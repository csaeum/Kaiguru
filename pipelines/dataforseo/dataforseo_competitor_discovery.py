"""
Automatische Konkurrenten-Erkennung (Issue #155-Nachtrag, Monatsjob seit #379). Findet fuer jede
aktive eigene Domain (dataforseo_own_domains) Domains mit Keyword-Ueberschneidung
(dataforseo_labs/google/competitors_domain/live) und legt sie in dataforseo_competitor_sources
als Kandidaten an (source='dataforseo_auto', status='candidate', keyword_limit=0 -- kostet nichts,
bis ein Mensch sie in der Symfony-App unter "Konkurrenten" uebernimmt).

Bei jedem Lauf werden die Kennzahlen JEDER gefundenen Domain aktualisiert, auch bei bereits
uebernommenen oder verworfenen. Der Status wird nie angefasst: eine menschliche Entscheidung hat
immer Vorrang, ein verworfener Konkurrent wird also nicht wieder zum Kandidaten.

Kennzahlen (Antwortaufbau in der Sandbox geprueft, siehe Migration 99):
- intersections, avg_position (Position der Konkurrenz auf den gemeinsamen Keywords)
- competitor_metrics.organic.etv -> shared_etv (Konkurrenz, nur gemeinsame Keywords)
- metrics.organic.etv            -> own_shared_etv (wir, nur gemeinsame Keywords)
- full_domain_metrics.organic    -> domain_etv / domain_keywords (ganze Domain)

Kadenz: monatlich am zweiten Montag 03:30 UTC. Ofelia feuert woechentlich montags, das Skript
ueberspringt alle anderen Montage (Cron kann "zweiter Montag" nicht ausdruecken, siehe
docs/). Bewusst nicht der erste Montag (Keyword-Ideen) und nicht Sonntag
(woechentlicher Batch), wegen des Tageslimits von DataForSEO.
"""

import datetime
import sys

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402
import cost_tracking  # noqa: E402

from cron_status import track  # noqa: E402
from dataforseo_client import DataForSEOError, call  # noqa: E402
from dataforseo_keywords import _SENGINE_LOCATIONS, _target_domain, load_domains  # noqa: E402

DISCOVERY_LIMIT = 100

_UPSERT_SQL = """
    INSERT INTO {tenant}.dataforseo_competitor_sources
        (sales_channel, competitor, base_url, keyword_limit, source, status, status_changed_at,
         last_seen_at, intersections, avg_position, shared_etv, own_shared_etv, domain_etv, domain_keywords)
    VALUES (%s, %s, %s, 0, 'dataforseo_auto', 'candidate', now(), now(), %s, %s, %s, %s, %s, %s)
    ON CONFLICT (sales_channel, base_url) DO UPDATE SET
        last_seen_at    = now(),
        intersections   = EXCLUDED.intersections,
        avg_position    = EXCLUDED.avg_position,
        shared_etv      = EXCLUDED.shared_etv,
        own_shared_etv  = EXCLUDED.own_shared_etv,
        domain_etv      = EXCLUDED.domain_etv,
        domain_keywords = EXCLUDED.domain_keywords
    RETURNING (xmax = 0) AS inserted
"""


def _organic(item: dict, key: str) -> dict:
    # a block can be missing or explicitly null (same as in domain_rank_overview)
    return (item.get(key) or {}).get("organic") or {}


def metrics_row(item: dict) -> tuple:
    """Kennzahlen eines competitors_domain-Items in Spaltenreihenfolge von _UPSERT_SQL."""
    return (
        item.get("intersections"),
        item.get("avg_position"),
        _organic(item, "competitor_metrics").get("etv"),
        _organic(item, "metrics").get("etv"),
        _organic(item, "full_domain_metrics").get("etv"),
        _organic(item, "full_domain_metrics").get("count"),
    )


def discover_and_store(tenant: str, login: str, password: str, domains: list[dict]) -> None:
    # Selbst-Match-Fix (Issue #176): gegen ALLE eigenen Domains des Mandanten pruefen, nicht nur
    # gegen das aktuelle target -- sonst landet z. B. example.de als Konkurrent unter 'at'.
    own_domains = {d.lower() for dom in domains if (d := _target_domain(dom["urlpattern"]))}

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
                    "limit": DISCOVERY_LIMIT,
                    "exclude_top_domains": True,
                }
            ]
            try:
                resp = call(
                    "dataforseo_labs/google/competitors_domain/live",
                    tasks,
                    login,
                    password,
                    tenant=tenant,
                    cost_callback=lambda cost: cost_tracking.record_dataforseo_cost(
                        conn, tenant, "competitor_discovery", cost
                    ),
                )
            except DataForSEOError as exc:
                print(f"  -> {channel}: DataForSEO-Fehler ({exc}), uebersprungen")
                continue

            results = (resp.get("tasks") or [{}])[0].get("result") or []
            items = (results[0].get("items") if results else None) or []
            if not items:
                print(f"  -> {channel}: keine Konkurrenten gefunden")
                continue

            new_count = 0
            for item in items:
                comp_domain = (item.get("domain") or "").lower()
                if not comp_domain or comp_domain in own_domains:
                    # the target itself comes back as baseline, other own domains as top overlap (#176)
                    continue
                cur.execute(
                    _UPSERT_SQL.format(tenant=tenant),
                    (channel, comp_domain, f"https://{comp_domain}", *metrics_row(item)),
                )
                row = cur.fetchone()
                new_count += 1 if row and row[0] else 0
            conn.commit()

            print(
                f"  -> {channel}: {len(items)} Domains gefunden, {new_count} neue Kandidaten "
                f"(Kosten {resp.get('cost')} USD)"
            )
    conn.close()


def is_second_monday(today: datetime.date) -> bool:
    return today.weekday() == 0 and 8 <= today.day <= 14


@track(
    "dataforseo-competitor-discovery", "DataForSEO Konkurrenten-Erkennung (monatlich, zweiter Montag)", "0 30 3 * * 1"
)
def main() -> None:
    if not is_second_monday(datetime.datetime.now(datetime.timezone.utc).date()):
        print("Nicht der zweite Montag des Monats -- ueberspringe.")
        return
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

        print(f"[{tenant}] Konkurrenten-Erkennung...")
        discover_and_store(tenant, creds["login"], creds["password"], domains)


if __name__ == "__main__":
    main()
