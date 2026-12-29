"""
CTR-gewichtete Sichtbarkeitsformel (Issue #154, ausgelagert in Issue #197) -- gemeinsam genutzt
von own_visibility_index.py (eigene Domains) und dataforseo_competitors.py (Konkurrenten), damit
beide Seiten exakt dieselbe, vergleichbare Formel anwenden statt einer Code-Duplizierung.

Formel + Begruendung: docs/datamodel.md -> own_visibility_index.
"""

FORMULA_VERSION = 1

# Grobe Orientierung an oeffentlich bekannten organischen CTR-Studien (Positions-Buckets),
# bewusst NICHT DataForSEOs eigene etv-Kennzahl (deren CTR-Modell ist nicht offengelegt -
# exakt dieselbe Blackbox, die XOVIs alter OVI schon war). Siehe docs/datamodel.md.
CTR_WEIGHTS = {
    1: 0.32,
    2: 0.17,
    3: 0.11,
    4: 0.08,
    5: 0.06,
    6: 0.05,
    7: 0.04,
    8: 0.03,
    9: 0.03,
    10: 0.02,
}


def ctr_weight(position: int | None) -> float:
    if position is None:
        return 0.0
    if position in CTR_WEIGHTS:
        return CTR_WEIGHTS[position]
    if position <= 20:
        return 0.01
    if position <= 50:
        return 0.003
    return 0.001


def compute_score(rows: list[tuple[int | None, int | None]]) -> dict:
    """rows: Liste aus (position, search_volume)-Tupeln. Liefert dieselbe Aggregation, die
    own_visibility_index.py::compute_and_store() und die Konkurrenz-Berechnung brauchen."""
    keyword_count = 0
    total_search_volume = 0
    visibility_score = 0.0
    for position, search_volume in rows:
        sv = search_volume or 0
        keyword_count += 1
        total_search_volume += sv
        visibility_score += sv * ctr_weight(position)
    return {
        "keyword_count": keyword_count,
        "total_search_volume": total_search_volume,
        "visibility_score": visibility_score,
    }
