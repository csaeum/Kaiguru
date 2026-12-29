"""
Agent 3 – Content-Creator.
FastAPI-Service: POST /run → 200 sofort, Content-Erstellung im Hintergrund.
n8n triggert diesen Endpoint wenn ein Task den Status 'creating' erhält.

Ablauf:
  1. Task + Briefing laden
  2. Modus bestimmen: optimize | market_derive
  3. Hauptcontent per Dify/Mistral erstellen → content_drafts
  4. Wenn create_social_posts=True: 5 Social-Varianten erstellen → content_drafts
  5. Status → 'qa' (triggert Agent 4)
"""

import logging
import os
import secrets

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

import db
import dify
import html_clean
import link_validation
import prompts

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)
log = logging.getLogger("agent3")

app = FastAPI(title="Agent 3 – Content-Creator")

_DERIVE_LOCALES = {"de-AT", "de-CH", "en-INT"}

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


# agents/agent5/discovery.py setzt neu entdeckte Felder automatisch active=true, auch ohne
# bestaetigte Instruction (Platzhalter-Prefix "Discovery:") -- Issue #119 Punkt 11.
_PLACEHOLDER_INSTRUCTION_PREFIX = "Discovery:"


def _has_confirmed_instruction(template: dict) -> bool:
    instruction = (template.get("instruction") or "").strip()
    return bool(instruction) and not instruction.startswith(_PLACEHOLDER_INSTRUCTION_PREFIX)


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
    task_type: str = ""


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
        "drafts_created": int(row["drafts_created"] or 0),
        "last_dify_run_id": row["last_dify_run_id"],
        "last_error": row["last_error"],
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
    log.info("Starte Content-Erstellung für Task %s", task_id)

    # Agentenlauf-Tracking (UX-Feedback 2026-07-05, Issue #102 Teilumsetzung).
    try:
        agent_run_id = db.start_agent_run(tenant, task_id, "agent3")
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

    if not task.get("briefing_data"):
        _fail(tenant, task_id, "Kein briefing_data — Agent 1 muss zuerst laufen.", agent_run_id)
        return

    cms_type = task.get("cms_type") or "shopware_product"
    locale = task.get("locale") or "de-DE"
    content_type = prompts.content_type_for(cms_type)

    # 2. Field-Templates laden (erlebniswelt-spezifisch falls von Agent 5 discovery erkannt,
    # siehe Issue #76 — vorher wurde erlebniswelt hier nie durchgereicht und Agent 3 nutzte
    # deshalb immer nur das Default-Feldset)
    try:
        templates = db.get_field_templates(tenant, content_type, task.get("erlebniswelt") or "")
    except Exception as exc:
        _fail(tenant, task_id, f"Fehler beim Laden der Field-Templates: {exc}", agent_run_id)
        return

    if not templates:
        _fail(tenant, task_id, f"Keine field_templates für content_type='{content_type}' gefunden.", agent_run_id)
        return

    # Issue #119 Punkt 11: Felder mit leerer oder unbestaetigter Discovery-Platzhalter-Instruction
    # nicht ans LLM schicken (sonst generiert Agent 3 Content fuer Felder, deren Instruction nie
    # ein Mensch geprueft hat).
    templates = [t for t in templates if _has_confirmed_instruction(t)]
    if not templates:
        _fail(
            tenant,
            task_id,
            f"Alle field_templates für content_type='{content_type}' haben eine unbestätigte "
            "Discovery-Platzhalter-Instruction — bitte in den Feld-Einstellungen prüfen/bestätigen.",
            agent_run_id,
        )
        return

    # 3. Markt-Profil laden
    market_profile = None
    try:
        market_profile = db.get_market_profile(tenant, locale)
    except Exception as exc:
        log.warning("Task %s: Markt-Profil konnte nicht geladen werden: %s", task_id, exc)

    research_data = task.get("seo_research_data")

    # 3b. Interne Linkvorschlaege aus dem Sitecrawl-Snapshot anreichern (Issue #51-Folgeschritt).
    # Best effort, nicht persistiert - nur fuer diesen Prompt-Render, kein DB-Schreibvorgang.
    try:
        primary_kw = (
            ((research_data or {}).get("primary_keyword") or {}).get("keyword")
            or (task.get("briefing_data") or {}).get("seo_context", {}).get("primary_keyword")
            or ""
        )
        candidates = db.get_internal_link_candidates(tenant, task.get("url") or "", primary_kw, locale)
        if candidates:
            research_data = {**(research_data or {}), "internal_link_candidates": candidates}
    except Exception as exc:
        log.warning("Task %s: interne Linkvorschlaege konnten nicht geladen werden: %s", task_id, exc)

    # 4. Modus bestimmen und Hauptcontent erstellen
    main_draft_id = _run_main_content(
        tenant, task_id, task, templates, market_profile, content_type, locale, research_data, agent_run_id
    )
    if main_draft_id is None:
        return

    # 5. Social-Varianten (wenn gewünscht)
    if task.get("create_social_posts"):
        _run_social_variants(tenant, task_id, task, main_draft_id, locale)

    # 6. Status → 'qa' (triggert Agent 4 via n8n)
    try:
        db.set_task_status(tenant, task_id, "qa")
        log.info("Task %s — Content erstellt, Status → qa", task_id)
    except Exception as exc:
        log.error("Task %s: Fehler beim Setzen von Status 'qa': %s", task_id, exc)
        _finish_run(tenant, agent_run_id, "error", str(exc))
        return

    _finish_run(tenant, agent_run_id, "success")
    # Issue #120: manuelles Gate -- siehe Agent 1.
    if task.get("auto_advance", True):
        _trigger_n8n(tenant, task_id, "qa", task.get("task_type", ""))


# ---------------------------------------------------------------------------
# Hauptcontent
# ---------------------------------------------------------------------------


def _run_main_content(
    tenant: str,
    task_id: int,
    task: dict,
    templates: list[dict],
    market_profile: dict | None,
    content_type: str,
    locale: str,
    research_data: dict | None,
    agent_run_id: int | None,
) -> int | None:
    """Erstellt Hauptcontent (optimize oder market_derive). Gibt Draft-ID zurück oder None bei Fehler."""

    locale_is_derived = locale in _DERIVE_LOCALES
    de_draft = None

    if locale_is_derived:
        try:
            de_draft = db.get_de_draft(tenant, task_id)
        except Exception as exc:
            log.warning("Task %s: DE-Draft konnte nicht geladen werden: %s", task_id, exc)

    # Modus und Prompt wählen
    if locale_is_derived and de_draft:
        mode = "market_derive"
        system_prompt = prompts.render_derive_system(templates, market_profile, tenant)
        user_prompt = prompts.render_derive_user(task, de_draft, tenant)
        source_type = "sibling"
        source_ref = f"draft:{de_draft['id']}"
        log.info("Task %s — Modus: market_derive (DE-Draft #%s → %s)", task_id, de_draft["id"], locale)
    else:
        mode = "optimize"
        system_prompt = prompts.render_main_system(
            templates, content_type, market_profile, tenant, cms_type=task.get("cms_type") or ""
        )
        user_prompt = prompts.render_main_user(task, research_data, tenant)
        source_type = "briefing"
        source_ref = None
        log.info("Task %s — Modus: %s (locale=%s, content_type=%s)", task_id, mode, locale, content_type)

    # Dify aufrufen
    try:
        dify_resp = dify.call_workflow(system_prompt, user_prompt)
        parsed = dify.parse_llm_json(dify_resp)
        run_id, tokens = dify.get_run_meta(dify_resp)
    except Exception as exc:
        _fail(tenant, task_id, f"Dify-Fehler beim Hauptcontent: {exc}", agent_run_id)
        return None

    # Output aufteilen und speichern
    core, extra, body_format = prompts.split_main_output(templates, parsed, research_data, locale)

    # Issue #257: erfundene interne Links deterministisch durch einen echten, noch unbenutzten
    # Kandidaten ersetzen (oder ersatzlos entfernen wenn keiner mehr uebrig ist), statt sich
    # auf einen QA-Retry zu verlassen. Best effort -- schlaegt die Validierung fehl (z.B.
    # Sitecrawl-Tabelle nicht erreichbar), bleibt der Draft unveraendert und QA faengt einen
    # erfundenen Link wie bisher ab.
    try:
        known_urls = db.get_known_urls(tenant)
        link_candidates = (research_data or {}).get("internal_link_candidates") or []

        def _lookup_by_anchor(anchor: str) -> list[dict]:
            # Nur fuer erfundene Links ohne Treffer im Pool: Suche mit dem Ankertext statt dem Hauptkeyword.
            return db.get_internal_link_candidates(tenant, task.get("url") or "", anchor, locale, limit=12)

        core, extra, fix_notes = link_validation.validate_and_fix_links(
            core, extra, known_urls, link_candidates, _lookup_by_anchor
        )
        for note in fix_notes:
            log.info("Task %s — Link-Validierung: %s", task_id, note)
    except Exception as exc:
        log.warning("Task %s: Link-Validierung fehlgeschlagen (Draft bleibt unveraendert): %s", task_id, exc)

    # Produktbeschreibung: kein Umschlag-div, keine CSS-Klassen (das Theme kuerzt `.product-description`
    # auf drei Zeilen). Best effort, ein Fehler hier laesst den Draft unveraendert.
    if content_type == "product_page" and isinstance(core.get("body"), str):
        try:
            cleaned_body, html_notes = html_clean.clean_product_html(core["body"])
            core = {**core, "body": cleaned_body}
            for note in html_notes:
                log.info("Task %s — HTML bereinigt: %s", task_id, note)
        except Exception as exc:
            log.warning("Task %s: HTML-Bereinigung fehlgeschlagen (Draft bleibt unveraendert): %s", task_id, exc)

    briefing = task.get("briefing_data") or {}
    live = briefing.get("live_content") or {}
    image_refs = [img for img in (live.get("images") or []) if isinstance(img, str)]

    try:
        draft_id = db.write_draft(
            tenant=tenant,
            task_id=task_id,
            url=task.get("url") or "",
            locale=locale,
            content_type=content_type,
            mode=mode,
            core=core,
            extra=extra,
            body_format=body_format,
            platform=None,
            image_refs=image_refs,
            source_type=source_type,
            source_ref=source_ref,
            parent_draft_id=None,
            dify_run_id=run_id,
            tokens_completion=tokens,
        )
        log.info("Task %s — Hauptcontent gespeichert: draft #%s (%s, %d Tokens)", task_id, draft_id, mode, tokens or 0)
        return draft_id
    except Exception as exc:
        _fail(tenant, task_id, f"DB-Fehler beim Speichern des Hauptcontent: {exc}", agent_run_id)
        return None


# ---------------------------------------------------------------------------
# Social-Varianten
# ---------------------------------------------------------------------------


def _run_social_variants(
    tenant: str,
    task_id: int,
    task: dict,
    main_draft_id: int,
    locale: str,
) -> None:
    """Erstellt alle 5 Social-Varianten als separate Drafts (parent_draft_id = main_draft_id)."""
    briefing = task.get("briefing_data") or {}
    live = briefing.get("live_content") or {}
    url = task.get("url") or ""

    # Hauptcontent als Basis für Social (body_text der Live-Seite als Kontext)
    main_content = (live.get("body_text") or "")[:4000]

    for platform in prompts.SOCIAL_PLATFORMS:
        try:
            sys_prompt = prompts.render_social_system(platform, url, tenant)
            user_prompt = prompts.render_social_user(task, main_content, tenant)
            dify_resp = dify.call_workflow(sys_prompt, user_prompt)
            parsed = dify.parse_llm_json(dify_resp)
            run_id, tokens = dify.get_run_meta(dify_resp)

            body, meta_title, extra = prompts.split_social_output(platform, parsed)
            core = {"body": body, "meta_title": meta_title, "meta_description": None, "h1": None}

            draft_id = db.write_draft(
                tenant=tenant,
                task_id=task_id,
                url=url,
                locale=locale,
                content_type=prompts.content_type_for(task.get("cms_type") or "shopware_product"),
                mode="social",
                core=core,
                extra=extra,
                body_format="text",
                platform=platform,
                image_refs=[],
                source_type="main_draft",
                source_ref=f"draft:{main_draft_id}",
                parent_draft_id=main_draft_id,
                dify_run_id=run_id,
                tokens_completion=tokens,
            )
            log.info("Task %s — Social-Variant '%s' gespeichert: draft #%s", task_id, platform, draft_id)

        except Exception as exc:
            log.error("Task %s — Social-Variant '%s' fehlgeschlagen: %s", task_id, platform, exc)
            # Einzelner Social-Fehler bricht den gesamten Task nicht ab


# ---------------------------------------------------------------------------
# Fehlerbehandlung
# ---------------------------------------------------------------------------


def _finish_run(tenant: str, agent_run_id: int | None, status: str, error: str | None = None) -> None:
    if agent_run_id is None:
        return
    try:
        db.finish_agent_run(tenant, agent_run_id, status, error)
    except Exception as exc:
        log.warning("Agentenlauf-Tracking (Ende) fehlgeschlagen: %s", exc)


def _fail(tenant: str, task_id: int, reason: str, agent_run_id: int | None = None) -> None:
    log.error("Task %s fehlgeschlagen: %s", task_id, reason)
    try:
        db.write_failed(tenant, task_id, reason)
    except Exception as exc:
        log.error("Fehler beim Schreiben des Fehlerstatus für Task %s: %s", task_id, exc)
    _finish_run(tenant, agent_run_id, "error", reason)
