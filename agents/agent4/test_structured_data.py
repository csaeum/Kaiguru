"""Tests für die Prüfung strukturierter Daten (Issue #170 Teil 2).

Lokal: python -m pytest agents/agent4/test_structured_data.py
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "pipelines", "_shared"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from structured_data import check_structured_data  # noqa: E402

TERMS = [{"term": "Stahl", "wikidata_id": "Q1"}]


def _term(**kw):
    return {"@context": "https://schema.org", "@type": "DefinedTerm", "name": "Stahl", "sameAs": ["https://x"], **kw}


def test_clean_draft_has_no_notes():
    assert check_structured_data({"body": "<p>Text</p>", "extra": {}}) == ([], False)


def test_defined_terms_field_is_valid():
    draft = {"body": "", "extra": {"terms": json.dumps([_term()])}}
    assert check_structured_data(draft, "shopware_glossary", TERMS) == ([], False)


def test_invalid_json_ld_fails():
    draft = {"body": '<script type="application/ld+json">{"@type": </script>', "extra": {}}
    notes, fail = check_structured_data(draft)
    assert fail and notes[0].startswith("FAIL JSON-LD nicht parsebar")


def test_node_without_type_or_name_fails():
    draft = {"body": "", "extra": {"a": json.dumps({"@context": "https://schema.org", "name": "x"})}}
    assert check_structured_data(draft)[1] is True
    draft = {"body": "", "extra": {"a": json.dumps([_term(name="")])}}
    assert "FAIL JSON-LD DefinedTerm ohne name" in check_structured_data(draft)[0]


def test_graph_is_flattened_and_missing_same_as_warns():
    graph = {"@context": "https://schema.org", "@graph": [{"@type": "DefinedTerm", "name": "Stahl"}]}
    notes, fail = check_structured_data({"body": "", "extra": {"a": json.dumps(graph)}})
    assert not fail and notes == ["WARN JSON-LD DefinedTerm 'Stahl' ohne sameAs"]


def test_faq_entries_need_question_and_answer():
    notes, fail = check_structured_data({"extra": {"faq": [{"q": "A?", "a": "ja"}, {"q": "B?", "a": " "}]}})
    assert fail and "Nr. 2" in notes[0]
    notes, fail = check_structured_data({"extra": {"faq": [{"q": "A?", "a": "ja"}]}})
    assert not fail and notes[0].startswith("WARN Nur ein FAQ-Eintrag")


def test_glossary_without_defined_term_warns_only_with_verified_terms():
    draft = {"body": "<p>x</p>", "extra": {}}
    assert check_structured_data(draft, "shopware_glossary", TERMS)[0][0].startswith("WARN Glossar-Entwurf")
    assert check_structured_data(draft, "shopware_glossary", [{"term": "Stahl"}]) == ([], False)
    assert check_structured_data(draft, "shopware_category", TERMS) == ([], False)
