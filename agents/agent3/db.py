"""
Agent 3 – DB-Zugriff.
Liest Tasks, Feld-Templates und Markt-Profile; schreibt Content-Drafts.
"""

import logging
import os
import re
from urllib.parse import urlparse

import psycopg2
from psycopg2.extras import Json, RealDictCursor

from link_validation import normalize_url

_SCHEMA_RE = re.compile(r"^[a-z_][a-z0-9_]*$")

MODEL = "mistral-large-latest"
PROMPT_VERSION = "v3"

LOCALE_TO_CHANNEL = {
    "de-DE": "de",
    "de-AT": "at",
    "de-CH": "ch",
    "en-INT": "international",
    "fr-FR": "fr",
}

log = logging.getLogger("agent3.db")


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
    """Lädt vollständigen Task inkl. briefing_data und seo_research_data."""
    cf = cf_schema(tenant)
    sql = f"""
        SELECT id, cms_type, url, cms_id, locale, status, task_type,
               create_social_posts, custom_prompt, erlebniswelt,
               briefing_data, seo_research_data, auto_advance
        FROM {cf}.cf_tasks
        WHERE id = %s AND deleted_at IS NULL
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (task_id,))
        return cur.fetchone()


def get_field_templates(tenant: str, content_type: str, erlebniswelt: str = "") -> list[dict]:
    """Lädt aktive Feld-Templates für den Content-Typ, Fallback auf Default ('')."""
    cf = cf_schema(tenant)
    sql = f"""
        SELECT field_key, label, instruction, format, constraints, store_as, sort_order,
               shopware_target, protected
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
    return list(rows)


def get_market_profile(tenant: str, locale: str) -> dict | None:
    """Lädt Markt-Profil mit extra_prompt und glossary."""
    cf = cf_schema(tenant)
    sql = f"""
        SELECT locale, extra_prompt, glossary
        FROM {cf}.market_profiles
        WHERE locale = %s
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (locale,))
        return cur.fetchone()


def get_internal_link_candidates(
    tenant: str,
    url: str,
    keyword: str,
    locale: str,
    limit: int = 6,
) -> list[dict]:
    """Kandidaten fuer sinnvolle interne Linkvorschlaege aus dem woechentlichen
    Sitecrawl-Snapshot (site_pages/site_internal_links, Issue #51-Folgeschritt).
    Vier Signale, per UNION kombiniert (nur indexierbare Seiten mit Status 200, Werte aus dem
    Screaming-Frog-Export, Teil von #435):
    1) Seiten im selben Kategorie-Pfad-Abschnitt (z.B. /k/echtstahl/... fuer eine
       Seite unter /k/echtstahl/...) - thematische Nachbarschaft.
    2) Seiten die im Sitecrawl bereits mit aehnlichem Ankertext verlinkt werden -
       etablierte Linkziele fuer dieses Thema.
    3) Seiten deren <meta name="keywords"> das Ziel-Keyword enthaelt (Issue #150) -
       thematische Naehe unabhaengig von Pfad-Struktur/bestehender Verlinkung.
    4) Seiten, deren Titel, H1 oder URL Woerter des Ziel-Keywords enthalten, auch aus anderen
       Pfaden (z.B. Stahlpflege-Kategorie fuer eine Stahlarten-Seite).
    Sortierung: meiste Keyword-Treffer, dann Treffer in H1/URL, dann die intern am schwaechsten
    verlinkte Seite zuerst.
    Best effort: liefert bei jedem Fehler oder fehlender url [] zurueck, damit ein
    fehlender/leerer Sitecrawl-Snapshot Agent 3 nie blockiert."""
    if not url:
        return []
    channel = LOCALE_TO_CHANNEL.get(locale)
    if not channel:
        return []
    dwh = dwh_schema(tenant)

    parsed = urlparse(url)
    segments = [s for s in parsed.path.split("/") if s]
    section_prefix = f"{parsed.scheme}://{parsed.netloc}/{segments[0]}/{segments[1]}" if len(segments) >= 2 else None

    # Keyword-Woerter (ab 5 Zeichen) fuer das vierte Signal, auch ueber Pfadgrenzen hinweg
    tokens = sorted({t for t in re.findall(r"[a-zäöüß]{5,}", (keyword or "").lower())})

    sql = f"""
        WITH same_section AS (
            SELECT sp.url
            FROM {dwh}.site_pages sp
            WHERE sp.sales_channel = %(channel)s
              AND %(section_prefix)s IS NOT NULL
              AND sp.url LIKE %(section_prefix)s || '%%'
        ),
        by_anchor AS (
            SELECT DISTINCT l.target_url AS url
            FROM {dwh}.site_internal_links l
            WHERE l.sales_channel = %(channel)s
              AND %(keyword)s != ''
              AND l.anchor_text ILIKE '%%' || %(keyword)s || '%%'
        ),
        by_meta_keyword AS (
            SELECT sp.url
            FROM {dwh}.site_pages sp
            WHERE sp.sales_channel = %(channel)s
              AND %(keyword)s != ''
              AND sp.meta_keywords ILIKE '%%' || %(keyword)s || '%%'
        ),
        scored AS (
            -- Signal 4: Woerter des Keywords in Titel, H1 oder URL, auch aus anderen Pfaden
            SELECT sp.url,
                   (SELECT count(*) FROM unnest(%(tokens)s::text[]) t
                    WHERE lower(coalesce(sp.title, '') || ' ' || coalesce(sp.h1, '') || ' ' || sp.url)
                          LIKE '%%' || t || '%%') AS matches,
                   -- Treffer in H1/URL wiegen schwerer als einer irgendwo im Titel
                   (SELECT count(*) FROM unnest(%(tokens)s::text[]) t
                    WHERE lower(coalesce(sp.h1, '') || ' ' || sp.url) LIKE '%%' || t || '%%') AS core_matches
            FROM {dwh}.site_pages sp
            WHERE sp.sales_channel = %(channel)s
        ),
        picked AS (
            SELECT url FROM same_section
            UNION SELECT url FROM by_anchor
            UNION SELECT url FROM by_meta_keyword
            UNION SELECT url FROM scored WHERE matches > 0
        )
        SELECT sp.url, sp.title, sp.h1
        FROM picked
        JOIN {dwh}.site_pages sp ON sp.sales_channel = %(channel)s AND sp.url = picked.url
        JOIN scored ON scored.url = sp.url
        WHERE sp.url != %(own_url)s
          -- nur Seiten, die man verlinken darf: indexierbar und erreichbar (NULL = unbekannt, erlaubt)
          AND sp.indexable IS NOT FALSE
          AND (sp.status_code IS NULL OR sp.status_code = 200)
        -- erst die thematisch besten, bei Gleichstand die am schwaechsten intern verlinkten
        ORDER BY scored.matches DESC, scored.core_matches DESC, coalesce(sp.unique_inlinks, 0) ASC, sp.url
        LIMIT %(limit)s
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            sql,
            {
                "channel": channel,
                "section_prefix": section_prefix,
                "own_url": url,
                "keyword": (keyword or "").strip(),
                "tokens": tokens,
                "limit": limit,
            },
        )
        return list(cur.fetchall())


def get_known_urls(tenant: str) -> set[str]:
    """Alle per woechentlichem Sitecrawl bekannten, echten URLs ueber ALLE Sales-Channels/
    Domains hinweg (site_pages, Issue #51) -- 1:1 dieselbe Quelle/Definition wie
    agent4/db.py::get_known_urls() (Issue #257: Agent 3 validiert seine eigenen generierten
    Links VOR dem Schreiben deterministisch gegen dieselbe Whitelist, die QA ohnehin danach
    prueft, statt sich auf einen LLM-Retry zu verlassen). Bewusst kein Sales-Channel-Filter --
    ein Link auf eine andere Markt-Domain ist kein defekter Link, nur ein cross-market Verweis."""
    dwh = dwh_schema(tenant)
    sql = f"SELECT url FROM {dwh}.site_pages"
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql)
        return {normalize_url(row[0]) for row in cur.fetchall()}


def get_de_draft(tenant: str, task_id: int) -> dict | None:
    """
    Sucht den zuletzt genehmigten DE-Draft fuer AT/CH-Ableitung.
    Primary: cms_id-Match (Shopware-UUID, salesChannel-unabhaengig).
    Fallback: URL-Match (fuer Tasks ohne cms_id).
    """
    cf = cf_schema(tenant)
    sql = f"""
        SELECT cd.id, cd.meta_title, cd.meta_description, cd.h1,
               cd.body, cd.body_format, cd.target_keywords, cd.extra
        FROM {cf}.content_drafts cd
        JOIN {cf}.cf_tasks t ON t.id = cd.task_id
        JOIN {cf}.cf_tasks src ON src.id = %s
        WHERE t.locale = 'de-DE'
          AND cd.status IN ('approved', 'draft')
          AND cd.deleted_at IS NULL
          AND (
              -- Primary: cms_id-Match (zuverlaessig fuer Multi-Domain-Setups)
              (src.cms_id IS NOT NULL AND t.cms_id = src.cms_id)
              OR
              -- Fallback: URL-Match (wenn cms_id nicht gesetzt)
              (src.cms_id IS NULL AND t.url = src.url)
          )
        ORDER BY
          -- cms_id-Match bevorzugen
          CASE WHEN src.cms_id IS NOT NULL AND t.cms_id = src.cms_id THEN 0 ELSE 1 END,
          cd.id DESC
        LIMIT 1
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (task_id,))
        return cur.fetchone()


def get_task_status(tenant: str, task_id: int) -> dict | None:
    """Gibt Status-Übersicht zurück: Task-Status, Anzahl Drafts, letzter Dify-Run, Fehlertext."""
    cf = cf_schema(tenant)
    sql = f"""
        SELECT
            t.id,
            t.status,
            t.cms_type,
            t.locale,
            t.qa_notes                                              AS last_error,
            t.updated_at,
            COUNT(cd.id) FILTER (WHERE cd.deleted_at IS NULL)       AS drafts_created,
            (SELECT dify_run_id FROM {cf}.content_drafts
             WHERE task_id = t.id AND deleted_at IS NULL
             ORDER BY id DESC LIMIT 1)                              AS last_dify_run_id
        FROM {cf}.cf_tasks t
        LEFT JOIN {cf}.content_drafts cd ON cd.task_id = t.id
        WHERE t.id = %s AND t.deleted_at IS NULL
        GROUP BY t.id, t.status, t.cms_type, t.locale, t.qa_notes, t.updated_at
    """
    with _connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, (task_id,))
        return cur.fetchone()


def get_prompt_text(tenant: str, prompt_key: str) -> str | None:
    """Lädt Prompt-Text aus der DB (Fallback: Datei-Lesen in prompts.py)."""
    cf = cf_schema(tenant)
    sql = f"SELECT body FROM {cf}.prompt_texts WHERE prompt_key = %s"
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql, (prompt_key,))
        row = cur.fetchone()
    return row[0] if row else None


# ---------------------------------------------------------------------------
# Schreiben
# ---------------------------------------------------------------------------


def write_draft(
    tenant: str,
    task_id: int,
    url: str,
    locale: str,
    content_type: str,
    mode: str,
    core: dict,
    extra: dict,
    body_format: str,
    platform: str | None,
    image_refs: list,
    source_type: str,
    source_ref: str | None,
    parent_draft_id: int | None,
    dify_run_id: str | None,
    tokens_completion: int | None,
) -> int:
    """Schreibt einen Content-Draft und gibt die neue ID zurück."""
    cf = cf_schema(tenant)
    sql = f"""
        INSERT INTO {cf}.content_drafts (
            task_id, url, locale, content_type, mode, status,
            meta_title, meta_description, h1, body, body_format, target_keywords,
            extra, platform, image_refs, source_type, source_ref, parent_draft_id,
            model, prompt_version, dify_run_id, tokens_completion
        ) VALUES (
            %s, %s, %s, %s, %s, 'draft',
            %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s
        ) RETURNING id
    """
    with _connect() as conn, conn.cursor() as cur:
        # Issue #120: bei Re-Run (Status manuell zurueck auf "creating" gesetzt) soft-deleted
        # der ALTE Entwurf DERSELBEN Sorte (gleicher content_type+platform, z.B. Hauptcontent
        # ODER genau eine Social-Plattform) zuerst -- sonst haeuft sich content_drafts mit
        # mehreren gleichzeitig "aktuellen" Eintraegen an. Scoped auf content_type+platform,
        # NICHT auf den ganzen task_id, damit Hauptcontent und Social-Varianten sich beim
        # Schreiben in einem Lauf nicht gegenseitig loeschen.
        cur.execute(
            f"""
            UPDATE {cf}.content_drafts SET deleted_at = clock_timestamp()
            WHERE task_id = %s AND content_type = %s
              AND platform IS NOT DISTINCT FROM %s AND deleted_at IS NULL
        """,
            (task_id, content_type, platform),
        )
        cur.execute(
            sql,
            (
                task_id,
                url,
                locale,
                content_type,
                mode,
                core.get("meta_title"),
                core.get("meta_description"),
                core.get("h1"),
                core.get("body"),
                body_format,
                core.get("target_keywords"),
                Json(extra),
                platform,
                image_refs or [],
                source_type,
                source_ref,
                parent_draft_id,
                MODEL,
                PROMPT_VERSION,
                dify_run_id,
                tokens_completion,
            ),
        )
        draft_id = cur.fetchone()[0]
        conn.commit()
    return draft_id


def set_task_status(tenant: str, task_id: int, status: str) -> None:
    """Setzt den Task-Status (z.B. 'qa' nach erfolgreichem Content-Run)."""
    cf = cf_schema(tenant)
    sql = f"""
        UPDATE {cf}.cf_tasks
        SET status     = %s,
            updated_at = clock_timestamp()
        WHERE id = %s
    """
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(sql, (status, task_id))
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
        cur.execute(sql, (f"[Agent 3 – Content-Creator fehlgeschlagen] {reason}", task_id))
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
