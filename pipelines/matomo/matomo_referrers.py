import datetime
import sys

import requests

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402

from cron_status import track  # noqa: E402


def fetch_referrer_types(api_url, token, idsite, start, end):
    """Holt die taegliche Referrer-Typ-Aufteilung fuer eine Site in einem Call."""
    params = {
        "module": "API",
        "method": "Referrers.getReferrerType",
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


def to_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


@track("matomo-referrers", "Matomo Referrer (taeglich)", "0 35 6 * * *")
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

        print(f"[{tenant}] Matomo Referrer-Typen Lauf (alle Domains, volle Historie)")
        gesamt = 0

        for channel, cfg in sites.items():
            data = fetch_referrer_types(api_url, token, cfg["idsite"], cfg["start"], today)
            domain_rows = 0

            # period=day + Datumsbereich -> dict {date: [zeilen]}; leere Tage = []
            for date_str, rows in data.items():
                if not rows:
                    continue
                for r in rows:
                    referrer_type = r.get("label")
                    if not referrer_type:
                        continue
                    cur.execute(
                        f"""
                        INSERT INTO {tenant}.matomo_referrers
                            (sales_channel, idsite, date, referrer_type, nb_visits, nb_actions)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        ON CONFLICT (sales_channel, date, referrer_type) DO UPDATE SET
                            idsite     = EXCLUDED.idsite,
                            nb_visits  = EXCLUDED.nb_visits,
                            nb_actions = EXCLUDED.nb_actions
                        """,
                        (
                            channel,
                            cfg["idsite"],
                            date_str,
                            referrer_type,
                            to_int(r.get("nb_visits")),
                            to_int(r.get("nb_actions")),
                        ),
                    )
                    domain_rows += 1

            print(f"  -> {channel} (idSite {cfg['idsite']}): {domain_rows} Zeilen")
            gesamt += domain_rows

        conn.commit()
        cur.close()
        conn.close()
        print(f"[{tenant}] Fertig. {gesamt} Zeilen verarbeitet (eingefuegt/aktualisiert).")


if __name__ == "__main__":
    main()
