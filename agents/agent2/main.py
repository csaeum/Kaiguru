"""
Agent 2 – SEO-Recherche.
FastAPI-Service: POST /run → 200 sofort, Analyse im Hintergrund.
n8n ruft diesen Endpoint auf wenn Status auf 'researching' gesetzt wird.
"""

import logging
import os
import secrets
import time
from urllib.parse import urlparse

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

import crawler
import dataforseo
import db
import gap_analysis
import research

# Wie viele Konkurrenten tatsaechlich gecrawlt + per LLM analysiert werden (teuer: HTTP-Crawl +
# Gap-Analyse-Call). Kuratierte/bestaetigte werden davon unabhaengig IMMER vollstaendig gecrawlt
# (siehe _enrich_with_competitors()), dieses Limit budgetiert nur die restlichen SERP-Treffer.
# Nutzer-Feedback 2026-07-15: von 5 auf 10 angehoben. Es gibt bewusst KEIN COMPETITOR_RESULT_LIMIT
# mehr -- die Konkurrenten-Anzeige in cf-review ist uncapped, zeigt ALLE gefundenen Domains.
COMPETITOR_CRAWL_LIMIT = 10
COMPETITOR_BODY_MAX_CHARS = 3000
# Nutzer-Feedback 2026-07-15: zusaetzliche Keywords (Longtail/Striking-Distance) gegen
# DataForSEO pruefen, nicht nur das Primaer-Keyword -- deckt mehr relevante Konkurrenz-Domains auf.
EXTRA_KEYWORD_LIMIT = 3
# Max. Keywords pro DataForSEO-Domain-Check (ranked_keywords, Labs-Pricing $0,012 Basis +
# $0,00012/Zeile) fuer kuratierte Konkurrenten ohne aktuellen SERP-Treffer -- deckelt die Kosten
# pro Domain.
DOMAIN_CHECK_KEYWORD_LIMIT = 20

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)
log = logging.getLogger("agent2")

app = FastAPI(title="Agent 2 – SEO-Recherche")

N8N_WEBHOOK_URL = os.environ.get("N8N_WEBHOOK_URL", "").rstrip("/")

# Issue #237: Shared-Secret-Header als zweite Schicht zusaetzlich zum internen-only
# Docker-Netzwerk (Defense in Depth, falls ein anderer Container im selben v2-net
# kompromittiert wird). Ein leerer/fehlender INTERNAL_AGENT_TOKEN blockt IMMER (fail closed).
INTERNAL_AGENT_TOKEN = os.environ.get("INTERNAL_AGENT_TOKEN", "")


def _verify_internal_token(x_internal_token: str = Header(default="")) -> None:
    # compare_digest statt "!=" (Issue #276 Punkt 9): ein normaler String-Vergleich
    # bricht beim ersten abweichenden Zeichen ab, die Laufzeit verraet dadurch, wie
    # viele Zeichen des Tokens stimmen. Ueber Netzwerk kaum ausnutzbar, aber der
    # zeitkonstante Vergleich kostet nichts.
    if not INTERNAL_AGENT_TOKEN or not secrets.compare_digest(x_internal_token, INTERNAL_AGENT_TOKEN):
        raise HTTPException(status_code=401, detail="Fehlender oder ungültiger Internal-Token.")


def _trigger_n8n(tenant: str, task_id: int, status: str, task_type: str = "") -> None:
    """Feuert n8n fuer den naechsten Pipeline-Schritt (fire-and-forget, best effort)."""
    if not N8N_WEBHOOK_URL:
        return
    try:
        # The webhook uses header auth; without the token n8n answers 403 and the chain stops.
        response = httpx.post(
            N8N_WEBHOOK_URL,
            json={"task_id": task_id, "tenant": tenant, "status": status, "task_type": task_type},
            headers={"X-Internal-Token": INTERNAL_AGENT_TOKEN},
            timeout=10,
        )
        if response.status_code >= 400:
            log.warning("n8n-Trigger abgelehnt (HTTP %s, Status=%s, Task=%s)", response.status_code, status, task_id)
    except Exception as exc:
        log.warning("n8n-Trigger fehlgeschlagen (Status=%s, Task=%s): %s", status, task_id, exc)


class RunRequest(BaseModel):
    task_id: int
    tenant: str
    status: str = ""
    task_type: str = ""


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/run", dependencies=[Depends(_verify_internal_token)])
def run(req: RunRequest, background_tasks: BackgroundTasks) -> dict:
    log.info("Task %s (tenant=%s) empfangen", req.task_id, req.tenant)
    background_tasks.add_task(_process, req.task_id, req.tenant)
    return {"status": "accepted", "task_id": req.task_id}


def _process(task_id: int, tenant: str) -> None:
    log.info("Starte SEO-Recherche für Task %s", task_id)

    # Agentenlauf-Tracking (UX-Feedback 2026-07-05, Issue #102 Teilumsetzung).
    try:
        agent_run_id = db.start_agent_run(tenant, task_id, "agent2")
    except Exception as exc:
        log.warning("Agentenlauf-Tracking (Start) fehlgeschlagen: %s", exc)
        agent_run_id = None

    # 1. Task + briefing_data laden
    try:
        task = db.get_task_briefing(tenant, task_id)
    except Exception as exc:
        log.error("DB-Fehler beim Laden von Task %s: %s", task_id, exc)
        _finish_run(tenant, agent_run_id, "error", str(exc))
        return

    if not task:
        log.error("Task %s nicht gefunden (tenant=%s)", task_id, tenant)
        _finish_run(tenant, agent_run_id, "error", "Task nicht gefunden.")
        return

    briefing_data = task.get("briefing_data")
    if not briefing_data:
        _fail(tenant, task_id, "Kein briefing_data vorhanden — Agent 1 muss zuerst laufen.", agent_run_id)
        return

    # 2. Keyword-Analyse
    try:
        research_data = research.analyze(briefing_data, target_keyword=task.get("target_keyword"))
    except Exception as exc:
        _fail(tenant, task_id, f"Fehler bei der Keyword-Analyse: {exc}", agent_run_id)
        return

    # 2.5 Konkurrenten-Analyse (optional, Issue #35) — technische Fehler hier stoppen die
    # Aufgabe nicht (best effort), aber ein inhaltlich LEERES Ergebnis schon (UX-Feedback
    # 2026-07-13, siehe Check unten): eine Aufgabe die "Konkurrenzanalyse" angefordert hat,
    # aber keine bekommt, bringt Agent 3 keinen Mehrwert -- lieber stoppen und den Nutzer um
    # ein Ziel-Keyword oder eine kuratierte Konkurrenz-URL bitten, statt schweigend
    # durchzulaufen.
    if task.get("analyze_competitors"):
        try:
            _enrich_with_competitors(tenant, task, research_data)
        except Exception as exc:
            log.warning("Task %s — Konkurrenten-Analyse fehlgeschlagen: %s", task_id, exc)
            research_data.setdefault("competitors", [])

        if not research_data.get("competitors"):
            reason = _no_competitors_reason(research_data)
            _fail(tenant, task_id, reason, agent_run_id)
            return

    # 2.6 Begriffs-Kontext (Issue #52) — unconditional wie dataforseo_keywords, best effort. Matcht
    # Primaer-Keyword + Longtail-Cluster gegen cf_term_context (mehrdeutige Fachbegriffe).
    try:
        _enrich_with_term_context(tenant, research_data)
    except Exception as exc:
        log.warning("Task %s — Begriffs-Kontext-Abgleich fehlgeschlagen: %s", task_id, exc)

    # 2.7 KI-Sichtbarkeit (Issue #192) — unconditional, best effort, reiner DB-Read auf bereits
    # woechentlich vorberechnete Werte (kein zusaetzlicher Live-API-Call, anders als
    # _enrich_with_competitors()).
    try:
        _enrich_with_ai_visibility(tenant, task, research_data)
    except Exception as exc:
        log.warning("Task %s — KI-Sichtbarkeits-Abgleich fehlgeschlagen: %s", task_id, exc)

    # 2.8 Suchintention (Issue #211) — unconditional, best effort, reiner DB-Read auf die
    # woechentlich mitbefuellte dataforseo_keywords.search_intent-Spalte. Steuert in Agent 3 den
    # Content-Ton (erklaerend vs. verkaufsorientiert).
    try:
        _enrich_with_search_intent(tenant, task, research_data)
    except Exception as exc:
        log.warning("Task %s — Suchintentions-Abgleich fehlgeschlagen: %s", task_id, exc)

    # 3. In DB schreiben → Status wechselt auf 'creating', oder auf 'switching_erlebniswelt'
    # wenn eine Ziel-Erlebniswelt gesetzt ist (Issue #76) — Agent 5 wechselt dann zuerst die
    # Erlebniswelt und discovert neu, bevor Agent 3 startet.
    next_status = "switching_erlebniswelt" if task.get("target_erlebniswelt") else "creating"
    try:
        db.write_research(tenant, task_id, research_data, next_status)
        log.info(
            "Task %s — SEO-Recherche geschrieben, %d Striking-Distance-Keywords, Status → %s",
            task_id,
            len(research_data.get("striking_distance") or []),
            next_status,
        )
    except Exception as exc:
        log.error("DB-Fehler beim Schreiben der Recherche für Task %s: %s", task_id, exc)
        _finish_run(tenant, agent_run_id, "error", str(exc))
        return

    _finish_run(tenant, agent_run_id, "success")
    # Issue #120: manuelles Gate -- siehe Agent 1.
    if task.get("auto_advance", True):
        _trigger_n8n(tenant, task_id, next_status, task.get("task_type", ""))


_PRIORITY_ORDER = {"bestätigt": 0, "kuratiert": 1, "serp": 2, "domain-index": 3}

# Wie viele zusaetzliche Longtail-Keywords gegen die Live-SERP geprueft werden, wenn das
# Primaer-Keyword keine Treffer liefert (UX-Feedback 2026-07-13) -- kostet einen zusaetzlichen
# DataForSEO-Call pro Versuch, daher bewusst klein gehalten.
LONGTAIL_RETRY_LIMIT = 2


def _enrich_with_competitors(tenant: str, task: dict, research_data: dict) -> None:
    """Echte Google-SERP-Abfrage (DataForSEO serp/google/organic/live/advanced, Issue #155,
    vorher XOVI getKeywordRankings) fuer das Primaer-Keyword: zeigt wer TATSAECHLICH gerade vor
    uns rankt, unabhaengig von einer kuratierten Konkurrenz-Domain-Liste (Issue #35, Nachtrag
    2026-07-05 -- die vorherige db.get_competitors_for_keyword() prüfte nur 3 fest eingetragene
    Domains gegen, keine echte SERP-Sicht).

    Issue #109: zusaetzlich mit manuell kuratierten Konkurrenz-URLs (pro Produkt/Kategorie in
    cf-review gepflegt) abgleichen. Domain matcht sowohl in der SERP ALS AUCH kuratiert ->
    Tag 'bestätigt' (hoechste Prioritaet: "was macht dieser Konkurrent besser als wir" soll
    hier am gruendlichsten untersucht werden, siehe Folge-Issue #110). Nur kuratiert, keine
    SERP-Bestaetigung fuer dieses Keyword -> Tag 'kuratiert' (trotzdem wichtig, User hat das
    bewusst eingetragen). Nur SERP, keine Kuration -> Tag 'serp' (niedrigste Prioritaet).

    UX-Feedback 2026-07-13 -- zwei zusaetzliche Stufen, BEVOR die Aufgabe mangels
    Konkurrenzdaten gestoppt wird (siehe _no_competitors_reason() in main.py):
    1. Liefert die Live-SERP fuer das Primaer-Keyword nichts, werden bis zu
       LONGTAIL_RETRY_LIMIT verwandte Longtail-Keywords zusaetzlich abgefragt.
    2. Reichen SERP+kuratiert zusammen nicht (< COMPETITOR_CRAWL_LIMIT), wird mit Treffern aus
       dem woechentlich gepflegten Konkurrenz-Domain-Index aufgefuellt
       (dataforseo_competitor_sources/dataforseo_competitor_keywords, Issue #35/#155 -- seit dem
       SERP-Umbau ungenutzt, kostet keine zusaetzlichen Live-Calls weil bereits wöchentlich
       eingesammelt). Tag 'domain-index', niedrigste Prioritaet.

    Nutzer-Feedback 2026-07-15: zusaetzlich bis zu EXTRA_KEYWORD_LIMIT weitere Keywords
    (Longtail/Striking-Distance) gegen DataForSEO geprueft (breitere Erkennung), und kuratierte
    Domains ohne aktuellen SERP-Treffer bekommen einen DataForSEO-Domain-Level-Check (rankt die
    Domain fuer eines unserer Ziel-Keywords ueberhaupt, auch ausserhalb der aktuellen Top 10?).
    Anzeige ist seither uncapped (kein COMPETITOR_RESULT_LIMIT mehr) -- nur das tatsaechliche
    Crawlen bleibt budgetiert (COMPETITOR_CRAWL_LIMIT), kuratierte/bestaetigte werden davon
    unabhaengig IMMER vollstaendig gecrawlt.

    Crawlt danach die Top-Konkurrenten nach dieser Prioritaet (Headings + Volltext in einem
    Call — kein zusaetzlicher Aufwand ggue. reinem Headings-Crawl, da
    agents/agent2/crawler.py::crawl() beides liefert)."""
    primary = research_data.get("primary_keyword") or {}
    keyword = primary.get("keyword")
    if not keyword:
        research_data["competitors"] = []
        return

    sales_channel = db.LOCALE_TO_CHANNEL.get(task.get("locale") or "", "de")
    # Domain-Vergleich statt exaktem URL-Vergleich: die SERP liefert unsere eigene Seite oft
    # mit Tracking-Parametern (z.B. "?srsltid=...") oder als andere Seite derselben Domain --
    # ein exakter String-Vergleich mit der Task-URL haette uns selbst faelschlich als
    # "Konkurrent" durchgelassen (live beobachtet: example.de/k/echtstahl?srsltid=...
    # tauchte in der SERP fuer "stahl kaufen" auf).
    own_domain = urlparse(task.get("url") or "").netloc.removeprefix("www.")
    # Kosten pro Live-Call (AC #155) -- DataForSEO liefert den realen Preis direkt in jeder
    # Response zurueck, kein Vorher/Nachher-Credits-Diff wie bei XOVI noetig.
    total_cost = 0.0
    rankings, dataforseo_error, call_cost = dataforseo.get_keyword_rankings(keyword, sales_channel, tenant, limit=10)
    total_cost += call_cost

    # Longtail-Retry: das exakte Primaer-Keyword ist oft zu spezifisch fuer DataForSEOs Index
    # ("result empty"). Verwandte Keywords aus demselben Cluster geben der SERP-Pruefung eine
    # zweite Chance, bevor "keine Konkurrenten gefunden" feststeht.
    retry_keywords_used: list[str] = []
    if not rankings:
        longtail_candidates = [k["keyword"] for k in (research_data.get("longtail_cluster") or []) if k.get("keyword")][
            :LONGTAIL_RETRY_LIMIT
        ]
        for lt_keyword in longtail_candidates:
            lt_rankings, lt_error, lt_cost = dataforseo.get_keyword_rankings(
                lt_keyword, sales_channel, tenant, limit=10
            )
            total_cost += lt_cost
            retry_keywords_used.append(lt_keyword)
            if lt_rankings:
                rankings = lt_rankings
                dataforseo_error = None
                break
            dataforseo_error = dataforseo_error or lt_error

    serp_by_domain: dict[str, dict] = {}
    for r in rankings:
        url = r.get("url") or ""
        domain = urlparse(url).netloc.removeprefix("www.")
        if not url or not domain or (own_domain and domain == own_domain):
            continue
        serp_by_domain.setdefault(domain, {"url": url, "position": r.get("position"), "found_via_keyword": None})

    # Nutzer-Feedback 2026-07-15: zusaetzliche Keywords gegen DataForSEO pruefen, nicht nur das
    # Primaer-Keyword -- deckt weitere, thematisch verwandte Konkurrenz-Domains auf. Laeuft
    # IMMER (anders als der Longtail-Retry oben, der nur bei LEEREM Primaer-Ergebnis greift),
    # ergaenzt zusaetzliche Domains egal ob die Primaer-Abfrage schon Treffer hatte. Kostet
    # einen zusaetzlichen SERP-Live-Call pro Zusatz-Keyword (siehe agent2/dataforseo.py).
    used_keywords = {keyword} | set(retry_keywords_used)
    extra_candidates = [
        k["keyword"]
        for k in ((research_data.get("longtail_cluster") or []) + (research_data.get("striking_distance") or []))
        if k.get("keyword") and k["keyword"] not in used_keywords
    ]
    seen_extra: set[str] = set()
    for extra_kw in extra_candidates:
        if len(seen_extra) >= EXTRA_KEYWORD_LIMIT:
            break
        if extra_kw in seen_extra:
            continue
        seen_extra.add(extra_kw)
        extra_rankings, _, extra_cost = dataforseo.get_keyword_rankings(extra_kw, sales_channel, tenant, limit=10)
        total_cost += extra_cost
        for r in extra_rankings:
            url = r.get("url") or ""
            domain = urlparse(url).netloc.removeprefix("www.")
            if not url or not domain or (own_domain and domain == own_domain):
                continue
            if domain in serp_by_domain:
                continue  # bereits ueber Primaer-/ein anderes Zusatz-Keyword gefunden
            serp_by_domain[domain] = {"url": url, "position": r.get("position"), "found_via_keyword": extra_kw}

    curated = db.get_competitor_urls(tenant, task.get("cms_type") or "", task.get("cms_id") or "", sales_channel)
    curated_domains = set()
    competitors = []

    # Kuratierte URLs zuerst einordnen -- entscheidet ueber 'bestätigt' vs 'kuratiert'.
    for c in curated:
        url = c.get("url") or ""
        domain = urlparse(url).netloc.removeprefix("www.")
        if not url or not domain or (own_domain and domain == own_domain):
            continue
        curated_domains.add(domain)
        serp_hit = serp_by_domain.get(domain)
        competitors.append(
            {
                "competitor": domain,
                "url": serp_hit["url"] if serp_hit else url,
                "position": serp_hit["position"] if serp_hit else None,
                "label": c.get("label"),
                "priority": "bestätigt" if serp_hit else "kuratiert",
                "found_via_keyword": serp_hit.get("found_via_keyword") if serp_hit else None,
            }
        )

    # Nutzer-Feedback 2026-07-15: kuratierte Domains OHNE aktuellen SERP-Treffer (weder Primaer-
    # noch Zusatz-Keyword) zusaetzlich per XOVI-Domain-Check pruefen -- rankt die Domain fuer
    # IRGENDEINES unserer eigenen Ziel-Keywords, ist sie trotz fehlendem Top-10-Treffer heute
    # ein relevanter Player im Themenfeld. Bleibt Prioritaet 'kuratiert' (kein AKTUELLER
    # Top-10-Treffer fuer unser Primaer-Keyword), bekommt aber ein Transparenz-Flag fuer die UI.
    own_keywords = {keyword.lower()} | {
        k["keyword"].lower()
        for k in ((research_data.get("longtail_cluster") or []) + (research_data.get("striking_distance") or []))
        if k.get("keyword")
    }
    for comp in competitors:
        if comp["priority"] != "kuratiert":
            continue
        try:
            domain_kws, domain_cost = dataforseo.get_domain_keywords(
                comp["url"], sales_channel, tenant, limit=DOMAIN_CHECK_KEYWORD_LIMIT  # type: ignore[arg-type]  # noqa: E501  # see #345
            )
            total_cost += domain_cost
        except Exception as exc:
            log.warning("DataForSEO-Domain-Check für %s fehlgeschlagen: %s", comp["competitor"], exc)
            continue
        matched = sorted(  # type: ignore[type-var]  # see #345
            {d.get("keyword") for d in domain_kws if d.get("keyword") and d["keyword"].lower() in own_keywords}
        )
        if matched:
            comp["dataforseo_domain_match"] = matched

    # Reine SERP-Treffer ohne Kuration ergaenzen.
    for domain, hit in serp_by_domain.items():
        if domain in curated_domains:
            continue
        competitors.append(
            {
                "competitor": domain,
                "url": hit["url"],
                "position": hit["position"],
                "label": None,
                "priority": "serp",
                "found_via_keyword": hit.get("found_via_keyword"),
            }
        )

    # Domain-Index-Fallback: nur wenn SERP+kuratiert zusammen noch nicht genug fuer das
    # Crawl-Budget hergeben (Nutzer-Feedback 2026-07-15: nicht mehr an COMPETITOR_RESULT_LIMIT
    # gekoppelt, das gibt es nicht mehr -- die Anzeige ist jetzt uncapped).
    if len(competitors) < COMPETITOR_CRAWL_LIMIT:
        known_domains = {c["competitor"] for c in competitors}
        for hit in db.get_competitors_for_keyword(tenant, keyword, sales_channel, limit=COMPETITOR_CRAWL_LIMIT):
            url = hit.get("url") or ""
            domain = urlparse(url).netloc.removeprefix("www.")
            if not url or not domain or domain in known_domains or (own_domain and domain == own_domain):
                continue
            known_domains.add(domain)
            competitors.append(
                {
                    "competitor": hit.get("competitor") or domain,
                    "url": url,
                    "position": hit.get("position"),
                    "label": None,
                    "priority": "domain-index",
                    "found_via_keyword": None,
                }
            )
            if len(competitors) >= COMPETITOR_CRAWL_LIMIT:
                break

    # Nutzer-Feedback 2026-07-15: COMPETITOR_RESULT_LIMIT entfernt -- ALLE gefundenen
    # Konkurrenten werden angezeigt (vorher auf 10 gedeckelt). Nur das CRAWLEN (teuer: HTTP +
    # LLM-Gap-Analyse) bleibt budgetiert -- kuratierte/bestaetigte werden dabei IMMER
    # vollstaendig gecrawlt, auch wenn das ueber COMPETITOR_CRAWL_LIMIT hinausgeht (Issue #119
    # Punkt 6 galt bisher nur fuer die Anzeige, jetzt konsequent auch fuers Crawlen), den Rest
    # des Budgets fuellen die besten SERP-Treffer nach Prioritaet/Position.
    curated_competitors = sorted(
        (c for c in competitors if c["priority"] in ("bestätigt", "kuratiert")),
        key=lambda c: _PRIORITY_ORDER.get(c["priority"], 9),  # type: ignore[arg-type]  # see #345
    )
    other_competitors = sorted(
        (c for c in competitors if c["priority"] not in ("bestätigt", "kuratiert")),
        key=lambda c: _PRIORITY_ORDER.get(c["priority"], 9),  # type: ignore[arg-type]  # see #345
    )
    competitors = curated_competitors + other_competitors
    crawl_budget = max(0, COMPETITOR_CRAWL_LIMIT - len(curated_competitors))
    to_crawl = curated_competitors + other_competitors[:crawl_budget]

    for comp in to_crawl:
        try:
            crawled = crawler.crawl(comp["url"])  # type: ignore[arg-type]  # see #345
            # word_count VOM UNGEKUERZTEN Text (Issue Content-Gap-Synthese, 2026-07-15) --
            # body_text wird direkt danach fuers Prompt/Storage auf COMPETITOR_BODY_MAX_CHARS
            # gekuerzt, ein Wortcount danach wuerde lange Konkurrenzseiten systematisch
            # unterschaetzen.
            full_body_text = crawled.get("body_text") or ""
            comp["content"] = {
                "headings": crawled.get("headings"),
                "body_text": full_body_text[:COMPETITOR_BODY_MAX_CHARS],
                "word_count": len(full_body_text.split()),
            }
        except Exception as exc:
            log.warning("Konkurrent %s nicht crawlbar (%s): %s", comp.get("competitor"), comp["url"], exc)
            # Nutzer-Feedback 2026-07-15: ohne gespeicherten Grund zeigt cf-review nur ein
            # nacktes "-" in der "Gecrawlt"-Spalte -- sieht wie ein grundloser Ausfall aus statt
            # z.B. "SSL-Zertifikat abgelaufen". Kurzer Fehlertext fuers UI-Tooltip, kein Traceback.
            comp["crawl_error"] = str(exc)[:200]
            continue
        time.sleep(1)  # Hoeflichkeitspause gegenueber fremden Servern

        # Gap-Analyse (Issue #110): eigener LLM-Aufruf pro Konkurrent, strukturierte Analyse
        # statt Rohtext. Best effort -- ein fehlgeschlagener Gap-Analyse-Call darf weder die
        # anderen Konkurrenten noch den Rest der Recherche blockieren.
        gap = gap_analysis.analyze_competitor(comp, keyword)
        if gap:
            comp["gap_analysis"] = gap

    research_data["competitors"] = competitors

    # Content-Gap-Synthese (Nutzer-Feedback 2026-07-15): EIN Call ueber alle Einzelanalysen
    # hinweg, gespiegelt gegen unseren eigenen Content -- beantwortet explizit "warum ranken
    # die Konkurrenten aktuell vor uns", nicht nur einzelne Konkurrenz-Zusammenfassungen.
    # Best effort wie die Einzelanalysen, blockiert Agent 2 nie.
    own_live = (task.get("briefing_data") or {}).get("live_content") or {}
    own_headings = own_live.get("headings") or []
    own_body_text = own_live.get("body_text") or ""
    synthesis = gap_analysis.synthesize_gaps(competitors, own_headings, own_body_text, keyword)
    if synthesis:
        comp_word_counts = [c["content"]["word_count"] for c in competitors if c.get("content", {}).get("word_count")]  # type: ignore[index,union-attr]  # noqa: E501  # see #345
        synthesis["eigene_wortanzahl"] = len(own_body_text.split())
        if comp_word_counts:
            synthesis["konkurrenz_wortanzahl_avg"] = round(sum(comp_word_counts) / len(comp_word_counts))  # type: ignore[arg-type]  # noqa: E501  # see #345
            synthesis["konkurrenz_wortanzahl_max"] = max(comp_word_counts)
        research_data["content_gap_synthesis"] = synthesis
    # UX-Feedback 2026-07-05: sichtbar machen WARUM keine (oder wenige) Konkurrenten gefunden
    # wurden, statt einer stillen leeren Liste -- z.B. DataForSEO trackt sehr spezifische/seltene
    # Keywords oft gar nicht ("result empty"), das ist kein Fehler unsererseits.
    note = None
    if dataforseo_error:
        note = f"DataForSEO hat für das Keyword „{keyword}“ keine SERP-Daten geliefert: {dataforseo_error}"
        if retry_keywords_used:
            note += f" (auch nicht für die Longtail-Alternativen: {', '.join(retry_keywords_used)})"
    research_data["competitors_note"] = note
    # AC #155: Kosten pro Live-Call sichtbar machen (bisher XOVI-Credits-Tracking).
    if total_cost:
        log.info("Task-Konkurrenzanalyse — DataForSEO-Kosten: $%.4f", total_cost)


def _no_competitors_reason(research_data: dict) -> str:
    """Erklaerender Fehlertext fuer write_failed(), wenn trotz angeforderter Konkurrenzanalyse
    (analyze_competitors=true) am Ende null Konkurrenten gefunden wurden (UX-Feedback
    2026-07-13): eine Recherche ohne echte Konkurrenzdaten bringt Agent 3 keinen Mehrwert
    (Gap-Analyse, Issue #110, braucht etwas zum Vergleichen). Unterscheidet zwei Faelle, damit
    der Nutzer weiss WAS genau fehlt."""
    source = research_data.get("primary_keyword_source")
    if source in (None, "none"):
        return (
            "Keine Konkurrenzanalyse möglich: kein Ziel-Keyword gefunden (weder manuell "
            "gesetzt noch aus Opportunity/GSC/DataForSEO ableitbar). Bitte auf der Aufgabe ein "
            "Ziel-Keyword eintragen, dann Status zurück auf „researching“ setzen."
        )
    keyword = (research_data.get("primary_keyword") or {}).get("keyword")
    note = research_data.get("competitors_note") or ""
    return (
        f"Keine Konkurrenzanalyse möglich: für „{keyword}“ wurden weder in der Live-SERP noch "
        f"im kuratierten Konkurrenz-Domain-Index Treffer gefunden ({note}). Bitte eine "
        f"kuratierte Konkurrenz-URL für dieses Produkt/diese Kategorie eintragen und/oder ein "
        f"anderes Ziel-Keyword setzen, dann Status zurück auf „researching“ setzen."
    )


def _enrich_with_term_context(tenant: str, research_data: dict) -> None:
    """Gleicht Primaer-Keyword + Longtail-Cluster gegen cf_term_context ab (Issue #52)."""
    keywords = []
    primary = (research_data.get("primary_keyword") or {}).get("keyword")
    if primary:
        keywords.append(primary)
    keywords += [k["keyword"] for k in (research_data.get("longtail_cluster") or []) if k.get("keyword")]
    research_data["term_context"] = db.get_term_context(tenant, keywords)


def _enrich_with_ai_visibility(tenant: str, task: dict, research_data: dict) -> None:
    """Gleicht Primaer-Keyword + Longtail-Cluster gegen dataforseo_ai_citations ab (Issue #192,
    analog _enrich_with_term_context()) -- liest bereits woechentlich vorberechnete Werte, kein
    Live-API-Call."""
    keywords = []
    primary = (research_data.get("primary_keyword") or {}).get("keyword")
    if primary:
        keywords.append(primary)
    keywords += [k["keyword"] for k in (research_data.get("longtail_cluster") or []) if k.get("keyword")]
    sales_channel = db.LOCALE_TO_CHANNEL.get(task.get("locale") or "", "de")
    research_data["ai_visibility"] = db.get_ai_visibility_for_keywords(tenant, keywords, sales_channel)


def _enrich_with_search_intent(tenant: str, task: dict, research_data: dict) -> None:
    """Gleicht Primaer-Keyword + Longtail-Cluster gegen dataforseo_keywords.search_intent ab
    (Issue #211, analog _enrich_with_ai_visibility()) -- reiner DB-Read auf woechentlich
    vorberechnete Werte. Legt research_data['search_intent'] als Liste [{keyword, search_intent}]
    ab und spiegelt den Wert des Primaer-Keywords zusaetzlich nach
    research_data['primary_keyword']['search_intent'] fuer den direkten Zugriff in Agent 3."""
    keywords = []
    primary = (research_data.get("primary_keyword") or {}).get("keyword")
    if primary:
        keywords.append(primary)
    keywords += [k["keyword"] for k in (research_data.get("longtail_cluster") or []) if k.get("keyword")]
    sales_channel = db.LOCALE_TO_CHANNEL.get(task.get("locale") or "", "de")
    rows = db.get_search_intent_for_keywords(tenant, keywords, sales_channel)
    research_data["search_intent"] = rows
    if primary:
        by_kw = {r["keyword"].lower(): r["search_intent"] for r in rows if r.get("keyword")}
        primary_intent = by_kw.get(primary.lower())
        if primary_intent and isinstance(research_data.get("primary_keyword"), dict):
            research_data["primary_keyword"]["search_intent"] = primary_intent


def _finish_run(tenant: str, agent_run_id: int | None, status: str, error: str | None = None) -> None:
    if agent_run_id is None:
        return
    try:
        db.finish_agent_run(tenant, agent_run_id, status, error)
    except Exception as exc:
        log.warning("Agentenlauf-Tracking (Ende) fehlgeschlagen: %s", exc)


def _fail(tenant: str, task_id: int, reason: str, agent_run_id: int | None = None) -> None:
    log.error("Task %s fehlgeschlagen: %s", task_id, reason)
    try:
        db.write_failed(tenant, task_id, reason)
    except Exception as exc:
        log.error("Fehler beim Schreiben des Fehlerstatus für Task %s: %s", task_id, exc)
    _finish_run(tenant, agent_run_id, "error", reason)
