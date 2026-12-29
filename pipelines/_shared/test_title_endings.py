"""Tests fuer title_endings (Issue #436). Lokal: python -m pytest pipelines/_shared/test_title_endings.py"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from title_endings import (  # noqa: E402
    ends_dangling,
    ends_open_phrase,
    trim_dangling,
)

# Meta-Titel aus Draft #8 (Aufgabe 1, aluminium-pannel), endete mitten in der Wendung "für präzise ...".
DRAFT_8_TITLE = "ALCANTARA® Pannel Meterware – Gewebefrei für präzise"


def test_draft_8_title_loses_the_unfinished_phrase() -> None:
    assert trim_dangling(DRAFT_8_TITLE) == "ALCANTARA® Pannel Meterware – Gewebefrei"


def test_trailing_separator_and_function_word_are_cut() -> None:
    assert trim_dangling("Autostahl in OEM-Qualität |") == "Autostahl in OEM-Qualität"
    assert trim_dangling("Stahl kaufen bei") == "Stahl kaufen"
    assert trim_dangling("Stahl und") == "Stahl"


def test_finished_titles_stay_untouched() -> None:
    for title in ("Autostahl in OEM-Qualität", "Stahlpflege Set", "ALCANTARA® Pannel Meterware"):
        assert trim_dangling(title) == title


def test_trim_never_empties_the_text() -> None:
    assert trim_dangling("Wie") == "Wie"
    assert trim_dangling("Mit Stahl") == "Mit Stahl"


def test_ends_dangling_only_flags_separator_or_function_word() -> None:
    assert ends_dangling("Stahl kaufen bei")
    assert ends_dangling("Autostahl |")
    assert ends_dangling("Stahl –")
    assert not ends_dangling("Stahlpflege für alle")
    assert not ends_dangling("Autostahl für Möbel")
    assert not ends_dangling("")


def test_open_phrase_flags_the_draft_8_title() -> None:
    assert ends_open_phrase(DRAFT_8_TITLE)
    assert ends_open_phrase("Stahl für hochwertige")


def test_open_phrase_accepts_finished_titles() -> None:
    for title in (
        "Autostahl für Möbel",
        "Stahlpflege für alle",
        "Stahlpflege für unterwegs",
        "Autostahl reinigen und pflegen",
        "Stahl, leicht zu pflegen",
        "Stahl, das begeistert",
        "Hülle für iPhone",
        "Stahl in 2x",
        "Präzise",
        "",
    ):
        assert not ends_open_phrase(title), title
