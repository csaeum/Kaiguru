"""
Google Ads Keyword-Performance (Issue #162).

Laeuft nach google_ads_campaigns.py (Cron-Slot 20 Minuten spaeter, siehe
pipelines/docker-compose.yml) -- liest die sales_channel-Zuordnung deshalb einfach aus der
bereits befuellten google_ads_campaign_geo-Tabelle statt sie selbst neu aufzuloesen. Eine
Kampagne, die hier auftaucht aber noch nicht in google_ads_campaign_geo steht (z.B. ganz neu,
zwischen den beiden Laeufen angelegt), faellt lokal auf sales_channel='all' zurueck --
google_ads_campaigns.py traegt sie beim naechsten Lauf sauber nach.

Bewusst NICHT dlt, gleiches Muster wie google_ads_campaigns.py (siehe dessen Docstring).
"""

import datetime
import sys

import psycopg2.extras

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402

from cron_status import track  # noqa: E402
import google_ads_client  # noqa: E402
from google_ads_client import GoogleAdsError  # noqa: E402

_KEYWORDS_QUERY = """
    SELECT
        campaign.id,
        ad_group.id,
        ad_group_criterion.criterion_id,
        ad_group_criterion.keyword.text,
        ad_group_criterion.keyword.match_type,
        ad_group_criterion.quality_info.quality_score,
        metrics.impressions,
        metrics.clicks,
        metrics.cost_micros,
        metrics.conversions,
        metrics.conversions_value,
        segments.date
    FROM keyword_view
    WHERE segments.date BETWEEN '{start}' AND '{end}'
"""


def _load_campaign_channels(tenant: str) -> dict[int, str]:
    conn = tenant_config.connect()
    with conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(f"SELECT campaign_id, sales_channel FROM {tenant}.google_ads_campaign_geo")
        rows = {r["campaign_id"]: r["sales_channel"] for r in cur.fetchall()}
    conn.close()
    return rows


@track("google-ads-keywords", "Google Ads Keywords (woechentlich)", "0 20 8 * * 0")
def main() -> None:
    today = datetime.date.today()
    start = (today - datetime.timedelta(days=90)).isoformat()
    end = today.isoformat()

    for tenant in tenant_config.active_tenants():
        creds = tenant_config.get_credential(tenant, "google_ads")
        if not creds:
            print(f"[{tenant}] keine Google-Ads-Zugangsdaten hinterlegt, ueberspringe.")
            continue
        tenant_config.safe_slug(tenant)

        client = google_ads_client.build_client(creds)
        customer_id = creds["customer_id"]
        channels = _load_campaign_channels(tenant)

        conn = tenant_config.connect()
        conn.autocommit = False
        cur = conn.cursor()

        rows_written = 0
        try:
            query = _KEYWORDS_QUERY.format(start=start, end=end)
            for row in google_ads_client.search_stream(client, customer_id, query):
                cid = row.campaign.id
                channel = channels.get(cid, "all")
                # quality_score ist 0 wenn Google keinen Wert liefert (proto3-Default) --
                # als NULL speichern statt eine irrefuehrende "0"-Bewertung vorzutaeuschen.
                quality_score = row.ad_group_criterion.quality_info.quality_score or None

                cur.execute(
                    f"""
                    INSERT INTO {tenant}.google_ads_keywords
                        (sales_channel, campaign_id, ad_group_id, criterion_id, keyword_text,
                         match_type, impressions, clicks, cost, conversions,
                         conversions_value, quality_score, date)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (sales_channel, campaign_id, ad_group_id, criterion_id, date)
                    DO UPDATE SET
                        keyword_text      = EXCLUDED.keyword_text,
                        match_type        = EXCLUDED.match_type,
                        impressions       = EXCLUDED.impressions,
                        clicks            = EXCLUDED.clicks,
                        cost              = EXCLUDED.cost,
                        conversions       = EXCLUDED.conversions,
                        conversions_value = EXCLUDED.conversions_value,
                        quality_score     = EXCLUDED.quality_score,
                        fetched_at        = clock_timestamp()
                    """,
                    (
                        channel,
                        cid,
                        row.ad_group.id,
                        row.ad_group_criterion.criterion_id,
                        row.ad_group_criterion.keyword.text,
                        row.ad_group_criterion.keyword.match_type.name,
                        row.metrics.impressions,
                        row.metrics.clicks,
                        row.metrics.cost_micros / 1_000_000,
                        row.metrics.conversions,
                        row.metrics.conversions_value,
                        quality_score,
                        row.segments.date,
                    ),
                )
                rows_written += 1
        except GoogleAdsError as exc:
            print(f"[{tenant}] Keyword-Query fehlgeschlagen: {exc}")

        conn.commit()
        cur.close()
        conn.close()
        print(f"[{tenant}] {rows_written} Keyword-Performance-Zeilen (90-Tage-Fenster).")


if __name__ == "__main__":
    main()
