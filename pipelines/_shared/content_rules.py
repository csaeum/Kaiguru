# This file is part of Kaiguru.
#
# (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
#
# This source file is subject to the GNU Affero General Public License v3
# that is bundled with this source code in the file LICENSE.

"""Regeln, die Agent 3 (Vorgabe im Prompt) und Agent 4 (Pruefung) gemeinsam nutzen:
Umfang der Beschreibung gegenueber dem Bestand und Zusagen, die der Bestand nicht belegt."""

import html
import math
import re

# The new description must keep at least this share of the words of the existing one.
MIN_LENGTH_SHARE = 0.8
# Very short descriptions are no yardstick.
MIN_EXISTING_WORDS = 100
MAX_CLAIM_NOTES = 8

_CLAIMS = re.compile(
    r"\b(?:garant\w*|guarant\w*|zertifi\w*|certifi\w*|gepr(?:ü|ue)ft\w*|testsieger\w*|lebenslang\w*|lifetime"
    r"|farbecht\w*|lichtecht\w*|waschecht\w*|reibecht\w*|farbbest(?:ä|ae)ndig\w*|colou?rfast\w*)"
    r"|\b(?:schnell\w*|kostenlos\w*)\s+(?:versand|lieferung)\w*"
    r"|\b(?:free|fast)\s+(?:shipping|delivery)"
    r"|\b100\s?%",
    re.I,
)


def plain_text(value: str) -> str:
    value = re.sub(r"<[^>]+>", " ", value or "")
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


def texts_of(value: object) -> list[str]:
    """Alle Strings aus einem verschachtelten Wert (Liste, Dict, Text)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [t for v in value.values() for t in texts_of(v)]
    if isinstance(value, (list, tuple)):
        return [t for v in value for t in texts_of(v)]
    return []


def required_words(live: dict | None) -> tuple[int, int] | None:
    """(Woerter der bisherigen Beschreibung, Mindestzahl fuer die neue) oder None ohne Massstab."""
    description = ((live or {}).get("shopware_fields") or {}).get("description")
    words = len(plain_text(description if isinstance(description, str) else "").split())
    if words < MIN_EXISTING_WORDS:
        return None
    return words, math.ceil(words * MIN_LENGTH_SHARE)


def unbacked_claims(new: object, sources: object) -> list[str]:
    """Textstellen mit Zusagen (Garantie, Zertifikat, Echtheit, Versand ...), die in keiner Quelle stehen."""
    known = plain_text(" ".join(texts_of(sources))).lower()
    found: dict[str, str] = {}
    for text in map(plain_text, texts_of(new)):
        shown_until = 0
        for match in _CLAIMS.finditer(text):
            phrase = match.group(0).lower()
            if " " in phrase:
                backed = phrase in known
                key = phrase
            else:
                key = phrase[:7]
                backed = key in known
            # A second hit inside the quoted passage would only repeat the same sentence.
            if not backed and key not in found and match.start() >= shown_until:
                start, shown_until = max(match.start() - 40, 0), match.end() + 40
                found[key] = text[start:shown_until].strip()
    return list(found.values())[:MAX_CLAIM_NOTES]
