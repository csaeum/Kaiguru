import os
import datetime
import sys

import requests

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402
from url_utils import normalize_url  # noqa: E402

from cron_status import track  # noqa: E402

API_ROOT = os.environ.get("MATOMO_API_URL", "")

# Top-N Seiten je Tag (begrenzt das Datenvolumen)
PAGE_LIMIT = 100


def fetch_page_urls(token, idsite, start, end):
    """Holt die taeglichen Seitenmetriken (flach, volle URLs) fuer eine Site."""
    params = {
        "module": "API",
        "method": "Actions.getPageUrls",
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


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def parse_percent(v):
    """Matomo liefert bounce_rate/exit_rate als String 'NN %' -> Anteil 0..1."""
    if v is None:
        return None
    pct = to_float(str(v).replace("%", "").strip())
    return (pct / 100.0) if pct is not None else None


@track("matomo-page-metrics", "Matomo Page-Metrics (taeglich)", "0 45 6 * * *")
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

        print(f"[{tenant}] Matomo Seitenmetriken Lauf (alle Domains, volle Historie)")
        gesamt = 0

        for channel, cfg in sites.items():
            data = fetch_page_urls(token, cfg["idsite"], cfg["start"], today)
            domain_rows = 0

            # period=day + Datumsbereich -> dict {date: [zeilen]}; leere Tage = []
            for date_str, rows in data.items():
                if not rows:
                    continue
                # Mehrfache Eintraege zur gleichen normalisierten URL/Tag aggregieren
                # (Query-Param-Varianten) - visit-gewichteter Durchschnitt fuer Raten.
                seen = {}
                for r in rows:
                    page = normalize_url(r.get("url"))
                    if not page:
                        continue
                    visits = to_int(r.get("nb_visits")) or 0
                    acc = seen.setdefault(
                        page,
                        {
                            "visits": 0,
                            "uniq": 0,
                            "bounce_w": 0.0,
                            "exit_w": 0.0,
                            "time_w": 0.0,
                        },
                    )
                    acc["visits"] += visits
                    acc["uniq"] += to_int(r.get("nb_uniq_visitors")) or 0
                    bounce = parse_percent(r.get("bounce_rate"))
                    exit_r = parse_percent(r.get("exit_rate"))
                    time_p = to_float(r.get("avg_time_on_page"))
                    if bounce is not None:
                        acc["bounce_w"] += bounce * visits
                    if exit_r is not None:
                        acc["exit_w"] += exit_r * visits
                    if time_p is not None:
                        acc["time_w"] += time_p * visits

                for page, acc in seen.items():
                    visits = acc["visits"]
                    bounce_rate = (acc["bounce_w"] / visits) if visits else None
                    exit_rate = (acc["exit_w"] / visits) if visits else None
                    avg_time_on_page = (acc["time_w"] / visits) if visits else None

                    cur.execute(
                        f"""
                        INSERT INTO {tenant}.matomo_page_metrics
                            (sales_channel, url, date, visits, unique_visitors,
                             bounce_rate, avg_time_on_page, exit_rate)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (sales_channel, url, date) DO UPDATE SET
                            visits           = EXCLUDED.visits,
                            unique_visitors  = EXCLUDED.unique_visitors,
                            bounce_rate      = EXCLUDED.bounce_rate,
                            avg_time_on_page = EXCLUDED.avg_time_on_page,
                            exit_rate        = EXCLUDED.exit_rate
                        """,
                        (
                            channel,
                            page,
                            date_str,
                            visits,
                            acc["uniq"],
                            bounce_rate,
                            avg_time_on_page,
                            exit_rate,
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
