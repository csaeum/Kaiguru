"""Gemeinsame URL-Normalisierung fuer Cross-Pipeline-Joins (Issue #178).

War vierfach dupliziert (matomo_page_metrics.py, matomo_landingpages.py,
dataforseo_keywords.py, agent4/checks.py) mit einer echten Verhaltensabweichung: die drei
Pipeline-Varianten liessen einen trailing Slash im Pfad stehen, agent4/checks.py schnitt ihn
ab (und validierte Schema/Host nicht). Diese Version kombiniert beides -- siehe
docs/ fuer den Hintergrund.
"""

from urllib.parse import urlsplit, urlunsplit


def normalize_url(raw):
    """Reduziert eine URL auf schema://host/pfad (ohne Query/Fragment/trailing Slash).

    Verwirft Nicht-URL-Eintraege (z.B. Matomos Sammelzeile "... - Andere") indem nur
    http/https mit vorhandenem Host akzeptiert wird, damit Query-Param-Varianten (z.B.
    Tracking-Parameter wie ?srsltid=..., ?gad_source=...) zusammenfallen und Seiten sauber
    ueber GSC/Matomo/DataForSEO/Sitecrawl hinweg joinbar sind.
    """
    if not raw:
        return None
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), "", ""))
