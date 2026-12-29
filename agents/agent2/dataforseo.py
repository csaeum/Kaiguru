"""
Agent 2 -- DataForSEO-Client fuer die Konkurrenzanalyse (Issue #155, Nachfolger von xovi.py).

Ersetzt die feste XOVI-Konkurrenz-Domain-Pruefung durch echte DataForSEO-Live-Calls: wer steht
TATSAECHLICH gerade vor uns fuer das Primaer-Keyword (serp/google/organic/live/advanced), und
rankt eine kuratierte Konkurrenz-Domain ueberhaupt fuer eines unserer eigenen Ziel-Keywords
(dataforseo_labs/google/ranked_keywords/live, domain-scoped). Zugangsdaten kommen pro Mandant
verschluesselt aus shared.tenant_credentials (db.get_dataforseo_credential()) -- Kaiguru ist
multi-tenant (#158), ein globaler Flat-Key (wie das alte XOVI_API_KEY) waere ein Rueckschritt.

Best effort wie das alte xovi.py: leere Liste/None bei fehlenden Zugangsdaten, unbekanntem
sales_channel oder DataForSEO-Fehler -- blockiert Agent 2 nie.
"""

import urllib.parse

import httpx

import db

API_ROOT = "https://api.dataforseo.com/v3"
_OK_STATUS = 20000

SENGINE_BY_CHANNEL = {
    "de": ("Germany", "German"),
    "at": ("Austria", "German"),
    "ch": ("Switzerland", "German"),
    "international": ("United States", "English"),
    "fr": ("France", "French"),
}


def _auth(tenant: str) -> tuple[str, str] | None:
    creds = db.get_dataforseo_credential(tenant)
    if not creds:
        return None
    return creds["login"], creds["password"]


def _domain_of(url: str) -> str | None:
    """https://www.mitbewerber-c.example/... -> mitbewerber-c.example. Fuer den domain-scoped ranked_keywords-
    Call, der eine reine Domain als target erwartet (kein Wildcard-Pattern wie bei XOVI)."""
    host = (urllib.parse.urlparse(url).netloc or url).lower()
    return host[4:] if host.startswith("www.") else host or None


def get_keyword_rankings(
    keyword: str, sales_channel: str, tenant: str, limit: int = 10
) -> tuple[list[dict], str | None, float]:
    """Echte Live-SERP-Rankings (url, position) fuer ein Keyword (serp/google/organic/live/
    advanced). Best effort: leere Liste bei fehlenden Zugangsdaten/Keyword/sales_channel oder
    DataForSEO-Fehler (z.B. sehr seltene Keywords ohne Daten). Zweiter Rueckgabewert ist ein
    Klartext-Fehlergrund (None bei Erfolg) -- UX-Feedback 2026-07-05: soll in cf-review sichtbar
    sein WARUM keine Konkurrenten gefunden wurden, statt einer stillen leeren Liste. Dritter
    Rueckgabewert die realen Kosten laut DataForSEO-Response (AC #155: "Kosten pro Live-Call
    sichtbar machen" -- einfacher als XOVIs Vorher/Nachher-Credits-Diff, da DataForSEO den Preis
    direkt pro Call zurueckgibt)."""
    auth = _auth(tenant)
    location_language = SENGINE_BY_CHANNEL.get(sales_channel)
    if not auth or not keyword or not location_language:
        return [], None, 0.0
    location, language = location_language

    tasks = [
        {
            "keyword": keyword,
            "location_name": location,
            "language_name": language,
            "device": "desktop",
            "depth": limit,
        }
    ]
    try:
        resp = httpx.post(
            f"{API_ROOT}/serp/google/organic/live/advanced",
            auth=auth,
            json=tasks,
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        return [], f"DataForSEO-Fehler: {exc}", 0.0

    db.record_dataforseo_raw(tenant, "serp/google/organic/live/advanced", tasks, data)
    cost = float(data.get("cost") or 0.0)
    db.record_dataforseo_cost(tenant, "serp_check", cost)
    if data.get("status_code") != _OK_STATUS:
        return [], data.get("status_message") or "DataForSEO-Fehler (kein Grund angegeben)", cost

    task_result = (data.get("tasks") or [{}])[0]
    if task_result.get("status_code") != _OK_STATUS:
        return [], task_result.get("status_message") or "DataForSEO-Fehler (kein Grund angegeben)", cost

    results = task_result.get("result") or []
    items = results[0].get("items") if results else []
    rankings = [
        {"url": it.get("url"), "position": it.get("rank_group")} for it in items if it.get("type") == "organic"
    ][:limit]
    return rankings, None, cost


def get_domain_keywords(base_url: str, sales_channel: str, tenant: str, limit: int = 20) -> tuple[list[dict], float]:
    """Alle Keywords fuer die eine Domain laut DataForSEO rankt (dataforseo_labs/google/
    ranked_keywords/live, domain-scoped -- ersetzt XOVIs getKeywords). Fuer kuratierte
    Konkurrenten die im aktuellen Primaer-/Zusatz-Keyword-SERP-Check nicht auftauchen: zeigt ob
    die Domain trotzdem ein relevanter Player im Themenfeld ist. Best effort: leere Liste bei
    fehlenden Zugangsdaten/unbekanntem sales_channel/DataForSEO-Fehler. Zweiter Rueckgabewert
    die realen Kosten laut DataForSEO-Response (siehe get_keyword_rankings())."""
    auth = _auth(tenant)
    location_language = SENGINE_BY_CHANNEL.get(sales_channel)
    target = _domain_of(base_url)
    if not auth or not target or not location_language:
        return [], 0.0
    location, language = location_language

    tasks = [
        {
            "target": target,
            "location_name": location,
            "language_name": language,
            "limit": max(0, min(limit, 1000)),
        }
    ]
    try:
        resp = httpx.post(
            f"{API_ROOT}/dataforseo_labs/google/ranked_keywords/live",
            auth=auth,
            json=tasks,
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return [], 0.0

    db.record_dataforseo_raw(tenant, "dataforseo_labs/google/ranked_keywords/live", tasks, data)
    cost = float(data.get("cost") or 0.0)
    db.record_dataforseo_cost(tenant, "domain_keywords", cost)
    if data.get("status_code") != _OK_STATUS:
        return [], cost
    results = (data.get("tasks") or [{}])[0].get("result") or []
    items = results[0].get("items") if results else []
    keywords = [{"keyword": kw} for it in items if (kw := (it.get("keyword_data") or {}).get("keyword"))]
    return keywords, cost
