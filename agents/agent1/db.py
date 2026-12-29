"""
Agent 1 – DB-Zugriff.
Liest Task, SEO-Kontext und DWH-Daten; schreibt briefing_data und Status.
"""

import decimal
import json
import logging
import os
import re
from datetime import date, timedelta

import psycopg2
import psycopg2.extras
from cryptography.fernet import Fernet, InvalidToken
from psycopg2.extras import RealDictCursor

log = logging.getLogger("agent1.db")


class _SafeEncoder(json.JSONEncoder):
    """Konvertiert psycopg2-Decimal/date-Rückgaben für JSON-Serialisierung.
    date noetig seit Issue #34 (get_xovi_keywords() liefert echte date-Objekte) - live
    gemessen: ohne diese Erweiterung scheitert write_briefing() mit
    "Object of type date is not JSON serializable"."""

    def default(self, obj):
        if isinstance(obj, decimal.Decimal):
            return float(obj)
        if isinstance(obj, date):
            return obj.isoformat()
        return super().default(obj)


_SCHEMA_RE = re.compile(r"^[a-z_][a-z0-9_]*$")

LOCALE_TO_CHANNEL = {
    "de-DE": "de",
    "de-AT": "at",
    "de-CH": "ch",
    "en-INT": "international",
    "fr-FR": "fr",
}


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


def get_shopware_credential(tenant: str, service: str) -> dict | None:
    """Entschluesselte Shopware-Zugangsdaten (shared.tenant_credentials) fuer Agent 1s
    Read-Zugriff (Issue #250). service ist 'shopware_read' (Agent 1 schreibt nie). Analog zu
    agents/agent2/db.py::get_dataforseo_credential() -- gleiche Fernet-Entschluesselung ueber
    die bereits vorhandene _connect(). None, wenn noch keine Zugangsdaten hinterlegt sind."""
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT encrypted_value FROM shared.tenant_credentials " "WHERE tenant_slug = %s AND service = %s",
            (tenant, service),
        )
        row = cur.fetchone()
    if not row:
        return None
    try:
        fernet = Fernet(os.environ["TENANT_CREDENTIALS_ENCRYPTION_KEY"].encode())
        return json.loads(fernet.decrypt(bytes(row[0])).decode())
    except InvalidToken as exc:
        raise ValueError(
            f"Shopware-Zugangsdaten ({service}) fuer {tenant} nicht entschluesselbar "
            "(falscher TENANT_CREDENTIALS_ENCRYPTION_KEY?)"
        ) from exc


def cf_schema(tenant: str) -> str:
    return _safe_schema(f"{tenant}_cf")


def dwh_schema(tenant: str) -> str:
    return _safe_schema(tenant)


def get_task(tenant: str, task_id: int) -> dict | None:
    cf = cf_schema(tenant)
    sql = f"""
        SELECT id, cms_type, url, cms_id, product_number, title,
               locale, status, custom_prompt, opportunity_id, task_type, erlebniswelt,
               auto_advance
        FROM {cf}.cf_tasks
        WHERE id = %s AND deleted_at IS NULL
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (task_id,))
        return cur.fetchone()


def set_task_cms_id(tenant: str, task_id: int, cms_id: str) -> None:
    """Schreibt die per Shopware-seo-url-Aufloesung gefundene cms_id zurueck (siehe
    shopware.py::resolve_cms_id) -- cf_tasks.cms_id wird sonst so gut wie nie automatisch
    gesetzt."""
    cf = cf_schema(tenant)
    sql = f"UPDATE {cf}.cf_tasks SET cms_id = %s WHERE id = %s"
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql, (cms_id, task_id))
        conn.commit()


def get_crawl_selector(tenant: str, content_type: str) -> str | None:
    """CSS-Selektor des redaktionell editierbaren Containers (Issue #48).
    None wenn fuer den content_type nichts konfiguriert ist -> crawler.py
    faellt dann auf den globalen SHOPWARE_SELECTOR zurueck."""
    cf = cf_schema(tenant)
    sql = f"""
        SELECT container_selector
        FROM {cf}.cf_crawl_selectors
        WHERE content_type = %s
    """
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql, (content_type,))
        row = cur.fetchone()
        return row[0] if row else None


def get_allowed_hosts(tenant: str) -> set[str]:
    """Hosts, die Agent 1 crawlen darf (Issue #275, SSRF-Allowlist).

    Zwei Quellen bewusst vereinigt:
      - `dataforseo_own_domains.urlpattern` ist KONFIGURATION ("*.example.de/*") und
        existiert auch bei einem frisch angelegten Mandanten, dessen Pipelines noch nie liefen.
      - `shopware_pages.url` sind die real vorhandenen Seiten -- deckt zusaetzlich Hosts ab,
        die (noch) in keinem Muster stehen.
    Faellt eine der beiden Abfragen aus, liefert die andere weiterhin Werte; ein komplett
    leeres Ergebnis laesst urlguard.check_url() bewusst ALLES blocken statt alles durchzulassen.
    """
    dwh = dwh_schema(tenant)
    hosts: set[str] = set()

    # urlpattern -> Host: "*.example.de/*" => "example.de". Der fuehrende "*."-Teil
    # ist im Muster die Subdomain-Wildcard; urlguard erlaubt Subdomains ohnehin generell.
    sql_domains = f"""
        SELECT urlpattern FROM {dwh}.dataforseo_own_domains WHERE active IS TRUE
    """
    sql_pages = f"""
        SELECT DISTINCT split_part(split_part(url, '://', 2), '/', 1)
        FROM {dwh}.shopware_pages
        WHERE url IS NOT NULL AND url <> ''
    """
    with _connect() as conn, conn.cursor() as cur:
        try:
            cur.execute(sql_domains)
            for (pattern,) in cur.fetchall():
                host = (pattern or "").strip().lstrip("*").lstrip(".")
                host = host.split("/", 1)[0].strip().lower().rstrip(".")
                if host:
                    hosts.add(host)
        except Exception as exc:
            log.warning("Allowlist: dataforseo_own_domains nicht lesbar: %s", exc)

        try:
            cur.execute(sql_pages)
            for (host,) in cur.fetchall():
                host = (host or "").split(":", 1)[0].strip().lower().rstrip(".")
                if host:
                    hosts.add(host)
        except Exception as exc:
            log.warning("Allowlist: shopware_pages nicht lesbar: %s", exc)

    return hosts


def get_html_field_targets(tenant: str, content_type: str, erlebniswelt: str = "") -> list[dict]:
    """Aktive HTML-Feld-Ziele fuer den Headings-Abgleich (Issue #48),
    Fallback auf Default-Erlebniswelt ('') analog agent3.get_field_templates()."""
    cf = cf_schema(tenant)
    sql = f"""
        SELECT field_key, target_kind, shopware_target
        FROM {cf}.field_templates
        WHERE content_type = %s AND erlebniswelt = %s AND active IS TRUE AND format = 'html'
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (content_type, erlebniswelt))
        rows = cur.fetchall()
    if not rows and erlebniswelt:
        with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, (content_type, ""))
            rows = cur.fetchall()
    return [dict(r) for r in rows]


def get_sw_language_id(tenant: str, locale: str) -> str | None:
    cf = cf_schema(tenant)
    sql = f"SELECT sw_language_id FROM {cf}.cf_locale_map WHERE locale = %s"
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql, (locale,))
        row = cur.fetchone()
        return row[0] if row else None


def update_sulu_refresh_token(tenant: str, new_refresh_token: str) -> None:
    """Persistiert einen rotierten Sulu-refresh_token zurueck (Issue #265 Phase 4) --
    identisches Verhalten wie agents/agent5/db.py::update_sulu_refresh_token(), hier dupliziert
    weil Agent 1 in einem eigenen Docker-Image laeuft. Live gefunden (2026-09-21): der
    sulu/mcp-bundle-Token-Endpoint rotiert den refresh_token bei JEDEM Tausch -- ohne dieses
    Rueckschreiben wuerde bereits der naechste Aufloesungsversuch (egal ob durch Agent 1 oder
    Agent 5) mit dem dann ungueltigen alten Token scheitern (400 Bad Request)."""
    cred = get_shopware_credential(tenant, "sulu") or {}
    cred["refresh_token"] = new_refresh_token
    fernet = Fernet(os.environ["TENANT_CREDENTIALS_ENCRYPTION_KEY"].encode())
    encrypted = fernet.encrypt(json.dumps(cred).encode())
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE shared.tenant_credentials
            SET encrypted_value = %s, updated_at = clock_timestamp()
            WHERE tenant_slug = %s AND service = 'sulu'
            """,
            (psycopg2.Binary(encrypted), tenant),
        )
        conn.commit()


def get_sulu_locale_map(tenant: str, locale: str) -> dict | None:
    """sulu_locale + sulu_webspace_key fuer diese Locale (Issue #265 Phase 4) -- None wenn
    nicht konfiguriert (noch keine Produktivinstanz, siehe Migration 95)."""
    cf = cf_schema(tenant)
    sql = f"""
        SELECT sulu_locale, sulu_webspace_key
        FROM {cf}.cf_locale_map
        WHERE locale = %s
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (locale,))
        return cur.fetchone()


def get_opportunity(tenant: str, opp_id: int) -> dict | None:
    cf = cf_schema(tenant)
    sql = f"""
        SELECT opportunity_type, keyword, avg_position, impressions, ctr, optimization_goal
        FROM {cf}.cf_seo_opportunities
        WHERE id = %s
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (opp_id,))
        return cur.fetchone()


def get_product_data(tenant: str, product_id: str, sales_channel: str) -> dict | None:
    """Gepflegte Bilder, PDFs und Notiz eines Produkts in einem Markt."""
    cf = cf_schema(tenant)
    sql = f"""
        SELECT image_urls, pdf_paths, notes
        FROM {cf}.cf_product_data
        WHERE tenant = %s AND product_id = %s AND sales_channel = %s
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (tenant, product_id, sales_channel))
        row = cur.fetchone()
        return dict(row) if row else None


def get_gsc_keywords(tenant: str, url: str, sales_channel: str, days: int = 90) -> list[dict]:
    dwh = dwh_schema(tenant)
    since = date.today() - timedelta(days=days)
    sql = f"""
        SELECT query,
               round(avg(avg_position)::numeric, 1) AS avg_position,
               sum(impressions)                                AS impressions,
               sum(clicks)                                     AS clicks,
               CASE WHEN sum(impressions) > 0
                    THEN round((sum(clicks)::numeric / sum(impressions))::numeric, 4)
                    ELSE 0 END                                 AS ctr
        FROM {dwh}.gsc_page_queries
        WHERE url = %s AND sales_channel = %s AND date >= %s
        GROUP BY query
        ORDER BY impressions DESC
        LIMIT 30
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (url, sales_channel, since))
        return [dict(r) for r in cur.fetchall()]


def get_dataforseo_keywords(tenant: str, url: str, sales_channel: str, limit: int = 20) -> list[dict]:
    """Neueste DataForSEO-Keyword-Rankings fuer eine Task-URL (Issue #153, Nachfolger von
    get_xovi_keywords()/Issue #34). dataforseo_keywords.py liefert die URL direkt aus dem
    SERP-Item (keine eigene Normalisierung noetig), daher exakter Match."""
    dwh = dwh_schema(tenant)
    sql = f"""
        SELECT DISTINCT ON (keyword) keyword, position, search_volume, competition, cpc,
               keyword_difficulty, previous_position, is_new, is_up, is_down, date
        FROM {dwh}.dataforseo_keywords
        WHERE url = %s AND sales_channel = %s
        ORDER BY keyword, date DESC
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (url, sales_channel))
        rows = [dict(r) for r in cur.fetchall()]
    return sorted(rows, key=lambda r: (r["position"] is None, r["position"]))[:limit]


def get_matomo_stats(tenant: str, url: str, sales_channel: str, days: int = 30) -> dict | None:
    dwh = dwh_schema(tenant)
    since = date.today() - timedelta(days=days)
    sql = f"""
        SELECT round(avg(visits)::numeric, 0)          AS avg_visits,
               round(avg(bounce_rate)::numeric, 2)      AS avg_bounce_rate,
               round(avg(avg_time_on_page)::numeric, 0) AS avg_time_on_page
        FROM {dwh}.matomo_page_metrics
        WHERE url = %s AND sales_channel = %s AND date >= %s
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (url, sales_channel, since))
        row = cur.fetchone()
        if not row or row["avg_visits"] is None:
            return None
        return {k: float(v) for k, v in row.items() if v is not None}


def write_briefing(tenant: str, task_id: int, briefing_data: dict) -> None:
    """Schreibt briefing_data und setzt Status auf 'researching'."""
    cf = cf_schema(tenant)
    sql = f"""
        UPDATE {cf}.cf_tasks
        SET briefing_data = %s::jsonb,
            status        = 'researching',
            updated_at    = clock_timestamp()
        WHERE id = %s
    """
    json_str = json.dumps(briefing_data, cls=_SafeEncoder)
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql, (json_str, task_id))
        conn.commit()


def write_failed(tenant: str, task_id: int, reason: str) -> None:
    """Setzt Status auf 'qa_failed' und schreibt Fehlermeldung in qa_notes.
    qa_failed ist der einzige DB-gültige Fehlerstatus (briefing_failed existiert nicht im Schema).
    """
    cf = cf_schema(tenant)
    sql = f"""
        UPDATE {cf}.cf_tasks
        SET status     = 'qa_failed',
            qa_notes   = %s,
            updated_at = clock_timestamp()
        WHERE id = %s
    """
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql, (f"[Agent 1 – Briefing fehlgeschlagen] {reason}", task_id))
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
