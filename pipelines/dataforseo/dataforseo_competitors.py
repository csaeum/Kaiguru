"""
DataForSEO Konkurrenten-Keywords (Issue #155) -- Nachfolger von pipelines/xovi/xovi_competitors.py
(in #158 ersatzlos entfernt, siehe git show e3df931^:pipelines/xovi/xovi_competitors.py).

Gleicher Endpoint wie dataforseo_keywords.py (dataforseo_labs/google/ranked_keywords/live), aber
pro kuratiertem/automatisch erkanntem Konkurrenten aus dataforseo_competitor_sources statt der
eigenen Domains. Kein dlt hier (wie beim alten XOVI-Pendant) -- komplettes Ersetzen je Konkurrent
(DELETE+INSERT) passt nicht zum Merge/History-Modell von dlt, entspricht aber der Akzeptanz-
kriterien-Vorgabe "kein History-Tracking gewuenscht, wie bisher".

Issue #197: zusaetzlich ein Sichtbarkeitsindex je Konkurrent (dataforseo_competitor_visibility_index,
Spiegelbild von own_visibility_index). "_current"-Score wird kostenlos aus den Items DIESES Calls
berechnet (order_by=rank_group,asc). "_potential" (order_by=search_volume,desc) und dataforseo_etv
(domain_rank_overview/live) brauchen je einen zusaetzlichen Call pro Konkurrent und Woche.
new_keyword_count = Anzahl der gegenueber dem letzten Lauf neu hinzugekommenen Keywords (Diff vor
dem DELETE).
"""

import sys
import urllib.parse

import psycopg2.extras

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402
import cost_tracking  # noqa: E402
from visibility_formula import FORMULA_VERSION, compute_score  # noqa: E402

from cron_status import track  # noqa: E402
from dataforseo_client import DataForSEOError, call  # noqa: E402

# dataforseo_competitor_sources hat (anders als dataforseo_own_domains) keine eigene
# sengine-Spalte -- Konkurrenten werden direkt ueber sales_channel geographisch zugeordnet,
# analog dem alten xovi_competitors.py::SENGINE-Dict.
_SALES_CHANNEL_LOCATIONS = {
    "de": ("Germany", "German"),
    "at": ("Austria", "German"),
    "ch": ("Switzerland", "German"),
    "international": ("United States", "English"),
    "fr": ("France", "French"),
}


def _target_domain(base_url: str) -> str | None:
    """'https://www.mitbewerber-a.example' -> 'mitbewerber-a.example'. Anders als
    dataforseo_keywords.py::_target_domain() (parst eine Wildcard-urlpattern) bekommen wir hier
    eine echte URL aus dataforseo_competitor_sources.base_url."""
    host = (urllib.parse.urlparse(base_url).netloc or base_url).lower()
    return host[4:] if host.startswith("www.") else host or None


def load_competitors(tenant: str) -> list[dict]:
    conn = tenant_config.connect()
    with conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(f"""
            SELECT id, sales_channel, competitor, base_url, keyword_limit
            FROM {tenant}.dataforseo_competitor_sources
            WHERE active AND status = 'confirmed' AND keyword_limit > 0
            ORDER BY id
            """)
        rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


def run_tenant(tenant: str, login: str, password: str) -> None:
    competitors = load_competitors(tenant)
    if not competitors:
        print(f"[{tenant}] keine aktiven Konkurrenten mit keyword_limit > 0.")
        return

    conn = tenant_config.connect()
    conn.autocommit = False
    with conn, conn.cursor() as cur:
        for comp in competitors:
            target = _target_domain(comp["base_url"])
            location, language = _SALES_CHANNEL_LOCATIONS.get(comp["sales_channel"], (None, None))
            if not target or not location:
                print(f"  -> {comp['competitor']}: base_url/sales_channel nicht auswertbar, " f"uebersprungen")
                continue

            tasks = [
                {
                    "target": target,
                    "location_name": location,
                    "language_name": language,
                    "limit": comp["keyword_limit"],
                    # Explizit der von DataForSEO dokumentierte Default (aktuelle Bestplatzierung
                    # zuerst) -- siehe dataforseo_keywords.py. Speist dataforseo_competitor_keywords
                    # UND den "_current"-Score in dataforseo_competitor_visibility_index (Issue #197).
                    "order_by": ["ranked_serp_element.serp_item.rank_group,asc"],
                }
            ]
            try:
                resp = call(
                    "dataforseo_labs/google/ranked_keywords/live",
                    tasks,
                    login,
                    password,
                    tenant=tenant,
                    cost_callback=lambda cost: cost_tracking.record_dataforseo_cost(
                        conn, tenant, "competitor_keywords", cost
                    ),
                )
            except DataForSEOError as exc:
                print(f"  -> {comp['competitor']}: DataForSEO-Fehler ({exc}), uebersprungen")
                continue

            results = (resp.get("tasks") or [{}])[0].get("result") or []
            items = results[0].get("items") if results else []

            cur.execute(
                f"SELECT keyword FROM {tenant}.dataforseo_competitor_keywords " "WHERE competitor_id = %s",
                (comp["id"],),
            )
            old_keywords = {row[0] for row in cur.fetchall()}

            cur.execute(
                f"DELETE FROM {tenant}.dataforseo_competitor_keywords WHERE competitor_id = %s",
                (comp["id"],),
            )

            vals, seen = [], set()
            for item in items:
                kw_data = item.get("keyword_data") or {}
                kw = kw_data.get("keyword")
                if not kw or kw in seen:
                    continue
                seen.add(kw)
                serp_item = (item.get("ranked_serp_element") or {}).get("serp_item") or {}
                kw_info = kw_data.get("keyword_info") or {}
                vals.append(
                    (
                        comp["id"],
                        kw,
                        serp_item.get("url"),
                        serp_item.get("rank_absolute"),
                        kw_info.get("cpc"),
                        kw_info.get("search_volume"),
                        kw_info.get("competition"),
                    )
                )

            if vals:
                psycopg2.extras.execute_values(
                    cur,
                    f"INSERT INTO {tenant}.dataforseo_competitor_keywords "
                    "(competitor_id, keyword, url, position, cpc, search_volume, competition) "
                    "VALUES %s",
                    vals,
                    page_size=1000,
                )
            new_keyword_count = len(seen - old_keywords)
            current_score = compute_score([(v[3], v[5]) for v in vals])
            conn.commit()
            print(
                f"[{tenant}][{comp['competitor']}] {len(vals)} Keywords "
                f"(Limit {comp['keyword_limit']}, {new_keyword_count} neu, "
                f"Kosten {resp.get('cost')} USD)"
            )

            _fetch_and_store_potential(conn, cur, tenant, comp, login, password)
            _fetch_and_store_etv(conn, cur, tenant, comp, login, password)

            cur.execute(
                f"""
                INSERT INTO {tenant}.dataforseo_competitor_visibility_index
                    (competitor_id, date, keyword_count_current, total_search_volume_current,
                     visibility_score_current, new_keyword_count, formula_version)
                VALUES (%s, CURRENT_DATE, %s, %s, %s, %s, %s)
                ON CONFLICT (competitor_id, date) DO UPDATE SET
                    keyword_count_current = EXCLUDED.keyword_count_current,
                    total_search_volume_current = EXCLUDED.total_search_volume_current,
                    visibility_score_current = EXCLUDED.visibility_score_current,
                    new_keyword_count = EXCLUDED.new_keyword_count,
                    formula_version = EXCLUDED.formula_version
            """,
                (
                    comp["id"],
                    current_score["keyword_count"],
                    current_score["total_search_volume"],
                    current_score["visibility_score"],
                    new_keyword_count,
                    FORMULA_VERSION,
                ),
            )
            conn.commit()
    conn.close()


def _fetch_and_store_potential(conn, cur, tenant: str, comp: dict, login: str, password: str) -> None:
    """Zusaetzlicher Call mit order_by=search_volume,desc (Issue #197). Persistiert seit Issue
    #197-Folge zusaetzlich die vollstaendigen Keyword-Zeilen in
    dataforseo_competitor_keywords_potential (DELETE+INSERT je Konkurrent, reiner Snapshot ohne
    History -- gleiches Muster wie dataforseo_competitor_keywords), damit sie im
    cf-review-Keyword-Browser sichtbar sind. Score bleibt aus denselben Zeilen berechnet."""
    target = _target_domain(comp["base_url"])
    location, language = _SALES_CHANNEL_LOCATIONS.get(comp["sales_channel"], (None, None))
    if not target or not location:
        return

    tasks = [
        {
            "target": target,
            "location_name": location,
            "language_name": language,
            "limit": comp["keyword_limit"],
            "order_by": ["keyword_data.keyword_info.search_volume,desc"],
        }
    ]
    try:
        resp = call(
            "dataforseo_labs/google/ranked_keywords/live",
            tasks,
            login,
            password,
            tenant=tenant,
            cost_callback=lambda cost: cost_tracking.record_dataforseo_cost(
                conn, tenant, "competitor_keywords_potential", cost
            ),
        )
    except DataForSEOError as exc:
        print(f"  -> {comp['competitor']}: DataForSEO-Fehler bei Potential ({exc}), uebersprungen")
        return

    results = (resp.get("tasks") or [{}])[0].get("result") or []
    items = results[0].get("items") if results else []

    rows, vals_rows, seen = [], [], set()
    for item in items:
        kw_data = item.get("keyword_data") or {}
        kw = kw_data.get("keyword")
        if not kw or kw in seen:
            continue
        seen.add(kw)
        serp_item = (item.get("ranked_serp_element") or {}).get("serp_item") or {}
        kw_info = kw_data.get("keyword_info") or {}
        position = serp_item.get("rank_absolute")
        search_volume = kw_info.get("search_volume")
        rows.append((position, search_volume))
        vals_rows.append(
            (
                comp["id"],
                kw,
                serp_item.get("url"),
                position,
                kw_info.get("cpc"),
                search_volume,
                kw_info.get("competition"),
            )
        )

    cur.execute(
        f"DELETE FROM {tenant}.dataforseo_competitor_keywords_potential WHERE competitor_id = %s",
        (comp["id"],),
    )
    if vals_rows:
        psycopg2.extras.execute_values(
            cur,
            f"INSERT INTO {tenant}.dataforseo_competitor_keywords_potential "
            "(competitor_id, keyword, url, position, cpc, search_volume, competition) "
            "VALUES %s",
            vals_rows,
            page_size=1000,
        )
    vals = compute_score(rows)

    cur.execute(
        f"""
        INSERT INTO {tenant}.dataforseo_competitor_visibility_index
            (competitor_id, date, keyword_count_potential, total_search_volume_potential,
             visibility_score_potential, formula_version)
        VALUES (%s, CURRENT_DATE, %s, %s, %s, %s)
        ON CONFLICT (competitor_id, date) DO UPDATE SET
            keyword_count_potential = EXCLUDED.keyword_count_potential,
            total_search_volume_potential = EXCLUDED.total_search_volume_potential,
            visibility_score_potential = EXCLUDED.visibility_score_potential
    """,
        (comp["id"], vals["keyword_count"], vals["total_search_volume"], vals["visibility_score"], FORMULA_VERSION),
    )
    conn.commit()
    print(
        f"  -> {comp['competitor']}: Score (potential) {vals['visibility_score']:.1f} "
        f"(Kosten {resp.get('cost')} USD)"
    )


def _fetch_and_store_etv(conn, cur, tenant: str, comp: dict, login: str, password: str) -> None:
    """Guenstiger domain_rank_overview/live-Call fuer DataForSEOs eigenen ETV-Vergleichswert,
    analog own_visibility_index.py::fetch_and_store_etv()."""
    target = _target_domain(comp["base_url"])
    location, language = _SALES_CHANNEL_LOCATIONS.get(comp["sales_channel"], (None, None))
    if not target or not location:
        return

    tasks = [{"target": target, "location_name": location, "language_name": language}]
    try:
        resp = call(
            "dataforseo_labs/google/domain_rank_overview/live",
            tasks,
            login,
            password,
            tenant=tenant,
            cost_callback=lambda cost: cost_tracking.record_dataforseo_cost(conn, tenant, "competitor_etv", cost),
        )
    except DataForSEOError as exc:
        print(f"  -> {comp['competitor']}: DataForSEO-Fehler bei ETV ({exc}), uebersprungen")
        return

    results = (resp.get("tasks") or [{}])[0].get("result") or []
    items = results[0].get("items") if results else []
    etv = ((items[0].get("metrics") or {}).get("organic") or {}).get("etv") if items else None
    if etv is None:
        print(f"  -> {comp['competitor']}: kein etv-Feld in der Antwort")
        return

    cur.execute(
        f"""
        INSERT INTO {tenant}.dataforseo_competitor_visibility_index
            (competitor_id, date, dataforseo_etv, formula_version)
        VALUES (%s, CURRENT_DATE, %s, %s)
        ON CONFLICT (competitor_id, date) DO UPDATE SET
            dataforseo_etv = EXCLUDED.dataforseo_etv
    """,
        (comp["id"], etv, FORMULA_VERSION),
    )
    conn.commit()
    print(f"  -> {comp['competitor']}: DataForSEO-ETV {etv} (Kosten {resp.get('cost')} USD)")


@track("dataforseo-competitors", "DataForSEO Konkurrenten-Keywords (woechentlich)", "0 0 7 * * 0")
def main() -> None:
    for tenant in tenant_config.active_tenants():
        creds = tenant_config.get_credential(tenant, "dataforseo")
        if not creds:
            print(f"[{tenant}] keine DataForSEO-Zugangsdaten hinterlegt, ueberspringe.")
            continue
        tenant_config.safe_slug(tenant)
        run_tenant(tenant, creds["login"], creds["password"])


if __name__ == "__main__":
    main()
