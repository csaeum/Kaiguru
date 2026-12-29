"""
Google Ads Kampagnen-Performance + Standortausrichtung (Issue #162).

Bewusst NICHT dlt (anders als die meisten anderen Pipelines) -- direktes Vorbild
pipelines/matomo/matomo_goals.py: externe API mit Zeilen je Tag, idempotenter
ON CONFLICT DO UPDATE-Upsert, eine Verbindung mit conn.autocommit = False, ein commit() je
Mandant. Google Ads liefert ueber die offizielle google-ads-Bibliothek einen GAQL-Ergebnis-
Stream, kein tabellenfoermiges Bulk-Format wie dlt es fuer REST-Quellen erwartet -- ein
dlt.resource() wuerde hier keinen Mehrwert bringen, nur Umwege.

Zwei GAQL-Queries je Mandant:
1. campaign_criterion WHERE type = 'LOCATION' -> loest campaign_id -> Markt auf
   (geo_mapping.py), Ergebnis landet in google_ads_campaign_geo.
2. campaign mit metrics.* + segments.date, rollierendes 90-Tage-Fenster (Google backfillt
   Conversions bis zu ~7 Tage rueckwirkend, siehe Plan-Docstring in STATUS.md) ->
   google_ads_campaigns.

sales_channel fuer google_ads_campaigns kommt aus Query 1 (im selben Lauf ermittelt) -- kein
zusaetzliches SELECT auf google_ads_campaign_geo noetig. Kampagnen, die in Query 2 aber nicht
in Query 1 auftauchen (z.B. eine sehr alte REMOVED-Kampagne ganz ohne Standortkriterium),
werden trotzdem mit sales_channel='all' in google_ads_campaign_geo nachgetragen, damit die
Tabelle fuer JEDE bekannte Kampagne eine Zeile hat (sauberer JOIN fuer nachgelagerte Views/UI).
"""

import datetime
import sys

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402

from cron_status import track  # noqa: E402
import geo_mapping  # noqa: E402
import google_ads_client  # noqa: E402
from google_ads_client import GoogleAdsError  # noqa: E402

_GEO_QUERY = """
    SELECT
        campaign.id,
        campaign.name,
        campaign_criterion.negative,
        campaign_criterion.location.geo_target_constant
    FROM campaign_criterion
    WHERE campaign_criterion.type = 'LOCATION'
"""

_CAMPAIGNS_QUERY = """
    SELECT
        campaign.id,
        campaign.name,
        campaign.status,
        campaign.advertising_channel_type,
        metrics.impressions,
        metrics.clicks,
        metrics.cost_micros,
        metrics.conversions,
        metrics.conversions_value,
        segments.date
    FROM campaign
    WHERE segments.date BETWEEN '{start}' AND '{end}'
"""


def _fetch_campaign_geo(client, customer_id: str) -> dict[int, dict]:
    """campaign_id -> {"name": str, "geo_ids": set[int]}. Ausschluss-Kriterien
    (campaign_criterion.negative = true) zaehlen nicht als Zielausrichtung."""
    info: dict[int, dict] = {}
    try:
        for row in google_ads_client.search_stream(client, customer_id, _GEO_QUERY):
            if row.campaign_criterion.negative:
                continue
            cid = row.campaign.id
            entry = info.setdefault(cid, {"name": row.campaign.name, "geo_ids": set()})
            geo_id = geo_mapping.parse_geo_target_id(row.campaign_criterion.location.geo_target_constant)
            if geo_id is not None:
                entry["geo_ids"].add(geo_id)
    except GoogleAdsError as exc:
        print(f"    Geo-Query fehlgeschlagen ({exc}) -- sales_channel faellt auf 'all' zurueck.")
    return info


@track("google-ads-campaigns", "Google Ads Kampagnen (woechentlich)", "0 0 8 * * 0")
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

        campaign_info = _fetch_campaign_geo(client, customer_id)

        conn = tenant_config.connect()
        conn.autocommit = False
        cur = conn.cursor()

        campaign_rows = 0
        try:
            query = _CAMPAIGNS_QUERY.format(start=start, end=end)
            for row in google_ads_client.search_stream(client, customer_id, query):
                cid = row.campaign.id
                campaign_info.setdefault(cid, {"name": row.campaign.name, "geo_ids": set()})
                channel = geo_mapping.resolve_campaign_channel(campaign_info[cid]["geo_ids"])

                cur.execute(
                    f"""
                    INSERT INTO {tenant}.google_ads_campaigns
                        (sales_channel, campaign_id, campaign_name, status, channel_type,
                         impressions, clicks, cost, conversions, conversions_value, date)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (sales_channel, campaign_id, date) DO UPDATE SET
                        campaign_name     = EXCLUDED.campaign_name,
                        status            = EXCLUDED.status,
                        channel_type      = EXCLUDED.channel_type,
                        impressions       = EXCLUDED.impressions,
                        clicks            = EXCLUDED.clicks,
                        cost              = EXCLUDED.cost,
                        conversions       = EXCLUDED.conversions,
                        conversions_value = EXCLUDED.conversions_value,
                        fetched_at        = clock_timestamp()
                    """,
                    (
                        channel,
                        cid,
                        row.campaign.name,
                        row.campaign.status.name,
                        row.campaign.advertising_channel_type.name,
                        row.metrics.impressions,
                        row.metrics.clicks,
                        row.metrics.cost_micros / 1_000_000,
                        row.metrics.conversions,
                        row.metrics.conversions_value,
                        row.segments.date,
                    ),
                )
                campaign_rows += 1
        except GoogleAdsError as exc:
            print(f"[{tenant}] Kampagnen-Query fehlgeschlagen: {exc}")

        for cid, entry in campaign_info.items():
            channel = geo_mapping.resolve_campaign_channel(entry["geo_ids"])
            cur.execute(
                f"""
                INSERT INTO {tenant}.google_ads_campaign_geo
                    (campaign_id, campaign_name, sales_channel, geo_target_ids)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (campaign_id) DO UPDATE SET
                    campaign_name  = EXCLUDED.campaign_name,
                    sales_channel  = EXCLUDED.sales_channel,
                    geo_target_ids = EXCLUDED.geo_target_ids,
                    resolved_at    = clock_timestamp()
                """,
                (cid, entry["name"], channel, sorted(entry["geo_ids"])),
            )

        conn.commit()
        cur.close()
        conn.close()
        print(
            f"[{tenant}] {len(campaign_info)} Kampagnen (Geo-Zuordnung), "
            f"{campaign_rows} Performance-Zeilen (90-Tage-Fenster)."
        )


if __name__ == "__main__":
    main()
