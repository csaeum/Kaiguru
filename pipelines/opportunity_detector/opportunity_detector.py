"""
SEO-Opportunity-Detector: erkennt locale-spezifische Optimierungspotenziale aus dem DWH
und schreibt sie in <tenant>_cf.cf_seo_opportunities, fuer jeden aktiven Mandanten
(Issue #158 Baustein 5). Reine DB-zu-DB-Analyse ohne externe API -- braucht deshalb kein
Credential aus shared.tenant_credentials, laeuft fuer JEDEN aktiven Mandanten unbedingt
(ein Mandant ohne GSC-/Matomo-/Sitecrawl-Daten liefert einfach 0 Opportunities).

Erkannte Typen:
  striking_distance  — Position 5–20, ≥100 Impressionen (28 Tage)
  ctr_leak           — Position ≤10, ≥200 Impressionen, CTR <1% (28 Tage)
  cannibalization    — ≥2 URLs fuer dasselbe Keyword, ≥50 Impressionen (28 Tage)
  blog_decline       — Matomo: >30% Besuchsrueckgang ueber 60 Tage
  informational_gap  — Issue #53: GSC-Suchanfrage mit Frage-Muster (informationelle
                        Intention), aktuell rankende URL ist kein Blogartikel
  orphan_page        — Issue #116 (Wiederkehr von Issue #51, dort wegen 635
                        unhandhabbaren Zeilen am 2026-07-13 entfernt): Seite ohne
                        eingehenden internen Link UND ohne fremden Canonical-Tag (kein
                        Canonical ODER self-referencing, normalisiert verglichen ueber
                        demo.normalize_url()). Seiten mit fremdem Canonical haben
                        ihre Linkkraft bereits abgetreten und bleiben nur im
                        App-Seite "Technisches SEO" sichtbar, nicht als
                        Opportunity.
  broken_link        — Issue #151 Teil 2: externer Link, den der letzte woechentliche
                        Sitecrawl-Lauf tatsaechlich abgerufen und dabei einen Fehler
                        bekommen hat (site_broken_external_links). Interne kaputte Links
                        sind bereits vollstaendig ueber die site_pages-Whitelist in
                        Agent 4 abgedeckt (agents/agent4/checks.py Punkt 10), kein
                        eigener Opportunity-Typ dafuer noetig.
  ai_citation_gap    — Issue #192: fuer ein Keyword wird laut letzter woechentlicher
                        LLM-Mentions-Pruefung (dataforseo_ai_citations) ein Konkurrent
                        in KI-Antworten (Google AI Overview/ChatGPT) zitiert, die eigene
                        Domain nicht. URL kommt aus dataforseo_keywords (letzte bekannte
                        eigene Ranking-URL fuer dasselbe Keyword/Sales-Channel).
  competitor_keyword_gap — Issue #207: Keyword aus dataforseo_keyword_gaps (#206), fuer das
                        ein Konkurrent in Top-20 rankt und das >= 100 Suchvolumen hat, die
                        eigene Domain aber NIE gelistet ist. URL = beste Konkurrenz-Ranking-URL
                        (Referenz; pro Keyword eindeutig -> eine Board-Karte je Gap).
                        priority-Spalte wird gesetzt: high = Konkurrent Top-10,
                        medium = Suchvolumen >= 250, low = Rest.
  ai_visibility_gap  — Issue #188: Seite mit hohem menschlichem Traffic, die KI-Chatbots laut
                        Matomo BotTracking kaum/nie zitieren (matomo_ai_page_discrepancy,
                        favoured_by='human'). discrepancy_score ist ein Rolling-90-Tage-
                        Snapshot (siehe Migration 86) -- kein Zeitreihen-Feld, wird bei jedem
                        Pipeline-Lauf komplett ueberschrieben. Schwellenwerte aktuell
                        vorlaeufig, siehe Konstanten unten.

priority_score (Issue #165): einheitlicher 0-100-Score ueber ALLE obigen Typen, zusaetzlich zur
bereits bestehenden qualitativen priority-Spalte (die bleibt unveraendert bestehen, siehe
competitor_keyword_gap oben). Wird direkt in jedem detect_*() berechnet -- jeder Detektor hat
die noetigen Rohwerte (Position, CTR, Rueckgangsstaerke, Konkurrenzsignale ...) bereits lokal
vorliegen, bevor das Zeilen-Tupel gebaut wird, ein Zurueckrechnen aus den generischen
gespeicherten Spalten ist nicht noetig. Formel: score = impact (0-60, log-skalierte
Volumengroesse je Typ, siehe IMPACT_CAP) + severity (0-40, typ-spezifisches
"wie schlimm/wie nah dran"-Signal) + kd_bonus (0-10, additiv, nur bei Typen mit echtem
Ziel-Keyword UND bekannter DataForSEO keyword_difficulty -- die ist bei diesem Datenbestand nur
bei ~6% der Keywords bekannt, 0 bedeutet "unbekannt" nicht "trivial", siehe
docs/ -> DataForSEO -- deshalb bewusst additiver Bonus statt Hauptfaktor, No-Op
fuer die grosse Mehrheit der Zeilen). own_visibility_index (#154) bewusst NICHT eingebaut: ist
ein Channel-weiter Tages-/Wochen-Schnappschuss, kein Pro-URL-Signal, wuerde die Formel unsauber
koppeln -- Issue erlaubt das nur "sobald verfuegbar" als spaetere Ergaenzung, keine Pflicht.
Volle Formel + alle Konstanten je Typ: docs/datamodel.md -> cf_seo_opportunities.

Reine Monitoring-Schnappschuesse (kein eigener opportunity_type, keine pro-URL-Aufgabe):
  filter_url_history — Issue #169: Crawl-Budget-Management. Query-Parameter-URLs
                        ("?" im URL) sowohl im eigenen Sitecrawl (site_pages) als auch
                        unabhaengig davon in Googles bekannten/indexierten URLs
                        (gsc_page_metrics) je Sales-Channel. Empirisch verifiziert
                        (2026-09-12, siehe docs/ -> Shopware): Shopwares
                        Filter-Widget erzeugt keine echten <a href>-Filter-Links (rein
                        AJAX-basiert), sitecrawl_filter_count bleibt daher strukturell
                        nahe 0 -- die eigentliche Frage ist, ob Google ueber einen
                        anderen Weg trotzdem Filter-/Parameter-URLs kennt.

Uebersprungen (Phase 2):
  blog_outdated      — benoetigt Sulu REST API
  new_content        — benoetigt externe Keyword-Recherche

Automatisches Schliessen (Issue #380): eine 'new'-Opportunity, die bei 2 aufeinanderfolgenden
neuen Datenstaenden ihrer Quelle fehlt, wird 'resolved'; taucht sie wieder auf, geht sie zurueck
auf 'new'. Datenstand je Typ und Schutz vor Fehllaeufen: SOURCE_DATE_SQL, resolve_missing().

Laeuft taeglich um 07:00 (nach GSC 06:00 + Matomo 06:40).
"""

import math
import sys
from datetime import date, timedelta

from psycopg2.extras import execute_values

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402

from cron_status import track  # noqa: E402

CHANNEL_TO_LOCALE = {
    "de": "de-DE",
    "at": "de-AT",
    "ch": "de-CH",
    "international": "en-INT",
    "fr": "fr-FR",
}

LOCALE_TO_CHANNEL = {locale: channel for channel, locale in CHANNEL_TO_LOCALE.items()}


def tenant_channels(cur, tenant: str) -> list[str]:
    """Sales-Channels, die der Mandant wirklich hat (Issue #489): die Zeilen seiner cf_locale_map,
    begrenzt auf bekannte Maerkte. Ist die Karte leer oder fehlt sie, gelten alle bekannten Maerkte
    (wie in der App), damit ein halb eingerichteter Mandant nicht stumm ohne Schnappschuss bleibt.
    Ohne das schreiben die Verlaufs-Schnappschuesse fuer einen Ein-Markt-Mandanten Nullzeilen fuer
    Maerkte, die er gar nicht hat."""
    cur.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_schema = %s AND table_name = 'cf_locale_map'",
        (f"{tenant}_cf",),
    )
    if cur.fetchone() is None:
        return list(CHANNEL_TO_LOCALE)
    cur.execute(f"SELECT locale FROM {tenant}_cf.cf_locale_map")
    own = {LOCALE_TO_CHANNEL[row[0]] for row in cur.fetchall() if row[0] in LOCALE_TO_CHANNEL}
    return [channel for channel in CHANNEL_TO_LOCALE if channel in own] or list(CHANNEL_TO_LOCALE)


STRIKING_MIN_POSITION = 5.0
STRIKING_MAX_POSITION = 20.0
STRIKING_MIN_IMPRESSIONS = 100

CTR_LEAK_MAX_POSITION = 10.0
CTR_LEAK_MIN_IMPRESSIONS = 200
CTR_LEAK_MAX_CTR = 0.01

CANNIBALIZATION_MIN_URLS = 2
CANNIBALIZATION_MIN_IMPRESSIONS = 50

BLOG_DECLINE_MIN_OLDER_VISITS = 10
BLOG_DECLINE_THRESHOLD = 0.30

# Deutsche Frage-Woerter fuer informationelle Suchintention (Issue #53). Live an echten
# GSC-Queries gemessen (u.a. "was ist naturstahl", "wie wird stahl hergestellt") - alle
# aktuell auf Kategorieseiten (/k/...) landend statt auf einem Blogartikel.
INFORMATIONAL_QUESTION_PATTERN = r"^(wie|was|welche[rsn]?|warum|wieso|weshalb|wo|wer|wieviel)\s"
INFORMATIONAL_MIN_IMPRESSIONS = 20
# Blog-Artikel liegen unter /stahlmagazin/ (siehe cf_crawl_selectors, Issue #48/#71) -
# rankt bereits ein Blogartikel fuer die Frage, ist das kein Gap.
BLOG_URL_SEGMENT = "/stahlmagazin/"

# Fenster fuer verwaiste Seiten und die Filter-URL-Historie. Nicht aendern ohne die Trend-Snapshots
# (orphan_history, filter_url_history) neu zu bewerten: andere Fenster sind nicht vergleichbar.
GSC_WINDOW_DAYS = 28
# Fenster fuer die Content-Detektoren (Striking Distance, CTR-Leck, Kannibalisierung,
# Informationsluecke). 28 Tage liefert bei einem Shop dieser Groesse zu wenige Impressionen je
# Seite/Suchanfrage: gemessen mit der vollen GSC-Historie 18 statt 92 Striking-Funde (>= 100
# Impressionen, Position 5-20) und 3 statt 27 CTR-Lecks.
GSC_CONTENT_WINDOW_DAYS = 90
MATOMO_PERIOD_DAYS = 30

# competitor_keyword_gap (Issue #207) -- liest dataforseo_keyword_gaps (#206).
GAP_MAX_COMPETITOR_POSITION = 20  # Konkurrent muss mindestens Top-20 stehen
GAP_MIN_SEARCH_VOLUME = 100  # Keyword muss mindestens dieses Suchvolumen haben
GAP_HIGH_MAX_POSITION = 10  # Konkurrent Top-10 -> Prio hoch
GAP_MEDIUM_MIN_VOLUME = 250  # sonst: hohes Suchvolumen -> Prio mittel (Rest -> niedrig)

# ai_visibility_gap (Issue #188) -- VORLAEUFIGE Schwellenwerte, gemessen VOR dem Fix des
# KI-Tracking-Plugins wsc_swplugin_datalayerga4matomo (siehe docs/). Nach
# Eintreffen frischer Daten (ca. 2026-09-15) anhand echter Zahlen nachjustieren.
AI_VISIBILITY_MIN_HUMAN_VIEWS = 10  # Rauschfilter bei Kleinst-Traffic
AI_VISIBILITY_MIN_DISCREPANCY_SCORE = 70

# ---------------------------------------------------------------------------
# priority_score (Issue #165) -- siehe Modul-Docstring fuer die Formel-Begruendung.
# ---------------------------------------------------------------------------
IMPACT_MAX = 60
SEVERITY_MAX = 40
KD_BONUS_MAX = 10

# Wert, ab dem ein Typ die volle impact-Punktzahl (IMPACT_MAX) erreicht -- log-skaliert, damit
# ein einzelner Ausreisser (z.B. eine Startseite mit 50.000 Impressionen) nicht alle anderen
# Zeilen desselben Typs auf nahe 0 staucht.
IMPACT_CAP = {
    "striking_distance": 2000,  # impressions
    "ctr_leak": 2000,  # impressions
    "cannibalization": 1000,  # impressions
    "blog_decline": 500,  # visits_older (Matomo-Baseline vor dem Rueckgang)
    "informational_gap": 1000,  # impressions
    "orphan_page": 500,  # GSC-impressions der letzten GSC_WINDOW_DAYS (0 fuer eine
    # wirklich unsichtbare Waisenseite)
    "ai_citation_gap": 1000,  # search_volume
    "competitor_keyword_gap": 1000,  # search_volume
    "ai_visibility_gap": 500,  # unique_human_pageviews
    # broken_link hat kein Volumensignal -- eigener fester impact-Wert, siehe
    # detect_broken_external_links().
}


def _impact(value, cap: int) -> int:
    """0-60-Punkte-Komponente, log-skaliert auf den typ-spezifischen Cap. `value` und `cap`
    duerfen numeric/Decimal sein (aus psycopg2), werden hier zu float normalisiert."""
    if not value or float(value) <= 0:
        return 0
    v = float(value)
    return round(min(1.0, math.log10(1 + v) / math.log10(1 + cap)) * IMPACT_MAX)


def _clamp_score(raw: float) -> int:
    return max(0, min(100, round(raw)))


def load_keyword_difficulty(cur, tenant: str) -> dict[tuple[str, str], int]:
    """Letzte bekannte DataForSEO keyword_difficulty je (sales_channel, lower(keyword)) --
    einmal pro Lauf geladen, nicht pro Opportunity-Zeile (waere sonst N Einzel-Queries). 0
    bedeutet bei DataForSEO "unbekannt", nicht "trivial" (docs/ -> DataForSEO)
    -- deshalb hier bereits ausgefiltert, kd_bonus() muss den Fall dann nicht mehr behandeln."""
    cur.execute(f"""
        SELECT DISTINCT ON (sales_channel, lower(keyword))
            sales_channel, lower(keyword) AS keyword, keyword_difficulty
        FROM {tenant}.dataforseo_keywords
        WHERE keyword_difficulty IS NOT NULL AND keyword_difficulty > 0
        ORDER BY sales_channel, lower(keyword), date DESC
    """)
    return {(channel, keyword): kd for channel, keyword, kd in cur.fetchall()}


def _kd_bonus(kd_map: dict[tuple[str, str], int], channel: str, keyword: str | None) -> int:
    """0-10-Punkte-Bonus: leichteres Keyword (niedrige Difficulty) -> groesserer Bonus. No-Op
    (0), wenn kein Keyword vorhanden ist oder DataForSEO dafuer keine Difficulty kennt (aktuell
    ~94% der Zeilen) -- additiver Bonus, kein Hauptfaktor der Formel."""
    if not keyword:
        return 0
    kd = kd_map.get((channel, keyword.lower()))
    if kd is None:
        return 0
    return round((100 - kd) / 100 * KD_BONUS_MAX)


def upsert_opportunities(cur, tenant: str, rows: list[tuple], checked: date | None = None) -> int:
    """
    rows: (tenant, locale, opportunity_type, url, keyword, avg_position,
           impressions, ctr, source_date, optimization_goal[, priority[, priority_score]])

    Das 11. Element (priority: 'high'|'medium'|'low'|None) und das 12. Element (priority_score:
    0-100|None, Issue #165) sind optional -- kuerzere Tupel werden hier auf priority=NULL bzw.
    priority_score=NULL aufgefuellt.

    checked (Issue #380): Datenstand der Quelle dieses Typs, siehe SOURCE_DATE_SQL. Jede
    gefundene Opportunity gilt damit als geprueft, ihr Fehl-Zaehler wird zurueckgesetzt, und eine
    bereits geschlossene ('resolved') geht zurueck auf 'new'.
    """
    if not rows:
        return 0
    rows = [r if len(r) >= 11 else (*r, None) for r in rows]
    rows = [r if len(r) == 12 else (*r, None) for r in rows]
    rows = [(*r, checked) for r in rows]
    execute_values(
        cur,
        f"""
        INSERT INTO {tenant}_cf.cf_seo_opportunities
            (tenant, locale, opportunity_type, url, keyword, avg_position,
             impressions, ctr, source_date, optimization_goal, priority, priority_score,
             checked_source_date, last_detected_at)
        VALUES %s
        ON CONFLICT (url, keyword, opportunity_type, locale) DO UPDATE SET
            avg_position        = EXCLUDED.avg_position,
            impressions         = EXCLUDED.impressions,
            ctr                 = EXCLUDED.ctr,
            source_date         = EXCLUDED.source_date,
            optimization_goal   = EXCLUDED.optimization_goal,
            priority            = EXCLUDED.priority,
            priority_score      = EXCLUDED.priority_score,
            status              = 'new',
            resolved_at         = NULL,
            missed_runs         = 0,
            checked_source_date = EXCLUDED.checked_source_date,
            last_detected_at    = EXCLUDED.last_detected_at,
            updated_at          = clock_timestamp()
        WHERE {tenant}_cf.cf_seo_opportunities.status IN ('new', 'resolved')
    """,
        rows,
        template="(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, clock_timestamp())",
        page_size=500,
    )
    return len(rows)


# ---------------------------------------------------------------------------
# Automatisches Schliessen (Issue #380)
# ---------------------------------------------------------------------------
# Datenstand je Typ: gezaehlt wird ein Fehlen nur, wenn die Quelle seit der letzten Pruefung
# neuere Daten hat. Der Detektor laeuft taeglich, Sitecrawl und DataForSEO kommen aber nur
# woechentlich -- sonst schloesse ein kaputter Link schon 2 Tage nach einem neuen Crawl statt nach
# 2 Crawls. broken_link haengt bewusst am Crawl (site_pages), nicht an site_broken_external_links:
# sind alle Links repariert, ist diese Tabelle leer und haette keinen Datenstand.
SOURCE_DATE_SQL = {
    "striking_distance": "SELECT max(date) FROM {tenant}.gsc_page_queries",
    "ctr_leak": "SELECT max(date) FROM {tenant}.gsc_page_queries",
    "cannibalization": "SELECT max(date) FROM {tenant}.gsc_page_queries",
    "informational_gap": "SELECT max(date) FROM {tenant}.gsc_page_queries",
    "blog_decline": "SELECT max(date) FROM {tenant}.matomo_landingpages",
    "orphan_page": "SELECT max(crawled_at)::date FROM {tenant}.site_pages",
    "broken_link": "SELECT max(crawled_at)::date FROM {tenant}.site_pages",
    "ai_citation_gap": "SELECT max(date) FROM {tenant}.dataforseo_ai_citations",
    "competitor_keyword_gap": "SELECT max(detected_at)::date FROM {tenant}.dataforseo_keyword_gaps",
    "ai_visibility_gap": "SELECT max(computed_on) FROM {tenant}.matomo_ai_page_discrepancy",
}

# Neue Datenstaende in Folge ohne Fund, ab denen eine Opportunity geschlossen wird
RESOLVE_AFTER_MISSES = 2


def source_date(cur, tenant: str, opportunity_type: str) -> date | None:
    cur.execute(SOURCE_DATE_SQL[opportunity_type].format(tenant=tenant))
    row = cur.fetchone()
    return row[0] if row else None


def resolve_missing(
    cur, tenant: str, opportunity_type: str, checked: date | None, locales: set[str]
) -> tuple[int, int]:
    """Zaehlt fuer alle offenen ('new') Opportunities dieses Typs, die im aktuellen Datenstand
    fehlten, einen Fehlschlag und schliesst sie ab RESOLVE_AFTER_MISSES. Gefundene Zeilen hat
    upsert_opportunities() schon auf checked gesetzt, sie fallen hier heraus; ebenso alle, die
    gegen diesen Datenstand bereits gezaehlt wurden. Rueckgabe: (gezaehlt, geschlossen).

    Schutz vor Fehllaeufen: ohne Datenstand wird nichts gezaehlt, und nur in Maerkten (locales),
    in denen dieser Lauf mindestens einen Fund des Typs hat. Eine Quelle, die fuer einen Markt
    ploetzlich nichts liefert, ist eher kaputt als komplett repariert (z. B. ein ausgefallener
    GSC-Import nur fuer 'ch')."""
    if checked is None or not locales:
        return 0, 0
    cur.execute(
        f"""
        UPDATE {tenant}_cf.cf_seo_opportunities
        SET missed_runs         = missed_runs + 1,
            checked_source_date = %(checked)s,
            status              = CASE WHEN missed_runs + 1 >= %(limit)s THEN 'resolved' ELSE status END,
            resolved_at         = CASE WHEN missed_runs + 1 >= %(limit)s THEN clock_timestamp() END,
            updated_at          = clock_timestamp()
        WHERE opportunity_type = %(type)s
          AND status = 'new'
          AND locale = ANY(%(locales)s)
          AND (checked_source_date IS NULL OR checked_source_date < %(checked)s)
        RETURNING status
    """,
        {"checked": checked, "limit": RESOLVE_AFTER_MISSES, "type": opportunity_type, "locales": sorted(locales)},
    )
    statuses = [row[0] for row in cur.fetchall()]
    return len(statuses), statuses.count("resolved")


def store(cur, tenant: str, opportunity_type: str, rows: list[tuple]) -> int:
    """Schreibt die Funde eines Typs und schliesst, was im neuen Datenstand fehlt (Issue #380)."""
    checked = source_date(cur, tenant, opportunity_type)
    written = upsert_opportunities(cur, tenant, rows, checked)
    locales = {row[1] for row in rows}
    missed, resolved = resolve_missing(cur, tenant, opportunity_type, checked, locales)
    note = f", {missed} fehlten (davon {resolved} geschlossen)" if missed else ""
    if checked is None or not locales:
        note = ", nichts gezaehlt (kein Datenstand oder kein Fund)"
    print(f"[{tenant}] {opportunity_type + ':':<23} {written} Opportunities{note}")
    return written


# ---------------------------------------------------------------------------
# striking_distance
# ---------------------------------------------------------------------------
def _striking_sql(tenant: str) -> str:
    return f"""
SELECT
    sales_channel,
    url,
    query,
    round(avg(avg_position)::numeric, 2) AS avg_pos,
    sum(impressions)                                AS total_impressions,
    CASE WHEN sum(impressions) > 0
         THEN round((sum(clicks)::numeric / sum(impressions))::numeric, 4)
         ELSE 0 END                                 AS ctr
FROM {tenant}.gsc_page_queries
WHERE date >= %(since)s
  AND avg_position BETWEEN %(min_pos)s AND %(max_pos)s
GROUP BY sales_channel, url, query
HAVING sum(impressions) >= %(min_imp)s
ORDER BY sum(impressions) DESC
"""


def detect_striking(cur, tenant: str, since: date, kd_map: dict) -> list[tuple]:
    cur.execute(
        _striking_sql(tenant),
        {
            "since": since,
            "min_pos": STRIKING_MIN_POSITION,
            "max_pos": STRIKING_MAX_POSITION,
            "min_imp": STRIKING_MIN_IMPRESSIONS,
        },
    )
    rows = []
    for channel, url, query, avg_pos, impressions, ctr in cur.fetchall():
        locale = CHANNEL_TO_LOCALE.get(channel)
        if not locale:
            continue
        goal = f"Position {int(avg_pos)} → Ziel Top 5 anvisieren. Keyword: '{query}'."
        # severity: je naeher an Top 5, desto lohnender/dringlicher (nahe am Durchbruch).
        severity = round(
            (STRIKING_MAX_POSITION - float(avg_pos)) / (STRIKING_MAX_POSITION - STRIKING_MIN_POSITION) * SEVERITY_MAX
        )
        score = _clamp_score(
            _impact(impressions, IMPACT_CAP["striking_distance"]) + max(0, severity) + _kd_bonus(kd_map, channel, query)
        )
        rows.append(
            (tenant, locale, "striking_distance", url, query, avg_pos, impressions, ctr, since, goal, None, score)
        )
    return rows


# ---------------------------------------------------------------------------
# ctr_leak
# ---------------------------------------------------------------------------
def _ctr_leak_sql(tenant: str) -> str:
    return f"""
SELECT
    sales_channel,
    url,
    query,
    round(avg(avg_position)::numeric, 2) AS avg_pos,
    sum(impressions)                                AS total_impressions,
    CASE WHEN sum(impressions) > 0
         THEN round((sum(clicks)::numeric / sum(impressions))::numeric, 4)
         ELSE 0 END                                 AS ctr
FROM {tenant}.gsc_page_queries
WHERE date >= %(since)s
  AND avg_position <= %(max_pos)s
GROUP BY sales_channel, url, query
HAVING sum(impressions) >= %(min_imp)s
   AND CASE WHEN sum(impressions) > 0
            THEN sum(clicks)::numeric / sum(impressions)
            ELSE 0 END < %(max_ctr)s
ORDER BY sum(impressions) DESC
"""


def detect_ctr_leak(cur, tenant: str, since: date, kd_map: dict) -> list[tuple]:
    cur.execute(
        _ctr_leak_sql(tenant),
        {
            "since": since,
            "max_pos": CTR_LEAK_MAX_POSITION,
            "min_imp": CTR_LEAK_MIN_IMPRESSIONS,
            "max_ctr": CTR_LEAK_MAX_CTR,
        },
    )
    rows = []
    for channel, url, query, avg_pos, impressions, ctr in cur.fetchall():
        locale = CHANNEL_TO_LOCALE.get(channel)
        if not locale:
            continue
        goal = (
            f"Snippet optimieren: CTR {float(ctr)*100:.2f}% bei Position {float(avg_pos):.1f} "
            f"und {impressions} Impressionen. Keyword: '{query}'."
        )
        # severity: je naeher an 0% CTR (bei ohnehin guter Position), desto groesser die Luecke.
        severity = (CTR_LEAK_MAX_CTR - float(ctr)) / CTR_LEAK_MAX_CTR * SEVERITY_MAX
        score = _clamp_score(
            _impact(impressions, IMPACT_CAP["ctr_leak"]) + max(0, severity) + _kd_bonus(kd_map, channel, query)
        )
        rows.append((tenant, locale, "ctr_leak", url, query, avg_pos, impressions, ctr, since, goal, None, score))
    return rows


# ---------------------------------------------------------------------------
# cannibalization
# ---------------------------------------------------------------------------
def _cannib_keywords_sql(tenant: str) -> str:
    return f"""
SELECT
    sales_channel,
    query,
    count(DISTINCT url)  AS url_count,
    sum(impressions)     AS total_impressions
FROM {tenant}.gsc_page_queries
WHERE date >= %(since)s
GROUP BY sales_channel, query
HAVING count(DISTINCT url) >= %(min_urls)s
   AND sum(impressions) >= %(min_imp)s
ORDER BY sum(impressions) DESC
"""


def _cannib_urls_sql(tenant: str) -> str:
    # All competing URLs of one keyword with page type and crawl depth from the Screaming Frog crawl
    # (Issue #168). URLs without a crawl row (e.g. /detail/ variants) get NULL type and depth.
    return f"""
SELECT g.url, sum(g.impressions) AS impressions, p.page_type, p.crawl_depth
FROM {tenant}.gsc_page_queries g
LEFT JOIN {tenant}.site_pages p ON p.sales_channel = g.sales_channel AND p.url = g.url
WHERE g.date >= %(since)s
  AND g.sales_channel = %(channel)s
  AND g.query = %(query)s
GROUP BY g.url, p.page_type, p.crawl_depth
ORDER BY sum(g.impressions) DESC
"""


def _cannib_recommendation(urls: list[tuple]) -> str:
    """Page-type advice for a cannibalized keyword (Issue #168).

    urls: (url, impressions, page_type, crawl_depth), sorted by impressions descending.
    Rule: a category page should own a generic term. Product pages competing without any
    category page signal a missing or weak category page; blog/glossary pages are meant to
    support the category, not to replace it.
    """
    types = [u[2] or "nicht im Crawl" for u in urls]
    overview = ", ".join(f"{t} {types.count(t)}" for t in sorted(set(types)))
    category = next((u for u in urls if u[2] == "Kategorie"), None)
    if category:
        depth = f", Klicktiefe {category[3]}" if category[3] is not None else ""
        rank = urls.index(category) + 1
        advice = (
            f"Kategorieseite {category[0]} (Rang {rank} nach Impressionen{depth}) stärken, "
            "die anderen Typen darauf verlinken."
        )
    elif types.count("Produkt") >= 2:
        advice = (
            "Keine Kategorieseite im Wettbewerb: Kategorieseite anlegen oder stärken, Produkte darauf verweisen lassen."
        )
    elif types[0] == "nicht im Crawl":
        advice = "Top-URL behalten, die anderen darauf verlinken."
    else:
        advice = f"Seitentyp {types[0]} der Top-URL behalten, die anderen darauf verlinken."
    return f"Seitentypen: {overview}. {advice}"


CANNIB_PAGE_TYPE_BONUS_MAX = 10
CANNIB_DEEP_CLICK_DEPTH = 4  # ab dieser Klicktiefe gilt die Top-URL als schwer erreichbar


def _cannib_page_type_bonus(urls: list[tuple]) -> int:
    """0-10 Severity-Punkte aus dem Crawl (Issue #168 als Eingabe fuer #165, urls wie in
    _cannib_recommendation): 6 Punkte, wenn verschiedene Seitentypen um das Keyword konkurrieren
    (z.B. Kategorie gegen Produkt, der Typ-Konflikt ist die eigentliche Ursache), 4 Punkte, wenn die
    Top-URL tief im Shop liegt. URLs ohne Crawl-Zeile zaehlen nicht."""
    types = {u[2] for u in urls if u[2]}
    bonus = 6 if len(types) >= 2 else 0
    top_depth = urls[0][3] if urls else None
    if top_depth is not None and top_depth >= CANNIB_DEEP_CLICK_DEPTH:
        bonus += 4
    return min(bonus, CANNIB_PAGE_TYPE_BONUS_MAX)


def detect_cannibalization(cur, tenant: str, since: date) -> list[tuple]:
    cur.execute(
        _cannib_keywords_sql(tenant),
        {
            "since": since,
            "min_urls": CANNIBALIZATION_MIN_URLS,
            "min_imp": CANNIBALIZATION_MIN_IMPRESSIONS,
        },
    )
    keywords = cur.fetchall()
    rows = []
    for channel, query, url_count, impressions in keywords:
        locale = CHANNEL_TO_LOCALE.get(channel)
        if not locale:
            continue
        cur.execute(_cannib_urls_sql(tenant), {"since": since, "channel": channel, "query": query})
        urls = cur.fetchall()
        if not urls:
            continue
        url = urls[0][0]
        goal = (
            f"Kannibalisierung auflösen: {url_count} URLs konkurrieren um '{query}'. "
            f"Top-URL konsolidieren, andere intern verlinken oder canonical setzen. "
            f"{_cannib_recommendation(urls)}"
        )
        # severity: mehr konkurrierende URLs = groessere Verwirrung/Streuung fuer Google (bis 30 Punkte),
        # dazu Seitentyp-Konflikt und tiefe Top-URL aus dem Crawl (Issue #168 -> #165).
        severity = min(url_count / 5, 1) * (SEVERITY_MAX - CANNIB_PAGE_TYPE_BONUS_MAX) + _cannib_page_type_bonus(urls)
        score = _clamp_score(_impact(impressions, IMPACT_CAP["cannibalization"]) + severity)
        rows.append((tenant, locale, "cannibalization", url, query, None, impressions, None, since, goal, None, score))
    return rows


# ---------------------------------------------------------------------------
# blog_decline (Matomo)
# ---------------------------------------------------------------------------
def _blog_decline_sql(tenant: str) -> str:
    return f"""
WITH recent AS (
    SELECT sales_channel, page,
           sum(entry_visits) AS visits_recent
    FROM {tenant}.matomo_landingpages
    WHERE date >= %(recent_from)s
    GROUP BY sales_channel, page
),
older AS (
    SELECT sales_channel, page,
           sum(entry_visits) AS visits_older
    FROM {tenant}.matomo_landingpages
    WHERE date >= %(older_from)s
      AND date < %(recent_from)s
    GROUP BY sales_channel, page
)
SELECT
    r.sales_channel,
    r.page,
    r.visits_recent,
    o.visits_older,
    round(((o.visits_older - r.visits_recent)::numeric
           / nullif(o.visits_older, 0))::numeric, 4) AS decline_ratio
FROM recent r
JOIN older o ON o.sales_channel = r.sales_channel AND o.page = r.page
WHERE o.visits_older >= %(min_visits)s
  AND (o.visits_older - r.visits_recent)::numeric
      / nullif(o.visits_older, 0) > %(threshold)s
ORDER BY decline_ratio DESC
"""


def detect_blog_decline(cur, tenant: str, today: date) -> list[tuple]:
    recent_from = today - timedelta(days=MATOMO_PERIOD_DAYS)
    older_from = today - timedelta(days=MATOMO_PERIOD_DAYS * 2)
    cur.execute(
        _blog_decline_sql(tenant),
        {
            "recent_from": recent_from,
            "older_from": older_from,
            "min_visits": BLOG_DECLINE_MIN_OLDER_VISITS,
            "threshold": BLOG_DECLINE_THRESHOLD,
        },
    )
    rows = []
    for channel, page, visits_recent, visits_older, decline_ratio in cur.fetchall():
        locale = CHANNEL_TO_LOCALE.get(channel)
        if not locale:
            continue
        goal = (
            f"Seitenbesuche um {float(decline_ratio)*100:.0f}% gesunken "
            f"({visits_older} → {visits_recent} in 30 Tagen). Inhalt auffrischen."
        )
        # severity: staerkerer Rueckgang = dringlicher, gedeckelt bei 60% (mehr bringt keine
        # zusaetzliche Punktzahl, ein 90%-Einbruch ist nicht "dringlicher" als ein 60%-Einbruch).
        severity = min(float(decline_ratio) / 0.6, 1) * SEVERITY_MAX
        score = _clamp_score(_impact(visits_older, IMPACT_CAP["blog_decline"]) + severity)
        # keyword bewusst '' statt None (Issue #98): NULL != NULL in der UNIQUE-Constraint
        # (url, keyword, opportunity_type, locale) - ON CONFLICT greift bei NULL nie, jeder
        # Lauf legt sonst eine neue Dublette an statt die bestehende Zeile zu aktualisieren.
        rows.append((tenant, locale, "blog_decline", page, "", None, visits_older, None, older_from, goal, None, score))
    return rows


# ---------------------------------------------------------------------------
# informational_gap (Issue #53)
# ---------------------------------------------------------------------------
def _informational_gap_sql(tenant: str) -> str:
    return f"""
SELECT
    sales_channel,
    query,
    (array_agg(url ORDER BY impressions DESC))[1] AS top_url,
    sum(impressions)                                AS total_impressions,
    round(avg(avg_position)::numeric, 2)  AS avg_pos
FROM {tenant}.gsc_page_queries
WHERE date >= %(since)s
  AND query ~* %(pattern)s
GROUP BY sales_channel, query
HAVING sum(impressions) >= %(min_imp)s
ORDER BY sum(impressions) DESC
"""


def detect_informational_gap(cur, tenant: str, since: date, kd_map: dict) -> list[tuple]:
    """GSC-Suchanfragen mit Frage-Muster, deren aktuell bestrankende URL kein Blogartikel
    ist - Content-Luecke fuer informationelle Suchintention (Issue #53)."""
    cur.execute(
        _informational_gap_sql(tenant),
        {
            "since": since,
            "pattern": INFORMATIONAL_QUESTION_PATTERN,
            "min_imp": INFORMATIONAL_MIN_IMPRESSIONS,
        },
    )
    rows = []
    for channel, query, top_url, impressions, avg_pos in cur.fetchall():
        locale = CHANNEL_TO_LOCALE.get(channel)
        if not locale or not top_url:
            continue
        if BLOG_URL_SEGMENT in top_url:
            continue  # ein Blogartikel deckt die Frage bereits ab - kein Gap
        goal = (
            f"Informationelle Suchanfrage '{query}' ({impressions} Impressionen, "
            f"Ø Position {float(avg_pos):.1f}) hat keine dedizierte Content-Seite — "
            f"aktuell rankt {top_url} dafuer. Neuen Blogartikel erstellen, der die "
            f"Frage direkt beantwortet (cms_type=sulu_blog vorschlagen, siehe #27)."
        )
        # kein eigenes Schweregrad-Signal ueber den Impact hinaus -- fixer Sockelwert.
        severity = SEVERITY_MAX * 0.5
        score = _clamp_score(
            _impact(impressions, IMPACT_CAP["informational_gap"]) + severity + _kd_bonus(kd_map, channel, query)
        )
        rows.append(
            (tenant, locale, "informational_gap", top_url, query, avg_pos, impressions, None, since, goal, None, score)
        )
    return rows


# ---------------------------------------------------------------------------
# orphan_page (Issue #116, Wiederkehr von Issue #51)
# ---------------------------------------------------------------------------
def _orphan_pages_sql(tenant: str) -> str:
    # Orphan = vom Screaming-Frog-Spider ueber keinen Link erreicht (crawl_depth NULL). Nicht
    # unique_inlinks: das steht bei Orphans auf 1, weil die Sitemap als Verweis zaehlt.
    return f"""
SELECT p.sales_channel, p.url, p.title, p.word_count, g.impressions
FROM {tenant}.site_pages p
LEFT JOIN LATERAL (
    SELECT sum(m.impressions) AS impressions
    FROM {tenant}.gsc_page_metrics m
    WHERE m.sales_channel = p.sales_channel AND m.url = p.url AND m.date >= %(gsc_since)s
) g ON true
WHERE p.crawl_depth IS NULL
  AND (p.canonical_url IS NULL OR p.canonical_url = ''
       OR {tenant}.normalize_url(p.canonical_url) = {tenant}.normalize_url(p.url))
"""


def detect_orphan_pages(cur, tenant: str, today: date, gsc_since: date) -> list[tuple]:
    """Seite aus dem letzten Sitecrawl-Snapshot ohne eingehenden internen Link UND ohne
    fremden Canonical-Tag (Issue #116). canonical_url kommt aus dem Sitecrawl
    (pipelines/sitecrawl/sitecrawl.py::_fetch_canonicals) -- Seiten mit fremdem Canonical
    haben ihre Linkkraft bereits an die kanonische Quelle abgetreten und bleiben bewusst
    nur auf der App-Seite "Technisches SEO" sichtbar, keine Opportunity. impressions
    (Issue #165) kommt jetzt real aus gsc_page_metrics -- vorher hart 0, dadurch war fuer
    diesen Typ nie zwischen "Google kennt die Seite trotzdem" und "wirklich unsichtbar"
    unterscheidbar."""
    cur.execute(_orphan_pages_sql(tenant), {"gsc_since": gsc_since})
    rows = []
    for channel, url, title, word_count, impressions in cur.fetchall():
        locale = CHANNEL_TO_LOCALE.get(channel)
        if not locale:
            continue
        goal = (
            f"Orphan Page: keine interne Verlinkung im letzten Sitecrawl gefunden "
            f"(Titel: '{title or '–'}', {word_count or 0} Woerter). Interne Links von "
            f"thematisch passenden Seiten ergaenzen, damit Google/Nutzer sie ueber "
            f"die Navigation erreichen."
        )
        # severity: fixer Sockelwert -- kein "wie schlimm"-Signal jenseits des Impacts selbst.
        severity = SEVERITY_MAX * 0.5
        score = _clamp_score(_impact(impressions, IMPACT_CAP["orphan_page"]) + severity)
        # keyword bewusst '' statt None (Issue #98): NULL != NULL in der UNIQUE-Constraint
        # (url, keyword, opportunity_type, locale) - ON CONFLICT greift bei NULL nie.
        rows.append((tenant, locale, "orphan_page", url, "", None, impressions or 0, None, today, goal, None, score))
    return rows


# ---------------------------------------------------------------------------
# orphan_page-Historie (Issue #116): taeglicher Schnappschuss fuer den Trendverlauf.
# site_pages/site_internal_links werden nur woechentlich neu gecrawlt (Sonntag) -- die
# taeglich geschriebenen Werte bewegen sich also nur einmal pro Woche, das ist korrekt.
# ---------------------------------------------------------------------------
def _orphan_history_sql(tenant: str) -> str:
    return f"""
WITH orphans AS (
    SELECT p.sales_channel, p.url, p.canonical_url
    FROM {tenant}.site_pages p
    WHERE p.crawl_depth IS NULL
),
gsc_known AS (
    SELECT DISTINCT sales_channel, url
    FROM {tenant}.gsc_page_queries
    WHERE date >= %(gsc_since)s
)
SELECT
    o.sales_channel,
    count(*) AS orphan_total,
    count(*) FILTER (
        WHERE o.canonical_url IS NULL OR o.canonical_url = ''
           OR {tenant}.normalize_url(o.canonical_url) = {tenant}.normalize_url(o.url)
    ) AS orphan_actionable,
    count(*) FILTER (WHERE g.url IS NOT NULL) AS orphan_gsc_known
FROM orphans o
LEFT JOIN gsc_known g ON g.sales_channel = o.sales_channel AND g.url = o.url
GROUP BY o.sales_channel
"""


def record_orphan_history(cur, tenant: str, today: date, gsc_since: date) -> int:
    """Schreibt einen taeglichen Schnappschuss je Sales-Channel nach
    site_orphan_history (Issue #116) -- orphan_gsc_known = "verwaist laut GSC" (Google
    kennt/rankt die Seite trotzdem, hat GSC-Impressionen in den letzten 28 Tagen),
    orphan_total/orphan_actionable = "verwaist laut Sitecrawl". Grundlage fuer
    das Liniendiagramm auf der App-Seite "Technisches SEO"."""
    cur.execute(_orphan_history_sql(tenant), {"gsc_since": gsc_since})
    counts = {row[0]: row[1:] for row in cur.fetchall()}
    rows = [(today, channel, *counts.get(channel, (0, 0, 0))) for channel in tenant_channels(cur, tenant)]
    execute_values(
        cur,
        f"""
        INSERT INTO {tenant}.site_orphan_history
            (date, sales_channel, orphan_total, orphan_actionable, orphan_gsc_known)
        VALUES %s
        ON CONFLICT (sales_channel, date) DO UPDATE SET
            orphan_total      = EXCLUDED.orphan_total,
            orphan_actionable = EXCLUDED.orphan_actionable,
            orphan_gsc_known  = EXCLUDED.orphan_gsc_known
    """,
        rows,
        page_size=10,
    )
    return len(rows)


# ---------------------------------------------------------------------------
# broken_link (Issue #151 Teil 2)
# ---------------------------------------------------------------------------
def _broken_external_links_sql(tenant: str) -> str:
    return f"""
SELECT sales_channel, source_url, target_url, target_status
FROM {tenant}.site_broken_external_links
"""


# broken_link hat kein Volumensignal (keine Impressionen/kein Suchvolumen) -- fixer
# Impact-Sockelwert statt IMPACT_CAP-Eintrag/_impact()-Aufruf.
BROKEN_LINK_IMPACT = IMPACT_MAX * 0.5


def detect_broken_external_links(cur, tenant: str, today: date) -> list[tuple]:
    """Externe Links, die der letzte woechentliche Sitecrawl-Lauf tatsaechlich abgerufen
    und dabei einen Fehler bekommen hat (site_broken_external_links, Issue #151 Teil 2).
    keyword traegt bewusst target_url (nicht '' wie bei blog_decline/orphan_page) --
    verhindert Kollisionen wenn eine Seite mehrere kaputte externe Links hat (dieselbe
    (url, keyword, opportunity_type, locale)-UNIQUE-Constraint wie ueberall sonst)."""
    cur.execute(_broken_external_links_sql(tenant))
    rows = []
    for channel, source_url, target_url, target_status in cur.fetchall():
        locale = CHANNEL_TO_LOCALE.get(channel)
        if not locale:
            continue
        status_label = target_status if target_status is not None else "nicht erreichbar"
        goal = (
            f"Kaputter externer Link zu {target_url} (Status {status_label}) laut letztem "
            f"Sitecrawl. Link entfernen, korrigieren oder auf eine erreichbare Quelle "
            f"umbiegen."
        )
        # severity: eine komplett unerreichbare Zielseite (target_status NULL, z.B. Timeout/
        # DNS-Fehler) ist dringlicher als ein regulaerer HTTP-Fehlercode wie 404.
        severity = SEVERITY_MAX if target_status is None else SEVERITY_MAX * 0.75
        score = _clamp_score(BROKEN_LINK_IMPACT + severity)
        rows.append((tenant, locale, "broken_link", source_url, target_url, None, 0, None, today, goal, None, score))
    return rows


def _broken_external_link_history_sql(tenant: str) -> str:
    return f"""
SELECT sales_channel, count(*)
FROM {tenant}.site_broken_external_links
GROUP BY sales_channel
"""


def record_broken_external_link_history(cur, tenant: str, today: date) -> int:
    """Taeglicher Schnappschuss der Anzahl bekannter kaputter externer Links je
    Sales-Channel (Issue #151 Teil 2), analog record_orphan_history() -- Grundlage fuer
    den Trend auf der App-Seite. site_broken_external_links wird nur woechentlich neu
    gecrawlt, der taeglich geschriebene Wert bewegt sich also nur einmal pro Woche."""
    cur.execute(_broken_external_link_history_sql(tenant))
    counts = dict(cur.fetchall())
    rows = [(today, channel, counts.get(channel, 0)) for channel in tenant_channels(cur, tenant)]
    execute_values(
        cur,
        f"""
        INSERT INTO {tenant}.site_broken_external_link_history
            (date, sales_channel, broken_count)
        VALUES %s
        ON CONFLICT (sales_channel, date) DO UPDATE SET
            broken_count = EXCLUDED.broken_count
    """,
        rows,
        page_size=10,
    )
    return len(rows)


# ---------------------------------------------------------------------------
# filter_url_history (Issue #169) -- Crawl-Budget-Management, kein eigener
# opportunity_type: reine Bestandsaufnahme/Monitoring, keine pro-URL-Aufgabe.
# ---------------------------------------------------------------------------
def _filter_url_history_sql(tenant: str) -> str:
    """Query-Parameter-Heuristik ("?" im URL) sowohl im eigenen Sitecrawl-Snapshot
    (site_pages) als auch unabhaengig davon in Googles bekannten/indexierten URLs
    (gsc_page_metrics, 28-Tage-Fenster) -- letzteres ist die eigentlich interessante
    Zahl, da Google Query-Parameter-URLs auch ueber Wege kennen kann, die der eigene
    Sitecrawl (folgt nur echten <a href>-Links + Sitemap) nie sieht. Empirisch
    verifiziert (siehe Migrations-Kommentar): Shopwares Filter-Widget arbeitet rein per
    AJAX, sitecrawl_filter_count sollte daher strukturell nahe 0 liegen."""
    return f"""
WITH sitecrawl AS (
    SELECT sales_channel, url
    FROM {tenant}.site_pages
),
sitecrawl_agg AS (
    SELECT sales_channel,
           count(*) AS total,
           count(*) FILTER (WHERE url LIKE '%%?%%') AS filter_count
    FROM sitecrawl
    GROUP BY sales_channel
),
gsc AS (
    SELECT DISTINCT sales_channel, url
    FROM {tenant}.gsc_page_metrics
    WHERE date >= %(gsc_since)s
),
gsc_agg AS (
    SELECT g.sales_channel,
           count(*) AS total,
           count(*) FILTER (WHERE g.url LIKE '%%?%%') AS filter_count,
           count(*) FILTER (
               WHERE g.url LIKE '%%?%%' AND s.url IS NOT NULL
           ) AS filter_also_crawled
    FROM gsc g
    LEFT JOIN sitecrawl s ON s.sales_channel = g.sales_channel AND s.url = g.url
    GROUP BY g.sales_channel
)
SELECT
    channel,
    coalesce(sc.total, 0), coalesce(sc.filter_count, 0),
    coalesce(g.total, 0), coalesce(g.filter_count, 0), coalesce(g.filter_also_crawled, 0)
FROM unnest(%(channels)s) AS channel
LEFT JOIN sitecrawl_agg sc ON sc.sales_channel = channel
LEFT JOIN gsc_agg g ON g.sales_channel = channel
"""


def record_filter_url_history(cur, tenant: str, today: date, gsc_since: date) -> int:
    """Taeglicher Schnappschuss (Issue #169) je Sales-Channel -- Grundlage fuer das
    Crawl-Budget-Verlauf auf der App-Seite "Technisches SEO". Kein
    eigener opportunity_type: reine Bestandsaufnahme, keine pro-URL-Aufgabe (siehe
    Issue-Text: "Umsetzung der Empfehlung selbst ist NICHT Teil dieses Issues")."""
    cur.execute(
        _filter_url_history_sql(tenant),
        {
            "gsc_since": gsc_since,
            "channels": tenant_channels(cur, tenant),
        },
    )
    rows = [(today, *row) for row in cur.fetchall()]
    execute_values(
        cur,
        f"""
        INSERT INTO {tenant}.site_filter_url_history
            (date, sales_channel, sitecrawl_total, sitecrawl_filter_count,
             gsc_total, gsc_filter_count, gsc_filter_also_crawled)
        VALUES %s
        ON CONFLICT (sales_channel, date) DO UPDATE SET
            sitecrawl_total         = EXCLUDED.sitecrawl_total,
            sitecrawl_filter_count  = EXCLUDED.sitecrawl_filter_count,
            gsc_total               = EXCLUDED.gsc_total,
            gsc_filter_count        = EXCLUDED.gsc_filter_count,
            gsc_filter_also_crawled = EXCLUDED.gsc_filter_also_crawled
    """,
        rows,
        page_size=10,
    )
    return len(rows)


# ---------------------------------------------------------------------------
# ai_citation_gap (Issue #192)
# ---------------------------------------------------------------------------
def _ai_citation_gap_sql(tenant: str) -> str:
    return f"""
WITH latest_citations AS (
    SELECT DISTINCT ON (sales_channel, lower(keyword))
        sales_channel, keyword, cited, competitor_domains_cited, date
    FROM {tenant}.dataforseo_ai_citations
    ORDER BY sales_channel, lower(keyword), date DESC
)
SELECT lc.sales_channel, lc.keyword, lc.competitor_domains_cited, k.url, k.search_volume, k.position
FROM latest_citations lc
LEFT JOIN LATERAL (
    SELECT url, search_volume, position
    FROM {tenant}.dataforseo_keywords k2
    WHERE lower(k2.keyword) = lower(lc.keyword) AND k2.sales_channel = lc.sales_channel
    ORDER BY k2.date DESC
    LIMIT 1
) k ON true
WHERE lc.cited = false
  AND lc.competitor_domains_cited IS NOT NULL
  AND array_length(lc.competitor_domains_cited, 1) > 0
"""


def detect_ai_citation_gap(cur, tenant: str, today: date, kd_map: dict) -> list[tuple]:
    """Keyword, fuer das laut letzter woechentlicher LLM-Mentions-Pruefung ein Konkurrent in
    KI-Antworten zitiert wird, die eigene Domain nicht (Issue #192). URL kommt aus
    dataforseo_keywords (letzte bekannte eigene Ranking-URL fuer dasselbe Keyword/Sales-Channel)
    -- ohne bekannte eigene URL ist die Opportunity nicht handhabbar (cf_tasks.url ist Pflicht),
    solche Zeilen werden uebersprungen."""
    cur.execute(_ai_citation_gap_sql(tenant))
    rows = []
    for channel, keyword, competitor_domains, url, search_volume, position in cur.fetchall():
        locale = CHANNEL_TO_LOCALE.get(channel)
        if not locale or not url:
            continue
        goal = (
            f"KI-Sichtbarkeits-Luecke: fuer '{keyword}' wird {', '.join(competitor_domains)} in "
            f"KI-Antworten (Google AI Overview/ChatGPT) zitiert, wir nicht. Inhalt klar/"
            f"zitierfaehig strukturieren (kurze, direkte Antworten/Definitionen frueh im Text)."
        )
        # severity: je mehr Konkurrenten dort bereits zitiert werden, desto dringlicher --
        # gedeckelt bei 3 (mehr bringt keine zusaetzliche Punktzahl).
        severity = min(len(competitor_domains) / 3, 1) * SEVERITY_MAX
        score = _clamp_score(
            _impact(search_volume, IMPACT_CAP["ai_citation_gap"]) + severity + _kd_bonus(kd_map, channel, keyword)
        )
        rows.append(
            (tenant, locale, "ai_citation_gap", url, keyword, position, search_volume, None, today, goal, None, score)
        )
    return rows


# ---------------------------------------------------------------------------
# competitor_keyword_gap (Issue #207)
# ---------------------------------------------------------------------------
def _competitor_keyword_gap_sql(tenant: str) -> str:
    return f"""
SELECT
    g.sales_channel,
    min(g.keyword)                                                          AS keyword,
    min(g.competitor_position)                                              AS best_position,
    (array_agg(g.competitor_url ORDER BY g.competitor_position ASC NULLS LAST))[1] AS competitor_url,
    max(g.search_volume)                                                    AS search_volume,
    array_agg(DISTINCT cs.competitor)                                        AS competitors,
    count(*)                                                                AS competitor_count
FROM {tenant}.dataforseo_keyword_gaps g
JOIN {tenant}.dataforseo_competitor_sources cs ON cs.id = g.competitor_id
WHERE g.competitor_position <= %(max_pos)s
  AND g.search_volume >= %(min_vol)s
GROUP BY g.sales_channel, lower(g.keyword)
"""


# priority-Text -> severity-Punktzahl fuer den einheitlichen priority_score (Issue #165) --
# die bereits bestehende qualitative Einstufung ist hier selbst das Schweregrad-Signal.
COMPETITOR_GAP_SEVERITY = {"high": SEVERITY_MAX, "medium": SEVERITY_MAX * 0.6, "low": SEVERITY_MAX * 0.25}


def detect_competitor_keyword_gap(cur, tenant: str, today: date, kd_map: dict) -> list[tuple]:
    """Keyword, fuer das ein Konkurrent in Top-20 rankt und das >= 100 Suchvolumen hat, die
    eigene Domain in dataforseo_keywords aber NIE gelistet ist (Issue #206/#207). Eine Zeile
    pro (sales_channel, keyword); URL = beste Konkurrenz-Ranking-URL als Referenz (pro Keyword
    eindeutig -> eine Board-Karte je Gap). Setzt cf_seo_opportunities.priority:
    high = Konkurrent Top-10, medium = Suchvolumen >= 250, low = Rest."""
    cur.execute(
        _competitor_keyword_gap_sql(tenant),
        {
            "max_pos": GAP_MAX_COMPETITOR_POSITION,
            "min_vol": GAP_MIN_SEARCH_VOLUME,
        },
    )
    rows = []
    for channel, keyword, best_position, competitor_url, search_volume, competitors, competitor_count in cur.fetchall():
        locale = CHANNEL_TO_LOCALE.get(channel)
        if not locale or not competitor_url:
            continue
        if best_position is not None and best_position <= GAP_HIGH_MAX_POSITION:
            priority = "high"
        elif (search_volume or 0) >= GAP_MEDIUM_MIN_VOLUME:
            priority = "medium"
        else:
            priority = "low"
        names = ", ".join(c for c in competitors if c)
        others = f" (+{competitor_count - 1} weitere)" if competitor_count > 1 else ""
        goal = (
            f"Konkurrenz-Luecke: fuer '{keyword}' ({search_volume or 0} Suchvolumen) rankt "
            f"{names}{others} auf Position {best_position}, wir haben dazu keine eigene Seite. "
            f"Pruefen ob eine eigene Kategorie-/Glossar-/Blogseite sinnvoll ist. "
            f"Die hinterlegte URL zeigt die Konkurrenz-Referenz -- beim Annehmen die eigene "
            f"Ziel-URL eintragen."
        )
        score = _clamp_score(
            _impact(search_volume, IMPACT_CAP["competitor_keyword_gap"])
            + COMPETITOR_GAP_SEVERITY[priority]
            + _kd_bonus(kd_map, channel, keyword)
        )
        rows.append(
            (
                tenant,
                locale,
                "competitor_keyword_gap",
                competitor_url,
                keyword,
                best_position,
                search_volume,
                None,
                today,
                goal,
                priority,
                score,
            )
        )
    return rows


# ---------------------------------------------------------------------------
# ai_visibility_gap (Issue #188)
# ---------------------------------------------------------------------------
def _ai_visibility_gap_sql(tenant: str) -> str:
    return f"""
SELECT sales_channel, page_url, unique_human_pageviews, ai_chatbot_requests, discrepancy_score
FROM {tenant}.matomo_ai_page_discrepancy
WHERE favoured_by = 'human'
  AND unique_human_pageviews >= %(min_views)s
  AND discrepancy_score >= %(min_score)s
"""


def detect_ai_visibility_gap(cur, tenant: str, today: date) -> list[tuple]:
    """Seite mit hohem menschlichem Traffic, die KI-Chatbots laut Matomo BotTracking kaum/nie
    zitieren (Issue #188). Quelle ist ein Rolling-90-Tage-Snapshot (matomo_ai_page_discrepancy,
    favoured_by='human'), kein Tages-Zeitreihen-Wert -- siehe fetch_ai_page_discrepancy() in
    pipelines/matomo/matomo_ai_traffic.py. keyword bewusst '' statt None (Issue-#98-Muster:
    NULL != NULL in der UNIQUE-Constraint, ON CONFLICT greift bei NULL nie)."""
    cur.execute(
        _ai_visibility_gap_sql(tenant),
        {
            "min_views": AI_VISIBILITY_MIN_HUMAN_VIEWS,
            "min_score": AI_VISIBILITY_MIN_DISCREPANCY_SCORE,
        },
    )
    rows = []
    for channel, page_url, human_views, ai_requests, score in cur.fetchall():
        locale = CHANNEL_TO_LOCALE.get(channel)
        if not locale or not page_url:
            continue
        goal = (
            f"KI-Sichtbarkeits-Luecke: {human_views} menschliche Aufrufe, aber nur "
            f"{ai_requests or 0} KI-Chatbot-Zugriffe in den letzten 90 Tagen "
            f"(Diskrepanz-Score {float(score):.1f}). Inhalt klar/zitierfaehig strukturieren "
            f"(kurze, direkte Antworten/Definitionen frueh im Text)."
        )
        # severity direkt aus Matomos eigenem 0-100-Diskrepanz-Score (siehe docs/
        # -> Matomo, discrepancy_score ist bereits ein bewerteter Snapshot, kein Rohwert).
        severity = min(float(score) / 100, 1) * SEVERITY_MAX
        score_val = _clamp_score(_impact(human_views, IMPACT_CAP["ai_visibility_gap"]) + severity)
        rows.append(
            (tenant, locale, "ai_visibility_gap", page_url, "", None, human_views, None, today, goal, None, score_val)
        )
    return rows


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
@track("opportunity-daily", "SEO-Opportunity-Erkennung (taeglich)", "0 0 7 * * *")
def main() -> None:
    for tenant in tenant_config.active_tenants():
        tenant_config.safe_slug(tenant)
        try:
            run_tenant(tenant)
        except Exception as exc:
            # Ein Mandant mit unvollstaendigem/fehlerhaftem Schema darf die Erkennung fuer
            # die anderen Mandanten nicht blockieren (analog Shopware-Umbau).
            print(f"[{tenant}] FEHLER, ueberspringe diesen Mandanten: {exc}")


def run_tenant(tenant: str) -> None:
    conn = tenant_config.connect()
    conn.autocommit = False
    today = date.today()
    gsc_since = today - timedelta(days=GSC_WINDOW_DAYS)
    content_since = today - timedelta(days=GSC_CONTENT_WINDOW_DAYS)

    totals: dict[str, int] = {}
    try:
        with conn.cursor() as cur:
            # Einmal pro Lauf geladen (Issue #165), nicht pro Opportunity-Zeile -- siehe
            # load_keyword_difficulty()-Docstring.
            kd_map = load_keyword_difficulty(cur, tenant)

            totals["striking_distance"] = store(
                cur, tenant, "striking_distance", detect_striking(cur, tenant, content_since, kd_map)
            )
            totals["ctr_leak"] = store(cur, tenant, "ctr_leak", detect_ctr_leak(cur, tenant, content_since, kd_map))
            totals["cannibalization"] = store(
                cur, tenant, "cannibalization", detect_cannibalization(cur, tenant, content_since)
            )
            totals["blog_decline"] = store(cur, tenant, "blog_decline", detect_blog_decline(cur, tenant, today))
            totals["informational_gap"] = store(
                cur, tenant, "informational_gap", detect_informational_gap(cur, tenant, content_since, kd_map)
            )
            totals["orphan_page"] = store(
                cur, tenant, "orphan_page", detect_orphan_pages(cur, tenant, today, gsc_since)
            )

            history_rows = record_orphan_history(cur, tenant, today, gsc_since)
            print(f"[{tenant}] orphan_history:     {history_rows} Zeilen (Trend-Snapshot)")

            totals["broken_link"] = store(cur, tenant, "broken_link", detect_broken_external_links(cur, tenant, today))

            broken_history_rows = record_broken_external_link_history(cur, tenant, today)
            print(f"[{tenant}] broken_link_history: {broken_history_rows} Zeilen (Trend-Snapshot)")

            filter_history_rows = record_filter_url_history(cur, tenant, today, gsc_since)
            print(f"[{tenant}] filter_url_history: {filter_history_rows} Zeilen (Trend-Snapshot)")

            totals["ai_citation_gap"] = store(
                cur, tenant, "ai_citation_gap", detect_ai_citation_gap(cur, tenant, today, kd_map)
            )
            totals["competitor_keyword_gap"] = store(
                cur, tenant, "competitor_keyword_gap", detect_competitor_keyword_gap(cur, tenant, today, kd_map)
            )
            totals["ai_visibility_gap"] = store(
                cur, tenant, "ai_visibility_gap", detect_ai_visibility_gap(cur, tenant, today)
            )

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    total = sum(totals.values())
    print(f"[{tenant}] Fertig. {total} Opportunities gesamt geschrieben/aktualisiert.")


if __name__ == "__main__":
    main()
