"""
DataForSEO Keyword-Rankings fuer die eigenen Domains (Issue #153) -- Nachfolger von
pipelines/xovi/xovi_keywords.py (geloescht, siehe git show e3df931^:pipelines/xovi/
xovi_keywords.py fuer die alte Struktur). Gleiches dlt-Merge-Pattern, gleicher woechentlicher
Cron-Slot, aber ueber dataforseo_client.call() gegen dataforseo_labs/google/ranked_keywords/live
statt XOVIs getKeywords.
"""

import datetime
import re
import sys

import dlt
import psycopg2.extras

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402
import cost_tracking  # noqa: E402
from url_utils import normalize_url  # noqa: E402

from cron_status import track  # noqa: E402
from dataforseo_client import DataForSEOError, call, capped_limit  # noqa: E402

# sengine (z.B. "google.de") -> (location_name, language_name) fuer den DataForSEO-Request.
# Wiederverwendung der bestehenden dataforseo_own_domains.sengine-Seed-Daten statt neuer Spalten.
_SENGINE_LOCATIONS = {
    "google.de": ("Germany", "German"),
    "google.at": ("Austria", "German"),
    "google.ch": ("Switzerland", "German"),
    "google.com": ("United States", "English"),
    "google.fr": ("France", "French"),
}

_URLPATTERN_RE = re.compile(r"^\*?\.?([a-z0-9.-]+\.[a-z]{2,})/?\*?$", re.IGNORECASE)

# Lowercase labels, identical to the CHECK constraint on dataforseo_keywords.search_intent.
_INTENT_LABELS = {"informational", "navigational", "commercial", "transactional"}


def _norm_intent(label) -> str | None:
    """DataForSEO-Label -> einer der vier CHECK-Werte, sonst None.

    Quelle ist seit #367 search_intent_info.main_intent aus ranked_keywords. Der frühere
    Zusatzaufruf search_intent/live ist gestrichen, der genaue Vergleich steht in #373.
    """
    value = (label or "").strip().lower()
    return value if value in _INTENT_LABELS else None


def _target_domain(urlpattern: str) -> str | None:
    """'*.example.de/*' -> 'example.de'. DataForSEO braucht eine reine Domain als
    target, XOVIs urlpattern-Spalte (unveraendert uebernommen) ist eine Wildcard-URL."""
    match = _URLPATTERN_RE.match(urlpattern.strip())
    return match.group(1) if match else None


def load_domains(tenant: str) -> list[dict]:
    """Liest die aktiven Domain-Konfigurationen aus <tenant>.dataforseo_own_domains
    (editierbar in cf-review /admin/dataforseo, Issue #153). ai_keyword_limit (Issue #192)
    wird nur von dataforseo_ai_visibility.py genutzt, reitet hier nur mit, da diese Funktion
    ohnehin schon die komplette Domain-Konfigurationszeile laedt."""
    conn = tenant_config.connect()
    with conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(f"""
            SELECT sales_channel, urlpattern, sengine, keyword_limit, ai_keyword_limit
            FROM {tenant}.dataforseo_own_domains
            WHERE active
            ORDER BY sales_channel
            """)
        rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


@dlt.resource(
    primary_key=["sales_channel", "keyword", "url", "date"],
    write_disposition="merge",
    table_name="dataforseo_keywords",
    # A first value of 0 or 1 would otherwise make these bigint and split fractions off.
    # Lists must stay one jsonb column, otherwise dlt splits them into child tables.
    columns={
        "competition": {"data_type": "double", "nullable": True},
        "cpc": {"data_type": "double", "nullable": True},
        "etv": {"data_type": "double", "nullable": True},
        "serp_item_types": {"data_type": "json", "nullable": True},
        "monthly_searches": {"data_type": "json", "nullable": True},
        "serp_title": {"data_type": "text", "nullable": True},
        "serp_snippet": {"data_type": "text", "nullable": True},
    },
)
def dataforseo_keywords_resource(login: str, password: str, domains: list[dict], tenant: str):
    # Echtes date-Objekt (nicht .isoformat()-String) -- dlt leitet aus einem String faelschlich
    # "varchar" ab, die generierte Merge-JOIN-Bedingung (date = varchar) schlaegt dann in
    # Postgres fehl (siehe docs/, dlt-Merge-Abschnitt).
    today = datetime.date.today()

    # Eigene, kurzlebige Verbindung nur fuer die Kostenerfassung (Issue #195) -- getrennt von
    # dlts eigener Destination-Verbindung fuer die geyieldeten Zeilen.
    cost_conn = tenant_config.connect()

    for domain in domains:
        channel = domain["sales_channel"]
        target = _target_domain(domain["urlpattern"])
        location, language = _SENGINE_LOCATIONS.get(domain["sengine"], (None, None))
        if not target or not location:
            print(
                f"  -> {channel}: urlpattern/sengine nicht auswertbar, uebersprungen "
                f"({domain['urlpattern']!r} / {domain['sengine']!r})"
            )
            continue

        tasks = [
            {
                "target": target,
                "location_name": location,
                "language_name": language,
                # keyword_limit ist ein echter Gesamt-Deckel, kein Pagination-Parameter -- siehe
                # dataforseo_client.py::capped_limit() Docstring fuer die zugrunde liegende Falle.
                "limit": capped_limit(domain["keyword_limit"]),
                # Explizit der von DataForSEO dokumentierte Default (aktuelle Bestplatzierung
                # zuerst) -- bewusst explizit statt implizit, falls DataForSEO den Default je
                # aendert. Diese Tabelle speist die Keyword-Rankings/Trend-Ansicht (is_new/is_up/
                # is_down) UND own_visibility_index.py's "_current"-Score (Issue #197) -- die
                # "_potential"-Sicht (search_volume,desc) holt own_visibility_index.py separat.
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
                    cost_conn, tenant, "keyword_ranking", cost
                ),
            )
        except DataForSEOError as exc:
            print(f"  -> {channel}: DataForSEO-Fehler ({exc}), uebersprungen")
            continue

        results = (resp.get("tasks") or [{}])[0].get("result") or []
        items = results[0].get("items") if results else []
        if not items:
            print(f"  -> {channel}: keine Daten")
            continue

        total = 0
        with_intent = 0
        for item in items:
            kw_data = item.get("keyword_data") or {}
            kw_info = kw_data.get("keyword_info") or {}
            kw_props = kw_data.get("keyword_properties") or {}
            serp_item = (item.get("ranked_serp_element") or {}).get("serp_item") or {}
            rank_changes = serp_item.get("rank_changes") or {}

            keyword = kw_data.get("keyword")
            if not keyword:
                continue

            intent = _norm_intent((kw_data.get("search_intent_info") or {}).get("main_intent"))
            total += 1
            with_intent += intent is not None
            yield {
                "keyword": keyword,
                "sales_channel": channel,
                "url": normalize_url(serp_item.get("url")),
                "position": serp_item.get("rank_absolute"),
                "previous_position": rank_changes.get("previous_rank_absolute"),
                "is_new": rank_changes.get("is_new"),
                "is_up": rank_changes.get("is_up"),
                "is_down": rank_changes.get("is_down"),
                "search_volume": kw_info.get("search_volume"),
                "competition": kw_info.get("competition"),
                "keyword_difficulty": kw_props.get("keyword_difficulty"),
                "cpc": kw_info.get("cpc"),
                "search_intent": intent,
                "etv": serp_item.get("etv"),
                "serp_item_types": (kw_data.get("serp_info") or {}).get("serp_item_types"),
                "monthly_searches": kw_info.get("monthly_searches"),
                "serp_title": serp_item.get("title"),
                # the snippet sits in "description", there is no "text" field
                "serp_snippet": serp_item.get("description"),
                "date": today,
            }

        print(
            f"  -> {channel}: {total} Keywords (Limit {domain['keyword_limit']}, "
            f"{with_intent} mit Intent, Kosten {resp.get('cost')} USD)"
        )

    cost_conn.close()


@dlt.source
def dataforseo_keywords_source(login: str, password: str, domains: list[dict], tenant: str):
    yield dataforseo_keywords_resource(login, password, domains, tenant)


@track("dataforseo-keywords", "DataForSEO Keyword-Rankings (woechentlich)", "0 20 6 * * 0")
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

        pipeline = dlt.pipeline(
            pipeline_name=f"dataforseo_keywords_{tenant}",
            destination=dlt.destinations.postgres(credentials=dlt.secrets["destination.postgres.credentials"]),
            dataset_name=tenant,
        )

        info = pipeline.run(dataforseo_keywords_source(creds["login"], creds["password"], domains, tenant))
        print(f"[{tenant}] {info}")


if __name__ == "__main__":
    main()
