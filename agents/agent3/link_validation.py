"""
Agent 3 – deterministische Validierung interner Links (Issue #257).

Agent 4s QA (agent4/checks.py Punkt 10) erkennt zuverlaessig, wenn Agent 3 einen internen Link
erfindet, der laut Sitecrawl (site_pages) gar nicht existiert -- fing das aber nur ueber einen
LLM-Retry ab (bis zu 3 Versuche, danach qa_failed obwohl der Rest des Contents passte). Dieses
Modul validiert dieselben zwei Linkquellen (Body-HTML-<a href>, strukturiertes
extra["internal_links"]-Feld) deterministisch VOR dem Schreiben des Drafts und ersetzt einen
nicht existierenden Link durch einen echten, noch unbenutzten Kandidaten aus
db.get_internal_link_candidates(), der THEMATISCH zum Ankertext passt (Issue #435). Gibt es keinen,
wird der Link entfernt (Text bleibt): ein fehlender Link ist besser als ein falscher.

Bewusst dieselbe "nur eigene Domains pruefen"-Logik wie agent4/checks.py Punkt 10 (own_domains
aus known_urls abgeleitet) -- ein Fund hier soll 1:1 das abdecken, was QA sonst als FAIL werfen
wuerde, keine abweichende/strengere Definition von "kaputt".
"""

import re
import sys
from collections.abc import Callable
from urllib.parse import urlparse

sys.path.insert(0, "/app_shared")
from url_utils import normalize_url  # noqa: E402,F401 (re-exportiert fuer db.py)

_TAG_RE = re.compile(r"<[^>]+>")
_A_TAG_RE = re.compile(r'<a\b([^>]*)href="([^"]*)"([^>]*)>(.*?)</a>', re.I | re.S)


def _own_domains(known_urls: set[str]) -> set[str]:
    return {urlparse(u).netloc for u in known_urls if urlparse(u).netloc}


_TOKEN_RE = re.compile(r"[a-zäöüß]{5,}")
# Allgemeine Woerter, die in fast jedem Ankertext und Titel vorkommen und nichts ueber das Thema sagen.
_GENERIC_TOKENS = frozenset(
    {"produkte", "produkt", "shop", "entdecken", "mehr", "hier", "jetzt", "alle", "unsere", "unser", "kaufen", "seite"}
)


def _tokens(text: str) -> set[str]:
    return {t for t in _TOKEN_RE.findall((text or "").lower()) if t not in _GENERIC_TOKENS}


def _is_topical(anchor: str, candidate: dict) -> bool:
    """Passt der Kandidat thematisch zum Ankertext? Ja, wenn ein Wort aus Ankertext und
    Kandidat (Titel + H1 + URL-Pfad) gleich ist oder das eine mit dem anderen beginnt, ab 6 Buchstaben (Issue #435).
    Ein fehlender Link ist besser als ein falscher, deshalb lieber streng."""
    from urllib.parse import urlparse as _up

    cand = _tokens(f"{candidate.get('title') or ''} {candidate.get('h1') or ''} {_up(candidate.get('url') or '').path}")
    return any(_same_stem(a, c) for a in _tokens(anchor) for c in cand)


def _same_stem(a: str, c: str) -> bool:
    """Gleiches Wort, oder eines beginnt mit dem anderen. Der Anfangs-Vergleich gilt erst ab 6 Buchstaben
    des kuerzeren Worts: ein kurzer Stamm wie "stahl" steht in einem Stahlshop auf fast jeder Seite
    und machte sonst jeden Kandidaten zum Treffer fuer "Stahlpflege"."""
    if a == c:
        return True
    short, long_ = (a, c) if len(a) <= len(c) else (c, a)
    return len(short) >= 6 and long_.startswith(short)


# Sucht Kandidaten zu einem Ankertext (statt zum Hauptkeyword der Seite), siehe _pop_candidate.
AnchorLookup = Callable[[str], list[dict]]


def _first_topical(pool: list[dict], used: set[str], anchor: str) -> dict | None:
    for c in pool:
        url = c.get("url")
        if url and url not in used and _is_topical(anchor, c):
            return c
    return None


def _pop_candidate(pool: list[dict], used: set[str], anchor: str, lookup: AnchorLookup | None = None) -> dict | None:
    """Erster noch nicht verwendete Kandidat, der thematisch zum Ankertext passt (Issue #257, #435).
    Die Kandidatenliste entsteht aus dem Hauptkeyword der Seite und kennt Themen, die nur der Ankertext
    nennt, oft nicht (Aufgabe 9: Keyword "glattstahl", Anker "Stahlpflege-Sets"). Findet der Pool nichts,
    sucht `lookup` mit dem Ankertext selbst. Auch dort gilt dieselbe Themenpruefung, sonst wird der Link
    entfernt. Ein Fehler der Suche faellt auf "kein Kandidat" zurueck."""
    found = _first_topical(pool, used, anchor)
    if found or lookup is None or not anchor.strip():
        return found
    try:
        return _first_topical(lookup(anchor) or [], used, anchor)
    except Exception:
        return None


def _fix_body_links(
    body: str,
    known_urls: set[str],
    own_domains: set[str],
    pool: list[dict],
    used: set[str],
    notes: list[str],
    lookup: AnchorLookup | None = None,
) -> str:
    def repl(m: re.Match) -> str:
        pre_attrs, href, post_attrs, inner = m.groups()
        netloc = urlparse(href).netloc
        if netloc not in own_domains or normalize_url(href) in known_urls:
            return m.group(0)  # kein eigener Domain-Link oder existiert wirklich -- unangetastet
        candidate = _pop_candidate(pool, used, _TAG_RE.sub(" ", inner), lookup)
        if candidate:
            used.add(candidate["url"])
            notes.append(f"Body-Link ersetzt: {href} → {candidate['url']}")
            return f'<a{pre_attrs}href="{candidate["url"]}"{post_attrs}>{inner}</a>'
        notes.append(f"Body-Link entfernt (kein passender Kandidat): {href}")
        return inner

    return _A_TAG_RE.sub(repl, body)


def _fix_extra_internal_links(
    items: list,
    known_urls: set[str],
    own_domains: set[str],
    pool: list[dict],
    used: set[str],
    notes: list[str],
    lookup: AnchorLookup | None = None,
) -> list:
    fixed = []
    for item in items:
        if not isinstance(item, dict):
            fixed.append(item)
            continue
        target = item.get("target") or ""
        netloc = urlparse(target).netloc
        if netloc not in own_domains or normalize_url(target) in known_urls:
            fixed.append(item)
            continue
        candidate = _pop_candidate(pool, used, item.get("anchor") or "", lookup)
        if candidate:
            used.add(candidate["url"])
            notes.append(f"internal_links-Feld ersetzt: {target} → {candidate['url']}")
            fixed.append(
                {
                    **item,
                    "target": candidate["url"],
                    "anchor": item.get("anchor") or candidate.get("title") or candidate["url"],
                }
            )
        else:
            notes.append(f"internal_links-Feld entfernt (kein passender Kandidat): {target}")
            # Eintrag faellt komplett weg, kein kaputter Rest im Feld.
    return fixed


def validate_and_fix_links(
    core: dict,
    extra: dict,
    known_urls: set[str],
    candidates: list[dict],
    lookup: AnchorLookup | None = None,
) -> tuple[dict, dict, list[str]]:
    """Prueft Body-<a href> UND extra['internal_links'] gegen known_urls (site_pages) und
    ersetzt erfundene eigene Links durch einen echten Kandidaten (oder entfernt sie, falls
    kein Kandidat mehr uebrig ist). known_urls leer/fehlend (z.B. Sitecrawl noch nie gelaufen)
    -> best effort, Draft bleibt unveraendert (QA-Retry bleibt als Fallback bestehen)."""
    notes: list[str] = []
    if not known_urls:
        return core, extra, notes

    own_domains = _own_domains(known_urls)
    used: set[str] = set()
    pool = list(candidates or [])

    body = core.get("body")
    if isinstance(body, str) and body:
        core = {**core, "body": _fix_body_links(body, known_urls, own_domains, pool, used, notes, lookup)}

    internal_links = extra.get("internal_links") if isinstance(extra, dict) else None
    if isinstance(internal_links, list) and internal_links:
        extra = {
            **extra,
            "internal_links": _fix_extra_internal_links(
                internal_links, known_urls, own_domains, pool, used, notes, lookup
            ),
        }

    return core, extra, notes
