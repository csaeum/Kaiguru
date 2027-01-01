"""Matomo PagePerformance-Ingest (Issue #188): site-weites taegliches Aggregat
(avg_page_load_time etc.). Der JS-Tracker sammelt das automatisch, ohne dass es bisher
abgeholt wurde. PagePerformance.get liefert live verifiziert NUR ein Aggregat pro Zeitraum,
keinen Report pro einzelner URL -- ein Pro-URL-Ingest bräuchte einen eigenen
segment=pageUrl==...-Call je bekannter URL (hunderte zusaetzliche API-Calls/Tag). Bewusst
site-weit gehalten, reicht fuer einen Trendverlauf (siehe Issue-Text, als
explizit erlaubter Fallback zu einem eigenen Opportunity-Typ)."""

import datetime
import sys

import requests

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402

from cron_status import track  # noqa: E402


def fetch_page_performance(api_url, token, idsite, start, end):
    """Holt die taegliche PagePerformance-Serie fuer eine Site in einem Call."""
    params = {
        "module": "API",
        "method": "PagePerformance.get",
        "idSite": idsite,
        "period": "day",
        "date": f"{start},{end}",
        "format": "JSON",
        "token_auth": token,
        "filter_limit": -1,  # all rows, Matomo cuts off at 100 by default
    }
    resp = requests.post(api_url, data=params, timeout=180)
    resp.raise_for_status()
    data = resp.json()
    if isinstance(data, dict) and data.get("result") == "error":
        raise RuntimeError(f"Matomo-Fehler (idSite {idsite}): {data.get('message')}")
    return data


@track("matomo-page-performance", "Matomo Page-Performance (taeglich)", "0 57 6 * * *")
def main():
    today = datetime.date.today().isoformat()

    for tenant in tenant_config.active_tenants():
        creds = tenant_config.get_credential(tenant, "matomo")
        if not creds:
            print(f"[{tenant}] keine Matomo-Zugangsdaten hinterlegt, ueberspringe.")
            continue
        tenant_config.safe_slug(tenant)
        api_url, token, sites = creds["api_url"], creds["token_auth"], creds["sites"]

        conn = tenant_config.connect()
        conn.autocommit = False
        cur = conn.cursor()

        print(f"[{tenant}] Matomo PagePerformance Lauf (alle Domains, volle Historie)")
        gesamt = 0

        for channel, cfg in sites.items():
            data = fetch_page_performance(api_url, token, cfg["idsite"], cfg["start"], today)
            domain_rows = 0

            for date_str, metrics in data.items():
                if not metrics:
                    continue
                avg_page_load_time = metrics.get("avg_page_load_time")
                if not avg_page_load_time:
                    # Tage ohne Page-Load-Messung (kein Traffic) nicht speichern
                    continue

                cur.execute(
                    f"""
                    INSERT INTO {tenant}.matomo_page_performance
                        (sales_channel, idsite, date, avg_time_network, avg_time_server,
                         avg_time_transfer, avg_time_dom_processing, avg_time_dom_completion,
                         avg_time_on_load, avg_page_load_time)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (sales_channel, date) DO UPDATE SET
                        idsite                  = EXCLUDED.idsite,
                        avg_time_network        = EXCLUDED.avg_time_network,
                        avg_time_server         = EXCLUDED.avg_time_server,
                        avg_time_transfer       = EXCLUDED.avg_time_transfer,
                        avg_time_dom_processing = EXCLUDED.avg_time_dom_processing,
                        avg_time_dom_completion = EXCLUDED.avg_time_dom_completion,
                        avg_time_on_load        = EXCLUDED.avg_time_on_load,
                        avg_page_load_time      = EXCLUDED.avg_page_load_time
                    """,
                    (
                        channel,
                        cfg["idsite"],
                        date_str,
                        metrics.get("avg_time_network"),
                        metrics.get("avg_time_server"),
                        metrics.get("avg_time_transfer"),
                        metrics.get("avg_time_dom_processing"),
                        metrics.get("avg_time_dom_completion"),
                        metrics.get("avg_time_on_load"),
                        avg_page_load_time,
                    ),
                )
                domain_rows += 1

            print(f"  -> {channel} (idSite {cfg['idsite']}): {domain_rows} Tage")
            gesamt += domain_rows

        conn.commit()
        cur.close()
        conn.close()
        print(f"[{tenant}] Fertig. {gesamt} Zeilen verarbeitet (eingefuegt/aktualisiert).")


if __name__ == "__main__":
    main()
