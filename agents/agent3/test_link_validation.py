"""Tests fuer die Link-Validierung (Issue #257, #435). Lokal: python -m pytest agents/agent3/test_link_validation.py"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "pipelines", "_shared"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import link_validation  # noqa: E402

BASE = "https://example.de"
KNOWN = {
    "https://example.de/k/stahlarten/anilinstahl",
    "https://example.de/k/stahlarten/antikstahl",
    "https://example.de/k/zubehoer-stahlpflege",
}
# Pool wie in Aufgabe 9: nur Geschwister aus /k/stahlarten/, die Pflege-Seite fehlt.
SIBLINGS = [
    {"url": f"{BASE}/k/stahlarten/anilinstahl", "title": "Anilinstahl"},
    {"url": f"{BASE}/k/stahlarten/antikstahl", "title": "Antikstahl"},
]
CARE = {"url": f"{BASE}/k/zubehoer-stahlpflege", "title": "Zubehör Stahlpflege"}


def _body(anchor: str) -> dict:
    return {"body": f'<p>Mehr dazu: <a href="{BASE}/pflege">{anchor}</a> im Shop.</p>'}


def test_invented_link_is_removed_when_no_candidate_matches_the_anchor() -> None:
    core, _, notes = link_validation.validate_and_fix_links(_body("KERALUX Stahlpflege-Sets"), {}, KNOWN, SIBLINGS)
    assert "<a " not in core["body"]
    assert "KERALUX Stahlpflege-Sets" in core["body"]
    assert "anilinstahl" not in core["body"]
    assert any("entfernt" in n for n in notes)


def test_invented_link_is_replaced_by_the_matching_candidate() -> None:
    core, _, _ = link_validation.validate_and_fix_links(_body("KERALUX Stahlpflege-Sets"), {}, KNOWN, [*SIBLINGS, CARE])
    assert f'href="{CARE["url"]}"' in core["body"]


def test_internal_links_field_entry_without_match_is_dropped() -> None:
    extra = {"internal_links": [{"target": f"{BASE}/pflege", "anchor": "Stahlpflege-Produkte für Glattstahl"}]}
    _, extra, _ = link_validation.validate_and_fix_links({}, extra, KNOWN, SIBLINGS)
    assert extra["internal_links"] == []


def test_real_links_stay_untouched() -> None:
    body = {"body": f'<a href="{BASE}/k/stahlarten/anilinstahl">Anilinstahl</a>'}
    core, _, notes = link_validation.validate_and_fix_links(body, {}, KNOWN, SIBLINGS)
    assert core == body and notes == []


def test_candidate_matches_via_h1_across_paths() -> None:
    # Titel nennt das Thema nicht, die H1 schon: der Kandidat gilt trotzdem als passend.
    candidate = {"url": f"{BASE}/k/anderer-pfad", "title": "Zubehör", "h1": "Stahlpflege von LCK"}
    assert link_validation._is_topical("Stahlpflege-Sets", candidate)
    assert not link_validation._is_topical("Sitzbezüge", candidate)


def test_short_common_stem_is_not_topical():
    # "stahl" (5 letters) appears in nearly every page of a ceramic shop, so it must not make
    # an anilinstahl page a match for a "Stahlpflege" anchor (Issue #435).
    cand = {"url": "https://x.de/k/stahlarten/anilinstahl", "title": "Anilinstahl", "h1": "Stahl mit Charakter"}
    assert not link_validation._is_topical("Stahlpflege-Sets für Glattstahl entdecken", cand)
    care = {"url": "https://x.de/k/zubehoer-stahlpflege", "title": "Zubehör", "h1": "Stahlpflege"}
    assert link_validation._is_topical("Stahlpflege-Sets für Glattstahl entdecken", care)


def _invented_pflege_extra():
    return {"internal_links": [{"target": f"{BASE}/pflege", "anchor": "Stahlpflege-Sets für Glattstahl entdecken"}]}


def test_anchor_lookup_finds_candidate_missing_from_pool():
    # Pool is built from the page keyword and only holds siblings; the anchor names another topic.
    care = {"url": f"{BASE}/k/zubehoer-stahlpflege", "title": "Zubehör", "h1": "Stahlpflege"}
    calls = []

    def lookup(anchor):
        calls.append(anchor)
        return [SIBLINGS[0], care]

    _, extra, notes = link_validation.validate_and_fix_links({}, _invented_pflege_extra(), KNOWN, SIBLINGS, lookup)
    assert extra["internal_links"][0]["target"] == care["url"]
    assert len(calls) == 1 and "Stahlpflege" in calls[0]


def test_anchor_lookup_result_must_still_be_topical():
    _, extra, _ = link_validation.validate_and_fix_links(
        {}, _invented_pflege_extra(), KNOWN, SIBLINGS, lambda anchor: SIBLINGS
    )
    assert extra["internal_links"] == []


def test_anchor_lookup_error_falls_back_to_removal():
    def boom(anchor):
        raise RuntimeError("db down")

    _, extra, _ = link_validation.validate_and_fix_links({}, _invented_pflege_extra(), KNOWN, SIBLINGS, boom)
    assert extra["internal_links"] == []


def test_anchor_lookup_not_called_when_pool_has_match():
    pool = [{"url": f"{BASE}/k/zubehoer-stahlpflege", "title": "Zubehör", "h1": "Stahlpflege"}]
    calls = []
    link_validation.validate_and_fix_links({}, _invented_pflege_extra(), KNOWN, pool, lambda a: calls.append(a) or [])
    assert calls == []


PAGE = f"{BASE}/k/textilien/alcantara"


def test_invented_relative_links_are_removed_everywhere() -> None:
    core = {"body": '<p><a href="/alcantara-muster">Muster</a></p>'}
    extra = {
        "cf_seo_zusatztext": "<p><a href='/alcantara-auto'>Autositze</a></p>",
        "internal_links": [{"target": "/alcantara-pflegeanleitung", "anchor": "Pflege"}],
    }
    core, extra, _ = link_validation.validate_and_fix_links(core, extra, KNOWN, [], page_url=PAGE)
    assert core["body"] == "<p>Muster</p>"
    assert extra["cf_seo_zusatztext"] == "<p>Autositze</p>"
    assert extra["internal_links"] == []


def test_real_relative_www_anchor_and_external_links_stay() -> None:
    html = (
        '<a href="/k/stahlarten/anilinstahl">a</a><a href="https://www.example.de/k/stahlarten/antikstahl">b</a>'
        '<a href="#faq">c</a><a href="mailto:info@example.de">d</a><a href="https://wikipedia.org/x">e</a>'
    )
    core, _, notes = link_validation.validate_and_fix_links({"body": html}, {}, KNOWN, [], page_url=PAGE)
    assert core["body"] == html and notes == []


def test_without_crawl_data_no_internal_link_survives() -> None:
    body = {"body": f'<a href="/k/x">a</a> <a href="{BASE}/y">b</a>'}
    core, _, _ = link_validation.validate_and_fix_links(body, {}, set(), [], page_url=PAGE)
    assert core["body"] == "a b"
