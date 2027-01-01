"""
Agent 4 – Deterministische QA-Prüfroutinen (kein LLM).
Gibt (passed: bool, notes: list[str]) zurück.
FAIL-Noten führen zu hard fail, WARN-Noten sind informativ.
"""

import html
import re
import sys
from difflib import SequenceMatcher

sys.path.insert(0, "/app_shared")
from content_rules import required_words, unbacked_claims  # noqa: E402
from structured_data import check_structured_data  # noqa: E402
from title_endings import ends_dangling, ends_open_phrase  # noqa: E402
from url_utils import InternalLinkCheck, normalize_url  # noqa: E402,F401 (re-exportiert fuer db.py)

META_TITLE_RANGE = (50, 65)
META_DESC_RANGE = (140, 165)
MIN_KEYWORDS_IN_TEXT = 3
BODY_MIN_WORDS = 80
DUP_THRESHOLD = 0.80
DE_LOCALES = {"de-DE", "de-AT", "de-CH"}

_HREF_RE = re.compile(r"""href=(["'])(.+?)\1""", re.I)
_ID_RE = re.compile(r'id="([^"]+)"', re.I)


def extract_links(*texts: str) -> set[str]:
    """Alle <a href="..."> aus beliebig vielen HTML-Texten (Body + HTML-Extra-Felder)."""
    hrefs: set[str] = set()
    for text in texts:
        if not text:
            continue
        hrefs.update(href for _quote, href in _HREF_RE.findall(text))
    return hrefs


def extract_ids(*texts: str) -> set[str]:
    """Alle id="..." Attribute aus beliebig vielen HTML-Texten (Body + HTML-Extra-Felder)."""
    ids: set[str] = set()
    for text in texts:
        if not text:
            continue
        ids.update(_ID_RE.findall(text))
    return ids


# HTML-Muster die nie im Content vorkommen dürfen (Shopware-6-Regel)
_FORBIDDEN_HTML = [
    (r"style\s*=", "inline style-Attribut"),
    (r"font-(family|size)", "font-family/font-size"),
    (r"color\s*:", "color:-Eigenschaft"),
    (r"col-md-10|offset-md", "spalten-einschränkende Bootstrap-Klasse"),
    (r"<h1[\s>]", "H1 im Body (reserviert für Shop-Template)"),
    (r"<h2[\s>]", "H2 im Body (reserviert für Shop-Template)"),
]


def strip_html(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def word_count(text: str) -> int:
    return len(text.split())


def _text_values(value: object) -> list[str]:
    """Alle Strings aus einem verschachtelten Wert (Liste, Dict, Text)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [t for v in value.values() for t in _text_values(v)]
    if isinstance(value, list):
        return [t for v in value for t in _text_values(v)]
    return []


def find_variant_mentions(draft: dict, variants: dict | None) -> list[str]:
    """Variantenbezeichnungen, die im Entwurf stehen (Issue #397).

    `variants` ist `{Gruppe: ["blue navy | 6609", ...]}` aus dem Briefing. Gesucht wird nur, was
    eindeutig ist: die Nummer nach dem "|" (ganzes Wort, mindestens 3 Ziffern), der volle Name samt
    Nummer und Namen aus mehreren Woertern ("blue navy"). Einzelwoerter wie "grau" oder "java"
    sind ohne Zusammenhang nicht von normalem Text zu trennen und bleiben der Prompt-Regel
    ueberlassen. Gepruefte Felder: meta_title, meta_description, h1, body und alle Texte in extra.
    """
    if not variants:
        return []
    texts = [draft.get(f) or "" for f in ("meta_title", "meta_description", "h1")]
    texts.append(strip_html(draft.get("body") or ""))
    for v in (draft.get("extra") or {}).values():
        texts.extend(strip_html(t) for t in _text_values(v))
    hay = " ".join(texts).lower()

    found: list[str] = []
    for names in variants.values():
        for full in names or []:
            name, _, code = (p.strip() for p in full.partition("|"))
            needles = [full.lower()]
            if name and len(name.split()) >= 2:
                needles.append(name.lower())
            if code.isdigit() and len(code) >= 3:
                needles.append(code)
            for needle in needles:
                if re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", hay):
                    found.append(full)
                    break
    return found


def run_checks(
    draft: dict,
    sibling_drafts: list[dict],
    blocklist_patterns: list[str],
    primary_keyword: str,
    term_context: list[dict] | None = None,
    active_fields: set[str] | None = None,
    known_urls: set[str] | None = None,
    broken_external_targets: set[str] | None = None,
    variants: dict | None = None,
    cms_type: str | None = None,
    page_url: str | None = None,
    briefing: dict | None = None,
    facts: list | None = None,
) -> tuple[bool, list[str]]:
    notes: list[str] = []
    hard_fail = False
    body = draft.get("body") or ""
    plain_text = strip_html(body)
    locale = draft.get("locale") or ""

    # 1) Pflichtfelder -- body ist immer Pflicht (der eigentliche Content). meta_title/
    # meta_description/h1 sind einzeln ueber field_templates (de)aktivierbar (UX-Feedback
    # 2026-07-13: H1 mappt auf den echten Produkt-Erlebniswelten auf den nativen Shopware-
    # Produktnamen und ist deshalb per Discovery bewusst active=false -- ein bewusst
    # deaktiviertes/gesperrtes Feld soll die QA nicht mehr hart durchfallen lassen).
    # active_fields is None = field_templates hatte keine Zeilen (z.B. Erlebniswelt noch nicht
    # discovered) -- dann sicherheitshalber wie bisher immer pruefen.
    for field in ("meta_title", "meta_description", "h1", "body"):
        if field != "body" and active_fields is not None and field not in active_fields:
            continue
        if not (draft.get(field) or "").strip():
            notes.append(f"FAIL Pflichtfeld leer: {field}")
            hard_fail = True

    # 2) Mindestlänge Body
    wc = word_count(plain_text)
    if wc < BODY_MIN_WORDS:
        notes.append(f"FAIL Body zu kurz: {wc} Wörter (Minimum {BODY_MIN_WORDS})")
        hard_fail = True

    # 2b) Umfang gegenueber dem Bestand: ein viel kuerzerer Text wuerde Inhalt von der Seite nehmen.
    live = (briefing or {}).get("live_content") or {}
    required = required_words(live)
    if required and wc < required[1]:
        notes.append(
            f"FAIL Beschreibung viel kürzer als der Bestand: {wc} Wörter, "
            f"bisher {required[0]} (mindestens {required[1]})"
        )
        hard_fail = True

    # 2c) Zusagen ohne Beleg: nur ein Hinweis, ob sie stimmen, weiss nur der Mensch im Review.
    if briefing is not None:
        written = [draft.get(k) for k in ("meta_title", "meta_description", "h1", "body", "extra")]
        sources = [live, briefing.get("product_data"), facts]
        for claim in unbacked_claims(written, sources):
            notes.append(f"WARN Unbelegte Zusage, bitte prüfen: „{claim}“")

    # 3) HTML-Regeln (Shopware-6-konform)
    for pattern, label in _FORBIDDEN_HTML:
        if re.search(pattern, body, re.I):
            notes.append(f"FAIL HTML-Verletzung: {label}")
            hard_fail = True

    # 4) Meta-Längen (Warnung, kein hard fail)
    mt_len = len(draft.get("meta_title") or "")
    md_len = len(draft.get("meta_description") or "")
    lo, hi = META_TITLE_RANGE
    if mt_len and not (lo <= mt_len <= hi):
        notes.append(f"WARN meta_title {mt_len} Zeichen (Ziel {lo}–{hi})")
    # Issue #436: a title cut mid-phrase went live with "QA bestanden". Agent 3 only trims titles it
    # shortens itself, so a short unfinished title from the model can only be caught here.
    title = (draft.get("meta_title") or "").strip()
    if ends_dangling(title) or (locale in DE_LOCALES and ends_open_phrase(title)):
        notes.append(f"WARN meta_title endet abgebrochen: '{title[-30:]}'")
    lo, hi = META_DESC_RANGE
    if md_len and not (lo <= md_len <= hi):
        notes.append(f"WARN meta_description {md_len} Zeichen (Ziel {lo}–{hi})")

    # 5) Primary-Keyword in meta_title
    if primary_keyword:
        title_lower = (draft.get("meta_title") or "").lower()
        if primary_keyword.lower() not in title_lower:
            notes.append(f"WARN Primary-Keyword '{primary_keyword}' fehlt in meta_title")

    # 6) target_keywords im Gesamttext
    kws = draft.get("target_keywords") or []
    if isinstance(kws, str):
        kws = [k.strip() for k in kws.split(",") if k.strip()]
    hay = f"{plain_text} {draft.get('meta_title') or ''} {draft.get('h1') or ''}".lower()
    missing_kws = [k for k in kws if k.lower() not in hay]
    if missing_kws:
        # Issue #119 Punkt 13: komplett fehlende Ziel-Keywords sind schwerwiegender als eine
        # reine Formatierungs-Warnung (z.B. meta_title-Laenge) -- FAIL statt WARN, wenn ALLE
        # gesetzten Ziel-Keywords fehlen, damit eine Aufgabe ohne jedes Keyword im Text nicht
        # unbemerkt in "review" landen kann. Fehlt nur ein Teil, bleibt es eine Warnung.
        if kws and len(missing_kws) == len(kws):
            notes.append(f"FAIL Keywords nicht im Text (alle {len(kws)} fehlen): {', '.join(missing_kws[:6])}")
            hard_fail = True
        else:
            notes.append(f"WARN Keywords nicht im Text: {', '.join(missing_kws[:6])}")
    # Issue #448: Agent 3 fuellt keine Fuellwoerter mehr auf, also ist die Zahl der echten Keywords
    # im Text ein Qualitaetssignal. Weniger als MIN_KEYWORDS_IN_TEXT heisst: der Text trifft zu wenige
    # der recherchierten Zielkeywords.
    present_kws = [k for k in kws if k.lower() in hay]
    if len(present_kws) < MIN_KEYWORDS_IN_TEXT and not (kws and len(missing_kws) == len(kws)):
        notes.append(f"WARN nur {len(present_kws)} Ziel-Keywords im Text (mind. {MIN_KEYWORDS_IN_TEXT} empfohlen)")

    # 7) Blocklist: gesperrte Muster im Content
    for pattern in blocklist_patterns:
        sql_pat = pattern.replace("%", "")  # ILIKE-Wildcards entfernen für einfachen Substring-Check
        if sql_pat and sql_pat.lower() in plain_text.lower():
            notes.append(f"FAIL Gesperrter Begriff im Content: '{sql_pat}'")
            hard_fail = True

    # 8) Duplicate-Content vs. DE-Geschwister (nur innerhalb DACH-Sprachraum)
    if locale in DE_LOCALES:
        for sib in sibling_drafts:
            sib_locale = sib.get("locale") or ""
            if sib_locale not in DE_LOCALES or sib_locale == locale:
                continue
            sib_text = strip_html(sib.get("body") or "")
            if not sib_text:
                continue
            sim = SequenceMatcher(None, plain_text, sib_text).ratio()
            if sim >= DUP_THRESHOLD:
                notes.append(
                    f"FAIL Duplicate Content: {locale} ~ {sib_locale} "
                    f"Ähnlichkeit {sim:.0%} (Schwelle {DUP_THRESHOLD:.0%})"
                )
                hard_fail = True
            else:
                notes.append(f"OK Duplicate-Check {locale} ~ {sib_locale}: {sim:.0%}")

    # 9) Begriffs-Kontext (Issue #52): wenn ein mehrdeutiger Fachbegriff erkannt wurde (Agent 2
    # gegen cf_term_context gematcht), sollte der Begriff selbst im Content vorkommen - sonst
    # deutet das darauf hin, dass die Disambiguierungs-Instruktion ignoriert wurde oder der
    # Content am eigentlichen Ziel-Begriff vorbeigeschrieben ist. WARN statt FAIL: die Pruefung
    # kann nur den Begriff selbst finden, nicht ob die Disambiguierung inhaltlich beachtet wurde.
    for t in term_context or []:
        term = (t.get("term") or "").strip()
        if term and term.lower() not in hay:
            notes.append(
                f"WARN Begriffs-Kontext '{term}' nicht im Content gefunden "
                f"(Disambiguierungs-Hinweis war vorhanden, ggf. ignoriert)"
            )

    # 10) Erfundene interne Links (live gefunden 2026-08-09, Task #82 "Wasserbueffelstahl"):
    # Agent 3 hat ohne echte internal_link_candidates zwei plausibel klingende, aber nicht
    # existierende URLs erfunden (/muster, /pflege) - sowohl im strukturierten internal_links-
    # Feld als auch als <a href> mitten im Fliesstext. known_urls (site_pages aus dem
    # woechentlichen Sitecrawl, Issue #51) ist die einzige Quelle der Wahrheit fuer "existiert
    # wirklich" - nur eigene Domains und relative Links werden geprueft, externe (z.B. Wikipedia) nicht.
    # html_texts/hrefs werden unabhaengig von
    # known_urls extrahiert, da der Fragment-Link-Check (Punkt 10b) kein known_urls braucht.
    html_texts = [body] + [v for v in (draft.get("extra") or {}).values() if isinstance(v, str)]
    hrefs = extract_links(*html_texts)
    for link in (draft.get("extra") or {}).get("internal_links") or []:
        target = link.get("target") if isinstance(link, dict) else None
        if target:
            hrefs.add(target)

    link_check = InternalLinkCheck(known_urls, page_url)
    broken = sorted(href for href in hrefs if link_check.is_unverified(href))
    if broken:
        notes.append(f"FAIL Erfundene/kaputte interne Links (nicht im Sitecrawl gefunden): {', '.join(broken[:5])}")
        hard_fail = True

    # 10b) Kaputte Fragment-/Anker-Links (Issue #151, Folgefund zu #149): der Check oben prueft
    # nur absolute Domain-URLs (urlparse(href).netloc) - reine Fragment-Links wie href="#muster"
    # haben ein leeres netloc und rutschen komplett durch, obwohl sie funktional genauso kaputt
    # sind wenn die Ziel-Sprungmarke nicht existiert. Christian hat sich bewusst fuer "erlauben,
    # aber validieren" statt eines Komplettverbots entschieden (2026-08-16) - legitime Inpage-
    # Anker (z.B. FAQ-Akkordeons) bleiben moeglich, es wird nur geprueft ob die Ziel-id
    # tatsaechlich irgendwo im generierten Content (body + alle HTML-Extra-Felder) existiert.
    fragment_hrefs = {h for h in hrefs if h.startswith("#") and len(h) > 1}
    if fragment_hrefs:
        ids = extract_ids(*html_texts)
        broken_fragments = sorted(h for h in fragment_hrefs if h[1:] not in ids)
        if broken_fragments:
            notes.append(f"FAIL Kaputte Anker-Links (Ziel-id fehlt im Content): " f"{', '.join(broken_fragments[:5])}")
            hard_fail = True

    # 10c) Bekannte kaputte externe Links (Issue #151 Teil 2): interne Links sind bereits durch
    # Punkt 10 (known_urls-Whitelist) vollstaendig abgedeckt - fuer externe Ziele gibt es keine
    # Whitelist (das gesamte Internet), deshalb hier eine "bekannt kaputt"-Liste aus dem
    # woechentlichen Sitecrawl-Lauf. WARN statt FAIL: ein externes Ziel kann zwischen Crawl und
    # QA-Lauf kaputt gegangen sein, ohne dass Agent 3 etwas falsch gemacht hat.
    if broken_external_targets is not None:
        matched = sorted(h for h in hrefs if not h.startswith("#") and normalize_url(h) in broken_external_targets)
        if matched:
            notes.append(f"WARN Bekannte kaputte externe Links (letzter Crawl): {', '.join(matched[:5])}")

    # 11) Variantenbezeichnungen (Issue #397): die Seite zeigt nur eine Variante, der Text gilt fuer
    # alle. Eine einzelne Farbe/Nummer im Text optimiert die Seite auf genau diese Variante.
    mentioned = find_variant_mentions(draft, variants)
    if mentioned:
        notes.append(f"FAIL Variantenbezeichnung im Entwurf (darf nicht vorkommen): {', '.join(mentioned[:5])}")
        hard_fail = True

    # 12) Produktbeschreibung ohne CSS-Klassen: das Theme kuerzt `.product-description` (Listing-Karte)
    # auf drei Zeilen, auf der Produktseite waere der Text dann kaum sichtbar. Andere Klassen nur WARN.
    if draft.get("content_type") == "product_page":
        if re.search(r"""class\s*=\s*["'][^"']*\bproduct-description\b""", body, re.I):
            notes.append("FAIL Klasse 'product-description' im Body (das Theme kuerzt sie auf drei Zeilen)")
            hard_fail = True
        elif re.search(r"\sclass\s*=", body, re.I):
            notes.append("WARN CSS-Klassen im Body (Beschreibung soll schlichtes HTML sein)")

    # 13) Strukturierte Daten im Entwurf (Issue #170 Teil 2): JSON-LD parsebar, DefinedTerm/FAQ vollstaendig
    sd_notes, sd_fail = check_structured_data(draft, cms_type, term_context)
    notes.extend(sd_notes)
    hard_fail = hard_fail or sd_fail

    if not hard_fail and not any(n.startswith("FAIL") for n in notes):
        notes.insert(0, "QA bestanden")

    return (not hard_fail), notes
