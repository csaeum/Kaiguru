"""
Agent 2 – DB-Zugriff.
Liest briefing_data von Agent 1; schreibt seo_research_data und Status.
"""

import json
import logging
import os
import re
import sys

import psycopg2
from cryptography.fernet import Fernet, InvalidToken
from psycopg2.extras import RealDictCursor

sys.path.insert(0, "/app_shared")
import cost_tracking  # noqa: E402
import dataforseo_raw  # noqa: E402

_SCHEMA_RE = re.compile(r"^[a-z_][a-z0-9_]*$")

LOCALE_TO_CHANNEL = {
    "de-DE": "de",
    "de-AT": "at",
    "de-CH": "ch",
    "en-INT": "international",
    "fr-FR": "fr",
}

log = logging.getLogger("agent2.db")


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


def get_task_briefing(tenant: str, task_id: int) -> dict | None:
    """Lädt task mit briefing_data für Agent 2."""
    cf = cf_schema(tenant)
    sql = f"""
        SELECT id, cms_type, cms_id, url, locale, status, task_type,
               briefing_data, custom_prompt, analyze_competitors, target_erlebniswelt,
               target_keyword, auto_advance
        FROM {cf}.cf_tasks
        WHERE id = %s AND deleted_at IS NULL
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (task_id,))
        return cur.fetchone()


def get_competitor_urls(tenant: str, cms_type: str, cms_id: str, sales_channel: str) -> list[dict]:
    """Kuratierte Konkurrenz-URLs fuer ein Produkt/Kategorie (Issue #109), gepflegt in
    cf-review auf der Produkt-/Kategorie-Detailseite. Leere Liste wenn cms_id fehlt oder
    keine URLs hinterlegt sind. cms_id ist ueber alle 4 Sales-Channels identisch (geteilte
    Shopware-Entity) -- nur Eintraege mit sales_channel='all' oder dem passenden Channel
    sind fuer diesen Task relevant (UX-Feedback 2026-07-13: ein reiner DE-Konkurrent darf
    nicht in die AT/CH/INTL-Gap-Analyse einfliessen)."""
    if not cms_id:
        return []
    cf = cf_schema(tenant)
    sql = f"""
        SELECT url, label
        FROM {cf}.cf_competitor_urls
        WHERE tenant = %s AND cms_type = %s AND cms_id = %s
          AND sales_channel IN ('all', %s)
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (tenant, cms_type, cms_id, sales_channel))
        return list(cur.fetchall())


def get_dataforseo_credential(tenant: str) -> dict | None:
    """Entschluesselte DataForSEO-Zugangsdaten (shared.tenant_credentials) fuer Agent 2s Live-
    SERP-Konkurrenzanalyse (Issue #155). Dieselbe verschluesselte Tabelle wie die Pipelines
    (pipelines/_shared/tenant_config.py::get_credential()) -- bewusst KEIN Import dieses Moduls
    hier, da es an /app/.dlt/secrets.toml gekoppelt ist (Agent 2 mountet das nicht, getrennter
    Docker-Build-Context) und stattdessen ueber Agent 2s bereits vorhandene _connect() liest
    (shared liegt in derselben Postgres-Instanz wie {tenant}_cf). None, wenn noch keine
    Zugangsdaten hinterlegt sind -- Aufrufer (dataforseo.py) behandelt das best effort."""
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT encrypted_value FROM shared.tenant_credentials "
            "WHERE tenant_slug = %s AND service = 'dataforseo'",
            (tenant,),
        )
        row = cur.fetchone()
    if not row:
        return None
    try:
        fernet = Fernet(os.environ["TENANT_CREDENTIALS_ENCRYPTION_KEY"].encode())
        return json.loads(fernet.decrypt(bytes(row[0])).decode())
    except InvalidToken as exc:
        raise ValueError(
            f"DataForSEO-Zugangsdaten fuer {tenant} nicht entschluesselbar "
            "(falscher TENANT_CREDENTIALS_ENCRYPTION_KEY?)"
        ) from exc


def record_dataforseo_cost(tenant: str, call_type: str, cost_usd: float) -> None:
    """Persistiert einen Agent-2-DataForSEO-Call fuer die Kostenuebersicht (Issue #195). Eigener
    kurzlebiger Connect statt eines dedizierten Persist-Callback-Parameters wie bei
    dataforseo_client.py::call() -- Agent 2 nutzt dafuer kein gemeinsames call()-Modul, sondern
    eigenen httpx-Code (agents/agent2/dataforseo.py), daher hier direkt aufgerufen."""
    with _connect() as conn:
        cost_tracking.record_dataforseo_cost(conn, tenant, call_type, cost_usd)


def record_dataforseo_raw(tenant: str, endpoint: str, tasks: list[dict], response: dict) -> None:
    """Speichert eine bezahlte Antwort vollstaendig (Issue #353). Best effort: Die Pipeline laeuft
    auch weiter, wenn das Speichern scheitert."""
    try:
        with _connect() as conn:
            dataforseo_raw.store_response(conn, tenant, endpoint, tasks, response)
    except Exception as exc:
        print(f"[dataforseo] FEHLER: Rohantwort nicht gespeichert ({endpoint}): {exc}")


def get_competitors_for_keyword(tenant: str, keyword: str, sales_channel: str, limit: int = 5) -> list[dict]:
    """Konkurrenten-Rankings fuer ein Keyword (Issue #35/#155).
    dataforseo_keywords (Issue #153) kennt nur die eigenen Domains - dataforseo_competitor_keywords
    wird von pipelines/dataforseo/dataforseo_competitors.py aus der kuratierten +
    automatisch erkannten Konkurrenz-Domain-Liste (dataforseo_competitor_sources) befuellt."""
    dwh = dwh_schema(tenant)
    sql = f"""
        SELECT cs.competitor, ck.url, ck.position
        FROM {dwh}.dataforseo_competitor_keywords ck
        JOIN {dwh}.dataforseo_competitor_sources cs ON cs.id = ck.competitor_id
        WHERE lower(ck.keyword) = lower(%s)
          AND cs.sales_channel = %s
          AND cs.active
          AND cs.status = 'confirmed'
        ORDER BY ck.position ASC NULLS LAST
        LIMIT %s
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (keyword, sales_channel, limit))
        return [dict(r) for r in cur.fetchall()]


def get_term_context(tenant: str, keywords: list[str]) -> list[dict]:
    """Gleicht die gegebenen Keywords gegen cf_term_context.term ODER synonyms ab (ILIKE-Substring,
    Issue #52 + #137-Folge) - liefert Disambiguierungs-Kontext + kuratierte Quelle fuer erkannte
    mehrdeutige Fachbegriffe. synonyms deckt regionale/alternative Schreibweisen desselben
    Begriffs ab (z.B. "Wohnmotorwagen" fuer "Wohnmobil"), ohne die Zeile doppelt kuratieren zu
    muessen. Marktunabhaengig (Gegenstueck zu market_profiles.glossary, das pro Locale gilt)."""
    kws = [k for k in (keywords or []) if k]
    if not kws:
        return []
    cf = cf_schema(tenant)
    sql = f"""
        SELECT term, context, facts, source_url, source_label, wikidata_id, wikidata_label,
               wikidata_label_en, gnd_id, wikipedia_url, wikipedia_url_en, glossary_urls, synonyms
        FROM {cf}.cf_term_context
        WHERE EXISTS (
            SELECT 1 FROM unnest(%s::text[]) AS kw
            WHERE kw ILIKE '%%' || term || '%%'
               OR EXISTS (
                    SELECT 1 FROM unnest(synonyms) AS syn WHERE kw ILIKE '%%' || syn || '%%'
               )
        )
        ORDER BY term
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (kws,))
        return [dict(r) for r in cur.fetchall()]


def get_ai_visibility_for_keywords(tenant: str, keywords: list[str], sales_channel: str) -> list[dict]:
    """Liest die zuletzt geprueften KI-Sichtbarkeits-Daten (Issue #192) fuer die gegebenen
    Keywords -- reiner DB-Read auf bereits vorberechnete Werte aus dataforseo_ai_citations
    (woechentlich von pipelines/dataforseo/dataforseo_ai_visibility.py befuellt), anders als
    get_competitors_for_keyword() KEIN zusaetzlicher Live-API-Call, daher unconditional/best
    effort in main.py aufrufbar (analog _enrich_with_term_context())."""
    kws = [k for k in (keywords or []) if k]
    if not kws:
        return []
    dwh = dwh_schema(tenant)
    sql = f"""
        SELECT DISTINCT ON (lower(keyword))
               keyword, ai_overview_present, cited, competitor_domains_cited
        FROM {dwh}.dataforseo_ai_citations
        WHERE lower(keyword) = ANY(%s) AND sales_channel = %s
        ORDER BY lower(keyword), date DESC
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, ([k.lower() for k in kws], sales_channel))
        return [dict(r) for r in cur.fetchall()]


def get_search_intent_for_keywords(tenant: str, keywords: list[str], sales_channel: str) -> list[dict]:
    """Liest die zuletzt klassifizierte Suchintention (Issue #211) fuer die gegebenen Keywords --
    reiner DB-Read auf bereits vorberechnete Werte aus dataforseo_keywords.search_intent
    (woechentlich von pipelines/dataforseo/dataforseo_keywords.py mitbefuellt), kein zusaetzlicher
    Live-API-Call, daher unconditional/best effort in main.py aufrufbar (analog
    get_ai_visibility_for_keywords())."""
    kws = [k for k in (keywords or []) if k]
    if not kws:
        return []
    dwh = dwh_schema(tenant)
    sql = f"""
        SELECT DISTINCT ON (lower(keyword)) keyword, search_intent
        FROM {dwh}.dataforseo_keywords
        WHERE lower(keyword) = ANY(%s) AND sales_channel = %s AND search_intent IS NOT NULL
        ORDER BY lower(keyword), date DESC
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, ([k.lower() for k in kws], sales_channel))
        return [dict(r) for r in cur.fetchall()]


def write_research(tenant: str, task_id: int, research_data: dict, next_status: str = "creating") -> None:
    """Schreibt seo_research_data und setzt Status (Default 'creating').
    Issue #76: next_status='switching_erlebniswelt' wenn target_erlebniswelt gesetzt ist -
    Agent 5 wechselt dann zuerst die Erlebniswelt, bevor es weiter zu 'creating' geht."""
    cf = cf_schema(tenant)
    sql = f"""
        UPDATE {cf}.cf_tasks
        SET seo_research_data = %s::jsonb,
            status            = %s,
            updated_at        = clock_timestamp()
        WHERE id = %s
    """
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql, (json.dumps(research_data), next_status, task_id))
        conn.commit()


def write_failed(tenant: str, task_id: int, reason: str) -> None:
    """Setzt Status auf 'qa_failed' und schreibt Fehler in qa_notes."""
    cf = cf_schema(tenant)
    sql = f"""
        UPDATE {cf}.cf_tasks
        SET status     = 'qa_failed',
            qa_notes   = %s,
            updated_at = clock_timestamp()
        WHERE id = %s
    """
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql, (f"[Agent 2 – SEO-Recherche fehlgeschlagen] {reason}", task_id))
        conn.commit()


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
