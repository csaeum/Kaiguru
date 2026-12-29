"""
Agent 3 – schlichtes HTML fuer Produktbeschreibungen.

Das Shop-Theme formatiert Klassen wie ``product-description`` fuer die Produktkarten im Listing
(feste Hoehe, drei Zeilen, ``overflow: hidden``). Packt das Modell die Beschreibung in einen
Umschlag mit dieser Klasse, zeigt die Produktseite nur ca. drei Zeilen. Deshalb entfernt dieses
Modul vor dem Speichern alle ``class``-Attribute und einen Umschlag-``div`` um den ganzen Text.
Das Modell haelt sich trotz Prompt-Regel nicht immer daran (live gesehen 2026-11-19).
"""

import re

_CLASS_ATTR_RE = re.compile(r"""\sclass\s*=\s*(?:"[^"]*"|'[^']*')""", re.I)
_EMPTY_ICON_RE = re.compile(r"<i\b[^>]*>\s*</i>\s*", re.I)
_WRAPPER_RE = re.compile(r"^\s*<div\b[^>]*>(.*)</div>\s*$", re.I | re.S)


def _balanced_divs(fragment: str) -> bool:
    """True, wenn jedes <div> im Fragment auch wieder geschlossen wird (und nie zu frueh)."""
    depth = 0
    for m in re.finditer(r"<(/?)div\b", fragment, re.I):
        depth += -1 if m.group(1) else 1
        if depth < 0:
            return False
    return depth == 0


def clean_product_html(html: str) -> tuple[str, list[str]]:
    """Entfernt class-Attribute und einen aeusseren Umschlag-<div>. Gibt (html, Hinweise) zurueck."""
    notes: list[str] = []
    if not html:
        return html, notes

    cleaned, n_classes = _CLASS_ATTR_RE.subn("", html)
    if n_classes:
        notes.append(f"{n_classes} class-Attribut(e) entfernt")
    cleaned = _EMPTY_ICON_RE.sub("", cleaned)

    # Umschlag nur entfernen, wenn er wirklich den ganzen Text umschliesst (innen ausgeglichen).
    while True:
        m = _WRAPPER_RE.match(cleaned)
        if not m or not _balanced_divs(m.group(1)):
            break
        cleaned = m.group(1).strip()
        notes.append("Umschlag-div entfernt")

    return cleaned, notes
