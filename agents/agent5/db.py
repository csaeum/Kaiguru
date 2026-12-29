"""
Agent 5 — DB-Zugriff.
Liest Tasks und Drafts; schreibt Backups, Impact-Marker und Status.
"""

import json
import logging
import os
import re

import psycopg2
from cryptography.fernet import Fernet, InvalidToken
from psycopg2.extras import Json, RealDictCursor

log = logging.getLogger("agent5.db")

_SCHEMA_RE = re.compile(r"^[a-z_][a-z0-9_]*$")

LOCALE_TO_CHANNEL: dict[str, str] = {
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


def _safe_schema(s: str) -> str:
    if not _SCHEMA_RE.match(s):
        raise ValueError(f"invalid schema name: {s!r}")
    return s


def cf_schema(tenant: str) -> str:
    return _safe_schema(f"{tenant}_cf")


def get_shopware_credential(tenant: str, service: str) -> dict | None:
    """Entschluesselte Shopware-Zugangsdaten (shared.tenant_credentials) fuer Agent 5s Lese-
    UND Schreib-Zugriff (Issue #250). service ist 'shopware_read' oder 'shopware_write'. Analog
    zu agents/agent2/db.py::get_dataforseo_credential() -- gleiche Fernet-Entschluesselung ueber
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


def update_sulu_refresh_token(tenant: str, new_refresh_token: str) -> None:
    """Persistiert einen rotierten Sulu-refresh_token zurueck (Issue #265 Phase 3). Manche
    OAuth-2.1-Server -- u.a. league/oauth2-server-bundle, die Basis von sulu/mcp-bundle --
    rotieren den refresh_token bei jedem Tausch; ohne diesen Rueckschreibe-Schritt wuerde der
    naechste Agent-5-Lauf mit dem dann ungueltigen alten Token scheitern.

    Read-modify-write auf denselben verschluesselten Blob wie cf-review
    (review/cf-review/app/tenant_registry.py::set_credential_field()) -- hier dupliziert, weil
    Agent 5 in einem eigenen Docker-Image laeuft und cf-review-Module nicht importieren kann."""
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


def dwh_schema(tenant: str) -> str:
    return _safe_schema(tenant)


# ---------------------------------------------------------------------------
# Lesen
# ---------------------------------------------------------------------------


def get_task(tenant: str, task_id: int) -> dict | None:
    cf = cf_schema(tenant)
    sql = f"""
        SELECT id, tenant, cms_type, locale, url, cms_id,
               status, create_social_posts, published_at,
               erlebniswelt, target_erlebniswelt
        FROM {cf}.cf_tasks
        WHERE id = %s AND deleted_at IS NULL
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (task_id,))
        return cur.fetchone()


def get_approved_draft(tenant: str, task_id: int) -> dict | None:
    """Neuester approved Draft (kein Social-Post)."""
    cf = cf_schema(tenant)
    sql = f"""
        SELECT id, meta_title, meta_description, h1, body, body_format,
               target_keywords, extra
        FROM {cf}.content_drafts
        WHERE task_id = %s
          AND status = 'approved'
          AND (platform IS NULL OR platform = '')
          AND deleted_at IS NULL
        ORDER BY id DESC
        LIMIT 1
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (task_id,))
        return cur.fetchone()


def get_locale_map(tenant: str, locale: str) -> dict | None:
    """Gibt sw_language_id + sulu_locale/sulu_webspace_key fuer diese Locale zurueck (None wenn
    nicht konfiguriert). sulu_locale/sulu_webspace_key seit Issue #265 Phase 3 (Sulu-Writer) --
    sw_language_id-Aufrufer (Shopware-Pfad) ignorieren die zusaetzlichen Spalten einfach."""
    cf = cf_schema(tenant)
    sql = f"""
        SELECT locale, sw_language_id, sulu_locale, sulu_webspace_key
        FROM {cf}.cf_locale_map
        WHERE locale = %s
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (locale,))
        return cur.fetchone()


def list_locale_map(tenant: str) -> list[dict]:
    """Kompletter Ist-Stand der Locale-Zuordnung (Issue #284) — fuer die Anzeige in cf-review."""
    cf = cf_schema(tenant)
    sql = f"""
        SELECT locale, sw_language_id, label
        FROM {cf}.cf_locale_map
        ORDER BY locale
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql)
        return cur.fetchall()


def set_locale_language_ids(tenant: str, mapping: dict[str, str]) -> list[str]:
    """
    Schreibt die ermittelten Shopware-Sprach-UUIDs (Issue #284).

    Legt fehlende Locale-Zeilen an (UPSERT): ein per pg_dump --schema-only provisionierter
    Mandant hat eine komplett leere cf_locale_map, nicht nur fehlende UUIDs. Gibt die Locales
    zurueck, deren UUID sich dadurch tatsaechlich geaendert hat.
    """
    if not mapping:
        return []
    cf = cf_schema(tenant)
    sql = f"""
        INSERT INTO {cf}.cf_locale_map (locale, sw_language_id, label)
        VALUES (%s, %s, '')
        ON CONFLICT (locale) DO UPDATE
            SET sw_language_id = EXCLUDED.sw_language_id
        WHERE {cf}.cf_locale_map.sw_language_id IS DISTINCT FROM EXCLUDED.sw_language_id
        RETURNING locale
    """
    geaendert: list[str] = []
    with _connect() as conn, conn.cursor() as cur:
        for locale, lang_id in sorted(mapping.items()):
            cur.execute(sql, (locale, lang_id))
            row = cur.fetchone()
            if row:
                geaendert.append(row[0])
        conn.commit()
    return geaendert


def get_active_field_templates(tenant: str, content_type: str, erlebniswelt: str = "") -> list[dict]:
    """Aktive Feld-Templates fuer die target_map-gesteuerte Payload-Erstellung (Issue #45).
    Fallback auf Default-Erlebniswelt ('') analog agent3.get_field_templates()."""
    cf = cf_schema(tenant)
    sql = f"""
        SELECT field_key, format, store_as, target_kind, shopware_target, target_map, protected
        FROM {cf}.field_templates
        WHERE content_type = %s AND erlebniswelt = %s AND active IS TRUE
        ORDER BY sort_order
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (content_type, erlebniswelt))
        rows = cur.fetchall()
    if not rows and erlebniswelt:
        with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, (content_type, ""))
            rows = cur.fetchall()
    return [dict(r) for r in rows]


def get_gsc_snapshot(tenant: str, url: str, locale: str) -> dict:
    """Aktuelle GSC-Kennzahlen für Impact-Marker (letzte 30 Tage, best effort)."""
    channel = LOCALE_TO_CHANNEL.get(locale)
    if not channel or not url:
        return {}
    dwh = dwh_schema(tenant)
    sql = f"""
        SELECT
            round(avg(avg_position)::numeric, 1)          AS position,
            sum(impressions)                                         AS impressions,
            CASE WHEN sum(impressions) > 0
                 THEN round(sum(clicks)::numeric / sum(impressions), 4)
                 ELSE NULL END                                       AS ctr
        FROM {dwh}.gsc_page_queries
        WHERE url = %s AND sales_channel = %s
          AND date >= CURRENT_DATE - INTERVAL '30 days'
    """
    try:
        with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, (url, channel))
            row = cur.fetchone()
            return dict(row) if row else {}
    except Exception:
        return {}


def get_backup(tenant: str, backup_id: int) -> dict | None:
    cf = cf_schema(tenant)
    sql = f"""
        SELECT id, task_id, draft_id, url, locale, cms_type, cms_id,
               backup_data, backup_reason, created_at, restored_at
        FROM {cf}.content_backups
        WHERE id = %s
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (backup_id,))
        return cur.fetchone()


def list_backups_for_task(tenant: str, task_id: int) -> list[dict]:
    cf = cf_schema(tenant)
    sql = f"""
        SELECT id, backup_reason, locale, cms_type, created_at, restored_at
        FROM {cf}.content_backups
        WHERE task_id = %s
        ORDER BY created_at DESC
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (task_id,))
        return list(cur.fetchall())


def get_task_status(tenant: str, task_id: int) -> dict | None:
    cf = cf_schema(tenant)
    sql = f"""
        SELECT id, status, cms_type, locale, published_at, updated_at
        FROM {cf}.cf_tasks
        WHERE id = %s AND deleted_at IS NULL
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (task_id,))
        return cur.fetchone()


# ---------------------------------------------------------------------------
# Schreiben
# ---------------------------------------------------------------------------


def write_backup(
    tenant: str,
    task_id: int,
    draft_id: int,
    url: str,
    locale: str,
    cms_type: str,
    cms_id: str,
    backup_data: dict,
    reason: str = "pre_write",
) -> int:
    """Schreibt Snapshot in content_backups. Gibt backup_id zurück."""
    cf = cf_schema(tenant)
    sql = f"""
        INSERT INTO {cf}.content_backups
            (task_id, draft_id, url, locale, cms_type, cms_id, backup_data, backup_reason)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
    """
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql, (task_id, draft_id, url, locale, cms_type, cms_id, Json(backup_data), reason))
        conn.commit()
        return cur.fetchone()[0]


def write_optimization(
    tenant: str,
    task_id: int,
    draft_id: int,
    url: str,
    locale: str,
    cms_type: str,
    fields_changed: list[str],
    position: float | None,
    ctr: float | None,
    impressions: int | None,
) -> None:
    cf = cf_schema(tenant)
    sql = f"""
        INSERT INTO {cf}.content_optimizations
            (task_id, draft_id, url, locale, cms_type, tenant,
             fields_changed, position_before, ctr_before, impressions_before)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql, (task_id, draft_id, url, locale, cms_type, tenant, fields_changed, position, ctr, impressions))
        conn.commit()


def set_task_published(tenant: str, task_id: int) -> None:
    cf = cf_schema(tenant)
    sql = f"""
        UPDATE {cf}.cf_tasks
        SET status = 'published', published_at = clock_timestamp(),
            updated_at = clock_timestamp()
        WHERE id = %s
    """
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql, (task_id,))
        conn.commit()


def set_task_failed(tenant: str, task_id: int, error_msg: str) -> None:
    cf = cf_schema(tenant)
    sql = f"""
        UPDATE {cf}.cf_tasks
        SET status = 'publish_failed', qa_notes = %s,
            updated_at = clock_timestamp()
        WHERE id = %s
    """
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql, (error_msg[:2000], task_id))
        conn.commit()
    # Issue #331: here and not at run level, because the Erlebniswelt switch has no agent run.
    log_agent_error(tenant, task_id, "agent5", error_msg)


def set_task_erlebniswelt(tenant: str, task_id: int, erlebniswelt: str) -> None:
    """Persistiert die von discovery.run_discovery() erkannte Erlebniswelt (Issue #76) -
    ohne das las Agent 3 sein Feldset nie erlebniswelt-spezifisch laden."""
    cf = cf_schema(tenant)
    sql = f"""
        UPDATE {cf}.cf_tasks
        SET erlebniswelt = %s, updated_at = clock_timestamp()
        WHERE id = %s
    """
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql, (erlebniswelt, task_id))
        conn.commit()


def set_target_erlebniswelt(tenant: str, task_id: int, cms_page_id: str | None) -> None:
    """Setzt/löscht die vom Nutzer gewählte Ziel-Erlebniswelt (Issue #76)."""
    cf = cf_schema(tenant)
    sql = f"""
        UPDATE {cf}.cf_tasks
        SET target_erlebniswelt = %s, updated_at = clock_timestamp()
        WHERE id = %s
    """
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql, (cms_page_id, task_id))
        conn.commit()


def set_task_creating(tenant: str, task_id: int) -> None:
    """Nach erfolgreichem Erlebniswelt-Wechsel: weiter zu 'creating' (Issue #76)."""
    cf = cf_schema(tenant)
    sql = f"""
        UPDATE {cf}.cf_tasks
        SET status = 'creating', updated_at = clock_timestamp()
        WHERE id = %s
    """
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql, (task_id,))
        conn.commit()


def log_agent_error(tenant: str, task_id: int | None, agent: str, message: str) -> None:
    """Schreibt einen Eintrag in agent_errors (Audit 2026-10-02, H4).

    Grundlage fuer die "Agent-Fehler"-Karte in cf-review und die Alarm-
    Mail. Best effort: ein Fehler beim Protokollieren darf den eigentlichen
    Fehlerpfad nie ueberdecken, deshalb wird er nur geloggt.
    """
    try:
        cf = cf_schema(tenant)
        sql = f"""
            INSERT INTO {cf}.agent_errors (task_id, agent, error_message)
            VALUES (%s, %s, %s)
        """
        with _connect() as conn, conn.cursor() as cur:
            cur.execute(sql, (task_id, agent, message[:2000]))
            conn.commit()
    except Exception as exc:
        log.warning("agent_errors-Eintrag fehlgeschlagen (%s): %s", agent, exc)


def mark_backup_restored(tenant: str, backup_id: int) -> None:
    cf = cf_schema(tenant)
    sql = f"""
        UPDATE {cf}.content_backups
        SET restored_at = clock_timestamp()
        WHERE id = %s
    """
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql, (backup_id,))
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
