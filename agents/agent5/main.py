"""
Agent 5 — Shopware-Schreiber.
FastAPI-Service: POST /run → 200 sofort, Schreiben im Hintergrund.
n8n triggert diesen Endpoint wenn ein Task den Status 'approved' erhält.

Ablauf:
  1. Task + approved Draft laden
  2. sw_language_id aus cf_locale_map → fehlt? → publish_failed
  3. cms_id fehlt? → publish_failed (kein Produkt identifizierbar)
  4. Backup: translated.*-Felder lesen (ShopwareReader) → content_backups schreiben
  5. Backup fehlgeschlagen? → Abbruch, publish_failed (nie ohne Backup schreiben)
  6. Payload aus Draft bauen (nur Felder mit Inhalt)
  7. PATCH via ShopwareWriter
  8. GSC-Position lesen (best effort, blockiert nicht)
  9. content_optimizations schreiben
  10. Status → published

POST /restore/{backup_id}: schreibt Backup-Daten zurück in Shopware.
GET  /health
GET  /status/{task_id}?tenant=
"""

import logging
import os
import secrets

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

import db
import discovery as disc
import shopware
import sulu

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)
log = logging.getLogger("agent5")

app = FastAPI(title="Agent 5 – Shopware-Schreiber")

# cms_type -> Agent-3-Content-Type (agents/agent3/prompts.py::_CMS_TYPE_MAP). Discovery muss
# field_templates unter DEMSELBEN content_type schreiben, den Agent 3 tatsaechlich abfragt -
# vorher wurde hier der rohe cms_type ("shopware_product") verwendet, Agent 3 fragt aber immer
# "product_page"/"category" ab. Bug entdeckt beim Live-Test von Issue #76: field_templates
# enthielt eine komplett verwaiste "shopware_product"-Zeilengruppe, nie von Agent 3 gelesen.
CMS_TYPE_TO_CONTENT_TYPE = {
    "shopware_product": "product_page",
    "shopware_category": "category",
    "shopware_glossary": "category",
    "shopware_blog": "blog",
}


class RunRequest(BaseModel):
    task_id: int
    tenant: str
    status: str = ""


class RestoreRequest(BaseModel):
    tenant: str


class DiscoverRequest(BaseModel):
    task_id: int
    tenant: str
    dry_run: bool = False


# Fallback, wenn cf_locale_map eines Mandanten noch voellig leer ist (Issue #284: ein per
# pg_dump --schema-only provisionierter Mandant hat keine einzige Zeile). Deckt sich mit dem
# Seed in core/init/002-baseline-seed.sql.
_DEFAULT_LOCALES = ("de-DE", "de-AT", "de-CH", "en-INT")


class LanguageSync(BaseModel):
    tenant: str


class SwitchErlebniswelt(BaseModel):
    task_id: int
    tenant: str
    status: str = ""


N8N_WEBHOOK_URL = os.environ.get("N8N_WEBHOOK_URL", "").rstrip("/")

# Issue #237: Shared-Secret-Header als zweite Schicht zusaetzlich zum internen-only
# Docker-Netzwerk (Defense in Depth, falls ein anderer Container im selben v2-net
# kompromittiert wird). Ein leerer/fehlender INTERNAL_AGENT_TOKEN blockt IMMER (fail closed).
# Besonders wichtig hier: Agent 5 kann Shopware-Live-Content ueberschreiben/Erlebniswelten
# wechseln/Backups zurueckschreiben.
INTERNAL_AGENT_TOKEN = os.environ.get("INTERNAL_AGENT_TOKEN", "")


def _verify_internal_token(x_internal_token: str = Header(default="")) -> None:
    # compare_digest statt "!=" (Issue #276 Punkt 9): ein normaler String-Vergleich
    # bricht beim ersten abweichenden Zeichen ab, die Laufzeit verraet dadurch, wie
    # viele Zeichen des Tokens stimmen. Ueber Netzwerk kaum ausnutzbar, aber der
    # zeitkonstante Vergleich kostet nichts.
    if not INTERNAL_AGENT_TOKEN or not secrets.compare_digest(x_internal_token, INTERNAL_AGENT_TOKEN):
        raise HTTPException(status_code=401, detail="Fehlender oder ungültiger Internal-Token.")


def _trigger_n8n(tenant: str, task_id: int, status: str, task_type: str = "") -> None:
    """Feuert n8n fuer den naechsten Pipeline-Schritt (fire-and-forget, best effort) -
    gleiche lokale Kopie wie in den anderen Agenten (agent1-4/main.py)."""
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


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/status/{task_id}", dependencies=[Depends(_verify_internal_token)])
def status(task_id: int, tenant: str) -> dict:
    row = db.get_task_status(tenant, task_id)
    if not row:
        raise HTTPException(404, f"Task {task_id} nicht gefunden")
    backups = db.list_backups_for_task(tenant, task_id)
    return {
        "task_id": row["id"],
        "status": row["status"],
        "cms_type": row["cms_type"],
        "locale": row["locale"],
        "published_at": row["published_at"].isoformat() if row["published_at"] else None,
        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
        "backups": [
            {
                "id": b["id"],
                "reason": b["backup_reason"],
                "created_at": b["created_at"].isoformat(),
                "restored_at": b["restored_at"].isoformat() if b["restored_at"] else None,
            }
            for b in backups
        ],
    }


@app.post("/run", dependencies=[Depends(_verify_internal_token)])
def run(req: RunRequest, background_tasks: BackgroundTasks) -> dict:
    log.info("Task %s (tenant=%s) empfangen", req.task_id, req.tenant)
    background_tasks.add_task(_process, req.task_id, req.tenant)
    return {"status": "accepted", "task_id": req.task_id}


@app.get("/erlebniswelten", dependencies=[Depends(_verify_internal_token)])
def erlebniswelten(tenant: str) -> list[dict]:
    """Liste verfuegbarer Shopping-Experiences fuer das Ziel-Erlebniswelt-Dropdown (Issue #76).
    tenant ist Pflicht-Query-Parameter (Issue #250 -- ShopwareReader braucht den Mandanten,
    um die richtigen shared.tenant_credentials-Zugangsdaten aufzuloesen)."""
    reader = shopware.ShopwareReader(tenant)
    return reader.list_product_detail_pages()


@app.post("/languages/sync", dependencies=[Depends(_verify_internal_token)])
def languages_sync(req: LanguageSync) -> dict:
    """
    Uebernimmt die Shopware-Sprach-UUIDs in cf_locale_map (Issue #284).

    Wird von cf-review aufgerufen: automatisch beim Speichern der Shopware-Zugangsdaten und
    per Button in der Mandanten-UI. Synchron, damit das Ergebnis direkt angezeigt werden kann.

    Zugeordnet wird ueber `locale.code`, nie ueber den Anzeigenamen der Sprache (der ist pro
    Installation frei vergeben). Locales ohne Treffer bleiben unangetastet — eine falsche UUID
    waere deutlich schlimmer als eine fehlende: Agent 5 bricht ohne UUID sauber ab, mit der
    falschen wuerde er Content in die Sprache eines anderen Marktes schreiben.
    """
    try:
        reader = shopware.ShopwareReader(req.tenant)
        languages = reader.list_languages()
    except Exception as exc:
        log.error("Sprach-Sync (%s) fehlgeschlagen: %s", req.tenant, exc)
        raise HTTPException(status_code=502, detail=f"Shopware nicht erreichbar: {exc}")

    bekannte = [row["locale"] for row in db.list_locale_map(req.tenant)] or list(_DEFAULT_LOCALES)
    mapping = shopware.match_language_ids(bekannte, languages)
    geaendert = db.set_locale_language_ids(req.tenant, mapping)
    ohne_treffer = [loc for loc in bekannte if loc not in mapping]

    log.info(
        "Sprach-Sync (%s): %d Sprache(n) im Shop, %d zugeordnet, %d geaendert, ohne Treffer: %s",
        req.tenant,
        len(languages),
        len(mapping),
        len(geaendert),
        ohne_treffer or "-",
    )
    return {
        "shop_languages": [{"code": lang.get("code"), "name": lang.get("name")} for lang in languages],
        "zugeordnet": mapping,
        "geaendert": geaendert,
        "ohne_treffer": ohne_treffer,
    }


@app.post("/discover", dependencies=[Depends(_verify_internal_token)])
def discover(req: DiscoverRequest) -> dict:
    """
    Liest Shopware-Erlebniswelt + CustomFields und befüllt field_templates.
    Synchron — cf-review zeigt Ergebnis direkt.
    """
    task = db.get_task(req.tenant, req.task_id)
    if not task:
        raise HTTPException(404, f"Task {req.task_id} nicht gefunden")
    if not task.get("cms_id"):
        # Kein Fehler: n8n ruft /discover automatisch bei JEDER 'researching'-Transition auf,
        # unabhaengig davon ob die Aufgabe ueberhaupt eine cms_id hat (z.B. manuell angelegte
        # Aufgaben ohne Opportunity-Verknuepfung). Das manuelle "Felder erkennen"-Formular in
        # cf-review ist bereits UI-seitig auf cms_id gegated -- dieser Fall betrifft also nur
        # den automatischen Aufruf, fuer den "nicht anwendbar" kein Agentenfehler ist (vorher:
        # HTTPException(422), landete faelschlich als rotes Agent-Fehler-Warnsymbol in
        # cf-review, siehe UX-Feedback 2026-07-05).
        log.info("Task %s: Discovery übersprungen — keine cms_id gesetzt.", req.task_id)
        return {"skipped": True, "reason": "Keine cms_id gesetzt — Erlebniswelt nicht erkennbar."}
    try:
        result = disc.run_discovery(
            tenant=req.tenant,
            cms_id=task["cms_id"],
            content_type=CMS_TYPE_TO_CONTENT_TYPE.get(task["cms_type"], task["cms_type"]),
            cms_type=task["cms_type"],
            dry_run=req.dry_run,
        )
        if not req.dry_run:
            db.set_task_erlebniswelt(req.tenant, req.task_id, result["erlebniswelt"])
        log.info("Discovery Task %s: %s", req.task_id, result)
        return result
    except Exception as exc:
        log.error("Discovery Task %s fehlgeschlagen: %s", req.task_id, exc)
        raise HTTPException(500, str(exc))


@app.post("/switch-erlebniswelt", dependencies=[Depends(_verify_internal_token)])
def switch_erlebniswelt(req: SwitchErlebniswelt, background_tasks: BackgroundTasks) -> dict:
    """n8n triggert diesen Endpoint wenn ein Task den Status 'switching_erlebniswelt' erhält
    (Issue #76). Synchron waere hier riskant (Shopware-PATCH + re-discovery kann dauern) -
    daher Background-Task wie /run."""
    log.info("Erlebniswelt-Wechsel Task %s (tenant=%s) empfangen", req.task_id, req.tenant)
    background_tasks.add_task(_switch_erlebniswelt, req.task_id, req.tenant)
    return {"status": "accepted", "task_id": req.task_id}


@app.post("/restore/{backup_id}", dependencies=[Depends(_verify_internal_token)])
def restore(backup_id: int, req: RestoreRequest, background_tasks: BackgroundTasks) -> dict:
    log.info("Restore Backup %s (tenant=%s)", backup_id, req.tenant)
    background_tasks.add_task(_restore, backup_id, req.tenant)
    return {"status": "accepted", "backup_id": backup_id}


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------


def _process(task_id: int, tenant: str) -> None:
    log.info("=== Agent 5 startet für Task %s ===", task_id)

    # Agentenlauf-Tracking (UX-Feedback 2026-07-05, Issue #102 Teilumsetzung).
    try:
        agent_run_id = db.start_agent_run(tenant, task_id, "agent5")
    except Exception as exc:
        log.warning("Agentenlauf-Tracking (Start) fehlgeschlagen: %s", exc)
        agent_run_id = None

    # 1. Task laden
    task = db.get_task(tenant, task_id)
    if not task:
        log.error("Task %s nicht gefunden (tenant=%s)", task_id, tenant)
        _finish_run(tenant, agent_run_id, "error", "Task nicht gefunden.")
        return

    # Issue #265 Phase 3: Sulu-Tasks laufen komplett getrennt vom Shopware-Pfad unten (eigene
    # Auth, eigenes Payload-Format, kein field_templates/target_map) -- siehe _process_sulu().
    if (task.get("cms_type") or "").startswith("sulu_"):
        _process_sulu(task_id, tenant, agent_run_id, task)
        return

    # 2. cms_id prüfen — ohne UUID kein Shopware-PATCH
    if not task.get("cms_id"):
        msg = (
            f"cms_id fehlt für Task {task_id} — Shopware-Entity nicht identifizierbar. "
            f"Bitte cms_id in cf_seo_opportunities oder cf_tasks setzen."
        )
        log.error(msg)
        db.set_task_failed(tenant, task_id, msg)
        _finish_run(tenant, agent_run_id, "error", msg)
        return

    # 3. cms_type prüfen
    entity = shopware.ENTITY_MAP.get(task["cms_type"])
    if not entity:
        msg = f"cms_type '{task['cms_type']}' nicht für Shopware-Schreiber geeignet (kein shopware_* Typ)."
        log.error(msg)
        db.set_task_failed(tenant, task_id, msg)
        _finish_run(tenant, agent_run_id, "error", msg)
        return

    # 4. sw_language_id aus cf_locale_map
    locale_row = db.get_locale_map(tenant, task["locale"])
    sw_lang = (locale_row or {}).get("sw_language_id")
    if not sw_lang:
        msg = (
            f"Shopware-Sprach-UUID für Locale '{task['locale']}' nicht konfiguriert. "
            f"Bitte sw_language_id in {tenant}_cf.cf_locale_map nachtragen."
        )
        log.error(msg)
        db.set_task_failed(tenant, task_id, msg)
        _finish_run(tenant, agent_run_id, "error", msg)
        return

    # 5. approved Draft laden
    draft = db.get_approved_draft(tenant, task_id)
    if not draft:
        msg = f"Kein approved Draft für Task {task_id} — Agent 4 muss zuerst laufen."
        log.error(msg)
        db.set_task_failed(tenant, task_id, msg)
        _finish_run(tenant, agent_run_id, "error", msg)
        return

    cms_id = task["cms_id"]
    locale = task["locale"]
    url = task["url"] or ""

    # 6. Payload aus Draft bauen — target_map-gesteuert ueber field_templates (Issue #45).
    # Vorgezogen (frueher nach dem Backup) damit wir VOR dem Backup wissen, welche
    # editor_slot-Felder (Issue #71) betroffen sind und deren Original mit sichern koennen.
    content_type = CMS_TYPE_TO_CONTENT_TYPE.get(task["cms_type"], task["cms_type"])
    erlebniswelt = task.get("erlebniswelt") or ""
    field_templates = db.get_active_field_templates(tenant, content_type, erlebniswelt)
    payload, fields_changed, slot_writes = shopware.build_payload(draft, field_templates)
    if not payload and not slot_writes:
        msg = "Payload leer — Draft enthält keine zu schreibenden Felder."
        log.error("Task %s — %s", task_id, msg)
        db.set_task_failed(tenant, task_id, msg)
        _finish_run(tenant, agent_run_id, "error", msg)
        return

    # 7. Backup: aktuellen Shopware-Inhalt lesen (translated.* + betroffene Slot-Originale)
    try:
        reader = shopware.ShopwareReader(tenant)
        native_fields = shopware.BACKUP_NATIVE_MAP.get(task["cms_type"], shopware.BACKUP_NATIVE)
        current = reader.read_translated(entity, cms_id, sw_lang, native_fields)
        slot_configs: dict[str, dict] = {}
        if slot_writes:
            for sw in slot_writes:
                slot_configs[sw["slot_id"]] = reader.read_slot_config(sw["slot_id"], sw_lang)
            current = {
                **current,
                "slots": {sid: ((cfg.get("content") or {}).get("value") or "") for sid, cfg in slot_configs.items()},
            }
        log.info(
            "Task %s — Backup-Lesen OK (entity=%s/%s, lang=%s, slots=%d)",
            task_id,
            entity,
            cms_id,
            sw_lang,
            len(slot_writes),
        )
    except Exception as exc:
        msg = f"Backup-Lesen fehlgeschlagen: {exc}"
        log.error("Task %s — %s", task_id, msg)
        db.set_task_failed(tenant, task_id, msg)
        _finish_run(tenant, agent_run_id, "error", msg)
        return

    # 8. Backup in DB schreiben — PFLICHT vor dem Schreiben
    try:
        backup_id = db.write_backup(
            tenant,
            task_id,
            draft["id"],
            url,
            locale,
            task["cms_type"],
            cms_id,
            current,
        )
        log.info("Task %s — Backup #%s gespeichert", task_id, backup_id)
    except Exception as exc:
        msg = f"Backup-Schreiben fehlgeschlagen: {exc}"
        log.error("Task %s — %s", task_id, msg)
        db.set_task_failed(tenant, task_id, msg)
        _finish_run(tenant, agent_run_id, "error", msg)
        return

    log.info("Task %s — Payload: %s", task_id, ", ".join(fields_changed))

    # 9. PATCH in Shopware (native + customFields) — nur wenn ueberhaupt vorhanden, ein
    # reiner Slot-Task (nur editor_slot-Felder aktiv) kann ein leeres payload haben.
    try:
        writer = shopware.ShopwareWriter(tenant)
        if payload:
            status_code = writer.patch(entity, cms_id, sw_lang, payload)
            log.info("Task %s — Shopware PATCH %s (HTTP %s)", task_id, entity, status_code)
    except Exception as exc:
        msg = f"Shopware-PATCH fehlgeschlagen: {exc}"
        log.error("Task %s — %s", task_id, msg)
        db.set_task_failed(tenant, task_id, msg)
        _finish_run(tenant, agent_run_id, "error", msg)
        return

    # 9b. PATCH je editor_slot (Issue #71) — Read-Merge: die in Schritt 7 gelesene config
    # wird wiederverwendet, nur content.value wird ersetzt (config ist ein json_object-Feld,
    # Shopware ersetzt es beim PATCH komplett statt zu mergen).
    slots_ok = 0
    for sw in slot_writes:
        try:
            cfg = slot_configs[sw["slot_id"]]
            cfg.setdefault("content", {})["value"] = sw["html"]
            writer.patch_slot(sw["slot_id"], sw_lang, cfg)
            slots_ok += 1
            log.info("Task %s — Slot-PATCH %s OK", task_id, sw["slot_id"])
        except Exception as exc:
            # Anders als beim Haupt-PATCH (Schritt 9, dort ist bei einem Fehler noch nichts
            # geschrieben) steht Shopware hier TEILWEISE beschrieben da: das Hauptfeld-PATCH
            # war erfolgreich, evtl. auch schon einzelne Slots. Es wird bewusst NICHT
            # automatisch zurueckgerollt (Issue #276 Punkt 13) -- ein Rollback ist selbst ein
            # Schreibvorgang und scheitert im Zweifel an derselben Stoerung, die schon diesen
            # PATCH hat scheitern lassen; das Ergebnis waere ein zweiter halber Schreibvorgang
            # statt eines sauberen Zustands. Stattdessen benennt die Meldung den Teilzustand
            # genau, damit am Backup bewusst entschieden werden kann.
            geschrieben = []
            if payload:
                geschrieben.append(f"{len(fields_changed)} Feld(er)")
            if slots_ok:
                geschrieben.append(f"{slots_ok} von {len(slot_writes)} Textbloecken")
            teil = " und ".join(geschrieben) if geschrieben else "nichts"
            msg = (
                f"Slot-PATCH {sw['slot_id']} fehlgeschlagen: {exc} — "
                f"ACHTUNG: Shopware ist teilweise beschrieben ({teil}). "
                f"Es wird nicht automatisch zurueckgesetzt. Der Stand von vor dem Schreiben "
                f"liegt als Backup vor und kann ueber 'Wiederherstellen' zurueckgespielt werden."
            )
            log.error("Task %s — %s", task_id, msg)
            db.set_task_failed(tenant, task_id, msg)
            _finish_run(tenant, agent_run_id, "error", msg)
            return

    # 10. GSC-Position für Impact-Marker (best effort)
    gsc = db.get_gsc_snapshot(tenant, url, locale)
    log.info("Task %s — GSC-Snapshot: %s", task_id, gsc or "nicht verfügbar")

    # 11. Impact-Marker schreiben
    try:
        db.write_optimization(
            tenant,
            task_id,
            draft["id"],
            url,
            locale,
            task["cms_type"],
            fields_changed,
            gsc.get("position"),
            gsc.get("ctr"),
            gsc.get("impressions"),
        )
    except Exception as exc:
        log.warning("Task %s — Impact-Marker fehlgeschlagen (nicht kritisch): %s", task_id, exc)

    # 12. Task → published
    db.set_task_published(tenant, task_id)
    log.info("=== Task %s veröffentlicht ✓ (backup=%s, felder=%s) ===", task_id, backup_id, fields_changed)
    _finish_run(tenant, agent_run_id, "success")


def _process_sulu(task_id: int, tenant: str, agent_run_id: int | None, task: dict) -> None:
    """Sulu-Gegenstueck zu _process() (Issue #265 Phase 3) — gleicher Backup-vor-Schreiben-
    Ablauf, aber ueber den Sulu-MCP-Server statt Shopwares Admin-REST-API. Agent 5 aktualisiert
    NUR eine bereits existierende Sulu-Seite (cms_id = Sulu-Page-UUID, manuell in Sulu Admin
    angelegt und in cf_tasks.cms_id eingetragen — analog zum bestehenden Shopware-Blog-Muster,
    "neue Blog-Posts werden manuell angelegt"), erstellt keine neuen Seiten."""

    # 1. cms_id prüfen — ohne UUID keine Sulu-Seite identifizierbar
    if not task.get("cms_id"):
        msg = (
            f"cms_id fehlt für Task {task_id} — Sulu-Seite nicht identifizierbar. "
            f"Bitte die Seite zuerst in Sulu anlegen und ihre UUID in cf_tasks.cms_id "
            f"eintragen."
        )
        log.error(msg)
        db.set_task_failed(tenant, task_id, msg)
        _finish_run(tenant, agent_run_id, "error", msg)
        return

    cms_type = task["cms_type"]
    if cms_type not in sulu.ENTITY_MAP:
        msg = f"cms_type '{cms_type}' nicht für Sulu-Schreiber geeignet."
        log.error(msg)
        db.set_task_failed(tenant, task_id, msg)
        _finish_run(tenant, agent_run_id, "error", msg)
        return

    # 2. sulu_locale + sulu_webspace_key aus cf_locale_map
    locale_row = db.get_locale_map(tenant, task["locale"]) or {}
    sulu_locale = locale_row.get("sulu_locale")
    webspace = locale_row.get("sulu_webspace_key")
    if not sulu_locale or not webspace:
        msg = (
            f"Sulu-Locale/Webspace für Locale '{task['locale']}' nicht vollständig "
            f"konfiguriert (sulu_locale={sulu_locale!r}, sulu_webspace_key={webspace!r}). "
            f"Bitte in {tenant}_cf.cf_locale_map nachtragen."
        )
        log.error(msg)
        db.set_task_failed(tenant, task_id, msg)
        _finish_run(tenant, agent_run_id, "error", msg)
        return

    # 3. approved Draft laden
    draft = db.get_approved_draft(tenant, task_id)
    if not draft:
        msg = f"Kein approved Draft für Task {task_id} — Agent 4 muss zuerst laufen."
        log.error(msg)
        db.set_task_failed(tenant, task_id, msg)
        _finish_run(tenant, agent_run_id, "error", msg)
        return

    cms_id = task["cms_id"]
    locale = task["locale"]
    url = task["url"] or ""

    # 4. Payload aus Draft bauen
    try:
        payload, fields_changed = sulu.build_payload(draft, cms_type)
    except Exception as exc:
        msg = f"Sulu-Payload-Aufbau fehlgeschlagen: {exc}"
        log.error("Task %s — %s", task_id, msg)
        db.set_task_failed(tenant, task_id, msg)
        _finish_run(tenant, agent_run_id, "error", msg)
        return
    if not any(k in payload for k in ("title", "content", "seo")):
        msg = "Payload leer — Draft enthält keine zu schreibenden Felder."
        log.error("Task %s — %s", task_id, msg)
        db.set_task_failed(tenant, task_id, msg)
        _finish_run(tenant, agent_run_id, "error", msg)
        return

    # 5. Sulu-Client aufbauen (Token-Refresh) + Backup: aktuellen Seiteninhalt lesen
    try:
        client = sulu.SuluClient(tenant)
        current = client.get_page(webspace, sulu_locale, cms_id)
        log.info("Task %s — Sulu-Backup-Lesen OK (uuid=%s, locale=%s)", task_id, cms_id, sulu_locale)
    except Exception as exc:
        msg = f"Sulu-Backup-Lesen fehlgeschlagen: {exc}"
        log.error("Task %s — %s", task_id, msg)
        db.set_task_failed(tenant, task_id, msg)
        _finish_run(tenant, agent_run_id, "error", msg)
        return

    # 6. Backup in DB schreiben — PFLICHT vor dem Schreiben
    try:
        backup_id = db.write_backup(tenant, task_id, draft["id"], url, locale, cms_type, cms_id, current)
        log.info("Task %s — Backup #%s gespeichert", task_id, backup_id)
    except Exception as exc:
        msg = f"Backup-Schreiben fehlgeschlagen: {exc}"
        log.error("Task %s — %s", task_id, msg)
        db.set_task_failed(tenant, task_id, msg)
        _finish_run(tenant, agent_run_id, "error", msg)
        return

    log.info("Task %s — Sulu-Payload: %s", task_id, ", ".join(fields_changed))

    # 7. Draft in Sulu schreiben (sulu_page_update)
    try:
        client.update_page(cms_id, sulu_locale, **payload)
        log.info("Task %s — Sulu-Update OK (uuid=%s)", task_id, cms_id)
    except Exception as exc:
        msg = f"Sulu-Update fehlgeschlagen: {exc}"
        log.error("Task %s — %s", task_id, msg)
        db.set_task_failed(tenant, task_id, msg)
        _finish_run(tenant, agent_run_id, "error", msg)
        return

    # 8. Veroeffentlichen (Sulu trennt Draft/Publish, anders als Shopware — ein PATCH allein
    # ist noch nicht live). Schlaegt dieser Schritt fehl, ist der Inhalt bereits als Draft
    # geschrieben (nicht automatisch zurueckgerollt, Issue #276 Punkt 13 — Backup deckt das ab).
    try:
        client.publish(cms_id, sulu_locale)
        log.info("Task %s — Sulu-Publish OK (uuid=%s)", task_id, cms_id)
    except Exception as exc:
        msg = (
            f"Sulu-Veröffentlichung fehlgeschlagen: {exc} — ACHTUNG: der Inhalt wurde bereits "
            f"als Draft in Sulu geschrieben, aber nicht veröffentlicht. Nicht automatisch "
            f"zurückgesetzt; Backup #{backup_id} kann bei Bedarf wiederhergestellt werden."
        )
        log.error("Task %s — %s", task_id, msg)
        db.set_task_failed(tenant, task_id, msg)
        _finish_run(tenant, agent_run_id, "error", msg)
        return

    # 9. GSC-Position für Impact-Marker (best effort)
    gsc = db.get_gsc_snapshot(tenant, url, locale)
    log.info("Task %s — GSC-Snapshot: %s", task_id, gsc or "nicht verfügbar")

    # 10. Impact-Marker schreiben
    try:
        db.write_optimization(
            tenant,
            task_id,
            draft["id"],
            url,
            locale,
            cms_type,
            fields_changed,
            gsc.get("position"),
            gsc.get("ctr"),
            gsc.get("impressions"),
        )
    except Exception as exc:
        log.warning("Task %s — Impact-Marker fehlgeschlagen (nicht kritisch): %s", task_id, exc)

    # 11. Task → published
    db.set_task_published(tenant, task_id)
    log.info("=== Task %s (Sulu) veröffentlicht ✓ (backup=%s, felder=%s) ===", task_id, backup_id, fields_changed)
    _finish_run(tenant, agent_run_id, "success")


def _restore_sulu(backup_id: int, tenant: str, backup: dict) -> None:
    """Sulu-Gegenstueck zu _restore() (Issue #265 Phase 3) — schreibt den Backup-Snapshot
    zurueck und veroeffentlicht ihn erneut (sonst bliebe die Live-Seite auf dem zurueckgesetzten
    Draft-Stand, wie beim urspruenglichen Schreibvorgang trennt Sulu Draft/Publish)."""
    task_id = backup.get("task_id")
    locale_row = db.get_locale_map(tenant, backup["locale"]) or {}
    sulu_locale = locale_row.get("sulu_locale")
    webspace = locale_row.get("sulu_webspace_key")
    if not sulu_locale or not webspace:
        _restore_failed(
            tenant, task_id, backup_id, f"sulu_locale/sulu_webspace_key für '{backup['locale']}' nicht konfiguriert"
        )
        return

    backup_data = backup["backup_data"] or {}
    restore_payload = {k: backup_data.get(k) for k in ("title", "content", "excerpt", "seo") if k in backup_data}

    try:
        client = sulu.SuluClient(tenant)
        client.update_page(backup["cms_id"], sulu_locale, **restore_payload)
    except Exception as exc:
        _restore_failed(tenant, task_id, backup_id, f"Sulu-Restore fehlgeschlagen, nichts zurückgeschrieben: {exc}")
        return
    try:
        client.publish(backup["cms_id"], sulu_locale)
    except Exception as exc:
        # Draft ist bereits zurueckgesetzt, live steht noch der alte Stand -- genau benennen.
        _restore_failed(
            tenant,
            task_id,
            backup_id,
            "TEILWEISE wiederhergestellt — Sulu-Entwurf zurückgesetzt, aber "
            f"Veröffentlichen fehlgeschlagen (live noch alter Stand): {exc}",
        )
        return

    db.mark_backup_restored(tenant, backup_id)
    log.info("=== Sulu-Backup %s erfolgreich wiederhergestellt ===", backup_id)


def _finish_run(tenant: str, agent_run_id: int | None, status: str, error: str | None = None) -> None:
    if agent_run_id is None:
        return
    try:
        db.finish_agent_run(tenant, agent_run_id, status, error)
    except Exception as exc:
        log.warning("Agentenlauf-Tracking (Ende) fehlgeschlagen: %s", exc)


def _switch_erlebniswelt(task_id: int, tenant: str) -> None:
    """Wechselt cmsPageId auf task.target_erlebniswelt (mit Backup vorher, Pflicht laut
    AGENTS.md), discovert danach neu fuer die NEUE Erlebniswelt und routet weiter zu
    'creating' (Issue #76)."""
    log.info("=== Agent 5 Erlebniswelt-Wechsel startet für Task %s ===", task_id)

    task = db.get_task(tenant, task_id)
    if not task:
        log.error("Task %s nicht gefunden (tenant=%s)", task_id, tenant)
        return

    target = task.get("target_erlebniswelt")
    if not target:
        msg = f"Task {task_id} hat keine target_erlebniswelt gesetzt — Wechsel abgebrochen."
        log.error(msg)
        db.set_task_failed(tenant, task_id, msg)
        return

    if not task.get("cms_id"):
        msg = f"cms_id fehlt für Task {task_id} — Erlebniswelt-Wechsel nicht möglich."
        log.error(msg)
        db.set_task_failed(tenant, task_id, msg)
        return

    entity = shopware.ENTITY_MAP.get(task["cms_type"])
    if not entity:
        msg = f"cms_type '{task['cms_type']}' nicht für Erlebniswelt-Wechsel geeignet."
        log.error(msg)
        db.set_task_failed(tenant, task_id, msg)
        return

    cms_id = task["cms_id"]

    # 1. Backup: aktuelle cmsPageId lesen — PFLICHT vor dem Schreiben
    try:
        reader = shopware.ShopwareReader(tenant)
        current_cms_page_id = reader.read_cms_page_id(entity, cms_id)
    except Exception as exc:
        msg = f"Erlebniswelt-Wechsel: Backup-Lesen fehlgeschlagen: {exc}"
        log.error("Task %s — %s", task_id, msg)
        db.set_task_failed(tenant, task_id, msg)
        return

    try:
        backup_id = db.write_backup(
            tenant,
            task_id,
            None,  # type: ignore[arg-type]  # see #345
            task.get("url") or "",
            task["locale"],
            task["cms_type"],
            cms_id,
            {"cmsPageId": current_cms_page_id},
            reason="cms_page_switch",
        )
        log.info(
            "Task %s — Erlebniswelt-Backup #%s gespeichert (cmsPageId=%s)", task_id, backup_id, current_cms_page_id
        )
    except Exception as exc:
        msg = f"Erlebniswelt-Wechsel: Backup-Schreiben fehlgeschlagen: {exc}"
        log.error("Task %s — %s", task_id, msg)
        db.set_task_failed(tenant, task_id, msg)
        return

    # 2. PATCH cmsPageId
    locale_row = db.get_locale_map(tenant, task["locale"])
    sw_lang = (locale_row or {}).get("sw_language_id")
    if not sw_lang:
        msg = f"Shopware-Sprach-UUID für Locale '{task['locale']}' nicht konfiguriert."
        log.error("Task %s — %s", task_id, msg)
        db.set_task_failed(tenant, task_id, msg)
        return

    try:
        writer = shopware.ShopwareWriter(tenant)
        writer.patch(entity, cms_id, sw_lang, {"cmsPageId": target})
        log.info("Task %s — cmsPageId gewechselt: %s → %s", task_id, current_cms_page_id, target)
    except Exception as exc:
        msg = f"Erlebniswelt-Wechsel: Shopware-PATCH fehlgeschlagen: {exc}"
        log.error("Task %s — %s", task_id, msg)
        db.set_task_failed(tenant, task_id, msg)
        return

    # 3. Neu discovern für die NEUE Erlebniswelt (liest das Produkt frisch, sieht die neue
    # cmsPageId und upserted field_templates dafür)
    try:
        content_type = CMS_TYPE_TO_CONTENT_TYPE.get(task["cms_type"], task["cms_type"])
        result = disc.run_discovery(tenant=tenant, cms_id=cms_id, content_type=content_type)
        db.set_task_erlebniswelt(tenant, task_id, result["erlebniswelt"])
        log.info("Task %s — Re-Discovery nach Wechsel OK: erlebniswelt=%s", task_id, result["erlebniswelt"])
    except Exception as exc:
        msg = f"Erlebniswelt-Wechsel: Re-Discovery fehlgeschlagen: {exc}"
        log.error("Task %s — %s", task_id, msg)
        db.set_task_failed(tenant, task_id, msg)
        return

    # 4. Ziel-Feld konsumiert, weiter zu 'creating'
    db.set_target_erlebniswelt(tenant, task_id, None)
    db.set_task_creating(tenant, task_id)
    _trigger_n8n(tenant, task_id, "creating", "")
    log.info("=== Task %s — Erlebniswelt-Wechsel abgeschlossen, Status → creating ===", task_id)


def _restore_failed(tenant: str, task_id: int | None, backup_id: int, msg: str) -> None:
    """Fehler eines Restore-Laufs sichtbar machen (Audit 2026-10-02, H4).

    Der Restore laeuft als BackgroundTask -- cf-review hat zu diesem Zeitpunkt laengst
    "gestartet" angezeigt. Ohne diesen Eintrag stand ein Fehlschlag nur im Container-Log,
    die Aufgabe sah danach aus, als sei nichts passiert. agent_errors speist die
    "Agent-Fehler"-Karte der Aufgabe und die Alarm-Mail.
    """
    log.error("Backup %s — %s", backup_id, msg)
    db.log_agent_error(tenant, task_id, "agent5:restore", f"Backup #{backup_id}: {msg}")


def _restore(backup_id: int, tenant: str) -> None:
    """Einstieg fuer den BackgroundTask. Faengt auch unerwartete Fehler ab (z. B. DB nicht
    erreichbar), damit kein Restore-Fehlschlag ohne agent_errors-Eintrag endet."""
    try:
        _do_restore(backup_id, tenant)
    except Exception as exc:
        log.exception("Restore Backup %s abgebrochen", backup_id)
        _restore_failed(tenant, None, backup_id, f"unerwarteter Fehler: {exc}")


def _do_restore(backup_id: int, tenant: str) -> None:
    log.info("=== Restore Backup %s (tenant=%s) ===", backup_id, tenant)

    backup = db.get_backup(tenant, backup_id)
    if not backup:
        _restore_failed(tenant, None, backup_id, f"nicht gefunden (tenant={tenant})")
        return
    task_id = backup.get("task_id")

    if (backup["cms_type"] or "").startswith("sulu_"):
        _restore_sulu(backup_id, tenant, backup)
        return

    locale_row = db.get_locale_map(tenant, backup["locale"])
    sw_lang = (locale_row or {}).get("sw_language_id")
    if not sw_lang:
        _restore_failed(tenant, task_id, backup_id, f"sw_language_id für '{backup['locale']}' nicht konfiguriert")
        return

    entity = shopware.ENTITY_MAP.get(backup["cms_type"])
    if not entity:
        _restore_failed(tenant, task_id, backup_id, f"cms_type '{backup['cms_type']}' nicht unterstützt")
        return

    backup_data = backup["backup_data"] or {}
    restore_payload: dict = {}

    if backup["backup_reason"] == "cms_page_switch":
        # Erlebniswelt-Backup (Issue #76) enthaelt NUR cmsPageId — nicht die generischen
        # Content-Felder mitbehandeln, sonst wuerde ein reiner Layout-Restore versehentlich
        # metaTitle/description/customFields auf None (= zurueck an DE gekoppelt) setzen.
        restore_payload["cmsPageId"] = backup_data.get("cmsPageId")
    else:
        # Native Felder aus Backup wiederherstellen (Issue #273).
        #
        # backup_data haelt in den Feldern selbst den AUFGELOESTEN Wert (translated.*) -- bei
        # einem erbenden AT/CH-Feld also den DE-Text, nicht null. Wuerde man den direkt
        # zurueckschreiben, entstuende daraus ein eigener, harter Marktwert und die Vererbung
        # waere gekappt: optisch identisch, strukturell falsch, und eine spaetere DE-Aenderung
        # schlaegt fuer diesen Markt nicht mehr durch. Welche Felder geerbt haben, steht
        # deshalb in "_inherited" (von read_translated() beim Backup mitgeschrieben).
        native_fields = shopware.BACKUP_NATIVE_MAP.get(backup["cms_type"], shopware.BACKUP_NATIVE)
        if "_inherited" not in backup_data and backup["locale"] != "de-DE":
            # Alt-Backup von vor #273: Vererbungszustand wurde nie erfasst und laesst sich
            # nachtraeglich nicht rekonstruieren (ein identischer Text kann geerbt ODER
            # bewusst gesetzt sein). Fallback auf das alte Verhalten -- aber sichtbar.
            log.warning(
                "Backup %s (%s) stammt von vor Issue #273 und kennt den Vererbungszustand "
                "nicht — die nativen Felder werden als harte Werte zurueckgeschrieben, "
                "zuvor geerbte Felder erben danach NICHT mehr von DE.",
                backup_id,
                backup["locale"],
            )
        native_payload, recoupled = shopware.build_restore_payload(backup_data, native_fields)
        restore_payload.update(native_payload)
        if recoupled:
            log.info(
                "Backup %s — %d Feld(er) werden wieder an DE gekoppelt: %s",
                backup_id,
                len(recoupled),
                ", ".join(sorted(recoupled)),
            )

        # customFields aus Backup
        cf = backup_data.get("customFields")
        restore_payload["customFields"] = cf  # None koppelt gesamten Block zurück

    try:
        writer = shopware.ShopwareWriter(tenant)
        writer.patch(entity, backup["cms_id"], sw_lang, restore_payload)
    except Exception as exc:
        _restore_failed(tenant, task_id, backup_id, f"Restore-PATCH fehlgeschlagen, nichts zurückgeschrieben: {exc}")
        return

    # editor_slot-Originale zurückschreiben (Issue #71) — Read-Merge wie beim urspruenglichen
    # Schreibvorgang: aktuelle config lesen, nur content.value auf den Backup-Wert zuruecksetzen.
    slots = backup_data.get("slots") or {}
    reader = shopware.ShopwareReader(tenant)
    done_slots = 0
    for slot_id, old_html in slots.items():
        try:
            cfg = reader.read_slot_config(slot_id, sw_lang)
            cfg.setdefault("content", {})["value"] = old_html
            writer.patch_slot(slot_id, sw_lang, cfg)
            done_slots += 1
            log.info("Backup %s — Slot %s zurückgesetzt", backup_id, slot_id)
        except Exception as exc:
            # Teilzustand genau benennen, wie beim Schreibvorgang selbst (Issue #276 Punkt 13).
            _restore_failed(
                tenant,
                task_id,
                backup_id,
                f"TEILWEISE wiederhergestellt — Hauptfelder und {done_slots} von {len(slots)} "
                f"Textblöcken zurückgeschrieben, Slot {slot_id} fehlgeschlagen: {exc}",
            )
            return

    db.mark_backup_restored(tenant, backup_id)
    log.info("=== Backup %s erfolgreich wiederhergestellt ===", backup_id)
