"""
Gemeinsame Domain-Extraktion fuer die DataForSEO-Backlinks-Skripte (Issue #208/#209).

- `_domain_from_urlpattern`: '*.example.de/*' -> 'example.de'
  (Format von dataforseo_own_domains.urlpattern, identisch zu dataforseo_keywords.py::_target_domain)
- `_domain_from_url`:        'https://www.mitbewerber-a.example' -> 'mitbewerber-a.example'
  (Format von dataforseo_competitor_sources.base_url, wie dataforseo_competitors.py)
"""

import re
import urllib.parse

_URLPATTERN_RE = re.compile(r"^\*?\.?([a-z0-9.-]+\.[a-z]{2,})/?\*?$", re.IGNORECASE)


def domain_from_urlpattern(urlpattern: str) -> str | None:
    match = _URLPATTERN_RE.match((urlpattern or "").strip())
    return match.group(1) if match else None


def domain_from_url(base_url: str) -> str | None:
    host = (urllib.parse.urlparse(base_url or "").netloc or base_url or "").lower()
    return host[4:] if host.startswith("www.") else host or None
