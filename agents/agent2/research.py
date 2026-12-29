"""
Agent 2 – Keyword-Analyse aus briefing_data.
Clustering basiert auf GSC-Daten (Agent 1 Output). DataForSEO-Keyword-Rankings werden von
Agent 1 mitgeliefert (Issue #153, Nachfolger von Issue #34/XOVI) -- fuer die Primaer-Keyword-
Aufloesung/-Validierung genutzt (UX-Feedback: schlechtes/fehlendes Keyword macht die
Konkurrenzanalyse in main.py::_enrich_with_competitors() wertlos). Konkurrenten-Analyse
(Issue #35, optional) passiert separat in agents/agent2/main.py nach diesem Analyse-Schritt.
"""


def _classify_position(pos: float | None) -> str:
    if pos is None:
        return "unknown"
    if pos <= 3:
        return "top3"
    if pos <= 10:
        return "page1"
    if pos <= 20:
        return "striking_distance"
    return "low"


def _match_keyword(keywords: list[dict], text: str) -> dict | None:
    for kw in keywords:
        if (kw.get("keyword") or "").lower() == text.lower():
            return kw
    return None


def _enrich_with_dataforseo(keywords: list[dict], dfs_list: list[dict]) -> None:
    """Reichert jedes Keyword-Dict in-place mit echten DataForSEO-Werten an (Issue #156) --
    vorher flossen search_volume/competition nur ins Primaer-Keyword (siehe analyze()), alle
    anderen Listen (striking_distance, longtail_cluster, ...) blieben ohne echte Zahlen und
    hatten dadurch keinen Einfluss auf die Recherche/den Agent-3-Prompt."""
    if not dfs_list:
        return
    for kw in keywords:
        if not kw.get("keyword"):
            continue
        hit = _match_keyword(dfs_list, kw["keyword"])
        if hit:
            kw["search_volume"] = hit.get("search_volume")
            kw["keyword_difficulty"] = hit.get("keyword_difficulty")
            kw["competition"] = hit.get("competition")


def _find_primary_keyword(
    keywords: list[dict],
    target_keyword: str | None,
    opportunity_keyword: str | None,
    dataforseo_keywords: list[dict],
) -> tuple[dict | None, str]:
    """Primär-Keyword-Auflösung (UX-Feedback 2026-07-13), Priorität:
    1. target_keyword    -- vom Nutzer manuell auf der Aufgabe gesetzt (task_detail.html),
                             hoechste Prioritaet, auch wenn GSC dafuer noch keine Historie hat.
    2. opportunity_keyword -- aus der SEO-Opportunity, die zur Aufgabe gefuehrt hat.
    3. GSC-Keyword mit den meisten Impressionen.
    4. DataForSEO-Keyword mit dem hoechsten Suchvolumen -- letzter Ausweg fuer brandneue Seiten
       ohne GSC-Historie und ohne Opportunity/manuelles Keyword. Wird als 'dataforseo_suggested'
       markiert, kein bestaetigtes Nutzer-Keyword.

    Rückgabe: (keyword_dict | None, source), source in
    {"manual","opportunity","gsc","dataforseo_suggested","none"}.
    """
    if target_keyword:
        hit = _match_keyword(keywords, target_keyword)
        if hit:
            return hit, "manual"
        return {
            "keyword": target_keyword,
            "position": None,
            "impressions": None,
            "clicks": None,
            "ctr": None,
            "tier": "unknown",
        }, "manual"

    if opportunity_keyword:
        hit = _match_keyword(keywords, opportunity_keyword)
        if hit:
            return hit, "opportunity"

    if keywords:
        return max(keywords, key=lambda k: k.get("impressions") or 0), "gsc"

    if dataforseo_keywords:
        best = max(dataforseo_keywords, key=lambda k: k.get("search_volume") or 0)
        if best.get("search_volume"):
            return {
                "keyword": best.get("keyword"),
                "position": best.get("position"),
                "impressions": None,
                "clicks": None,
                "ctr": None,
                "tier": "unknown",
                "search_volume": best.get("search_volume"),
            }, "dataforseo_suggested"

    return None, "none"


def analyze(briefing_data: dict, target_keyword: str | None = None) -> dict:
    """
    Analysiert briefing_data von Agent 1 und liefert strukturierte SEO-Recherche.

    Input:  briefing_data (cf_tasks.briefing_data), target_keyword (cf_tasks.target_keyword,
            manuelles Nutzer-Override -- UX-Feedback 2026-07-13)
    Output: research_data (→ cf_tasks.seo_research_data)
    """
    seo_ctx = briefing_data.get("seo_context") or {}
    live = briefing_data.get("live_content") or {}
    custom_prompt = briefing_data.get("custom_prompt") or ""

    all_keywords: list[dict] = seo_ctx.get("all_keywords") or []
    opportunity_keyword: str | None = seo_ctx.get("primary_keyword")
    dataforseo_kw_list: list[dict] = seo_ctx.get("dataforseo_keywords") or []

    # --- Keyword-Klassifizierung ---
    classified: list[dict] = []
    for kw in all_keywords:
        pos = kw.get("position")
        classified.append(
            {
                "keyword": kw.get("keyword"),
                "position": pos,
                "impressions": kw.get("impressions"),
                "clicks": kw.get("clicks"),
                "ctr": kw.get("ctr"),
                "tier": _classify_position(pos),
            }
        )
    _enrich_with_dataforseo(classified, dataforseo_kw_list)

    striking = [k for k in classified if k["tier"] == "striking_distance"]
    page1 = [k for k in classified if k["tier"] in ("top3", "page1")]
    low = [k for k in classified if k["tier"] == "low"]

    # --- Primär-Keyword + Quelle (manual/opportunity/gsc/dataforseo_suggested/none) ---
    primary, primary_source = _find_primary_keyword(classified, target_keyword, opportunity_keyword, dataforseo_kw_list)

    # --- DataForSEO-Suchvolumen-Abgleich (UX-Feedback 2026-07-13, urspruenglich XOVI): erkennt
    # ein schlecht gewaehltes Keyword (0 Suchvolumen) und reichert das Primaer-Keyword mit
    # echtem Suchvolumen/Wettbewerb an, wo GSC das gar nicht kennt. ---
    keyword_warning = None
    if primary and primary.get("keyword"):
        dfs_hit = _match_keyword(dataforseo_kw_list, primary["keyword"])
        if dfs_hit:
            primary.setdefault("search_volume", dfs_hit.get("search_volume"))
            primary.setdefault("competition", dfs_hit.get("competition"))
            primary.setdefault("keyword_difficulty", dfs_hit.get("keyword_difficulty"))
            if (dfs_hit.get("search_volume") or 0) == 0:
                keyword_warning = (
                    f'DataForSEO zeigt für „{primary["keyword"]}“ ein Suchvolumen von 0 — '
                    f"vermutlich kein sinnvolles Ziel-Keyword."
                )
        elif primary_source == "manual":
            keyword_warning = (
                f'Für das manuell gesetzte Ziel-Keyword „{primary["keyword"]}“ liegen keine '
                f"DataForSEO-Daten vor (weder Suchvolumen noch Konkurrenz-Ranking) — Recherche "
                f"wird trotzdem versucht, ist aber ungeprüft."
            )

    # --- Longtail-Cluster: Keywords die das Primär-Keyword enthalten ---
    longtails: list[dict] = []
    if primary and primary.get("keyword"):
        root = primary["keyword"].lower()
        longtails = [
            k for k in classified if k["keyword"] and root in k["keyword"].lower() and k["keyword"].lower() != root
        ]

    # --- Keyword-Lücken: hohe Impressionen, niedrige CTR ---
    ctr_leaks = [
        k
        for k in classified
        if (k.get("impressions") or 0) > 100
        and (k.get("ctr") or 0) < 0.02
        and k["tier"] in ("page1", "striking_distance")
    ]

    # --- Aktuelle Live-Seite: Headings auswerten ---
    headings_h1 = [h["text"] for h in (live.get("headings") or []) if h.get("level") == "h1"]
    headings_h2 = [h["text"] for h in (live.get("headings") or []) if h.get("level") == "h2"]

    # Issue #119 Punkt 4: optimization_goal ist Freitext-Prosa aus der urspruenglichen
    # SEO-Opportunity (agents/agent1/main.py) und nennt darin das damalige Opportunity-Keyword
    # woertlich (z.B. "Position 10 -> Ziel Top 5 anvisieren. Keyword: 'autostahl'."). Ueberschreibt
    # der Nutzer spaeter target_keyword, wird dieser Text nie neu generiert -- die Zahlen/das
    # Keyword im Fliesstext wuerden dann zum tatsaechlich verwendeten Primaer-Keyword nicht mehr
    # passen. Keine Textmanipulation der Prosa (zu fragil), stattdessen expliziten Hinweis anhaengen.
    optimization_goal = seo_ctx.get("optimization_goal")
    if primary_source == "manual" and opportunity_keyword and primary and primary.get("keyword") != opportunity_keyword:
        override_note = (
            f'Hinweis: Ziel-Keyword wurde manuell auf „{primary["keyword"]}“ geändert '
            f"(ursprünglich: „{opportunity_keyword}“) — der Text oben bezieht sich noch auf "
            f"das ursprüngliche Keyword."
        )
        optimization_goal = f"{optimization_goal} {override_note}" if optimization_goal else override_note

    return {
        "primary_keyword": primary,
        "primary_keyword_source": primary_source,
        "keyword_warning": keyword_warning,
        "striking_distance": striking[:10],
        "page1_keywords": page1[:10],
        "low_keywords": low[:10],
        "longtail_cluster": longtails[:15],
        "ctr_leaks": ctr_leaks[:10],
        "current_h1": headings_h1,
        "current_h2": headings_h2[:10],
        "optimization_goal": optimization_goal,
        "opportunity_type": seo_ctx.get("reason"),
        "custom_prompt": custom_prompt or None,
        # dataforseo_keywords: von Agent 1 in briefing_data.seo_context befuellt
        # (Issue #153, Nachfolger von Issue #34/XOVI).
        "dataforseo_keywords": seo_ctx.get("dataforseo_keywords"),
        # competitors: nur befuellt wenn cf_tasks.analyze_competitors=true - siehe
        # agents/agent2/main.py::_enrich_with_competitors() (Issue #35).
        "competitors": None,
        # term_context: unconditional befuellt (best effort) - siehe
        # agents/agent2/main.py::_enrich_with_term_context() (Issue #52).
        "term_context": None,
        # ai_visibility: unconditional befuellt (best effort, reiner DB-Read) - siehe
        # agents/agent2/main.py::_enrich_with_ai_visibility() (Issue #192).
        "ai_visibility": None,
        # search_intent: unconditional befuellt (best effort, reiner DB-Read) - siehe
        # agents/agent2/main.py::_enrich_with_search_intent() (Issue #211).
        "search_intent": None,
        "data_sources": {
            "gsc_keywords_count": len(all_keywords),
            "dataforseo_keywords_count": len(dataforseo_kw_list),
        },
    }
