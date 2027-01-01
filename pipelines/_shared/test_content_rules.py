"""Lokal: python -m pytest pipelines/_shared/test_content_rules.py"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import content_rules  # noqa: E402


def _live(words: int) -> dict:
    return {"shopware_fields": {"description": "<p>" + " ".join(["Wort"] * words) + "</p>"}}


def test_required_words_is_eighty_percent_of_the_existing_description() -> None:
    assert content_rules.required_words(_live(500)) == (500, 400)


def test_short_or_missing_description_is_no_yardstick() -> None:
    assert content_rules.required_words(_live(50)) is None
    assert content_rules.required_words({}) is None
    assert content_rules.required_words(None) is None


def test_claims_missing_in_the_sources_are_reported() -> None:
    new = {"body": "<p>Mit garantierter Farbechtheit und schnellem Versand.</p>", "faq": [{"a": "Zertifizierte Ware."}]}
    found = content_rules.unbacked_claims(new, ["Das Material ist farbecht."])
    # Both hits of the first sentence are quoted once.
    assert len(found) == 2
    assert any("garantierter" in f for f in found)
    assert any("Zertifizierte" in f for f in found)


def test_claims_backed_by_a_source_are_not_reported() -> None:
    new = "Lichtecht, zertifiziert und mit 100 % Polyester."
    sources = {"body_text": "Die Lichtechtheit ist hoch. Zertifikat liegt vor. 100 % Polyester."}
    assert content_rules.unbacked_claims(new, sources) == []
