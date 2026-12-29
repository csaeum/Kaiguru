"""
AI-Sichtbarkeitsindex (Issue #192) -- Google AI Overview + LLM Mentions (ChatGPT), ein
eigenstaendiges Signal zu own_visibility_index (#154, klassisches organisches Ranking) und den
Matomo-KI-Referrern (#138, Traffic-Herkunft von KI-Tools). Beantwortet: tauchen wir in
KI-Antworten ueberhaupt auf, werden wir dort zitiert, und wie stehen Konkurrenten da.

Laeuft woechentlich, NACH dataforseo-keywords -- nutzt dessen bereits abgerufene Top-Keywords
als Eingabe, kein eigener Keyword-Discovery-Call. Kostenpflichtig (LLM Mentions API, ~$0,10 pro
Request), deshalb geprueft werden NUR die Top-`ai_keyword_limit`-Keywords je Sales-Channel
(editierbar in cf-review /admin/dataforseo) statt aller Bestandskeywords wie bei `keyword_limit`.

Bewusst EIN einzelner LLM-Mentions-Call pro Keyword statt eines zusaetzlichen SERP-ai_overview-
Calls: liefert in `sources[]` sowohl unsere eigene Zitierung als auch Konkurrenz-Domains in
einem Aufwasch.

WICHTIG -- live gegen die Doku verifiziert (Issue #200, 25.08.2026): `platform` ist ein
Request-Parameter mit genau zwei moeglichen Werten, `"google"` (Default, hier verwendet) oder
`"chat_gpt"` (eigener, zusaetzlich kostenpflichtiger Call, laut Doku nur fuer US-Standort
verfuegbar). Dieser Call deckt also NUR Google AI Overview ab, KEIN ChatGPT -- anders als
urspruenglich angenommen. `model_name` (Issue #200, jetzt mitgespeichert in
dataforseo_ai_citation_items) zeigt deshalb aktuell immer `"google_ai_overview"`.
`llm_mentioned`/`llm_competitor_mentioned` (Marken-Erwaehnung ohne Quellenzitat, DataForSEOs
`search_scope: brand_entities`) bleiben bewusst NULL -- in mehreren Live-Testcalls und allen
offiziellen Doku-Beispielen durchgehend leer, siehe docs/ DataForSEO-Abschnitt.
"""

import datetime
import sys

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402
import cost_tracking  # noqa: E402

from cron_status import track  # noqa: E402
from dataforseo_client import DataForSEOError, call, capped_limit  # noqa: E402
from dataforseo_competitors import _target_domain as _competitor_target_domain  # noqa: E402
from dataforseo_competitors import load_competitors  # noqa: E402
from dataforseo_keywords import _SENGINE_LOCATIONS, _target_domain, load_domains  # noqa: E402

FORMULA_VERSION = 1
AI_KEYWORD_HARD_CAP = 200  # deutlich niedriger als der 1000er-Hard-Cap fuer keyword_limit --
# jeder geprueften Zeile stehen hier ~$0,10 statt ~$0,00012 Kosten gegenueber.


def _top_keywords(tenant: str, sales_channel: str, limit: int) -> list[str]:
    """Top-Keywords (nach Suchvolumen) aus der aktuellsten dataforseo_keywords-Woche fuer
    diesen Sales-Channel -- reine Wiederverwendung, kein eigener Discovery-Call."""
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


def _competitor_domains(tenant: str, sales_channel: str) -> set[str]:
    competitors = load_competitors(tenant)
    domains = set()
    for comp in competitors:
        if comp["sales_channel"] != sales_channel:
            continue
        target = _competitor_target_domain(comp["base_url"])
        if target:
            domains.add(target.lower())
    return domains


def _normalize_domain(raw: str) -> str:
    domain = (raw or "").lower()
    # Live verifiziert (Issue #192): sources[].domain kommt teils MIT "www."-Praefix
    # (z.B. "www.mitbewerber-b.example"), waehrend unsere eigenen/Konkurrenz-Domains ueber
    # _target_domain() immer OHNE "www." gespeichert sind -- ohne Normalisierung wuerde
    # ein Treffer stillschweigend verfehlt.
    return domain[4:] if domain.startswith("www.") else domain


def _check_keyword(
    keyword: str,
    location: str,
    language: str,
    login: str,
    password: str,
    own_domain: str,
    competitor_domains: set[str],
    *,
    tenant: str,
    cost_callback=None,
) -> tuple[dict, list[dict]] | None:
    """Ein LLM-Mentions-Call fuer EIN Keyword. Best effort (analog agents/agent2/xovi.py,
    dataforseo_keywords.py) -- ein einzelnes fehlgeschlagenes Keyword darf den Rest des Laufs
    nicht abbrechen. Rueckgabe: (Aggregat-Dict fuer dataforseo_ai_citations, Liste der
    Roh-Items fuer dataforseo_ai_citation_items -- Issue #200) oder None bei Fehler.

    `target` ist zwingend ein Array (bis zu 10 Entitaeten moeglich, hier immer genau eine) --
    live verifiziert (Issue #192, 2026-08-21): ein `keyword`-Top-Level-Feld ohne `target`-Wrapper
    scheitert mit 'Invalid Field: target is missing' (kostenlos, Task-Fehler statt API-Fehler,
    siehe docs/). `search_scope` bewusst NICHT gesetzt (Default "any") -- deckt
    sources UND brand_entities in einem Call ab, kein Mehrpreis ggue. einer Einschraenkung auf
    "sources" (live gegengeprueft: identische Kosten, identische items)."""
    tasks = [
        {
            "location_name": location,
            "language_name": language,
            "target": [{"keyword": keyword}],
            "platform": "google",
        }
    ]
    try:
        resp = call(
            "ai_optimization/llm_mentions/search/live",
            tasks,
            login,
            password,
            tenant=tenant,
            cost_callback=cost_callback,
        )
    except DataForSEOError as exc:
        print(f"    -> {keyword!r}: DataForSEO-Fehler ({exc}), uebersprungen")
        return None

    results = (resp.get("tasks") or [{}])[0].get("result") or []
    items = results[0].get("items") if results else []
    if not items:
        return {
            "ai_overview_present": False,
            "cited": False,
            "competitor_domains_cited": [],
            "llm_mentioned": None,
            "llm_competitor_mentioned": None,
        }, []

    cited_domains: set[str] = set()
    raw_items: list[dict] = []
    for item in items:
        item_domains = sorted(
            {
                _normalize_domain(source.get("domain"))
                for source in item.get("sources") or []
                if _normalize_domain(source.get("domain"))
            }
        )
        cited_domains.update(item_domains)
        raw_items.append(
            {
                "model_name": item.get("model_name"),
                "question": item.get("question"),
                "answer": item.get("answer"),
                "sources": item_domains,
            }
        )

    return {
        "ai_overview_present": True,
        "cited": own_domain.lower() in cited_domains,
        "competitor_domains_cited": sorted(cited_domains & competitor_domains),
        "llm_mentioned": None,
        "llm_competitor_mentioned": None,
    }, raw_items


def _store_citation(cur, tenant: str, sales_channel: str, keyword: str, date, row: dict) -> None:
    cur.execute(
        f"""
        INSERT INTO {tenant}.dataforseo_ai_citations
            (sales_channel, keyword, date, ai_overview_present, cited,
             competitor_domains_cited, llm_mentioned, llm_competitor_mentioned)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (sales_channel, keyword, date) DO UPDATE SET
            ai_overview_present      = EXCLUDED.ai_overview_present,
            cited                    = EXCLUDED.cited,
            competitor_domains_cited = EXCLUDED.competitor_domains_cited,
            llm_mentioned            = EXCLUDED.llm_mentioned,
            llm_competitor_mentioned = EXCLUDED.llm_competitor_mentioned
    """,
        (
            sales_channel,
            keyword,
            date,
            row["ai_overview_present"],
            row["cited"],
            row["competitor_domains_cited"],
            row["llm_mentioned"],
            row["llm_competitor_mentioned"],
        ),
    )


def _store_citation_items(
    cur,
    tenant: str,
    sales_channel: str,
    keyword: str,
    date,
    items: list[dict],
) -> None:
    """DELETE+INSERT je Lauf (Issue #200, analog dataforseo_competitor_keywords) -- alte
    Frage/Antwort-Texte sind nicht auswertungsrelevant, nur der aktuelle Stand zaehlt."""
    cur.execute(
        f"""
        DELETE FROM {tenant}.dataforseo_ai_citation_items
        WHERE sales_channel = %s AND keyword = %s AND date = %s
    """,
        (sales_channel, keyword, date),
    )
    for idx, item in enumerate(items):
        cur.execute(
            f"""
            INSERT INTO {tenant}.dataforseo_ai_citation_items
                (sales_channel, keyword, date, item_index, model_name, question, answer, sources)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """,
            (
                sales_channel,
                keyword,
                date,
                idx,
                item["model_name"],
                item["question"],
                item["answer"],
                item["sources"],
            ),
        )


def check_and_store(tenant: str, login: str, password: str, domains: list[dict]) -> None:
    today = datetime.date.today()

    conn = tenant_config.connect()
    conn.autocommit = False
    try:
        with conn.cursor() as cur:
            for domain in domains:
                channel = domain["sales_channel"]
                limit = capped_limit(domain.get("ai_keyword_limit") or 0, AI_KEYWORD_HARD_CAP)
                if limit <= 0:
                    print(f"  -> {channel}: ai_keyword_limit=0, AI-Sichtbarkeit uebersprungen.")
                    continue

                target = _target_domain(domain["urlpattern"])
                location, language = _SENGINE_LOCATIONS.get(domain["sengine"], (None, None))
                if not target or not location:
                    print(f"  -> {channel}: urlpattern/sengine nicht auswertbar, uebersprungen.")
                    continue

                keywords = _top_keywords(tenant, channel, limit)
                if not keywords:
                    print(f"  -> {channel}: keine Keywords in dataforseo_keywords vorhanden.")
                    continue

                competitor_domains = _competitor_domains(tenant, channel)
                print(
                    f"  -> {channel}: pruefe {len(keywords)} Keywords "
                    f"(Limit {limit}, {len(competitor_domains)} Konkurrenten bekannt)..."
                )

                checked = 0
                for keyword in keywords:
                    result = _check_keyword(
                        keyword,
                        location,
                        language,  # type: ignore[arg-type]  # see #345
                        login,
                        password,
                        target,
                        competitor_domains,
                        tenant=tenant,
                        cost_callback=lambda cost: cost_tracking.record_dataforseo_cost(
                            conn, tenant, "ai_visibility", cost
                        ),
                    )
                    if result is None:
                        continue
                    row, items = result
                    _store_citation(cur, tenant, channel, keyword, today, row)
                    _store_citation_items(cur, tenant, channel, keyword, today, items)
                    checked += 1
                print(f"  -> {channel}: {checked}/{len(keywords)} Keywords gespeichert.")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def compute_ai_visibility_index(tenant: str) -> None:
    """Aggregiert die aktuellste Woche aus dataforseo_ai_citations je Sales-Channel in
    ai_visibility_index -- analog own_visibility_index.py::compute_and_store()."""
    conn = tenant_config.connect()
    with conn, conn.cursor() as cur:
        cur.execute(f"""
            SELECT k.sales_channel, k.date,
                   count(*)                                   AS checked_keywords,
                   count(*) FILTER (WHERE ai_overview_present) AS ai_overview_present_count,
                   count(*) FILTER (WHERE cited)                AS ai_overview_cited_count,
                   count(*) FILTER (WHERE llm_mentioned)         AS llm_mention_count
            FROM {tenant}.dataforseo_ai_citations k
            JOIN (
                SELECT sales_channel, MAX(date) AS date
                FROM {tenant}.dataforseo_ai_citations
                GROUP BY sales_channel
            ) latest ON latest.sales_channel = k.sales_channel AND latest.date = k.date
            GROUP BY k.sales_channel, k.date
        """)
        rows = cur.fetchall()

        for channel, date, checked, present_count, cited_count, mention_count in rows:
            score = (cited_count / checked) if checked else 0.0
            cur.execute(
                f"""
                INSERT INTO {tenant}.ai_visibility_index
                    (sales_channel, date, checked_keywords, ai_overview_present_count,
                     ai_overview_cited_count, llm_mention_count, ai_visibility_score,
                     formula_version)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (sales_channel, date) DO UPDATE SET
                    checked_keywords          = EXCLUDED.checked_keywords,
                    ai_overview_present_count = EXCLUDED.ai_overview_present_count,
                    ai_overview_cited_count   = EXCLUDED.ai_overview_cited_count,
                    llm_mention_count         = EXCLUDED.llm_mention_count,
                    ai_visibility_score       = EXCLUDED.ai_visibility_score,
                    formula_version           = EXCLUDED.formula_version
            """,
                (channel, date, checked, present_count, cited_count, mention_count, score, FORMULA_VERSION),
            )
            print(f"  -> {channel} ({date}): {checked} geprueft, {cited_count} zitiert, " f"Score {score:.2f}")
    conn.close()


@track("dataforseo-ai-visibility", "AI-Sichtbarkeitsindex (woechentlich)", "0 20 7 * * 0")
def main() -> None:
    for tenant in tenant_config.active_tenants():
        tenant_config.safe_slug(tenant)
        creds = tenant_config.get_credential(tenant, "dataforseo")
        if not creds:
            print(f"[{tenant}] keine DataForSEO-Zugangsdaten hinterlegt, ueberspringe.")
            continue

        domains = load_domains(tenant)
        if not domains:
            print(f"[{tenant}] keine aktiven Domains in dataforseo_own_domains.")
            continue

        print(f"[{tenant}] pruefe AI-Sichtbarkeit...")
        check_and_store(tenant, creds["login"], creds["password"], domains)
        compute_ai_visibility_index(tenant)


if __name__ == "__main__":
    main()
