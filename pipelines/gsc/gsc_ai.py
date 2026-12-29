# This file is part of Kaiguru.
#
# (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
#
# Proprietary, all rights reserved (see LICENSE).
"""
GSC-Daten zu KI-Funktionen (scope = "generativeAi") je Seite (Issue #215).

Quelle ist dieselbe Search-Analytics-Abfrage wie bei gsc_pipeline.py, nur mit
scope = "generativeAi". Die Antwort kennt nur clicks, impressions und ctr (keine Position) und
die Dimensionen date, page, country und device. Die Dimension "query" lehnt die API mit HTTP 400
ab (docs/, Abschnitt GSC).

Bewusst nicht dlt: Die Tabelle kommt aus Migration z20 und muss deshalb auch in der Klonvorlage
fuer neue Mandanten stehen. dlt wuerde eine fremde Tabelle erweitern (Typableitung bei ctr,
Eigentuemer, Staging, siehe docs/). Der Import ist ein idempotenter
ON CONFLICT-Upsert, Vorbild pipelines/bing/bing_webmaster.py. Die OAuth-Anmeldung kommt
unveraendert aus gsc_pipeline.py.

Aufruf von Hand (im Container v2-gsc-pipeline):
    python gsc_ai.py --backfill          # ab FIRST_DATE bis heute-3
    python gsc_ai.py 2026-12-01 2026-12-10
"""

import datetime as dt
import sys

import psycopg2
import psycopg2.extras
from google.auth.exceptions import GoogleAuthError
from googleapiclient.errors import HttpError

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402

from gsc_pipeline import _service  # noqa: E402

AI_SCOPE = "generativeAi"
DIMENSIONS = ["date", "page", "country", "device"]
PAGE_SIZE = 25000

# The API has no data before this day (checked on 2026-12-15 back to 2025-09-01: 0 rows for all
# four properties). A too early date would not be an error, only an empty request.
FIRST_DATE = dt.date(2026, 5, 18)

Row = tuple[str, dt.date, str, str, str, int, int, float | None]


def default_window(today: dt.date) -> tuple[str, str]:
    """Fenster des taeglichen Laufs, wie beim Web-Import (heute-5 .. heute-2): spaete
    Korrekturen der letzten Tage ueberschreiben die alten Werte."""
    return (today - dt.timedelta(days=5)).isoformat(), (today - dt.timedelta(days=2)).isoformat()


def backfill_window(today: dt.date) -> tuple[str, str]:
    """Alle Tage, fuer die es KI-Daten gibt: ab FIRST_DATE bis heute-3."""
    return FIRST_DATE.isoformat(), (today - dt.timedelta(days=3)).isoformat()


def parse_rows(channel: str, api_rows: list[dict]) -> list[Row]:
    """Wandelt API-Zeilen in Tabellenzeilen um. Die Reihenfolge der Schluessel entspricht
    DIMENSIONS. Doppelte Schluessel behalten den letzten Wert, sonst scheitert das Upsert mit
    "ON CONFLICT DO UPDATE command cannot affect row a second time"."""
    rows: dict[tuple, Row] = {}
    for item in api_rows:
        day, page, country, device = item["keys"]
        key = (channel, dt.date.fromisoformat(day), page, country, device)
        rows[key] = (*key, int(item["impressions"]), int(item["clicks"]), item.get("ctr"))
    return list(rows.values())


def fetch_rows(service, site: str, start_date: str, end_date: str) -> list[dict]:
    """Holt alle Zeilen einer Property fuer das Fenster, seitenweise zu je PAGE_SIZE Zeilen.
    Eine Property ohne KI-Daten (heute ch) liefert 0 Zeilen und ist kein Fehler."""
    rows: list[dict] = []
    start_row = 0
    while True:
        resp = (
            service.searchanalytics()
            .query(
                siteUrl=site,
                body={
                    "startDate": start_date,
                    "endDate": end_date,
                    "dimensions": DIMENSIONS,
                    "scope": AI_SCOPE,
                    "rowLimit": PAGE_SIZE,
                    "startRow": start_row,
                },
            )
            .execute()
        )
        page = resp.get("rows", [])
        rows.extend(page)
        if len(page) < PAGE_SIZE:
            return rows
        start_row += PAGE_SIZE


def upsert(cur, schema: str, rows: list[Row]) -> None:
    # safe_slug at the interpolation point: schema names cannot be bound as parameters.
    schema = tenant_config.safe_slug(schema)
    psycopg2.extras.execute_values(
        cur,
        f"""INSERT INTO {schema}.gsc_ai_page_metrics
                (sales_channel, date, url, country, device, impressions, clicks, ctr)
            VALUES %s
            ON CONFLICT (sales_channel, date, url, country, device) DO UPDATE
            SET impressions = EXCLUDED.impressions, clicks = EXCLUDED.clicks, ctr = EXCLUDED.ctr""",
        rows,
        page_size=1000,
    )


def import_property(conn, tenant: str, channel: str, service, site: str, start_date: str, end_date: str) -> int:
    """Holt zuerst alle Seiten der API und schreibt dann in einer Transaktion: faellt die API
    mittendrin aus, bleibt der alte Stand der Property unveraendert."""
    rows = parse_rows(channel, fetch_rows(service, site, start_date, end_date))
    if rows:
        with conn.cursor() as cur:
            upsert(cur, tenant, rows)
    conn.commit()
    return len(rows)


def run(start_date: str, end_date: str) -> None:
    """Importiert das Fenster fuer alle aktiven Mandanten. Ein Fehler bei einer Property wird
    gemeldet, die uebrigen laufen weiter. Am Ende steht der Lauf auf Fehler, nie still."""
    failures: list[str] = []
    for tenant in tenant_config.active_tenants():
        creds = tenant_config.get_credential(tenant, "gsc")
        if not creds:
            print(f"[{tenant}] keine GSC-Zugangsdaten hinterlegt, ueberspringe.")
            continue
        tenant_config.safe_slug(tenant)

        print(f"[{tenant}] GSC-KI-Import {start_date} .. {end_date}")
        service = _service(creds["client_id"], creds["client_secret"], creds["refresh_token"])
        with tenant_config.connect() as conn:
            for channel, site in creds["properties"].items():
                try:
                    count = import_property(conn, tenant, channel, service, site, start_date, end_date)
                except (HttpError, GoogleAuthError, psycopg2.Error) as exc:
                    conn.rollback()
                    failures.append(f"{tenant}/{channel}")
                    print(f"[{tenant}/{channel}] {site}: FEHLER {type(exc).__name__}: {str(exc)[:300]}")
                    continue
                print(f"[{tenant}/{channel}] {site}: {count} Zeilen")
    if failures:
        raise RuntimeError("GSC-KI-Import fehlgeschlagen fuer " + ", ".join(failures))


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "--backfill":
        window = backfill_window(dt.date.today())
        print(f"Backfill {window[0]} .. {window[1]}")
        run(*window)
    elif len(sys.argv) == 3:
        print(f"Manueller Lauf {sys.argv[1]} .. {sys.argv[2]}")
        run(sys.argv[1], sys.argv[2])
    else:
        print(__doc__)
        sys.exit(2)
