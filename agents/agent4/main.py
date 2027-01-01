"""
Agent 4 – Qualitätsprüfer.
FastAPI-Service: POST /run → 200 sofort, QA im Hintergrund.
n8n triggert diesen Endpoint wenn ein Task den Status 'qa' erhält.

Ablauf:
  1. Task + neuesten Draft laden
  2. Deterministische Prüfungen (Pflichtfelder, HTML, Längen, Keywords, Blocklist, Dup-Content)
  3a. Bestanden: Draft → approved, Task → review
  3b. Nicht bestanden (Retry < 3): qa_notes befüllen, Task → creating (Agent 3 startet erneut)
  3c. Nicht bestanden (Retry >= 3): Task → qa_failed, manueller Eingriff nötig
"""

import logging
import os
import secrets

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

import checks
import db

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)
log = logging.getLogger("agent4")

app = FastAPI(title="Agent 4 – Qualitätsprüfer")

# cms_type -> content_type, identisch zu agent3/prompts.py::_CMS_TYPE_MAP und
# cf-review/main.py::CMS_TYPE_TO_CONTENT_TYPE (Issue #45/#71, bewusst dupliziert -- kein
# gemeinsames Package zwischen den Agenten-Containern).
_CMS_TYPE_MAP = {
    "shopware_product": "product_page",
    "shopware_category": "category",
    "shopware_glossary": "category",
    "shopware_blog": "blog",
    "sulu_blog": "blog",
    "sulu_page": "blog",
}

N8N_WEBHOOK_URL = os.environ.get("N8N_WEBHOOK_URL", "").rstrip("/")

# Issue #237: Shared-Secret-Header als zweite Schicht zusaetzlich zum internen-only
# Docker-Netzwerk (Defense in Depth, falls ein anderer Container im selben v2-net
# kompromittiert wird). Ein leerer/fehlender INTERNAL_AGENT_TOKEN blockt IMMER (fail closed).
INTERNAL_AGENT_TOKEN = os.environ.get("INTERNAL_AGENT_TOKEN", "")


def _verify_internal_token(x_internal_token: str = Header(default="")) -> None:
    # compare_digest statt "!=" (Issue #276 Punkt 9): ein normaler String-Vergleich
    # bricht beim ersten abweichenden Zeichen ab, die Laufzeit verraet dadurch, wie
    # viele Zeichen des Tokens stimmen. Ueber Netzwerk kaum ausnutzbar, aber der
    # zeitkonstante Vergleich kostet nichts.
    if not INTERNAL_AGENT_TOKEN or not secrets.compare_digest(x_internal_token, INTERNAL_AGENT_TOKEN):
        raise HTTPException(status_code=401, detail="Fehlender oder ungültiger Internal-Token.")


def _trigger_n8n(tenant: str, task_id: int, status: str, task_type: str = "") -> None:
    """Feuert n8n fuer den naechsten Pipeline-Schritt (fire-and-forget, best effort)."""
    if not N8N_WEBHOOK_URL:
        return
    try:
        # The webhook uses header auth; without the token n8n answers 403 and the chain stops.
        response = httpx.post(
            N8N_WEBHOOK_URL,
            json={"task_id": task_id, "tenant": tenant, "status": status, "task_type": task_type},
            headers={"X-Internal-Token": INTERNAL_AGENT_TOKEN},
            timeout=10,
        )
        if response.status_code >= 400:
            log.warning("n8n-Trigger abgelehnt (HTTP %s, Status=%s, Task=%s)", response.status_code, status, task_id)
    except Exception as exc:
        log.warning("n8n-Trigger fehlgeschlagen (Status=%s, Task=%s): %s", status, task_id, exc)


class RunRequest(BaseModel):
    task_id: int
    tenant: str
    status: str = ""


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/status/{task_id}", dependencies=[Depends(_verify_internal_token)])
def status(task_id: int, tenant: str) -> dict:
    try:
        row = db.get_task_status(tenant, task_id)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    if not row:
        raise HTTPException(status_code=404, detail=f"Task {task_id} nicht gefunden (tenant={tenant})")
    return {
        "task_id": row["id"],
        "status": row["status"],
        "cms_type": row["cms_type"],
        "locale": row["locale"],
        "qa_retry_count": row["qa_retry_count"],
        "last_draft_id": row["last_draft_id"],
        "qa_notes": row["qa_notes"],
        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
    }


@app.post("/run", dependencies=[Depends(_verify_internal_token)])
def run(req: RunRequest, background_tasks: BackgroundTasks) -> dict:
    log.info("Task %s (tenant=%s) empfangen", req.task_id, req.tenant)
    background_tasks.add_task(_process, req.task_id, req.tenant)
    return {"status": "accepted", "task_id": req.task_id}


# ---------------------------------------------------------------------------
# Haupt-Worker
# ---------------------------------------------------------------------------


def _process(task_id: int, tenant: str) -> None:
    log.info("Starte QA für Task %s", task_id)

    # Agentenlauf-Tracking (UX-Feedback 2026-07-05, Issue #102 Teilumsetzung).
    try:
        agent_run_id = db.start_agent_run(tenant, task_id, "agent4")
    except Exception as exc:
        log.warning("Agentenlauf-Tracking (Start) fehlgeschlagen: %s", exc)
        agent_run_id = None

    # 1. Task laden
    try:
        task = db.get_task(tenant, task_id)
    except Exception as exc:
        log.error("DB-Fehler beim Laden von Task %s: %s", task_id, exc)
        _finish_run(tenant, agent_run_id, "error", str(exc))
        return

    if not task:
        log.error("Task %s nicht gefunden (tenant=%s)", task_id, tenant)
        _finish_run(tenant, agent_run_id, "error", "Task nicht gefunden.")
        return

    retry_count = task.get("qa_retry_count") or 0

    # 2. Neuesten Draft laden
    try:
        draft = db.get_latest_draft(tenant, task_id)
    except Exception as exc:
        log.error("Task %s: DB-Fehler beim Laden des Drafts: %s", task_id, exc)
        _finish_run(tenant, agent_run_id, "error", str(exc))
        return

    if not draft:
        log.error("Task %s: Kein Draft gefunden — Agent 3 muss zuerst laufen", task_id)
        _finish_run(tenant, agent_run_id, "error", "Kein Draft gefunden — Agent 3 muss zuerst laufen.")
        return

    # 3. Geschwister-Drafts (für Duplicate-Content-Check)
    sibling_drafts: list[dict] = []
    try:
        sibling_drafts = db.get_sibling_drafts(tenant, task_id)
    except Exception as exc:
        log.warning("Task %s: Geschwister-Drafts konnten nicht geladen werden: %s", task_id, exc)

    # 4. Blocklist laden
    blocklist: list[str] = []
    try:
        blocklist = db.get_blocklist(tenant)
    except Exception as exc:
        log.warning("Task %s: Blocklist konnte nicht geladen werden: %s", task_id, exc)

    # 5. Keyword aus Briefing + Begriffs-Kontext aus Recherche (Issue #52)
    primary_keyword = db.get_primary_keyword(task)
    term_context = db.get_term_context(task)

    # 5.5 field_templates-Abgleich (UX-Feedback 2026-07-13): welche der einzeln
    # (de)aktivierbaren Pflichtfelder (meta_title/meta_description/h1) sind fuer diesen
    # content_type/diese Erlebniswelt ueberhaupt aktiv? Best effort -- schlaegt der Abgleich
    # fehl, greift in checks.run_checks() der bisherige strikte Pflichtfeld-Check.
    active_fields = None
    try:
        content_type = _CMS_TYPE_MAP.get(task.get("cms_type") or "", "product_page")
        active_fields = db.get_active_field_keys(tenant, content_type, task.get("erlebniswelt") or "")
    except Exception as exc:
        log.warning("Task %s: field_templates-Abgleich fehlgeschlagen: %s", task_id, exc)

    # 5.6 Bekannte echte URLs aus dem Sitecrawl (Issue #51) fuer den Link-Check unten
    known_urls: set[str] | None = None
    try:
        known_urls = db.get_known_urls(tenant)
    except Exception as exc:
        log.warning("Task %s: Sitecrawl-URLs konnten nicht geladen werden: %s", task_id, exc)

    # 5.7 Bekannte kaputte externe Links aus dem letzten Sitecrawl-Lauf (Issue #151 Teil 2)
    broken_external_targets: set[str] | None = None
    try:
        broken_external_targets = db.get_broken_external_link_targets(tenant)
    except Exception as exc:
        log.warning("Task %s: kaputte externe Links konnten nicht geladen werden: %s", task_id, exc)

    # 6. Prüfungen
    draft_with_locale = dict(draft)
    draft_with_locale.setdefault("locale", task.get("locale") or "")

    passed, notes = checks.run_checks(
        draft=draft_with_locale,
        sibling_drafts=sibling_drafts,
        blocklist_patterns=blocklist,
        primary_keyword=primary_keyword,
        term_context=term_context,
        active_fields=active_fields,
        known_urls=known_urls,
        broken_external_targets=broken_external_targets,
        variants=(task.get("briefing_data") or {}).get("variants"),
        cms_type=task.get("cms_type"),
        page_url=task.get("url"),
        briefing=task.get("briefing_data") or {},
        facts=[task.get("custom_prompt"), term_context],
    )

    log.info(
        "Task %s — QA %s (%d Hinweise, Retry %d/%d)",
        task_id,
        "BESTANDEN" if passed else "NICHT BESTANDEN",
        len(notes),
        retry_count,
        db.QA_MAX_RETRIES,
    )
    for note in notes:
        log.info("  %s", note)

    # 7. Ergebnis speichern
    try:
        if passed:
            db.write_qa_pass(tenant, task_id, draft["id"], notes)
            log.info("Task %s — Status → review", task_id)
            # 'review' ist ein manuelles Gate — kein automatischer n8n-Trigger
        else:
            new_status = db.write_qa_fail(tenant, task_id, draft["id"], notes, retry_count)
            log.info("Task %s — Status → %s (retry %d)", task_id, new_status, retry_count + 1)
            # Issue #120: manuelles Gate -- siehe Agent 1.
            if new_status == "creating" and task.get("auto_advance", True):
                _trigger_n8n(tenant, task_id, "creating", task.get("task_type", ""))
    except Exception as exc:
        log.error("Task %s: DB-Fehler beim Schreiben des QA-Ergebnisses: %s", task_id, exc)
        _finish_run(tenant, agent_run_id, "error", str(exc))
        return

    # QA ist erfolgreich GELAUFEN, unabhaengig davon ob der Content bestanden hat --
    # "bestanden/nicht bestanden" ist ein inhaltliches Ergebnis (siehe qa_notes), keine
    # Agenten-Stoerung.
    _finish_run(tenant, agent_run_id, "success")


def _finish_run(tenant: str, agent_run_id: int | None, status: str, error: str | None = None) -> None:
    if agent_run_id is None:
        return
    try:
        db.finish_agent_run(tenant, agent_run_id, status, error)
    except Exception as exc:
        log.warning("Agentenlauf-Tracking (Ende) fehlgeschlagen: %s", exc)
