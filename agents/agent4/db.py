"""
Agent 4 – DB-Zugriff.
Liest Tasks und Drafts; schreibt QA-Ergebnisse und setzt Status.
"""

import logging
import os
import re

import psycopg2
from psycopg2.extras import RealDictCursor

from checks import normalize_url

_SCHEMA_RE = re.compile(r"^[a-z_][a-z0-9_]*$")

QA_MAX_RETRIES = 3

log = logging.getLogger("agent4.db")


def _connect():
    return psycopg2.connect(
        host=os.environ.get("CF_DB_HOST", "v2-postgres"),
        port=int(os.environ.get("CF_DB_PORT", "5432")),
        dbname=os.environ["CF_DB_NAME"],
        user=os.environ["CF_DB_USER"],
        password=os.environ["CF_DB_PASSWORD"],
        connect_timeout=5,
    )


def _safe_schema(schema: str) -> str:
    if not _SCHEMA_RE.match(schema):
        raise ValueError(f"invalid schema name: {schema!r}")
    return schema


def cf_schema(tenant: str) -> str:
    return _safe_schema(f"{tenant}_cf")


def dwh_schema(tenant: str) -> str:
    return _safe_schema(tenant)


# ---------------------------------------------------------------------------
# Lesen
# ---------------------------------------------------------------------------


def get_task(tenant: str, task_id: int) -> dict | None:
    cf = cf_schema(tenant)
    sql = f"""
        SELECT id, cms_type, url, cms_id, locale, status, task_type, erlebniswelt,
               custom_prompt, briefing_data, seo_research_data,
               qa_notes, qa_retry_count, auto_advance
        FROM {cf}.cf_tasks
        WHERE id = %s AND deleted_at IS NULL
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (task_id,))
        return cur.fetchone()


def get_latest_draft(tenant: str, task_id: int) -> dict | None:
    """Neuester Draft (kein Social) fuer diesen Task."""
    cf = cf_schema(tenant)
    sql = f"""
        SELECT id, meta_title, meta_description, h1, body, body_format,
               target_keywords, extra, locale, mode, qa_notes, qa_passed
        FROM {cf}.content_drafts
        WHERE task_id = %s
          AND (platform IS NULL OR platform = '')
          AND deleted_at IS NULL
        ORDER BY id DESC
        LIMIT 1
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (task_id,))
        return cur.fetchone()


def get_sibling_drafts(tenant: str, task_id: int) -> list[dict]:
    """
    Neueste Drafts anderer Locales desselben Produkts/Kategorie (DE-Geschwister fuer AT/CH).
    Matching via cms_id (primary) oder URL (fallback).
    """
    cf = cf_schema(tenant)
    sql = f"""
        SELECT DISTINCT ON (t2.locale)
               d2.id, d2.body, d2.locale
        FROM {cf}.cf_tasks t1
        JOIN {cf}.cf_tasks t2
          ON t2.id <> t1.id
         AND t2.deleted_at IS NULL
         AND (
             (t1.cms_id IS NOT NULL AND t2.cms_id = t1.cms_id)
             OR
             (t1.cms_id IS NULL AND t2.url = t1.url)
         )
        JOIN {cf}.content_drafts d2
          ON d2.task_id = t2.id
         AND d2.deleted_at IS NULL
         AND (d2.platform IS NULL OR d2.platform = '')
        WHERE t1.id = %s
        ORDER BY t2.locale, d2.id DESC
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (task_id,))
        return list(cur.fetchall())


def get_blocklist(tenant: str) -> list[str]:
    """Alle aktiven Blocklist-Pattern (ILIKE-Muster gegen Body-Content)."""
    cf = cf_schema(tenant)
    sql = f"""
        SELECT pattern FROM {cf}.field_blocklist
        WHERE active IS TRUE AND match_on = 'field_key'
    """
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql)
        return [row[0] for row in cur.fetchall()]


def get_active_field_keys(tenant: str, content_type: str, erlebniswelt: str) -> set[str] | None:
    """Field-Keys, die fuer diesen content_type/erlebniswelt tatsaechlich aktiv UND nicht
    gesperrt sind (UX-Feedback 2026-07-13): Agent 4s Pflichtfeld-Check kannte field_templates
    bisher nicht -- ein bewusst deaktiviertes/gesperrtes Feld wie H1 (auf den echten Produkt-
    Erlebniswelten mappt H1 auf den nativen Shopware-Produktnamen und ist deshalb schon per
    Discovery active=false) fuehrte trotzdem zu einem harten QA-Fail "Pflichtfeld leer: h1",
    obwohl Agent 3 es absichtlich nie erzeugt hat. None wenn field_templates fuer diese
    Kombination gar keine Zeilen hat (z.B. Erlebniswelt noch nicht discovered) -- dann greift
    der bisherige strikte Pflichtfeld-Check unveraendert (sicherer Default)."""
    cf = cf_schema(tenant)
    sql = f"""
        SELECT field_key, active, protected
        FROM {cf}.field_templates
        WHERE content_type = %s AND erlebniswelt = %s
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (content_type, erlebniswelt))
        rows = list(cur.fetchall())
    if not rows:
        return None
    return {r["field_key"] for r in rows if r["active"] and not r["protected"]}


def get_primary_keyword(task: dict) -> str:
    """Liest primary_keyword aus briefing_data.seo_context."""
    briefing = task.get("briefing_data") or {}
    seo = briefing.get("seo_context") or {}
    return (seo.get("keyword") or "").strip()


def get_term_context(task: dict) -> list[dict]:
    """Liest term_context aus seo_research_data (Issue #52, von Agent 2 befuellt)."""
    research = task.get("seo_research_data") or {}
    return research.get("term_context") or []


def get_known_urls(tenant: str) -> set[str]:
    """Alle per woechentlichem Sitecrawl bekannten, echten URLs ueber ALLE Sales-Channels/
    Domains hinweg (site_pages, Issue #51) - Grundlage fuer checks.py's Link-Check gegen
    erfundene interne Links (live gefunden 2026-08-09, Task #82: /muster und /pflege erfunden,
    beide 404). Bewusst kein Sales-Channel-Filter - ein Link auf eine andere Markt-Domain ist
    kein defekter Link, nur ein cross-market Verweis."""
    dwh = dwh_schema(tenant)
    sql = f"SELECT url FROM {dwh}.site_pages"
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql)
        return {normalize_url(row[0]) for row in cur.fetchall()}


def get_broken_external_link_targets(tenant: str) -> set[str]:
    """Alle externen Linkziele, die der letzte woechentliche Sitecrawl-Lauf tatsaechlich
    abgerufen und dabei einen Fehler bekommen hat (site_broken_external_links, Issue #151
    Teil 2) - Gegenstueck zu get_known_urls(): dort eine Whitelist (nur eigene Domains, "gibt
    es wirklich"), hier eine "bekannt kaputt"-Liste (nur externe Ziele, es gibt keine Liste
    "aller gueltigen Seiten im Internet" gegen die man pruefen koennte)."""
    dwh = dwh_schema(tenant)
    sql = f"SELECT DISTINCT target_url FROM {dwh}.site_broken_external_links"
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql)
        return {normalize_url(row[0]) for row in cur.fetchall()}


# ---------------------------------------------------------------------------
# Schreiben
# ---------------------------------------------------------------------------


def write_qa_pass(tenant: str, task_id: int, draft_id: int, notes: list[str]) -> None:
    """QA bestanden: Draft approved, Task → review, Retry-Counter reset."""
    cf = cf_schema(tenant)
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            f"UPDATE {cf}.content_drafts SET qa_passed = TRUE, qa_notes = %s, "
            f"status = 'approved', updated_at = clock_timestamp() WHERE id = %s",
            ("\n".join(notes), draft_id),
        )
        cur.execute(
            f"UPDATE {cf}.cf_tasks SET status = 'review', qa_notes = NULL, "
            f"qa_retry_count = 0, updated_at = clock_timestamp() WHERE id = %s",
            (task_id,),
        )
        conn.commit()


def write_qa_fail(tenant: str, task_id: int, draft_id: int, notes: list[str], retry_count: int) -> str:
    """
    QA nicht bestanden: Retry-Counter erhoehen.
    Gibt neuen Task-Status zurueck ('creating' oder 'qa_failed').
    """
    cf = cf_schema(tenant)
    new_count = retry_count + 1
    new_status = "qa_failed" if new_count >= QA_MAX_RETRIES else "creating"
    notes_text = "\n".join(notes)

    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            f"UPDATE {cf}.content_drafts SET qa_passed = FALSE, qa_notes = %s, "
            f"updated_at = clock_timestamp() WHERE id = %s",
            (notes_text, draft_id),
        )
        cur.execute(
            f"UPDATE {cf}.cf_tasks SET status = %s, qa_notes = %s, "
            f"qa_retry_count = %s, updated_at = clock_timestamp() WHERE id = %s",
            (new_status, notes_text, new_count, task_id),
        )
        conn.commit()
    return new_status


def get_task_status(tenant: str, task_id: int) -> dict | None:
    cf = cf_schema(tenant)
    sql = f"""
        SELECT t.id, t.status, t.cms_type, t.locale,
               t.qa_notes, t.qa_retry_count, t.updated_at,
               (SELECT id FROM {cf}.content_drafts
                WHERE task_id = t.id AND deleted_at IS NULL
                ORDER BY id DESC LIMIT 1) AS last_draft_id
        FROM {cf}.cf_tasks t
        WHERE t.id = %s AND t.deleted_at IS NULL
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (task_id,))
        return cur.fetchone()


# ---------------------------------------------------------------------------
# Agentenlauf-Tracking (UX-Feedback 2026-07-05, Issue #102 Teilumsetzung)
# ---------------------------------------------------------------------------


def start_agent_run(tenant: str, task_id: int, agent: str) -> int:
    """Schreibt 'running' beim Start eines Laufs, gibt die Zeilen-ID fuer finish_agent_run()
    zurueck. Grundlage fuer die Status-Icons + Laufzeit je Tab in cf-review."""
    cf = cf_schema(tenant)
    sql = f"""
        INSERT INTO {cf}.cf_agent_runs (task_id, agent, status, started_at)
        VALUES (%s, %s, 'running', clock_timestamp())
        RETURNING id
    """
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql, (task_id, agent))
        run_id = cur.fetchone()[0]
        conn.commit()
    return run_id


def finish_agent_run(tenant: str, run_id: int, status: str, error: str | None = None) -> None:
    """Schreibt 'success'/'error' + Laufzeit (serverseitig berechnet, kein Client-Uhr-Skew)."""
    cf = cf_schema(tenant)
    sql = f"""
        UPDATE {cf}.cf_agent_runs
        SET status = %s, finished_at = clock_timestamp(),
            duration_seconds = EXTRACT(EPOCH FROM (clock_timestamp() - started_at)),
            error_message = %s
        WHERE id = %s
    """
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql, (status, error, run_id))
        conn.commit()
    if status == "error":
        _log_run_error(cf, run_id)


def _log_run_error(cf: str, run_id: int) -> None:
    """Uebernimmt einen fehlgeschlagenen Lauf nach agent_errors (Issue #331).

    Speist die "Agent-Fehler" in cf-review und die Alarm-Mail. Best effort: ein Fehler beim
    Protokollieren darf den eigentlichen Fehlerpfad nie ueberdecken.
    """
    sql = f"""
        INSERT INTO {cf}.agent_errors (task_id, agent, error_message)
        SELECT task_id, agent, left(error_message, 2000) FROM {cf}.cf_agent_runs WHERE id = %s
    """
    try:
        with _connect() as conn, conn.cursor() as cur:
            cur.execute(sql, (run_id,))
            conn.commit()
    except Exception as exc:
        log.warning("agent_errors-Eintrag fehlgeschlagen (Lauf %s): %s", run_id, exc)
