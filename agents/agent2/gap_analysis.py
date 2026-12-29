"""
Agent 2 – Gap-Analyse-Stufe (Issue #110).
Eigener, dedizierter LLM-Aufruf pro gecrawltem Konkurrenten: strukturierte Analyse statt
rohem Text-Auszug. Bewusst getrennt vom Hauptcontent-Aufruf in Agent 3 (Konzept-Diskussion
2026-07-05, Option B) -- der Analyst-Prompt bekommt NUR den Konkurrenzinhalt, KEINEN Zugriff
auf eigene Produktdaten, um eine Vermischung von "was sagt die Konkurrenz" und "was sagen wir"
von vornherein auszuschliessen.
"""

import logging

import dify

log = logging.getLogger("agent2.gap_analysis")

SYSTEM_PROMPT = """Du bist ein SEO-Analyst. Du bekommst den Inhalt EINER Konkurrenzseite zu \
einem Ziel-Keyword, deren Google-Ranking-Position und eine Prioritaets-Einstufung.

Deine Aufgabe ist AUSSCHLIESSLICH die Analyse -- du schreibst KEINEN Produkttext und hast \
KEINEN Zugriff auf eigene Produktdaten.

Extrahiere aus dem gelieferten Inhalt:
1. Seitentyp: "kategorie", "blog" oder "produkt"
2. Behandelte Unterthemen/Fragen (Liste, so konkret wie moeglich)
3. Haeufig wiederkehrende Fachbegriffe (semantisches Feld, als Liste)
4. NUR falls Seitentyp = "produkt": welche Produkteigenschaften werden hervorgehoben (Liste, \
sonst leere Liste)
5. Intent-Einordnung: "transaktional", "informationell" oder "gemischt"

{priority_instruction}

Gib das Ergebnis NUR als JSON-Objekt zurueck, keine Erklaerung drumherum:
{{
  "seitentyp": "kategorie|blog|produkt",
  "gefundene_unterthemen": ["...", "..."],
  "semantisches_feld": ["...", "..."],
  "produkt_spezifische_insights": ["..."],
  "intent": "transaktional|informationell|gemischt",
  "einordnung": "Kurzer Satz: was macht diese Seite inhaltlich aus"
}}"""

# Verstaerkte Anweisung nur bei Konkurrenten, die wir explizit als relevant markiert haben
# (kuratiert vom Nutzer und/oder in der echten SERP bestaetigt, siehe Issue #109) -- fuer
# reine SERP-Zufallstreffer reicht die neutrale Themen-Extraktion.
_PRIORITY_INSTRUCTIONS = {
    "bestätigt": (
        "WICHTIG: Dieser Konkurrent wurde als besonders relevant eingestuft (manuell "
        "kuratiert UND aktuell in der echten Google-Suche bestätigt). Arbeite zusätzlich "
        "explizit und konkret heraus: WAS MACHT DIESER KONKURRENT INHALTLICH BESSER ALS "
        "üblich? Sei kritisch und spezifisch, keine Floskeln."
    ),
    "kuratiert": (
        "WICHTIG: Dieser Konkurrent wurde von uns manuell als echter, relevanter "
        "Wettbewerber eingetragen. Arbeite zusätzlich explizit heraus: WAS MACHT DIESER "
        "KONKURRENT INHALTLICH BESSER ALS üblich? Sei kritisch und spezifisch."
    ),
}


def analyze_competitor(competitor: dict, keyword: str) -> dict | None:
    """Fuehrt die Gap-Analyse fuer einen einzelnen, bereits gecrawlten Konkurrenten aus.
    None bei fehlendem Content oder LLM-Fehler -- best effort, blockiert Agent 2 nie."""
    content = competitor.get("content")
    if not content:
        return None

    headings = content.get("headings") or []
    h_text = "\n".join(f"{h['level'].upper()}: {h['text']}" for h in headings if h.get("text"))
    body = content.get("body_text") or ""

    user_prompt = (
        f"Ziel-Keyword: {keyword}\n"
        f"Konkurrenz-URL: {competitor.get('url')}\n"
        f"Google-Position: {competitor.get('position') or 'unbekannt'}\n\n"
        f"# Ueberschriften-Struktur\n{h_text or '(keine)'}\n\n"
        f"# Seiteninhalt\n{body or '(kein Text extrahiert)'}"
    )

    priority_instruction = _PRIORITY_INSTRUCTIONS.get(competitor.get("priority", ""), "")
    system_prompt = SYSTEM_PROMPT.format(priority_instruction=priority_instruction)

    try:
        resp = dify.call_workflow(system_prompt, user_prompt)
        return dify.parse_llm_json(resp)
    except Exception as exc:
        log.warning("Gap-Analyse fuer %s fehlgeschlagen: %s", competitor.get("competitor"), exc)
        return None


# ---------------------------------------------------------------------------
# Synthese-Stufe (Nutzer-Feedback 2026-07-15): aggregiert die bereits fertigen
# Einzelanalysen und spiegelt sie GEZIELT gegen unseren eigenen Content -- bewusst ein
# eigener, nachgelagerter Schritt statt analyze_competitor() zu erweitern, damit die
# Einzelanalyse pro Konkurrent weiterhin "blind" gegenueber eigenem Content bleibt
# (Konzept-Entscheidung 2026-07-05, siehe Modul-Docstring oben).
# ---------------------------------------------------------------------------

SYNTHESIS_SYSTEM_PROMPT = """Du bist ein SEO-Analyst. Du bekommst die bereits fertigen \
inhaltlichen Analysen mehrerer Konkurrenzseiten zu einem Ziel-Keyword (Unterthemen, \
Fachbegriffe, Intent) UND die Ueberschriften-Struktur sowie den Inhalt unserer eigenen Seite \
zum selben Keyword.

Deine Aufgabe: vergleiche BEIDE Seiten und identifiziere konkret:
1. fehlende_unterthemen: Unterthemen die MEHRERE Konkurrenten behandeln, unsere Seite aber \
NICHT (oder nur oberflaechlich) -- das ist die eigentliche Content-Luecke.
2. eigene_staerken: Unterthemen/Aspekte die UNSERE Seite behandelt, die Konkurrenten NICHT \
haben -- unsere Alleinstellungsmerkmale.
3. einordnung: EIN kurzer, konkreter Satz zum wahrscheinlichsten Grund warum die Konkurrenten \
aktuell besser ranken (z.B. Themenabdeckung, Content-Tiefe, Vertrauenssignale wie \
Zertifizierungen). NUR wenn aus dem Material tatsaechlich ableitbar -- keine Floskeln, keine \
Spekulation ohne Anhaltspunkt im Material. Ist nichts Konkretes erkennbar, sag das ehrlich \
("kein klarer Unterschied im vorliegenden Material erkennbar").

Gib das Ergebnis NUR als JSON-Objekt zurueck, keine Erklaerung drumherum:
{
  "fehlende_unterthemen": ["...", "..."],
  "eigene_staerken": ["...", "..."],
  "einordnung": "..."
}"""


def synthesize_gaps(competitors: list[dict], own_headings: list[dict], own_body_text: str, keyword: str) -> dict | None:
    """Ein einzelner Call ueber ALLE bereits analysierten Konkurrenten hinweg (nicht pro
    Konkurrent) -- fasst die Einzelanalysen zusammen und spiegelt sie gegen unseren eigenen
    Content. None wenn keine Konkurrenten-Analysen vorliegen oder der LLM-Call fehlschlaegt
    (best effort, blockiert Agent 2 nie, wie analyze_competitor())."""
    analyzed = [c for c in competitors if c.get("gap_analysis")]
    if not analyzed:
        return None

    competitor_summaries = []
    for c in analyzed:
        g = c["gap_analysis"]
        competitor_summaries.append(
            f"- {c.get('competitor')} (Prioritaet: {c.get('priority')}, Position: {c.get('position') or 'unbekannt'})\n"
            f"  Unterthemen: {', '.join(g.get('gefundene_unterthemen') or []) or '(keine)'}\n"
            f"  Fachbegriffe: {', '.join(g.get('semantisches_feld') or []) or '(keine)'}\n"
            f"  Einordnung: {g.get('einordnung') or '(keine)'}"
        )

    own_h_text = "\n".join(f"{h['level'].upper()}: {h['text']}" for h in (own_headings or []) if h.get("text"))

    user_prompt = (
        f"Ziel-Keyword: {keyword}\n\n"
        f"# Konkurrenz-Analysen ({len(analyzed)})\n" + "\n".join(competitor_summaries) + "\n\n"
        f"# Unsere eigene Seite — Ueberschriften-Struktur\n{own_h_text or '(keine)'}\n\n"
        f"# Unsere eigene Seite — Inhalt\n{own_body_text or '(kein Text extrahiert)'}"
    )

    try:
        resp = dify.call_workflow(SYNTHESIS_SYSTEM_PROMPT, user_prompt)
        return dify.parse_llm_json(resp)
    except Exception as exc:
        log.warning("Content-Gap-Synthese fehlgeschlagen: %s", exc)
        return None
