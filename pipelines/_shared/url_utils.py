"""Gemeinsame URL-Normalisierung fuer Cross-Pipeline-Joins (Issue #178).

War vierfach dupliziert (matomo_page_metrics.py, matomo_landingpages.py,
dataforseo_keywords.py, agent4/checks.py) mit einer echten Verhaltensabweichung: die drei
Pipeline-Varianten liessen einen trailing Slash im Pfad stehen, agent4/checks.py schnitt ihn
ab (und validierte Schema/Host nicht). Diese Version kombiniert beides -- siehe
docs/ fuer den Hintergrund.
"""

from urllib.parse import urljoin, urlsplit, urlunsplit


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


def _without_www(netloc):
    return netloc.lower().removeprefix("www.")


def _link_key(url):
    normalized = normalize_url(url)
    if normalized is None:
        return None
    parts = urlsplit(normalized)
    return _without_www(parts.netloc) + parts.path


class InternalLinkCheck:
    """Decides whether a link into the own shop is proven to exist.

    Relative links are resolved against the page they appear on. Without crawl data no internal
    link can be proven, so every one of them counts as unverified. External links are not judged.
    """

    def __init__(self, known_urls, page_url=None):
        known = known_urls or set()
        self.page_url = page_url or ""
        self.known = {_link_key(url) for url in known}
        self.hosts = {_without_www(urlsplit(url).netloc) for url in [*known, self.page_url] if url}
        self.hosts.discard("")

    def is_unverified(self, href):
        href = (href or "").strip()
        if href.startswith("#"):
            return False
        parts = urlsplit(href)
        if parts.scheme not in ("", "http", "https"):
            return False
        if parts.netloc and _without_www(parts.netloc) not in self.hosts:
            return False
        key = _link_key(urljoin(self.page_url, href))
        return key is None or key not in self.known
