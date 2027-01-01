import datetime
import sys
import time

import requests

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402

from cron_status import track  # noqa: E402

# Issue #241: vereinzelte TLS/SNI-Fehler (TLSV1_UNRECOGNIZED_NAME) gegen die Matomo-Domain.
# die Matomo-Domain wurden live nicht reproduzierbar reproduziert (DNS, IPv4-Konnektivitaet,
# roher TLS-Handshake UND exakt dieser requests.post()-Call liefen im selben Container sauber
# durch) -- alles deutet auf ein transientes Netzwerk-/TLS-Flackern hin, kein dauerhafter
# Code-/Config-Fehler. Retry mit Backoff als Haertung gegen genau solche kurzen Aussetzer.
_MAX_ATTEMPTS = 3
_RETRY_BACKOFF_SECONDS = (5, 15)


def fetch_visits(api_url, token, idsite, start, end):
    """Holt die taegliche VisitsSummary-Serie fuer eine Site in einem Call."""
    params = {
        "module": "API",
        "method": "VisitsSummary.get",
        "idSite": idsite,
        "period": "day",
        "date": f"{start},{end}",
        "format": "JSON",
        "token_auth": token,
        "filter_limit": -1,  # all rows, Matomo cuts off at 100 by default
    }
    last_exc = None
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        try:
            resp = requests.post(api_url, data=params, timeout=180)
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, dict) and data.get("result") == "error":
                raise RuntimeError(f"Matomo-Fehler (idSite {idsite}): {data.get('message')}")
            return data
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout, requests.exceptions.SSLError) as exc:
            last_exc = exc
            if attempt < _MAX_ATTEMPTS:
                wait = _RETRY_BACKOFF_SECONDS[attempt - 1]
                print(
                    f"  Warnung: Matomo-Call fehlgeschlagen (Versuch {attempt}/{_MAX_ATTEMPTS}, idSite {idsite}): "
                    f"{exc} -- retry in {wait}s"
                )
                time.sleep(wait)
            else:
                raise
    raise last_exc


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


@track("matomo-visits", "Matomo Besuche (taeglich)", "0 30 6 * * *")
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

        print(f"[{tenant}] Matomo VisitsSummary Lauf (alle Domains, volle Historie)")
        gesamt = 0

        for channel, cfg in sites.items():
            data = fetch_visits(api_url, token, cfg["idsite"], cfg["start"], today)
            domain_rows = 0

            # period=day + Datumsbereich -> dict {date: metrics}; leere Tage = [] / {}
            for date_str, metrics in data.items():
                if not metrics:
                    continue
                nb_visits = to_int(metrics.get("nb_visits"))
                if not nb_visits:
                    # Tage ganz ohne Besuche nicht speichern
                    continue

                bounce_count = to_int(metrics.get("bounce_count"))
                bounce_rate = bounce_count / nb_visits if (bounce_count is not None and nb_visits) else None

                cur.execute(
                    f"""
                    INSERT INTO {tenant}.matomo_visits
                        (sales_channel, idsite, date, nb_visits, nb_uniq_visitors,
                         nb_actions, bounce_count, bounce_rate, avg_time_on_site,
                         actions_per_visit, sum_visit_length)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (sales_channel, date) DO UPDATE SET
                        idsite            = EXCLUDED.idsite,
                        nb_visits         = EXCLUDED.nb_visits,
                        nb_uniq_visitors  = EXCLUDED.nb_uniq_visitors,
                        nb_actions        = EXCLUDED.nb_actions,
                        bounce_count      = EXCLUDED.bounce_count,
                        bounce_rate       = EXCLUDED.bounce_rate,
                        avg_time_on_site  = EXCLUDED.avg_time_on_site,
                        actions_per_visit = EXCLUDED.actions_per_visit,
                        sum_visit_length  = EXCLUDED.sum_visit_length
                    """,
                    (
                        channel,
                        cfg["idsite"],
                        date_str,
                        nb_visits,
                        to_int(metrics.get("nb_uniq_visitors")),
                        to_int(metrics.get("nb_actions")),
                        bounce_count,
                        bounce_rate,
                        to_int(metrics.get("avg_time_on_site")),
                        to_float(metrics.get("nb_actions_per_visit")),
                        to_int(metrics.get("sum_visit_length")),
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
