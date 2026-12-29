# This file is part of Kaiguru.
#
# (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
#
# This source file is subject to the GNU Affero General Public License v3
# that is bundled with this source code in the file LICENSE.
"""Tests fuer die sprachabhaengigen Wikidata-Werte (Issue #167).

Lokal: python -m pytest agents/agent3/test_term_context_locale.py
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "pipelines", "_shared"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import prompts  # noqa: E402

TERM = {
    "term": "Stahl",
    "context": "Material",
    "wikidata_id": "Q286",
    "wikidata_label": "Stahl",
    "wikipedia_url": "https://de.wikipedia.org/wiki/Stahl",
    "wikidata_label_en": "ceramic",
    "wikipedia_url_en": "https://en.wikipedia.org/wiki/Ceramic",
    "glossary_urls": {
        "de-DE": "https://example.de/k/glossar/stahl",
        "en-INT": "https://example.com/k/glossar/stahl",
    },
}


def _entry(term, locale):
    return json.loads(prompts._build_defined_terms_json([term], locale))[0]


def test_german_locale_uses_german_values():
    entry = _entry(TERM, "de-DE")
    assert entry["name"] == "Stahl"
    assert "https://de.wikipedia.org/wiki/Stahl" in entry["sameAs"]
    assert "https://en.wikipedia.org/wiki/Ceramic" not in entry["sameAs"]


def test_english_locale_uses_english_values_and_url():
    entry = _entry(TERM, "en-INT")
    assert entry["name"] == "ceramic"
    assert entry["sameAs"] == ["https://www.wikidata.org/wiki/Q286", "https://en.wikipedia.org/wiki/Ceramic"]
    assert entry["url"] == "https://example.com/k/glossar/stahl"


def test_missing_preferred_language_falls_back_to_the_other():
    only_german = {k: v for k, v in TERM.items() if not k.endswith("_en")}
    assert _entry(only_german, "en-INT")["name"] == "Stahl"
    only_english = {
        k: v for k, v in TERM.items() if k in ("term", "wikidata_id", "wikidata_label_en", "wikipedia_url_en")
    }
    entry = _entry(only_english, "de-DE")
    assert entry["name"] == "ceramic"
    assert "https://en.wikipedia.org/wiki/Ceramic" in entry["sameAs"]


def test_term_context_block_names_the_label_of_the_task_language():
    assert 'Wikidata-Entitaet: "ceramic"' in prompts._term_context_block([TERM], "en-INT")
    assert 'Wikidata-Entitaet: "Stahl"' in prompts._term_context_block([TERM], "de-AT")
    assert 'Wikidata-Entitaet: "Stahl"' in prompts._term_context_block([TERM])
