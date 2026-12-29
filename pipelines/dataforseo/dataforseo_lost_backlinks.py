"""
DataForSEO verlorene Backlinks (Issue #209) -- monatlicher Blick auf weggefallene Links je
eigener Domain. Folge zu #208 (aktuelles Linkprofil): #208 zeigt den Ist-Zustand, dieses Skript
zeigt Bewegung nach unten.

Zwei Endpunkte je eigener Domain (globale Backlinks-API, KEINE location/language):
  1. backlinks/timeseries_new_lost_summary/live  -> Monatsverlauf neu/verloren
     (KEIN date_from moeglich -- liefert immer die volle Historie), -> dataforseo_backlinks_lost_index
  2. backlinks/backlinks/live  status_type=lost  mode=one_per_domain
     -> die einzelnen verlorenen Links (eine Zeile je verweisender Domain), -> dataforseo_backlinks_lost

Kosten gegen echten Testcall verifiziert (example.de, 2026-08-29): ~$0,05/eigene Domain/Monat
(timeseries ~$0,026 bei voller Historie + backlinks-lost $0,024 + $0,000036/Zeile).

Konkurrenten werden NICHT abgefragt -- verlorene Links interessieren nur fuer die eigenen Domains.
Kein Opportunity-Typ: ein eigener Linkaufbau-Aufgaben-Typ folgt mit Issue #225.
"""

import sys

import psycopg2.extras

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402
import cost_tracking  # noqa: E402

from _domains import domain_from_urlpattern  # noqa: E402
from cron_status import track  # noqa: E402
from dataforseo_client import DataForSEOError, call  # noqa: E402

_LOST_COLS = (
    "domain",
    "sales_channel",
    "domain_from",
    "url_from",
    "url_to",
    "anchor",
    "dofollow",
    "domain_from_rank",
    "backlink_spam_score",
    "first_seen",
    "last_seen",
)


def _own_domains(tenant: str) -> list[dict]:
    """Eigene aktive Domains: [{domain, sales_channel}]."""
    conn = tenant_config.connect()
    out: list[dict] = []
    with conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            f"SELECT sales_channel, urlpattern FROM {tenant}.dataforseo_own_domains "
            "WHERE active ORDER BY sales_channel"
        )
        for row in cur.fetchall():
            domain = domain_from_urlpattern(row["urlpattern"])
            if domain:
                out.append({"domain": domain, "sales_channel": row["sales_channel"]})
    conn.close()
    return out


def _lost_row(target: dict, item: dict) -> tuple:
    return (
        target["domain"],
        target["sales_channel"],
        item.get("domain_from"),
        item.get("url_from"),
        item.get("url_to"),
        item.get("anchor"),
        item.get("dofollow"),
        item.get("domain_from_rank"),
        item.get("backlink_spam_score"),
        item.get("first_seen"),
        item.get("last_seen"),
    )


def _fetch_timeseries(cur, tenant: str, conn, target: dict, login: str, password: str) -> int:
    resp = call(
        "backlinks/timeseries_new_lost_summary/live",
        [{"target": target["domain"], "group_range": "month"}],
        login,
        password,
        tenant=tenant,
        cost_callback=lambda c: cost_tracking.record_dataforseo_cost(conn, tenant, "backlinks_timeseries", c),
    )
    res = ((resp.get("tasks") or [{}])[0].get("result") or [{}])[0]
    items = res.get("items") or []
    rows = [
        (
            target["domain"],
            (it.get("date") or "")[:10],
            target["sales_channel"],
            it.get("new_referring_domains"),
            it.get("lost_referring_domains"),
            it.get("new_backlinks"),
            it.get("lost_backlinks"),
        )
        for it in items
        if it.get("date")
    ]
    if rows:
        psycopg2.extras.execute_values(
            cur,
            f"""
            INSERT INTO {tenant}.dataforseo_backlinks_lost_index
                (domain, date, sales_channel, new_referring_domains, lost_referring_domains,
                 new_backlinks, lost_backlinks)
            VALUES %s
            ON CONFLICT (domain, date) DO UPDATE SET
                sales_channel          = EXCLUDED.sales_channel,
                new_referring_domains  = EXCLUDED.new_referring_domains,
                lost_referring_domains = EXCLUDED.lost_referring_domains,
                new_backlinks          = EXCLUDED.new_backlinks,
                lost_backlinks         = EXCLUDED.lost_backlinks
            """,
            rows,
        )
    return len(rows)


def _fetch_lost_links(cur, tenant: str, conn, target: dict, login: str, password: str) -> int:
    resp = call(
        "backlinks/backlinks/live",
        [
            {
                "target": target["domain"],
                "mode": "one_per_domain",
                "backlinks_status_type": "lost",
                "limit": 100,
                "order_by": ["domain_from_rank,desc"],
            }
        ],
        login,
        password,
        tenant=tenant,
        cost_callback=lambda c: cost_tracking.record_dataforseo_cost(conn, tenant, "backlinks_lost", c),
    )
    res = ((resp.get("tasks") or [{}])[0].get("result") or [{}])[0]
    items = res.get("items") or []
    # eine Zeile je verweisender Domain -- letzte gewinnt bei (unerwarteten) Dubletten
    by_domain = {it.get("domain_from"): it for it in items if it.get("domain_from")}
    rows = [_lost_row(target, it) for it in by_domain.values()]
    cur.execute(f"DELETE FROM {tenant}.dataforseo_backlinks_lost WHERE domain = %s", (target["domain"],))
    if rows:
        psycopg2.extras.execute_values(
            cur,
            f"INSERT INTO {tenant}.dataforseo_backlinks_lost ({', '.join(_LOST_COLS)}) VALUES %s",
            rows,
        )
    return len(rows)


def run_tenant(tenant: str, login: str, password: str) -> None:
    targets = _own_domains(tenant)
    if not targets:
        print(f"[{tenant}] keine eigenen aktiven Domains (dataforseo_own_domains).")
        return

    conn = tenant_config.connect()
    conn.autocommit = False
    with conn, conn.cursor() as cur:
        for target in targets:
            label = f"{target['domain']} ({target['sales_channel']})"
            try:
                months = _fetch_timeseries(cur, tenant, conn, target, login, password)
                lost = _fetch_lost_links(cur, tenant, conn, target, login, password)
            except DataForSEOError as exc:
                print(f"  -> {label}: DataForSEO-Fehler ({exc}), uebersprungen")
                continue
            conn.commit()
            print(f"[{tenant}] {label}: {months} Monatszeilen, {lost} verlorene Links")
    conn.close()


@track("dataforseo-lost-backlinks", "DataForSEO verlorene Backlinks (monatlich)", "0 0 5 1 * *")
def main() -> None:
    for tenant in tenant_config.active_tenants():
        creds = tenant_config.get_credential(tenant, "dataforseo")
        if not creds:
            print(f"[{tenant}] keine dataforseo-Credentials in shared.tenant_credentials, " f"uebersprungen.")
            continue
        tenant_config.safe_slug(tenant)
        run_tenant(tenant, creds["login"], creds["password"])


if __name__ == "__main__":
    main()
