"""
Agent 4 – Prüfung der strukturierten Daten im Entwurf (Issue #170 Teil 2).

Die Produkt- und Kategorie-Schemas erzeugt das Shop-Theme, nicht der Entwurf. Geprüft wird deshalb
nur, was der Entwurf selbst mitbringt: eingebettetes JSON-LD (Body oder HTML-Zusatzfelder), das
fertige DefinedTerm-Array aus dem Feld `defined_terms_json` und die FAQ-Einträge. Ein kaputtes
JSON-LD kostet im Shop das Rich Result, deshalb FAIL; fehlende Empfehlungen sind WARN.
Gibt (notes, hard_fail) zurück, damit checks.run_checks() sie nur anhängen muss.
"""

import json
import re

_LD_SCRIPT_RE = re.compile(r"<script[^>]*type\s*=\s*[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.I | re.S)


def _items(data: object) -> list[dict]:
    """Flacht ein JSON-LD-Dokument (Objekt, Liste oder @graph) in eine Liste von Knoten."""
    if isinstance(data, list):
        return [n for entry in data for n in _items(entry)]
    if isinstance(data, dict):
        graph = data.get("@graph")
        return _items(graph) if isinstance(graph, list) else [data]
    return []


def _is_ld_json(value: str) -> bool:
    """Ein Zusatzfeld zählt als JSON-LD, wenn es wie JSON beginnt und einen @context nennt."""
    text = value.strip()
    return text[:1] in ("[", "{") and "@context" in text


def _check_node(node: dict, notes: list[str]) -> bool:
    """Prüft einen JSON-LD-Knoten, True bei hartem Fehler."""
    node_type = node.get("@type")
    if not node_type:
        notes.append("FAIL JSON-LD-Knoten ohne @type")
        return True
    label = node_type if isinstance(node_type, str) else "/".join(map(str, node_type))
    if label == "DefinedTerm":
        if not str(node.get("name") or "").strip():
            notes.append("FAIL JSON-LD DefinedTerm ohne name")
            return True
        if not node.get("sameAs"):
            notes.append(f"WARN JSON-LD DefinedTerm '{node['name']}' ohne sameAs")
    elif label == "FAQPage" and not node.get("mainEntity"):
        notes.append("FAIL JSON-LD FAQPage ohne mainEntity")
        return True
    return False


def _check_faq(faq: object, notes: list[str]) -> bool:
    """Google verlangt je FAQ-Eintrag Frage und Antwort."""
    if not isinstance(faq, list) or not faq:
        return False
    incomplete = [
        i + 1
        for i, entry in enumerate(faq)
        if not isinstance(entry, dict) or not str(entry.get("q") or "").strip() or not str(entry.get("a") or "").strip()
    ]
    if incomplete:
        nums = ", ".join(map(str, incomplete[:5]))
        notes.append(f"FAIL FAQ-Eintrag ohne Frage oder Antwort (Nr. {nums}), Rich Result FAQ wäre ungültig")
        return True
    if len(faq) < 2:
        notes.append("WARN Nur ein FAQ-Eintrag (mindestens 2 empfohlen)")
    return False


def check_structured_data(
    draft: dict, cms_type: str | None = None, term_context: list[dict] | None = None
) -> tuple[list[str], bool]:
    notes: list[str] = []
    hard_fail = False
    extra = draft.get("extra") or {}

    # JSON-LD aus dem Body und aus allen HTML-/JSON-Zusatzfeldern einsammeln.
    blobs: list[str] = []
    for text in [draft.get("body") or ""] + [v for v in extra.values() if isinstance(v, str)]:
        blobs.extend(m.strip() for m in _LD_SCRIPT_RE.findall(text))
        if _is_ld_json(text):
            blobs.append(text.strip())

    nodes: list[dict] = []
    for blob in blobs:
        try:
            nodes.extend(_items(json.loads(blob)))
        except ValueError as exc:
            notes.append(f"FAIL JSON-LD nicht parsebar: {str(exc)[:80]}")
            hard_fail = True

    for node in nodes:
        hard_fail = _check_node(node, notes) or hard_fail

    hard_fail = _check_faq(extra.get("faq"), notes) or hard_fail

    # Ein Glossar mit verifizierten Begriffen soll ein DefinedTerm mitbringen (Referenzfall, Migration 53).
    if cms_type == "shopware_glossary":
        verified = [t for t in term_context or [] if t.get("wikidata_id")]
        has_defined_term = any(n.get("@type") == "DefinedTerm" for n in nodes)
        if verified and not has_defined_term:
            notes.append("WARN Glossar-Entwurf ohne DefinedTerm-JSON-LD (verifizierte Begriffe sind vorhanden)")

    return notes, hard_fail
