"""
DataForSEO Keyword-Ideen (Issue #210) -- neue Content-Chancen jenseits bereits rankender
Keywords. Alle anderen Keyword-Quellen (dataforseo_keywords #153, dataforseo_keyword_gaps #206,
GSC-Opportunities) brauchen bestehende Sichtbarkeit -- hier geht es um Themen, fuer die die
Domain gar nicht rankt.

Zwei DataForSEO-Labs-Endpunkte kombiniert:
  * keyword_ideas/live mit closely_variants=true -- EIN Call JE EINZELNEM SEED (nicht
    gebuendelt). Live am 2026-09-20 gefunden: ein Multi-Seed-Batch (alle Top-Keywords eines
    Marktes in einem Call) liess DataForSEO/Google die Ergebnisse intern zu breiteren
    "Themen-Gruppen" kategorisieren -- dabei kamen komplett themenfremde Hochvolumen-Begriffe
    zurueck ("ladestation fuer elektrofahrzeuge", "bares fuer rares" zu einem Stahlwaren-Shop),
    obwohl closely_variants gesetzt war. Ein Call je einzelnem Seed blieb dagegen zuverlaessig
    eng (bestaetigt am selben Tag: der term_context-Pool hatte zufaellig nur 1 Begriff und lieferte
    dadurch schon vorher saubere Treffer -- der Pool-Groesse, nicht closely_variants selbst, war
    die eigentliche Ursache). Nebenbei loest das auch die vorher fehlende Seed-Zuordnung:
    keyword_ideas attribuiert Ideen normalerweise NICHT einzelnen Seeds, bei genau einem Seed
    pro Call ist die Zuordnung aber trivial (der Seed selbst).
  * related_keywords/live depth=2 -- ein Call JE Seed, engste Nachbar-Themen, mit seed_keyword
    + Kettentiefe (depth). War immer schon Call-je-Seed und dadurch von diesem Bug nicht betroffen.

Zusaetzliche deterministische Relevanzpruefung (_is_relevant()) als Sicherheitsnetz: eine Idee
wird nur behalten, wenn sie mindestens ein signifikantes Wortstueck (>=4 Zeichen) mit ihrem
eigenen Seed teilt -- faengt vereinzelte Ausreisser ab, die auch ein Einzel-Seed-Call noch
liefern kann.

Seeds kombiniert (mit Christian abgestimmt): Top-Keywords je Domain (dataforseo_keywords,
kein eigener Discovery-Call) + kuratierte Begriffe aus cf_term_context (#52).

Kadenz: monatlich, erster Montag im Monat (bewusst nicht Sonntag -- siehe main() weiter unten
und Issue #210-Folge, 2026-09-20: kollidierte sonst mit dem woechentlichen Sonntags-DataForSEO-
Batch ums Tageslimit). Eigener Ofelia-Slot -- Content-Ideen aendern sich langsam.
"""

import datetime
import sys

import psycopg2.extras

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402
import cost_tracking  # noqa: E402

from cron_status import track  # noqa: E402
from dataforseo_client import DataForSEOError, call, capped_limit  # noqa: E402
from dataforseo_keywords import _SENGINE_LOCATIONS, _target_domain  # noqa: E402

KEYWORD_IDEAS_HARD_CAP = 40  # deckelt die Zahl der Top-Keyword-Seeds (jetzt Call je Seed fuer BEIDE Endpunkte)
_MIN_TOKEN_LEN = 4
_RELEVANCE_STOPWORDS = {
    "und",
    "oder",
    "der",
    "die",
    "das",
    "für",
    "fuer",
    "mit",
    "von",
    "zum",
    "zur",
    "im",
    "in",
    "am",
    "an",
    "auf",
    "bei",
    "aus",
    "als",
    "ist",
    "sind",
}
# Generische Kauf-/Handelsmodifikatoren -- tauchen in Seeds/Ideen JEDES Themengebiets auf
# ("aluminium kaufen" genauso wie "haus kaufen") und zaehlen deshalb NICHT als Beleg fuer
# thematische Naehe, obwohl sie laenger als _MIN_TOKEN_LEN sind. Live am 2026-09-20 gefunden:
# "haus kaufen" ueberlebte den ersten Filter-Entwurf ausschliesslich ueber das gemeinsame Wort
# "kaufen" mit dem Seed "aluminium kaufen".
_GENERIC_MODIFIERS = {
    "kaufen",
    "verkaufen",
    "bestellen",
    "mieten",
    "leasen",
    "gebraucht",
    "günstig",
    "guenstig",
    "online",
    "test",
    "tests",
    "vergleich",
    "preis",
    "preise",
    "angebot",
    "angebote",
    "shop",
}
_RELATED_DEPTH = 2
_IDEA_LIMIT = 100  # Items je Call
# Live-Vorfall 2026-09-20: bei ueberschrittenem DataForSEO-Tageslimit scheiterten fast alle
# Calls eines Kanals, "deduped" blieb (fast) leer, DELETE+INSERT committete trotzdem --
# vorher gute Daten wurden durch (fast) nichts ersetzt. Ab dieser Fehlerquote wird das
# DELETE+INSERT fuer den betroffenen Kanal uebersprungen, bestehende Daten bleiben stehen.
_MAX_CALL_FAILURE_RATIO = 0.5

_COLS = (
    "sales_channel",
    "keyword",
    "search_volume",
    "competition",
    "cpc",
    "keyword_difficulty",
    "idea_method",
    "seed_source",
    "seed_keyword",
    "depth",
)


def _load_domains(tenant: str) -> list[dict]:
    conn = tenant_config.connect()
    with conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(f"""
            SELECT sales_channel, urlpattern, sengine, keyword_ideas_limit
            FROM {tenant}.dataforseo_own_domains
            WHERE active
            ORDER BY sales_channel
            """)
        rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


def _top_keyword_seeds(tenant: str, sales_channel: str, limit: int) -> list[str]:
    """Top-Keywords (nach Suchvolumen) aus der aktuellsten dataforseo_keywords-Woche fuer diesen
    Sales-Channel -- gleiche CTE wie dataforseo_ai_visibility.py::_top_keywords()."""
    if limit <= 0:
        return []
    conn = tenant_config.connect()
    with conn, conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT k.keyword
            FROM {tenant}.dataforseo_keywords k
            JOIN (
                SELECT sales_channel, MAX(date) AS date
                FROM {tenant}.dataforseo_keywords
                WHERE sales_channel = %s
                GROUP BY sales_channel
            ) latest ON latest.sales_channel = k.sales_channel AND latest.date = k.date
            WHERE k.sales_channel = %s
            ORDER BY k.search_volume DESC NULLS LAST
            LIMIT %s
        """,
            (sales_channel, sales_channel, limit),
        )
        rows = [r[0] for r in cur.fetchall()]
    conn.close()
    return rows


def _term_context_seeds(tenant: str) -> list[str]:
    """Kuratierte Fachbegriffe aus <tenant>_cf.cf_term_context (#52) -- marktunabhaengig, kleine
    Tabelle. Zugriff aufs _cf-Schema aus einer Pipeline ist etabliert (opportunity_detector.py)."""
    conn = tenant_config.connect()
    with conn, conn.cursor() as cur:
        cur.execute(f"SELECT term FROM {tenant}_cf.cf_term_context ORDER BY term")
        rows = [r[0] for r in cur.fetchall()]
    conn.close()
    return rows


def _num(value):
    return value if isinstance(value, (int, float)) else None


def _row_from_item(item: dict, channel: str, method: str, seed_source: str, seed_keyword: str | None) -> tuple | None:
    """keyword_ideas: Felder flach am Item. related_keywords: unter item['keyword_data']."""
    data = item.get("keyword_data") or item
    keyword = data.get("keyword")
    if not keyword:
        return None
    info = data.get("keyword_info") or {}
    props = data.get("keyword_properties") or {}
    return (
        channel,
        keyword,
        _num(info.get("search_volume")),
        _num(info.get("competition")),
        _num(info.get("cpc")),
        _num(props.get("keyword_difficulty")),
        method,
        seed_source,
        seed_keyword,
        item.get("depth") if method == "related" else None,
    )


def _tokens(text: str) -> set[str]:
    return {w for w in text.lower().split() if len(w) >= _MIN_TOKEN_LEN and w not in _RELEVANCE_STOPWORDS}


def _is_relevant(idea_keyword: str, seed_keyword: str | None) -> bool:
    """Behaelt eine Idee nur, wenn sie ein signifikantes, NICHT-generisches Wortstueck mit
    ihrem eigenen Seed teilt (Substring-Vergleich statt exaktem Wortabgleich, wegen deutscher
    Komposita wie "stahlpflege"/"autostahl"). Ohne Seed (sollte nach der Umstellung nicht mehr
    vorkommen) wird defensiv durchgelassen. Eine Idee OHNE jedes bedeutungstragende Wortstueck
    (z.B. "wo ist", nur Kurzwoerter) wird verworfen statt durchgelassen -- so ein Fund taugt
    ohnehin nicht als Content-Idee, unabhaengig vom Seed."""
    if not seed_keyword:
        return True
    seed_tokens = _tokens(seed_keyword) - _GENERIC_MODIFIERS
    idea_tokens = _tokens(idea_keyword) - _GENERIC_MODIFIERS
    if not idea_tokens:
        return False
    if not seed_tokens:
        return True
    return any(st in it or it in st for st in seed_tokens for it in idea_tokens)


def _items(resp: dict) -> list[dict]:
    results = (resp.get("tasks") or [{}])[0].get("result") or []
    return results[0].get("items") or [] if results else []


def _dedupe(rows: list[tuple]) -> list[tuple]:
    """Eine Zeile je keyword. Prioritaet: related vor closely_variants (enger + hat Seed), dann
    top_keyword vor term_context, dann hoeheres Suchvolumen. Spaltenreihenfolge = _COLS."""
    method_rank = {"related": 0, "closely_variants": 1}
    source_rank = {"top_keyword": 0, "term_context": 1}
    best: dict[str, tuple] = {}
    for row in rows:
        keyword = row[1]
        key = (method_rank[row[6]], source_rank[row[7]], -(row[2] or 0))
        current = best.get(keyword)
        if current is None or key < current[0]:
            best[keyword] = (key, row)
    return [entry[1] for entry in best.values()]


def run_tenant(tenant: str, login: str, password: str) -> None:
    domains = _load_domains(tenant)
    if not domains:
        print(f"[{tenant}] keine aktiven Domains in dataforseo_own_domains.")
        return

    terms = _term_context_seeds(tenant)
    conn = tenant_config.connect()
    conn.autocommit = False

    def record(cost: float) -> None:
        cost_tracking.record_dataforseo_cost(conn, tenant, "keyword_ideas", cost)

    with conn, conn.cursor() as cur:
        for domain in domains:
            channel = domain["sales_channel"]
            target = _target_domain(domain["urlpattern"])
            location, language = _SENGINE_LOCATIONS.get(domain["sengine"], (None, None))
            if not target or not location:
                print(f"  -> {channel}: urlpattern/sengine nicht auswertbar, uebersprungen.")
                continue

            limit = capped_limit(domain["keyword_ideas_limit"], KEYWORD_IDEAS_HARD_CAP)
            top_kw = _top_keyword_seeds(tenant, channel, limit)
            pools = [("top_keyword", top_kw), ("term_context", terms)]
            if not any(seeds for _, seeds in pools):
                print(f"  -> {channel}: keine Seeds (dataforseo_keywords leer, cf_term_context leer).")
                continue

            rows: list[tuple] = []
            n_filtered = 0
            n_calls = 0
            n_calls_failed = 0

            # 1) keyword_ideas + closely_variants -- ein Call JE EINZELNEM Seed (siehe
            #    Modul-Docstring: ein Multi-Seed-Batch brachte themenfremde Treffer zurueck)
            for seed_source, seeds in pools:
                for seed in seeds:
                    n_calls += 1
                    try:
                        resp = call(
                            "dataforseo_labs/google/keyword_ideas/live",
                            [
                                {
                                    "keywords": [seed],
                                    "location_name": location,
                                    "language_name": language,
                                    "closely_variants": True,
                                    "order_by": ["keyword_info.search_volume,desc"],
                                    "limit": _IDEA_LIMIT,
                                }
                            ],
                            login,
                            password,
                            tenant=tenant,
                            cost_callback=record,
                        )
                    except DataForSEOError as exc:
                        n_calls_failed += 1
                        print(f"  -> {channel}: keyword_ideas-Fehler fuer {seed!r} ({exc})")
                        continue
                    for item in _items(resp):
                        row = _row_from_item(item, channel, "closely_variants", seed_source, seed)
                        if not row:
                            continue
                        if _is_relevant(row[1], seed):
                            rows.append(row)
                        else:
                            n_filtered += 1

            # 2) related_keywords -- ein Call je Seed
            for seed_source, seeds in pools:
                for seed in seeds:
                    n_calls += 1
                    try:
                        resp = call(
                            "dataforseo_labs/google/related_keywords/live",
                            [
                                {
                                    "keyword": seed,
                                    "depth": _RELATED_DEPTH,
                                    "location_name": location,
                                    "language_name": language,
                                    "limit": _IDEA_LIMIT,
                                }
                            ],
                            login,
                            password,
                            tenant=tenant,
                            cost_callback=record,
                        )
                    except DataForSEOError as exc:
                        n_calls_failed += 1
                        print(f"  -> {channel}: related_keywords-Fehler fuer {seed!r} ({exc})")
                        continue
                    for item in _items(resp):
                        row = _row_from_item(item, channel, "related", seed_source, seed)
                        if not row:
                            continue
                        if _is_relevant(row[1], seed):
                            rows.append(row)
                        else:
                            n_filtered += 1

            if n_calls and n_calls_failed / n_calls > _MAX_CALL_FAILURE_RATIO:
                print(
                    f"[{tenant}] {channel}: {n_calls_failed}/{n_calls} API-Calls fehlgeschlagen "
                    f"(vermutlich DataForSEO-Tageslimit erreicht) -- DELETE+INSERT wird "
                    f"uebersprungen, bestehende Daten fuer diesen Kanal bleiben unveraendert."
                )
                continue

            deduped = _dedupe(rows)
            cur.execute(
                f"DELETE FROM {tenant}.dataforseo_keyword_ideas WHERE sales_channel = %s",
                (channel,),
            )
            if deduped:
                psycopg2.extras.execute_values(
                    cur,
                    f"INSERT INTO {tenant}.dataforseo_keyword_ideas " f"({', '.join(_COLS)}) VALUES %s",
                    deduped,
                )
            conn.commit()
            n_related = sum(1 for r in deduped if r[6] == "related")
            print(
                f"[{tenant}] {channel}: {len(deduped)} Ideen "
                f"({n_related} related / {len(deduped) - n_related} closely_variants, "
                f"{n_filtered} durch Relevanzpruefung verworfen, "
                f"Seeds: {len(top_kw)} Top-Keyword + {len(terms)} Begriff)"
            )
    conn.close()


@track("dataforseo-keyword-ideas", "DataForSEO Keyword-Ideen (monatlich, erster Montag)", "0 0 3 * * 1")
def main() -> None:
    # Cron kennt kein "erster Montag im Monat" (day-of-month + weekday werden per ODER
    # verknuepft, nicht per UND) -- deshalb feuert Ofelia woechentlich montags, das Skript
    # selbst ueberspringt alle Montage ausser dem ersten. Bewusst verschoben von einem festen
    # Kalendertag (vorher: Tag 1) weg von Sonntag/beliebigem Wochentag, damit der monatliche
    # Lauf nie mit dem woechentlichen Sonntags-DataForSEO-Batch (dataforseo-keywords,
    # -visibility-index, -competitors, -keyword-gaps, -ai-visibility) ums Tageslimit
    # konkurriert (Live-Vorfall 2026-09-20).
    if datetime.datetime.now(datetime.timezone.utc).day > 7:
        print("Nicht der erste Montag des Monats -- ueberspringe (naechster Lauf naechsten Montag).")
        return
    for tenant in tenant_config.active_tenants():
        creds = tenant_config.get_credential(tenant, "dataforseo")
        if not creds:
            print(f"[{tenant}] keine dataforseo-Credentials in shared.tenant_credentials, " f"uebersprungen.")
            continue
        tenant_config.safe_slug(tenant)
        run_tenant(tenant, creds["login"], creds["password"])


if __name__ == "__main__":
    main()
