# This file is part of Kaiguru.
#
# (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
#
# This source file is subject to the GNU Affero General Public License v3
# that is bundled with this source code in the file LICENSE.
"""
Bing Webmaster Tools: Suchanfragen, Seiten, Tagessummen und Crawl-Statistik (Issue #412).

Bewusst nicht dlt: Die JSON-API liefert je Methode die komplette Historie in einem Aufruf, der
Import ist ein idempotenter ON CONFLICT-Upsert (Vorbild pipelines/google_ads). Die Methoden
GetQueryStats, GetPageStats, GetRankAndTrafficStats und GetCrawlStats akzeptieren nur siteUrl
und liefern immer alles. Der API-Schluessel gilt fuer alle verifizierten Sites des Bing-Kontos,
abgefragt werden nur die Sites aus creds["sites"] (Markt -> URL).
"""

import datetime as dt
import re
import sys

import requests

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402

from cron_status import track  # noqa: E402

BASE_URL = "https://ssl.bing.com/webmaster/api.svc/json"
_DATE_RE = re.compile(r"/Date\((-?\d+)")


def parse_date(value: str) -> dt.date:
    """Bing liefert Datumswerte im .NET-Format '/Date(1771545600000)/' (Millisekunden, UTC)."""
    match = _DATE_RE.search(value)
    if not match:
        raise ValueError(f"Unbekanntes Bing-Datumsformat: {value!r}")
    return dt.datetime.fromtimestamp(int(match.group(1)) / 1000, tz=dt.timezone.utc).date()


def _position(value) -> float | None:
    """Bing meldet -1, wenn es keine Position gibt (z. B. Click-Position ohne Klick)."""
    return None if value is None or value < 0 else float(value)


def _get(method: str, api_key: str, site: str) -> list[dict]:
    resp = requests.get(f"{BASE_URL}/{method}", params={"apikey": api_key, "siteUrl": site}, timeout=60)
    if resp.status_code != 200:
        # Never include the request URL here, it carries the API key.
        raise RuntimeError(f"Bing {method} fuer {site}: HTTP {resp.status_code}")
    data = resp.json().get("d")
    return data if isinstance(data, list) else []


def _upsert(cur, sql: str, rows: list[tuple]) -> None:
    for row in rows:
        cur.execute(sql, row)


def import_site(cur, schema: str, channel: str, api_key: str, site: str) -> dict:
    schema = tenant_config.safe_slug(schema)

    traffic = [
        (channel, parse_date(r["Date"]), r["Clicks"], r["Impressions"])
        for r in _get("GetRankAndTrafficStats", api_key, site)
    ]
    _upsert(
        cur,
        f"""INSERT INTO {schema}.bing_daily (sales_channel, date, clicks, impressions)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (sales_channel, date) DO UPDATE
            SET clicks = EXCLUDED.clicks, impressions = EXCLUDED.impressions""",
        traffic,
    )

    def detail_rows(method: str) -> list[tuple]:
        rows: dict[tuple, tuple] = {}
        for r in _get(method, api_key, site):
            key = (channel, parse_date(r["Date"]), r["Query"])
            rows[key] = (
                *key,
                r["Clicks"],
                r["Impressions"],
                _position(r.get("AvgImpressionPosition")),
                _position(r.get("AvgClickPosition")),
            )
        return list(rows.values())

    queries = detail_rows("GetQueryStats")
    _upsert(
        cur,
        f"""INSERT INTO {schema}.bing_queries
                (sales_channel, date, query, clicks, impressions, avg_impression_position, avg_click_position)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (sales_channel, date, query) DO UPDATE
            SET clicks = EXCLUDED.clicks, impressions = EXCLUDED.impressions,
                avg_impression_position = EXCLUDED.avg_impression_position,
                avg_click_position = EXCLUDED.avg_click_position""",
        queries,
    )

    # GetPageStats returns the page URL in the field "Query".
    pages = detail_rows("GetPageStats")
    _upsert(
        cur,
        f"""INSERT INTO {schema}.bing_pages
                (sales_channel, date, url, clicks, impressions, avg_impression_position, avg_click_position)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (sales_channel, date, url) DO UPDATE
            SET clicks = EXCLUDED.clicks, impressions = EXCLUDED.impressions,
                avg_impression_position = EXCLUDED.avg_impression_position,
                avg_click_position = EXCLUDED.avg_click_position""",
        pages,
    )

    crawl = [
        (
            channel,
            parse_date(r["Date"]),
            r.get("CrawledPages"),
            r.get("CrawlErrors"),
            r.get("InIndex"),
            r.get("InLinks"),
            r.get("Code2xx"),
            r.get("Code301"),
            r.get("Code302"),
            r.get("Code4xx"),
            r.get("Code5xx"),
            r.get("BlockedByRobotsTxt"),
            r.get("DnsFailures"),
            r.get("ConnectionTimeout"),
            r.get("ContainsMalware"),
            r.get("AllOtherCodes"),
        )
        for r in _get("GetCrawlStats", api_key, site)
    ]
    _upsert(
        cur,
        f"""INSERT INTO {schema}.bing_crawl_stats
                (sales_channel, date, crawled_pages, crawl_errors, in_index, in_links, code_2xx, code_301,
                 code_302, code_4xx, code_5xx, blocked_by_robots_txt, dns_failures, connection_timeout,
                 contains_malware, all_other_codes)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (sales_channel, date) DO UPDATE SET
                crawled_pages = EXCLUDED.crawled_pages, crawl_errors = EXCLUDED.crawl_errors,
                in_index = EXCLUDED.in_index, in_links = EXCLUDED.in_links, code_2xx = EXCLUDED.code_2xx,
                code_301 = EXCLUDED.code_301, code_302 = EXCLUDED.code_302, code_4xx = EXCLUDED.code_4xx,
                code_5xx = EXCLUDED.code_5xx, blocked_by_robots_txt = EXCLUDED.blocked_by_robots_txt,
                dns_failures = EXCLUDED.dns_failures, connection_timeout = EXCLUDED.connection_timeout,
                contains_malware = EXCLUDED.contains_malware, all_other_codes = EXCLUDED.all_other_codes""",
        crawl,
    )
    return {"daily": len(traffic), "queries": len(queries), "pages": len(pages), "crawl": len(crawl)}


def run() -> None:
    for tenant in tenant_config.active_tenants():
        creds = tenant_config.get_credential(tenant, "bing_webmaster")
        if not creds:
            print(f"[{tenant}] keine Bing-Zugangsdaten hinterlegt, ueberspringe.")
            continue
        tenant_config.safe_slug(tenant)
        with tenant_config.connect() as conn:
            conn.autocommit = False
            with conn.cursor() as cur:
                for channel, site in (creds.get("sites") or {}).items():
                    counts = import_site(cur, tenant, channel, creds["api_key"], site)
                    print(f"[{tenant}/{channel}] {site}: {counts}")
            conn.commit()


@track("bing-webmaster-daily", "Bing Webmaster taeglicher Import", "0 30 6 * * *")
def main() -> None:
    run()


if __name__ == "__main__":
    main()
