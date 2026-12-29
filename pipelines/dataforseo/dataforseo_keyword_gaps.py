"""
Competitor-Keyword-Gap (Issue #206) -- reiner SQL-Vergleich zwischen dataforseo_keywords
(eigene woechentliche Rankings) und dataforseo_competitor_keywords (Konkurrenz-Rankings,
ebenfalls woechentlich). KEIN zusaetzlicher DataForSEO-Call, keine zusaetzlichen Kosten -- laeuft
deshalb ohne DataForSEO-Zugangsdaten, rein gegen die bereits vorhandenen DWH-Daten.

Muss NACH dataforseo_competitors.py laufen (braucht dessen aktuelle Woche), siehe Cron-Reihenfolge
in pipelines/docker-compose.yml.

"Luecke" reproduziert exakt dieselbe Semantik wie die bereits live genutzte also_own-Badge-Logik
(review/cf-review/app/db.py::get_own_keyword_set(), Issue #177): "die eigene Domain hat dieses
Keyword IRGENDWANN (nicht zwingend AKTUELL) in dataforseo_keywords" -- kein WHERE auf das
neueste date, um konsistent zur bereits bestehenden UI-Badge-Berechnung zu bleiben.
"""

import sys

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402

from cron_status import track  # noqa: E402

_GAP_INSERT_SQL = """
    INSERT INTO {tenant}.dataforseo_keyword_gaps
        (sales_channel, keyword, competitor_id, competitor_position, competitor_url,
         search_volume, competition, cpc)
    SELECT cs.sales_channel, ck.keyword, ck.competitor_id, ck.position, ck.url,
           ck.search_volume, ck.competition, ck.cpc
    FROM {tenant}.dataforseo_competitor_keywords ck
    JOIN {tenant}.dataforseo_competitor_sources cs ON cs.id = ck.competitor_id
    -- rows of a rejected competitor stay in competitor_keywords until deleted, skip them (#379)
    WHERE cs.active AND cs.status = 'confirmed'
      AND NOT EXISTS (
        SELECT 1 FROM {tenant}.dataforseo_keywords k
        WHERE lower(k.keyword) = lower(ck.keyword) AND k.sales_channel = cs.sales_channel
    )
"""

_INDEX_UPSERT_SQL = """
    INSERT INTO {tenant}.dataforseo_keyword_gap_index
        (sales_channel, date, gap_count_top10, gap_count_top20, gap_count_top50, gap_count_all)
    SELECT sales_channel, CURRENT_DATE,
           count(*) FILTER (WHERE competitor_position <= 10),
           count(*) FILTER (WHERE competitor_position <= 20),
           count(*) FILTER (WHERE competitor_position <= 50),
           count(*)
    FROM {tenant}.dataforseo_keyword_gaps
    GROUP BY sales_channel
    ON CONFLICT (sales_channel, date) DO UPDATE SET
        gap_count_top10 = EXCLUDED.gap_count_top10,
        gap_count_top20 = EXCLUDED.gap_count_top20,
        gap_count_top50 = EXCLUDED.gap_count_top50,
        gap_count_all = EXCLUDED.gap_count_all
"""


def run_tenant(tenant: str) -> None:
    conn = tenant_config.connect()
    with conn, conn.cursor() as cur:
        cur.execute(f"DELETE FROM {tenant}.dataforseo_keyword_gaps")
        cur.execute(_GAP_INSERT_SQL.format(tenant=tenant))
        gap_count = cur.rowcount
        cur.execute(_INDEX_UPSERT_SQL.format(tenant=tenant))
        conn.commit()
    conn.close()
    print(f"[{tenant}] {gap_count} Luecken-Keywords erkannt.")


@track("dataforseo-keyword-gaps", "Competitor-Keyword-Gap (woechentlich)", "0 10 7 * * 0")
def main() -> None:
    for tenant in tenant_config.active_tenants():
        tenant_config.safe_slug(tenant)
        run_tenant(tenant)


if __name__ == "__main__":
    main()
