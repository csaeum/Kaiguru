"""
Eigener Sichtbarkeitsindex (Issue #154) -- Ersatz fuer XOVIs OVI. Laeuft woechentlich direkt
nach dataforseo_keywords.py und nutzt dessen bereits abgerufene Zeilen (kein zusaetzlicher
DataForSEO-API-Call, keine zusaetzlichen Kosten). Formel + Begruendung: docs/datamodel.md ->
own_visibility_index.

#154-Folge: zusaetzlich DataForSEOs eigene etv-Kennzahl (domain_rank_overview, ein guenstiger
Call pro Domain und Woche) als reiner Vergleichswert in derselben Tabelle/Zeile mitgespeichert
-- siehe fetch_and_store_etv().

Issue #197: zwei unabhaengige Scores statt einem. "_current" (diese Funktion, compute_and_store())
bleibt weiterhin kostenlos aus dataforseo_keywords.py's bereits abgerufenen Zeilen berechnet
(dessen order_by ist rank_group,asc -- wo rankt die Domain heute am besten). "_potential"
(fetch_and_store_potential()) braucht einen zusaetzlichen woechentlichen Call pro Domain mit
order_by=search_volume,desc -- hoechstes Suchvolumen unabhaengig von aktueller Platzierung.
"""

import datetime
import sys

import psycopg2.extras

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402
import cost_tracking  # noqa: E402
from url_utils import normalize_url  # noqa: E402
from visibility_formula import FORMULA_VERSION, compute_score, ctr_weight  # noqa: E402

from cron_status import track  # noqa: E402
from dataforseo_client import DataForSEOError, call  # noqa: E402
from dataforseo_keywords import _SENGINE_LOCATIONS, _target_domain, load_domains  # noqa: E402


def compute_and_store(tenant: str) -> None:
    conn = tenant_config.connect()
    with conn, conn.cursor() as cur:
        cur.execute(f"""
            SELECT k.sales_channel, k.date, k.position, k.search_volume
            FROM {tenant}.dataforseo_keywords k
            JOIN (
                SELECT sales_channel, MAX(date) AS date
                FROM {tenant}.dataforseo_keywords
                GROUP BY sales_channel
            ) latest ON latest.sales_channel = k.sales_channel AND latest.date = k.date
        """)
        rows = cur.fetchall()

        agg: dict[tuple[str, object], dict] = {}
        for sales_channel, date, position, search_volume in rows:
            sv = search_volume or 0
            key = (sales_channel, date)
            bucket = agg.setdefault(key, {"count": 0, "volume": 0, "score": 0.0})
            bucket["count"] += 1
            bucket["volume"] += sv
            bucket["score"] += sv * ctr_weight(position)

        for (sales_channel, date), vals in agg.items():
            cur.execute(
                f"""
                INSERT INTO {tenant}.own_visibility_index
                    (sales_channel, date, keyword_count_current, total_search_volume_current,
                     visibility_score_current, formula_version)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (sales_channel, date) DO UPDATE SET
                    keyword_count_current = EXCLUDED.keyword_count_current,
                    total_search_volume_current = EXCLUDED.total_search_volume_current,
                    visibility_score_current = EXCLUDED.visibility_score_current,
                    formula_version = EXCLUDED.formula_version
            """,
                (sales_channel, date, vals["count"], vals["volume"], vals["score"], FORMULA_VERSION),
            )
            print(
                f"  -> {sales_channel} ({date}): {vals['count']} Keywords, "
                f"Score (aktuell) {vals['score']:.1f}, Suchvolumen {vals['volume']}"
            )
    conn.close()


def fetch_and_store_potential(tenant: str, login: str, password: str, domains: list[dict]) -> None:
    """Zusaetzlicher woechentlicher Call je aktiver Domain mit order_by=search_volume,desc
    (Issue #197). Persistiert seit Issue #197-Folge zusaetzlich die vollstaendigen Keyword-Zeilen
    in dataforseo_keywords_potential (DELETE+INSERT je Kanal, reiner Snapshot ohne History --
    analog dataforseo_competitor_keywords), damit sie im cf-review-Keyword-Browser sichtbar sind.
    Score wird weiterhin aus denselben, bereits geparsten Zeilen berechnet -- kein zweiter Call.
    Analog fetch_and_store_etv(): fasst in own_visibility_index nur die eigenen
    "_potential"-Spalten an."""
    conn = tenant_config.connect()
    with conn, conn.cursor() as cur:
        for domain in domains:
            channel = domain["sales_channel"]
            target = _target_domain(domain["urlpattern"])
            location, language = _SENGINE_LOCATIONS.get(domain["sengine"], (None, None))
            if not target or not location:
                print(f"  -> {channel}: urlpattern/sengine nicht auswertbar, Potential uebersprungen")
                continue

            tasks = [
                {
                    "target": target,
                    "location_name": location,
                    "language_name": language,
                    "limit": domain["keyword_limit"],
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
                        conn, tenant, "keyword_ranking_potential", cost
                    ),
                )
            except DataForSEOError as exc:
                print(f"  -> {channel}: DataForSEO-Fehler bei Potential ({exc}), uebersprungen")
                continue

            results = (resp.get("tasks") or [{}])[0].get("result") or []
            items = results[0].get("items") if results else []
            if not items:
                print(f"  -> {channel}: keine Potential-Daten")
                continue

            vals_rows, rows, seen = [], [], set()
            for item in items:
                kw_data = item.get("keyword_data") or {}
                kw = kw_data.get("keyword")
                if not kw or kw in seen:
                    continue
                seen.add(kw)
                serp_item = (item.get("ranked_serp_element") or {}).get("serp_item") or {}
                kw_info = kw_data.get("keyword_info") or {}
                kw_props = kw_data.get("keyword_properties") or {}
                position = serp_item.get("rank_absolute")
                search_volume = kw_info.get("search_volume")
                rows.append((position, search_volume))
                vals_rows.append(
                    (
                        channel,
                        kw,
                        normalize_url(serp_item.get("url")),
                        position,
                        search_volume,
                        kw_info.get("competition"),
                        kw_info.get("cpc"),
                        kw_props.get("keyword_difficulty"),
                    )
                )

            cur.execute(
                f"DELETE FROM {tenant}.dataforseo_keywords_potential WHERE sales_channel = %s",
                (channel,),
            )
            if vals_rows:
                psycopg2.extras.execute_values(
                    cur,
                    f"INSERT INTO {tenant}.dataforseo_keywords_potential "
                    "(sales_channel, keyword, url, position, search_volume, competition, cpc, "
                    "keyword_difficulty, date) VALUES %s",
                    [(*v, datetime.date.today()) for v in vals_rows],
                    page_size=1000,
                )
            vals = compute_score(rows)

            cur.execute(
                f"""
                INSERT INTO {tenant}.own_visibility_index
                    (sales_channel, date, keyword_count_potential, total_search_volume_potential,
                     visibility_score_potential, formula_version)
                VALUES (%s, CURRENT_DATE, %s, %s, %s, %s)
                ON CONFLICT (sales_channel, date) DO UPDATE SET
                    keyword_count_potential = EXCLUDED.keyword_count_potential,
                    total_search_volume_potential = EXCLUDED.total_search_volume_potential,
                    visibility_score_potential = EXCLUDED.visibility_score_potential
            """,
                (
                    channel,
                    vals["keyword_count"],
                    vals["total_search_volume"],
                    vals["visibility_score"],
                    FORMULA_VERSION,
                ),
            )
            print(
                f"  -> {channel}: {vals['keyword_count']} Keywords, "
                f"Score (potential) {vals['visibility_score']:.1f} "
                f"(Kosten {resp.get('cost')} USD)"
            )
    conn.close()


def fetch_and_store_etv(tenant: str, login: str, password: str, domains: list[dict]) -> None:
    """Holt DataForSEOs eigene etv-Kennzahl (aktuelle Momentaufnahme) je aktiver Domain und
    schreibt sie spaltengetrennt in dieselbe Zeile wie compute_and_store() -- fasst dabei nie
    keyword_count/total_search_volume/visibility_score an (siehe Design-Entscheidung #154-Folge:
    jedes Schreib-Skript ist nur fuer seine eigenen Spalten zustaendig)."""
    conn = tenant_config.connect()
    with conn, conn.cursor() as cur:
        for domain in domains:
            channel = domain["sales_channel"]
            target = _target_domain(domain["urlpattern"])
            location, language = _SENGINE_LOCATIONS.get(domain["sengine"], (None, None))
            if not target or not location:
                print(f"  -> {channel}: urlpattern/sengine nicht auswertbar, ETV uebersprungen")
                continue

            tasks = [{"target": target, "location_name": location, "language_name": language}]
            try:
                resp = call(
                    "dataforseo_labs/google/domain_rank_overview/live",
                    tasks,
                    login,
                    password,
                    tenant=tenant,
                    cost_callback=lambda cost: cost_tracking.record_dataforseo_cost(
                        conn, tenant, "own_visibility_index", cost
                    ),
                )
            except DataForSEOError as exc:
                print(f"  -> {channel}: DataForSEO-Fehler bei ETV ({exc}), uebersprungen")
                continue

            results = (resp.get("tasks") or [{}])[0].get("result") or []
            items = results[0].get("items") if results else []
            if not items:
                print(f"  -> {channel}: keine ETV-Daten")
                continue

            etv = ((items[0].get("metrics") or {}).get("organic") or {}).get("etv")
            if etv is None:
                print(f"  -> {channel}: kein etv-Feld in der Antwort")
                continue

            cur.execute(
                f"""
                INSERT INTO {tenant}.own_visibility_index
                    (sales_channel, date, dataforseo_etv, formula_version)
                VALUES (%s, CURRENT_DATE, %s, %s)
                ON CONFLICT (sales_channel, date) DO UPDATE SET
                    dataforseo_etv = EXCLUDED.dataforseo_etv
            """,
                (channel, etv, FORMULA_VERSION),
            )
            print(f"  -> {channel}: DataForSEO-ETV {etv} (Kosten {resp.get('cost')} USD)")
    conn.close()


@track("dataforseo-visibility-index", "Eigener Sichtbarkeitsindex (woechentlich)", "0 40 6 * * 0")
def main() -> None:
    for tenant in tenant_config.active_tenants():
        tenant_config.safe_slug(tenant)
        print(f"[{tenant}] berechne Sichtbarkeitsindex...")
        compute_and_store(tenant)

        creds = tenant_config.get_credential(tenant, "dataforseo")
        domains = load_domains(tenant) if creds else []
        if not creds or not domains:
            print(f"[{tenant}] keine DataForSEO-Zugangsdaten/-Domains, ETV-Abgleich uebersprungen.")
            continue
        print(f"[{tenant}] hole DataForSEO-ETV zum Vergleich...")
        fetch_and_store_etv(tenant, creds["login"], creds["password"], domains)

        print(f"[{tenant}] hole Potential-Score (search_volume,desc)...")
        fetch_and_store_potential(tenant, creds["login"], creds["password"], domains)


if __name__ == "__main__":
    main()
