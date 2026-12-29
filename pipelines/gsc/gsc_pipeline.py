import datetime as dt
import sys

import dlt
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402

SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]


def _rnk_sql(tenant: str) -> str:
    # safe_slug an der Interpolationsstelle (Issue #276 Punkt 10): Schema-/Tabellennamen
    # koennen nicht per Platzhalter parametrisiert werden, der Slug landet also roh im SQL.
    # Er kommt zwar validiert aus shared.tenants, die Pruefung hier ist Verteidigung in
    # der Tiefe -- so machen es alle uebrigen Pipelines bereits.
    tenant = tenant_config.safe_slug(tenant)
    return f"""
    UPDATE {tenant}.gsc_page_queries q
    SET rnk = sub.r
    FROM (
        SELECT sales_channel, url, date, query,
               ROW_NUMBER() OVER (
                   PARTITION BY sales_channel, url, date
                   ORDER BY impressions DESC
               ) AS r
        FROM {tenant}.gsc_page_queries
    ) sub
    WHERE q.sales_channel = sub.sales_channel
      AND q.url           = sub.url
      AND q.date          = sub.date
      AND q.query         = sub.query;
    """


def _service(client_id: str, client_secret: str, refresh_token: str):
    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        client_id=client_id,
        client_secret=client_secret,
        token_uri="https://oauth2.googleapis.com/token",
        scopes=SCOPES,
    )
    return build("searchconsole", "v1", credentials=creds)


# Without a fixed type dlt infers it from the first value. A whole number then makes the column
# bigint, and later fractions end up in a separate __v_double column.
_METRIC_COLUMNS = {
    "ctr": {"data_type": "double", "nullable": True},
    "avg_position": {"data_type": "double", "nullable": True},
}


@dlt.resource(
    name="gsc_page_metrics",
    write_disposition="merge",
    primary_key=("sales_channel", "url", "date"),
    columns={"date": {"data_type": "date"}, **_METRIC_COLUMNS},
)
def _page_metrics(
    start_date: str,
    end_date: str,
    properties: dict,
    client_id: str,
    client_secret: str,
    refresh_token: str,
):
    service = _service(client_id, client_secret, refresh_token)
    for channel, site in properties.items():
        start_row = 0
        while True:
            resp = (
                service.searchanalytics()
                .query(
                    siteUrl=site,
                    body={
                        "startDate": start_date,
                        "endDate": end_date,
                        "dimensions": ["date", "page"],
                        "rowLimit": 25000,
                        "startRow": start_row,
                    },
                )
                .execute()
            )
            rows = resp.get("rows", [])
            for r in rows:
                d, page = r["keys"]
                yield {
                    "sales_channel": channel,
                    "url": page,
                    "date": d,
                    "impressions": int(r["impressions"]),
                    "clicks": int(r["clicks"]),
                    "ctr": r.get("ctr"),
                    "avg_position": r.get("position"),
                }
            if len(rows) < 25000:
                break
            start_row += 25000


@dlt.resource(
    name="gsc_page_queries",
    write_disposition="merge",
    primary_key=("sales_channel", "url", "date", "query"),
    columns={
        "date": {"data_type": "date"},
        "rnk": {"data_type": "bigint", "nullable": True},
        **_METRIC_COLUMNS,
    },
)
def _page_queries(
    start_date: str,
    end_date: str,
    properties: dict,
    client_id: str,
    client_secret: str,
    refresh_token: str,
):
    service = _service(client_id, client_secret, refresh_token)
    for channel, site in properties.items():
        start_row = 0
        while True:
            resp = (
                service.searchanalytics()
                .query(
                    siteUrl=site,
                    body={
                        "startDate": start_date,
                        "endDate": end_date,
                        "dimensions": ["date", "page", "query"],
                        "rowLimit": 25000,
                        "startRow": start_row,
                    },
                )
                .execute()
            )
            rows = resp.get("rows", [])
            for r in rows:
                d, page, query = r["keys"]
                yield {
                    "sales_channel": channel,
                    "url": page,
                    "date": d,
                    "query": query,
                    "impressions": int(r["impressions"]),
                    "clicks": int(r["clicks"]),
                    "ctr": r.get("ctr"),
                    "avg_position": r.get("position"),
                }
            if len(rows) < 25000:
                break
            start_row += 25000


def run(start_date: str, end_date: str) -> None:
    for tenant in tenant_config.active_tenants():
        creds = tenant_config.get_credential(tenant, "gsc")
        if not creds:
            print(f"[{tenant}] keine GSC-Zugangsdaten hinterlegt, ueberspringe.")
            continue
        tenant_config.safe_slug(tenant)

        print(f"[{tenant}] GSC-Import {start_date} .. {end_date}")
        pipeline = dlt.pipeline(
            pipeline_name=f"gsc_{tenant}",
            destination="postgres",
            dataset_name=tenant,
        )
        info = pipeline.run(
            [
                _page_metrics(
                    start_date,
                    end_date,
                    creds["properties"],
                    creds["client_id"],
                    creds["client_secret"],
                    creds["refresh_token"],
                ),
                _page_queries(
                    start_date,
                    end_date,
                    creds["properties"],
                    creds["client_id"],
                    creds["client_secret"],
                    creds["refresh_token"],
                ),
            ]
        )
        print(info)

        with pipeline.sql_client() as client:
            client.execute_sql(_rnk_sql(tenant))


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "--backfill":
        # Volle GSC-Historie fuer neu initialisierte Mandanten (Search Console
        # liefert maximal ca. 16 Monate zurueck).
        end = (dt.date.today() - dt.timedelta(days=3)).isoformat()
        start = (dt.date.today() - dt.timedelta(days=480)).isoformat()
        print(f"Backfill {start} .. {end}")
        run(start, end)
    elif len(sys.argv) == 3:
        start, end = sys.argv[1], sys.argv[2]
        print(f"Manueller Lauf {start} .. {end}")
        run(start, end)
    else:
        end = (dt.date.today() - dt.timedelta(days=3)).isoformat()
        start = (dt.date.today() - dt.timedelta(days=6)).isoformat()
        print(f"Inkrementeller Lauf {start} .. {end}")
        run(start, end)
