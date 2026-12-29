"""
DataForSEO Backlink-Profil (Issue #208) -- monatlicher Snapshot des Linkprofils je eigener
Domain + getracktem Konkurrenten. Groesste echte Neuland-Luecke im System: bisher null
Sichtbarkeit auf Backlinks.

Endpoint: backlinks/summary/live (global -- KEINE location/language noetig, nur target).
Kadenz: monatlich (eigener Ofelia-Zeitplan, NICHT in die woechentliche DataForSEO-Kette) --
Backlink-Profile aendern sich langsamer als Rankings, spart Kosten bei einer neuen API-Familie.

Kosten gegen echten Testcall verifiziert (example.de, 2026-08-29): $0,024036 pro Call.
Ein Call je EINDEUTIGER Ziel-Domain (nach Domain dedupliziert -- die Konkurrenztabelle fuehrt
dieselbe Domain je sales_channel mehrfach, backlinks/summary ist aber domain-global). Aktuell
4 eigene + 4 eindeutige Konkurrenz-Domains = 8 Calls ~ $0,19/Monat.

Umfang bewusst nur `summary` -- domain_intersection / new & lost timeseries sind Backlog #209.

Kein natives dofollow-Feld in der Response: dofollow-Domains = referring_domains -
referring_domains_nofollow (in der cf-review-UI abgeleitet, nicht gespeichert).
"""

import sys

import psycopg2.extras

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402
import cost_tracking  # noqa: E402

from _domains import domain_from_url as _domain_from_url  # noqa: E402
from _domains import domain_from_urlpattern as _domain_from_urlpattern  # noqa: E402
from cron_status import track  # noqa: E402
from dataforseo_client import DataForSEOError, call  # noqa: E402


def _load_targets(tenant: str) -> list[dict]:
    """Eigene aktive Domains + getrackte Konkurrenten (active, status 'confirmed', keyword_limit > 0
    -- derselbe Satz wie dataforseo_competitors.py, #379). Rueckgabe: [{domain, sales_channel, competitor_id, label}].

    Nach Domain dedupliziert: backlinks/summary/live ist domain-global (kein location/language),
    ein zweiter Call auf dieselbe Domain kostet nur -- die Konkurrenztabelle fuehrt dieselbe
    Domain aber mehrfach (je sales_channel). Eigene Domains werden zuerst geladen und gewinnen
    damit gegen einen Konkurrenten mit gleicher Domain; unter Konkurrenten gewinnt die kleinste id
    (ORDER BY id)."""
    conn = tenant_config.connect()
    targets: list[dict] = []
    seen: set[str] = set()
    with conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            f"SELECT sales_channel, urlpattern FROM {tenant}.dataforseo_own_domains "
            "WHERE active ORDER BY sales_channel"
        )
        for row in cur.fetchall():
            domain = _domain_from_urlpattern(row["urlpattern"])
            if domain and domain not in seen:
                seen.add(domain)
                targets.append(
                    {
                        "domain": domain,
                        "sales_channel": row["sales_channel"],
                        "competitor_id": None,
                        "label": f"eigene Domain ({row['sales_channel']})",
                    }
                )
        cur.execute(
            f"SELECT id, sales_channel, competitor, base_url "
            f"FROM {tenant}.dataforseo_competitor_sources "
            "WHERE active AND status = 'confirmed' AND keyword_limit > 0 ORDER BY id"
        )
        for row in cur.fetchall():
            domain = _domain_from_url(row["base_url"])
            if domain and domain not in seen:
                seen.add(domain)
                targets.append(
                    {
                        "domain": domain,
                        "sales_channel": None,
                        "competitor_id": row["id"],
                        "label": row["competitor"],
                    }
                )
    conn.close()
    return targets


_SUMMARY_COLS = (
    "domain",
    "sales_channel",
    "competitor_id",
    "rank",
    "backlinks",
    "referring_domains",
    "referring_main_domains",
    "referring_domains_nofollow",
    "referring_main_domains_nofollow",
    "referring_pages",
    "referring_pages_nofollow",
    "referring_ips",
    "referring_subnets",
    "backlinks_spam_score",
    "broken_backlinks",
    "broken_pages",
    "first_seen",
    "referring_links_types",
    "referring_links_attributes",
)


def _jsonb(value):
    return psycopg2.extras.Json(value) if value is not None else None


def _summary_row(target: dict, res: dict) -> tuple:
    return (
        target["domain"],
        target["sales_channel"],
        target["competitor_id"],
        res.get("rank"),
        res.get("backlinks"),
        res.get("referring_domains"),
        res.get("referring_main_domains"),
        res.get("referring_domains_nofollow"),
        res.get("referring_main_domains_nofollow"),
        res.get("referring_pages"),
        res.get("referring_pages_nofollow"),
        res.get("referring_ips"),
        res.get("referring_subnets"),
        res.get("backlinks_spam_score"),
        res.get("broken_backlinks"),
        res.get("broken_pages"),
        res.get("first_seen"),
        _jsonb(res.get("referring_links_types")),
        _jsonb(res.get("referring_links_attributes")),
    )


def run_tenant(tenant: str, login: str, password: str) -> None:
    targets = _load_targets(tenant)
    if not targets:
        print(f"[{tenant}] keine Ziel-Domains (dataforseo_own_domains / _competitor_sources).")
        return

    conn = tenant_config.connect()
    conn.autocommit = False
    all_domains = [t["domain"] for t in targets]
    with conn, conn.cursor() as cur:
        # verwaiste Zeilen entfernen (z.B. deaktivierte eigene Domain) -- Konkurrenten raeumt
        # die FK ON DELETE CASCADE, eigene Domains nicht.
        cur.execute(
            f"DELETE FROM {tenant}.dataforseo_backlinks_summary WHERE domain <> ALL(%s)",
            (all_domains,),
        )
        conn.commit()

        for target in targets:
            tasks = [{"target": target["domain"], "internal_list_limit": 10}]
            try:
                resp = call(
                    "backlinks/summary/live",
                    tasks,
                    login,
                    password,
                    tenant=tenant,
                    cost_callback=lambda cost: cost_tracking.record_dataforseo_cost(
                        conn, tenant, "backlinks_summary", cost
                    ),
                )
            except DataForSEOError as exc:
                print(f"  -> {target['label']} ({target['domain']}): DataForSEO-Fehler ({exc}), " f"uebersprungen")
                continue

            task = (resp.get("tasks") or [{}])[0]
            results = task.get("result") or []
            if not results:
                print(
                    f"  -> {target['label']} ({target['domain']}): kein Ergebnis "
                    f"({task.get('status_message')}), uebersprungen"
                )
                continue
            res = results[0]

            cur.execute(
                f"DELETE FROM {tenant}.dataforseo_backlinks_summary WHERE domain = %s",
                (target["domain"],),
            )
            psycopg2.extras.execute_values(
                cur,
                f"INSERT INTO {tenant}.dataforseo_backlinks_summary " f"({', '.join(_SUMMARY_COLS)}) VALUES %s",
                [_summary_row(target, res)],
                page_size=1,
            )
            cur.execute(
                f"""
                INSERT INTO {tenant}.dataforseo_backlinks_index
                    (domain, date, sales_channel, competitor_id, rank, backlinks,
                     referring_domains, referring_main_domains, referring_domains_nofollow,
                     backlinks_spam_score)
                VALUES (%s, CURRENT_DATE, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (domain, date) DO UPDATE SET
                    sales_channel              = EXCLUDED.sales_channel,
                    competitor_id              = EXCLUDED.competitor_id,
                    rank                       = EXCLUDED.rank,
                    backlinks                  = EXCLUDED.backlinks,
                    referring_domains          = EXCLUDED.referring_domains,
                    referring_main_domains     = EXCLUDED.referring_main_domains,
                    referring_domains_nofollow = EXCLUDED.referring_domains_nofollow,
                    backlinks_spam_score       = EXCLUDED.backlinks_spam_score
                """,
                (
                    target["domain"],
                    target["sales_channel"],
                    target["competitor_id"],
                    res.get("rank"),
                    res.get("backlinks"),
                    res.get("referring_domains"),
                    res.get("referring_main_domains"),
                    res.get("referring_domains_nofollow"),
                    res.get("backlinks_spam_score"),
                ),
            )
            conn.commit()
            print(
                f"[{tenant}] {target['label']} ({target['domain']}): rank {res.get('rank')}, "
                f"{res.get('backlinks')} Backlinks, {res.get('referring_domains')} ref. Domains "
                f"(Kosten {resp.get('cost')} USD)"
            )
    conn.close()


@track("dataforseo-backlinks", "DataForSEO Backlink-Profil (monatlich)", "0 0 4 1 * *")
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
