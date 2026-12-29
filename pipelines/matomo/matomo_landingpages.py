import os
import datetime
import sys

import requests

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402
from url_utils import normalize_url  # noqa: E402

from cron_status import track  # noqa: E402

API_ROOT = os.environ.get("MATOMO_API_URL", "")

# Top-N Einstiegsseiten je Tag (begrenzt das Datenvolumen)
PAGE_LIMIT = 100


def fetch_entry_pages(token, idsite, start, end):
    """Holt die taeglichen Einstiegsseiten (flach, volle URLs) fuer eine Site."""
    params = {
        "module": "API",
        "method": "Actions.getEntryPageUrls",
        "idSite": idsite,
        "period": "day",
        "date": f"{start},{end}",
        "flat": 1,
        "filter_limit": PAGE_LIMIT,
        "format": "JSON",
        "token_auth": token,
    }
    resp = requests.post(API_ROOT, data=params, timeout=180)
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


@track("matomo-landingpages", "Matomo Landingpages (taeglich)", "0 40 6 * * *")
def main():
    today = datetime.date.today().isoformat()

    for tenant in tenant_config.active_tenants():
        creds = tenant_config.get_credential(tenant, "matomo")
        if not creds:
            print(f"[{tenant}] keine Matomo-Zugangsdaten hinterlegt, ueberspringe.")
            continue
        tenant_config.safe_slug(tenant)
        token, sites = creds["token_auth"], creds["sites"]

        conn = tenant_config.connect()
        conn.autocommit = False
        cur = conn.cursor()

        print(f"[{tenant}] Matomo Einstiegsseiten Lauf (alle Domains, volle Historie)")
        gesamt = 0

        for channel, cfg in sites.items():
            data = fetch_entry_pages(token, cfg["idsite"], cfg["start"], today)
            domain_rows = 0

            # period=day + Datumsbereich -> dict {date: [zeilen]}; leere Tage = []
            for date_str, rows in data.items():
                if not rows:
                    continue
                # Mehrfache Eintraege zur gleichen URL/Tag aggregieren (PK-Schutz)
                seen = {}
                for r in rows:
                    page = normalize_url(r.get("url"))
                    if not page:
                        continue
                    entry_visits = to_int(r.get("entry_nb_visits")) or 0
                    bounce_count = to_int(r.get("entry_bounce_count")) or 0
                    acc = seen.setdefault(page, {"visits": 0, "bounce": 0})
                    acc["visits"] += entry_visits
                    acc["bounce"] += bounce_count

                for page, acc in seen.items():
                    visits = acc["visits"]
                    bounce_rate = (acc["bounce"] / visits) if visits else None
                    cur.execute(
                        f"""
                        INSERT INTO {tenant}.matomo_landingpages
                            (sales_channel, idsite, date, page, entry_visits, bounce_rate)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        ON CONFLICT (sales_channel, date, page) DO UPDATE SET
                            idsite       = EXCLUDED.idsite,
                            entry_visits = EXCLUDED.entry_visits,
                            bounce_rate  = EXCLUDED.bounce_rate
                        """,
                        (
                            channel,
                            cfg["idsite"],
                            date_str,
                            page,
                            visits,
                            bounce_rate,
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
