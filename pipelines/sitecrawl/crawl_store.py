# This file is part of Kaiguru.
#
# (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
#
# Proprietary, all rights reserved (see LICENSE).
"""Database side of the crawl export: spider findings, run status and the fallback after a failed run.

Three tables of the tenant schema (migration z21), next to site_pages:

  site_sd_issues   one row per URL, severity, validation type and message of the structured-data
                   validation (from sd_issues.py), with a count. Basis of the download in the app.
  site_crawl_runs  one row per market: when the spider last ran, whether it worked, why not.

site_pages itself is replaced as a whole by dlt on every run. If the spider delivered nothing for a
market (timeout, licence, no export), the page facts (status, page type, sd_* counters) would be NULL
afterwards, just like the market lost its findings. Therefore the last known facts are read first
(load_existing_facts) and written back for such a market, and its findings are not touched. The
export only changes with the next crawl that really works.

The functions take an open psycopg2 connection and leave opening and closing to the caller. Only the
standard library plus psycopg2, so the tests run with a fake connection.
"""

import re
from typing import Any

from screamingfrog import STATUS_OK

# Same shape rule as the PHP side (Schema.php) and tenant_config.safe_slug: the name goes into the SQL text.
_SCHEMA_RE = re.compile(r"^[a-z_][a-z0-9_]*$")

# site_pages columns that come from the spider export (see screamingfrog.parse_exports).
FACT_COLUMNS = (
    "status_code",
    "indexable",
    "crawl_depth",
    "unique_inlinks",
    "h1",
    "page_type",
    "sd_types",
    "sd_errors",
    "sd_warnings",
    "sd_rich_errors",
    "sd_rich_warnings",
    "sd_features",
)

INSERT_PAGE_SIZE = 2000


def _schema(tenant: str) -> str:
    if not _SCHEMA_RE.match(tenant):
        raise ValueError(f"invalid tenant schema: {tenant!r}")
    return tenant


def load_existing_facts(conn: Any, tenant: str, channels: list[str]) -> dict[str, dict[str, dict]]:
    """Last known spider facts per market and URL (fallback if the spider delivers nothing).

    Only rows that really came from a spider run (status_code set) count, a row without it carries
    no fact worth keeping.
    """
    schema = _schema(tenant)
    result: dict[str, dict[str, dict]] = {channel: {} for channel in channels}
    columns = ", ".join(FACT_COLUMNS)
    with conn.cursor() as cur:
        cur.execute(f"SELECT sales_channel, url, {columns} FROM {schema}.site_pages WHERE status_code IS NOT NULL")
        for row in cur.fetchall():
            channel, url, *values = row
            if channel in result:
                result[channel][url] = dict(zip(FACT_COLUMNS, values))
    return result


def store_channel_result(conn: Any, tenant: str, outcome: dict) -> None:
    """Writes the result of one market in ONE transaction: findings (only after a working spider run)
    and the run status (always).

    `outcome` has `sales_channel`, `status`, `message`, `seconds`, `pages` and `issues`
    (list of dicts from sd_issues.read_issues).
    """
    schema = _schema(tenant)
    channel = outcome["sales_channel"]
    ok = outcome["status"] == STATUS_OK
    with conn:  # one transaction: commit at the end, rollback on an exception
        with conn.cursor() as cur:
            if ok:
                cur.execute(f"DELETE FROM {schema}.site_sd_issues WHERE sales_channel = %s", (channel,))
                rows = [
                    (
                        channel,
                        issue["url"],
                        issue["severity"],
                        issue.get("validation_type"),
                        issue["problem"],
                        issue["occurrences"],
                    )
                    for issue in outcome["issues"]
                ]
                for start in range(0, len(rows), INSERT_PAGE_SIZE):
                    cur.executemany(
                        f"INSERT INTO {schema}.site_sd_issues "
                        "(sales_channel, url, severity, validation_type, problem, occurrences) "
                        "VALUES (%s, %s, %s, %s, %s, %s)",
                        rows[start : start + INSERT_PAGE_SIZE],
                    )
            cur.execute(
                f"""
                INSERT INTO {schema}.site_crawl_runs AS r
                    (sales_channel, last_attempt_at, last_success_at, last_status, spider_seconds, pages, message)
                VALUES (
                    %(channel)s, now(), CASE WHEN %(ok)s THEN now() END,
                    %(status)s, %(seconds)s, %(pages)s, %(message)s
                )
                ON CONFLICT (sales_channel) DO UPDATE SET
                    last_attempt_at = EXCLUDED.last_attempt_at,
                    last_success_at = COALESCE(EXCLUDED.last_success_at, r.last_success_at),
                    last_status = EXCLUDED.last_status,
                    spider_seconds = EXCLUDED.spider_seconds,
                    pages = EXCLUDED.pages,
                    message = EXCLUDED.message
                """,
                {
                    "channel": channel,
                    "ok": ok,
                    "status": outcome["status"],
                    "seconds": outcome["seconds"],
                    "pages": outcome["pages"],
                    "message": (outcome["message"] or None),
                },
            )
