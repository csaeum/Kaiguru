"""
Agent 1 – Datenbriefing.
FastAPI-Service: POST /run → 200 sofort, Arbeit im Hintergrund.
n8n ruft diesen Endpoint auf wenn Status auf 'briefing' gesetzt wird.
"""

import logging
import os
import secrets

import httpx
from bs4 import BeautifulSoup
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

import crawler
import db
import product_data
import shopware as sw
import sulu as su

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)
log = logging.getLogger("agent1")

app = FastAPI(title="Agent 1 – Datenbriefing")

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


# cms_type -> content_type (identisch zu agent3/prompts.py _CMS_TYPE_MAP
# und agent5/main.py CMS_TYPE_TO_CONTENT_TYPE)
CMS_TYPE_TO_CONTENT_TYPE = {
    "shopware_product": "product_page",
    "shopware_category": "category",
    "shopware_glossary": "category",
}

# shopware_glossary ist technisch dieselbe Shopware-Category-Entity wie shopware_category (siehe
# shopware.py::ENTITY_MAP) - Shopwares eigene seo-url-Route kennt diesen Unterschied nicht
# (liefert immer "shopware_category" zurueck). Ohne diesen Alias wuerde die cms_id-Autoaufloesung
# unten JEDES Mal "weicht ab" loggen und cms_id nie setzen.
GLOSSARY_ROUTE_ALIAS = {"shopware_glossary": "shopware_category"}


def _physical_cms_type(cms_type: str) -> str:
    return GLOSSARY_ROUTE_ALIAS.get(cms_type, cms_type)


def _headings_from_html(html: str) -> set[str]:
    if not html:
        return set()
    soup = BeautifulSoup(html, "lxml")
    return {
        tag.get_text(separator=" ", strip=True)
        for tag in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"])
        if tag.get_text(strip=True)
    }


def _split_reserved_editable(headings: list[dict], raw_texts: set[str]) -> tuple[list[dict], list[dict]]:
    """Trennt Container-Headings in reserved (fest, nicht von Agent 3 editierbar)
    und editable (kommt aus einem Feld, das Agent 3 sowieso neu schreibt)."""
    reserved, editable = [], []  # type: ignore[var-annotated]  # see #345
    for h in headings:
        (editable if h["text"] in raw_texts else reserved).append(h)
    return reserved, editable


def _load_shopware_snapshot(tenant: str, task: dict, locale: str) -> dict | None:
    """Liest den aktuellen Shopware-Rohzustand einmal und liefert daraus zwei Dinge:
    - shopware_fields / shopware_editor_slots: "Vorher"-Snapshot fuers Review (Issue #45)
    - raw_texts: Heading-Texte aus den editierbaren Rohfeldern, fuer den
      headings_reserved/editable-Split (Issue #48)

    None wenn cms_id fehlt oder der cms_type nicht Shopware-basiert ist.
    raw_texts bleibt None (nicht ein leeres set()) wenn kein aktives HTML-Feld
    konfiguriert ist — sonst wuerde _process() faelschlich ALLE Headings als
    "reserved" markieren statt den Split ganz zu ueberspringen (Issue #48-Verhalten)."""
    cms_type = task.get("cms_type") or ""
    cms_id = task.get("cms_id")
    entity = sw.ENTITY_MAP.get(cms_type)
    if not entity or not cms_id:
        return None

    sw_lang = db.get_sw_language_id(tenant, locale) or ""
    reader = sw.ShopwareReader(tenant)
    native_fields = sw.NATIVE_FIELDS_MAP.get(cms_type, ("name", "metaTitle", "metaDescription", "description"))
    translated = reader.read_translated(entity, cms_id, sw_lang, native_fields)

    result: dict = {
        "shopware_fields": translated,
        "shopware_editor_slots": {},
        "raw_texts": None,
    }

    content_type = CMS_TYPE_TO_CONTENT_TYPE.get(cms_type, cms_type)
    erlebniswelt = task.get("erlebniswelt") or ""
    targets = db.get_html_field_targets(tenant, content_type, erlebniswelt)
    if not targets:
        return result

    raw_texts: set[str] = set()
    cms_page_id: str | None = None

    for t in targets:
        shopware_target = t.get("shopware_target") or ""
        if t.get("target_kind") == "editor_slot" and shopware_target.startswith("cms_slot:"):
            if cms_page_id is None:
                cms_page_id = reader.read_cms_page_id(entity, cms_id) or ""
            if cms_page_id and not result["shopware_editor_slots"]:
                result["shopware_editor_slots"] = reader.read_editor_slots(cms_page_id)
            slot_id = shopware_target.removeprefix("cms_slot:")
            raw_texts |= _headings_from_html(result["shopware_editor_slots"].get(slot_id, ""))
        elif t.get("field_key") == "description":
            raw_texts |= _headings_from_html(translated.get("description", ""))

    result["raw_texts"] = raw_texts
    return result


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


@app.post("/run", dependencies=[Depends(_verify_internal_token)])
def run(req: RunRequest, background_tasks: BackgroundTasks) -> dict:
    """n8n sendet hier den Task-Trigger. Antwort sofort, Arbeit im Hintergrund."""
    log.info("Task %s (tenant=%s) empfangen", req.task_id, req.tenant)
    background_tasks.add_task(_process, req.task_id, req.tenant)
    return {"status": "accepted", "task_id": req.task_id}


# ---------------------------------------------------------------------------
# Hauptlogik
# ---------------------------------------------------------------------------


def _process(task_id: int, tenant: str) -> None:
    log.info("Starte Briefing für Task %s", task_id)

    # Agentenlauf-Tracking (UX-Feedback 2026-07-05, Issue #102 Teilumsetzung): 'running' beim
    # Start, 'success'/'error' an jedem Ausgang von _process(). Best effort -- ein Fehler beim
    # Tracking selbst darf den eigentlichen Lauf nie verhindern.
    try:
        agent_run_id = db.start_agent_run(tenant, task_id, "agent1")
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

    url = task.get("url") or ""
    locale = task.get("locale") or "de-DE"
    sales_channel = db.LOCALE_TO_CHANNEL.get(locale, "de")
    custom_prompt = task.get("custom_prompt") or ""
    opportunity_id = task.get("opportunity_id")

    if not url:
        _fail(tenant, task_id, "Keine URL hinterlegt — Briefing nicht möglich.", agent_run_id)
        return

    # 2. Seite crawlen
    try:
        container_selector = db.get_crawl_selector(tenant, task.get("cms_type") or "")
    except Exception as exc:
        log.warning("Crawl-Selektor nicht ladbar (Task %s): %s", task_id, exc)
        container_selector = None

    # SSRF-Allowlist (Issue #275): cf_tasks.url ist ein freies Formularfeld, Agent 1 haengt
    # am selben Docker-Netz wie n8n/Dify. Faellt die Abfrage aus, bleibt die Menge
    # leer und crawler.crawl() lehnt JEDE URL ab -- bewusst, statt ungeschuetzt zu crawlen.
    try:
        allowed_hosts = db.get_allowed_hosts(tenant)
    except Exception as exc:
        log.warning("Allowlist nicht ladbar (Task %s): %s", task_id, exc)
        allowed_hosts = set()

    try:
        live_content = crawler.crawl(url, container_selector, allowed_hosts)
    except RuntimeError as exc:
        _fail(tenant, task_id, str(exc), agent_run_id)
        return
    except Exception as exc:
        _fail(tenant, task_id, f"Unerwarteter Crawler-Fehler: {exc}", agent_run_id)
        return

    # 2a. cms_id automatisch aufloesen falls noch nicht gesetzt (Nachtrag Issue #109/#110,
    # 2026-07-05) -- cf_tasks.cms_id wird sonst so gut wie nie automatisch befuellt (nur wenn
    # die zugrundeliegende Opportunity es zufaellig schon hatte), was den Shopware-Snapshot
    # unten UND die Erlebniswelt-Erkennung in Agent 5 bisher meist komplett blockiert hat.
    # Best effort: ein Aufloesungsfehler stoppt das Briefing nicht, cms_id bleibt dann leer.
    physical_cms_type = _physical_cms_type(task.get("cms_type") or "")
    if not task.get("cms_id") and physical_cms_type in sw.ROUTE_TO_CMS_TYPE.values():
        try:
            resolved = sw.resolve_cms_id(url, tenant)
        except Exception as exc:
            log.warning("cms_id-Aufloesung fehlgeschlagen (Task %s): %s", task_id, exc)
            resolved = None
        if resolved:
            resolved_cms_type, resolved_cms_id = resolved
            if resolved_cms_type != physical_cms_type:
                log.warning(
                    "Task %s: aufgeloester cms_type '%s' weicht vom gespeicherten '%s' ab — "
                    "cms_id wird NICHT gesetzt, bitte manuell pruefen.",
                    task_id,
                    resolved_cms_type,
                    task.get("cms_type"),
                )
            else:
                db.set_task_cms_id(tenant, task_id, resolved_cms_id)
                task["cms_id"] = resolved_cms_id
                log.info("Task %s: cms_id automatisch aufgeloest -> %s", task_id, resolved_cms_id)

    # 2a-sulu. Dasselbe fuer Sulu-Aufgaben (Issue #265 Phase 4) -- eigener Zweig statt
    # Erweiterung von sw.ROUTE_TO_CMS_TYPE, da Sulu keine seo-url-Suche kennt (siehe
    # sulu.py-Modul-Docstring). Braucht zusaetzlich Webspace+Locale aus cf_locale_map, die es
    # fuer Shopware nicht braucht.
    if not task.get("cms_id") and physical_cms_type in ("sulu_page", "sulu_blog"):
        try:
            locale_map = db.get_sulu_locale_map(tenant, locale)
        except Exception as exc:
            log.warning("Sulu-Locale-Map nicht ladbar (Task %s): %s", task_id, exc)
            locale_map = None
        if not locale_map or not locale_map.get("sulu_locale") or not locale_map.get("sulu_webspace_key"):
            log.warning(
                "Task %s: sulu_locale/sulu_webspace_key fuer Locale '%s' nicht konfiguriert — "
                "cms_id kann nicht aufgeloest werden (siehe cf_locale_map).",
                task_id,
                locale,
            )
        else:
            try:
                resolved_cms_id = su.resolve_cms_id(  # type: ignore[assignment]  # see #345
                    url,
                    tenant,
                    locale_map["sulu_webspace_key"],
                    locale_map["sulu_locale"],
                )
            except Exception as exc:
                log.warning("Sulu-cms_id-Aufloesung fehlgeschlagen (Task %s): %s", task_id, exc)
                resolved_cms_id = None  # type: ignore[assignment]  # see #345
            if resolved_cms_id:
                db.set_task_cms_id(tenant, task_id, resolved_cms_id)
                task["cms_id"] = resolved_cms_id
                log.info("Task %s: Sulu-cms_id automatisch aufgeloest -> %s", task_id, resolved_cms_id)

    # 2b. Shopware-Rohzustand: Vorher-Snapshot (Issue #45) + Feld-Abgleich (Issue #48)
    try:
        snapshot = _load_shopware_snapshot(tenant, task, locale)
    except Exception as exc:
        log.warning("Shopware-Snapshot nicht ladbar (Task %s): %s", task_id, exc)
        snapshot = None
    if snapshot is not None:
        live_content["shopware_fields"] = snapshot["shopware_fields"]
        if snapshot["shopware_editor_slots"]:
            live_content["shopware_editor_slots"] = snapshot["shopware_editor_slots"]
        if snapshot["raw_texts"] is not None:
            reserved, editable = _split_reserved_editable(live_content["headings"], snapshot["raw_texts"])
            live_content["headings_reserved"] = reserved
            live_content["headings_editable"] = editable

    # 2c. Maintained product data. Best effort: it must not stop the briefing.
    product_info: dict | None = None
    if physical_cms_type == "shopware_product" and task.get("cms_id"):
        try:
            product_info = product_data.load(
                tenant,
                task["cms_id"],
                sales_channel,
                allowed_hosts,
                live_content.get("pdf_texts") or [],
            )
        except Exception as exc:
            log.warning("Produktdaten nicht ladbar (Task %s): %s", task_id, exc)

    # 2d. Variant names (colors, sizes, ...). Agent 3 must not put them into the texts (#397).
    # Best effort: it must not stop the briefing.
    variants: dict | None = None
    if physical_cms_type == "shopware_product" and task.get("cms_id"):
        try:
            variants = sw.ShopwareReader(tenant).read_variants(task["cms_id"]) or None
        except Exception as exc:
            log.warning("Varianten nicht ladbar (Task %s): %s", task_id, exc)

    # 3. SEO-Kontext aufbauen
    seo_context: dict = {}

    if opportunity_id:
        try:
            opp = db.get_opportunity(tenant, opportunity_id)
            if opp:
                seo_context.update(
                    {
                        "reason": opp.get("opportunity_type"),
                        "primary_keyword": opp.get("keyword"),
                        "position": float(opp["avg_position"]) if opp.get("avg_position") else None,
                        "impressions": opp.get("impressions"),
                        "ctr": float(opp["ctr"]) if opp.get("ctr") else None,
                        "optimization_goal": opp.get("optimization_goal"),
                    }
                )
        except Exception as exc:
            log.warning("Opportunity %s nicht ladbar: %s", opportunity_id, exc)
            seo_context["reason"] = "opportunity_not_found"

    # GSC-Keywords
    try:
        keywords = db.get_gsc_keywords(tenant, url, sales_channel)
        seo_context["all_keywords"] = [
            {
                "keyword": row["query"],
                "position": float(row["avg_position"]) if row.get("avg_position") else None,
                "impressions": row.get("impressions"),
                "clicks": row.get("clicks"),
                "ctr": float(row["ctr"]) if row.get("ctr") else None,
            }
            for row in keywords
        ]
        if not keywords:
            seo_context["gsc_hint"] = "Keine GSC-Daten für diese URL gefunden."
    except Exception as exc:
        log.warning("GSC-Daten nicht ladbar: %s", exc)
        seo_context["gsc_hint"] = f"GSC-Abfrage fehlgeschlagen: {exc}"

    # DataForSEO Keyword-Rankings (Issue #153, Nachfolger von Issue #34)
    try:
        dataforseo_kw = db.get_dataforseo_keywords(tenant, url, sales_channel)
        if dataforseo_kw:
            seo_context["dataforseo_keywords"] = dataforseo_kw
    except Exception as exc:
        log.warning("DataForSEO Keywords nicht ladbar: %s", exc)

    # Matomo (optional)
    try:
        matomo = db.get_matomo_stats(tenant, url, sales_channel)
        if matomo:
            seo_context["matomo"] = matomo
    except Exception as exc:
        log.warning("Matomo-Daten nicht ladbar: %s", exc)

    # 4. Briefing zusammenstellen
    briefing_data = {
        "live_content": live_content,
        "seo_context": seo_context,
        "custom_prompt": custom_prompt or None,
        "product_data": product_info,
        "variants": variants,
    }

    # 5. In DB schreiben → Status wechselt auf 'researching' (triggert Agent 2 via n8n)
    try:
        db.write_briefing(tenant, task_id, briefing_data)
        log.info("Task %s — Briefing geschrieben, Status → researching", task_id)
    except Exception as exc:
        log.error("DB-Fehler beim Schreiben des Briefings für Task %s: %s", task_id, exc)
        _finish_run(tenant, agent_run_id, "error", str(exc))
        return

    _finish_run(tenant, agent_run_id, "success")
    # Issue #120: manuelles Gate -- bei auto_advance=false schreibt der Agent den Status,
    # loest aber Agent 2 nicht automatisch aus (Nutzer stoesst den naechsten Schritt in
    # cf-review manuell an).
    if task.get("auto_advance", True):
        _trigger_n8n(tenant, task_id, "researching", task.get("task_type", ""))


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
