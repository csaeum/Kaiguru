"""
Einmaliger, manueller Backfill von DataForSEOs historischer etv-Kennzahl (#154-Folge) --
NICHT per Ofelia-Cron eingeplant, analog dataforseo_smoke_test.py per `docker exec` zu starten.

Nutzt dataforseo_labs/google/historical_rank_overview/live mit explizitem date_from=MIN_DATE_FROM
(fruehester von DataForSEO dokumentierter Wert). OHNE date_from liefert die API laut Doku NUR die
letzten 6 Monate (date_from faellt sonst implizit auf "heute minus 6 Monate" zurueck) -- live so
im ersten Backfill-Lauf entdeckt (siehe STATUS.md). Jedes Item liefert die Historie als getrennte
year/month-Integer-Felder (KEINE Wochen-Granularitaet, kein date-String) -- siehe
docs/datamodel.md -> own_visibility_index fuer die Begruendung.

Schreibt ausschliesslich dataforseo_etv + formula_version=2 (nur bei Neuanlage), fasst
keyword_count/total_search_volume/visibility_score (Domaene von own_visibility_index.py) nie an.
"""

import datetime
import sys

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402
import cost_tracking  # noqa: E402

from dataforseo_client import DataForSEOError, call  # noqa: E402
from dataforseo_keywords import _SENGINE_LOCATIONS, _target_domain, load_domains  # noqa: E402

FORMULA_VERSION = 2

# Fruehester von DataForSEO dokumentierter Wert fuer historical_rank_overview -- ohne
# date_from faellt die API sonst stillschweigend auf die letzten 6 Monate zurueck.
MIN_DATE_FROM = "2020-10-01"


def backfill_etv(tenant: str, login: str, password: str, domains: list[dict]) -> None:
    conn = tenant_config.connect()
    with conn, conn.cursor() as cur:
        for domain in domains:
            channel = domain["sales_channel"]
            target = _target_domain(domain["urlpattern"])
            location, language = _SENGINE_LOCATIONS.get(domain["sengine"], (None, None))
            if not target or not location:
                print(f"  -> {channel}: urlpattern/sengine nicht auswertbar, uebersprungen")
                continue

            tasks = [
                {
                    "target": target,
                    "location_name": location,
                    "language_name": language,
                    "date_from": MIN_DATE_FROM,
                }
            ]
            try:
                resp = call(
                    "dataforseo_labs/google/historical_rank_overview/live",
                    tasks,
                    login,
                    password,
                    tenant=tenant,
                    cost_callback=lambda cost: cost_tracking.record_dataforseo_cost(conn, tenant, "etv_backfill", cost),
                )
            except DataForSEOError as exc:
                print(f"  -> {channel}: DataForSEO-Fehler ({exc}), uebersprungen")
                continue

            results = (resp.get("tasks") or [{}])[0].get("result") or []
            items = results[0].get("items") if results else []
            if not items:
                print(f"  -> {channel}: keine historische Daten")
                continue

            written = 0
            for item in items:
                year = item.get("year")
                month = item.get("month")
                etv = ((item.get("metrics") or {}).get("organic") or {}).get("etv")
                if not year or not month or etv is None:
                    continue

                date = datetime.date(year, month, 1)
                cur.execute(
                    f"""
                    INSERT INTO {tenant}.own_visibility_index
                        (sales_channel, date, dataforseo_etv, formula_version)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (sales_channel, date) DO UPDATE SET
                        dataforseo_etv = EXCLUDED.dataforseo_etv
                """,
                    (channel, date, etv, FORMULA_VERSION),
                )
                written += 1

            print(f"  -> {channel}: {written} historische Monate geschrieben " f"(Kosten {resp.get('cost')} USD)")
    conn.close()


def main() -> None:
    for tenant in tenant_config.active_tenants():
        creds = tenant_config.get_credential(tenant, "dataforseo")
        if not creds:
            print(f"[{tenant}] keine DataForSEO-Zugangsdaten hinterlegt, ueberspringe.")
            continue
        tenant_config.safe_slug(tenant)

        domains = load_domains(tenant)
        if not domains:
            print(f"[{tenant}] keine aktiven Domains in dataforseo_own_domains.")
            continue

        print(f"[{tenant}] Backfill DataForSEO-ETV-Historie...")
        backfill_etv(tenant, creds["login"], creds["password"], domains)


if __name__ == "__main__":
    main()
