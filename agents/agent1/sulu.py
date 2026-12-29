"""
Sulu-MCP-Client (Issue #265 Phase 4) — nur cms_id-Aufloesung.

cf_tasks.cms_id wird sonst so gut wie nie automatisch gesetzt (identisches Problem wie bei
Shopware, siehe shopware.py::resolve_cms_id() -- kein UI-Weg um cms_id von Hand zu setzen).
Agent 5 ist reiner UPDATE-Schreiber (nie CREATE), braucht die cms_id also zwingend, bevor eine
Sulu-Aufgabe geschrieben werden kann.

Eigenstaendiges, schlankes Modul statt Import von agents/agent5/sulu.py -- analog zum bereits
bestehenden Muster, dass agent1/shopware.py und agent5/shopware.py zwei getrennte Module sind
(jeder Agent-Container hat sein eigenes Docker-Image, kein Cross-Container-Import moeglich).
Anders als agent5/sulu.py's SuluClient (Schreiben, Tool-Whitelist fuer page_get/update/publish)
braucht dieses Modul nur EIN MCP-Tool: sulu_page_list (Lesen).

Sulu bietet -- anders als Shopwares seo-url-Suche (exakter Filter auf seoPathInfo) -- keinen
serverseitigen Exact-Match-Filter auf die URL. sulu_content_search ist Volltext-Fuzzy-Suche
("Only published content is searchable") und daher fuer eine zuverlaessige Aufloesung ungeeignet
(live gegen die DDEV-Instanz geprueft, Issue #265 Phase 4: das Tool-Schema hat kein exaktes
URL-Feld). sulu_page_list(webspace, locale) OHNE parentId liefert dagegen -- live verifiziert --
eine FLACHE Liste ALLER Seiten des Webspaces (nicht nur Root-Level, Kind-Seiten sind enthalten),
inkl. des echten data.url-Felds. resolve_cms_id() paginiert deshalb client-seitig durch
sulu_page_list und vergleicht data.url exakt gegen den URL-Pfad -- dieselbe
Exact-Match-Philosophie wie bei Shopwares seoPathInfo-Filter, nur ohne Serverseiten-Unterstuetzung.
"""

import json
from urllib.parse import urlparse

import httpx

import db

_ALLOWED_TOOLS = frozenset({"sulu_page_list"})

_PAGE_LIST_LIMIT = 100
_MAX_PAGES_SCANNED = 50  # Sicherheitsgrenze -- 50 * 100 = 5000 Seiten, mehr als jeder reale Shop


def _get_credential(tenant: str) -> dict:
    cred = db.get_shopware_credential(tenant, "sulu")
    if not cred:
        raise ValueError(
            f"Keine Sulu-Zugangsdaten fuer Mandant '{tenant}' in shared.tenant_credentials " "hinterlegt (Issue #265)."
        )
    missing = [k for k in ("mcp_server_url", "client_id", "client_secret", "refresh_token") if not cred.get(k)]
    if missing:
        raise ValueError(f"Sulu-Zugangsdaten fuer '{tenant}' unvollstaendig (fehlt: {', '.join(missing)}).")
    return cred


def _refresh_access_token(tenant: str, cred: dict) -> str:
    """Muss den rotierten refresh_token zurueckschreiben (Issue #265 Phase 4, live gefunden
    2026-09-21): der sulu/mcp-bundle-Token-Endpoint rotiert den refresh_token bei JEDEM Tausch
    (identisches Verhalten wie agent5/sulu.py::_refresh_access_token()). Ohne db.
    update_sulu_refresh_token() haette bereits der zweite resolve_cms_id()-Aufruf mit dem dann
    ungueltigen alten Token scheitern muessen -- live per echtem Zweitaufruf gegen die DDEV-
    Instanz reproduziert, bevor dieser Rueckschreibe-Schritt ergaenzt wurde."""
    base = cred["mcp_server_url"].rstrip("/")
    r = httpx.post(
        f"{base}/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": cred["refresh_token"],
            "client_id": cred["client_id"],
            "client_secret": cred["client_secret"],
        },
        timeout=30,
    )
    r.raise_for_status()
    data = r.json()
    new_refresh = data.get("refresh_token")
    if new_refresh and new_refresh != cred["refresh_token"]:
        db.update_sulu_refresh_token(tenant, new_refresh)
    return data["access_token"]


class _McpSession:
    def __init__(self, tenant: str) -> None:
        cred = _get_credential(tenant)
        self._base = cred["mcp_server_url"].rstrip("/")
        self._token = _refresh_access_token(tenant, cred)
        self._session_id: str | None = None
        self._request_id = 0

    def _headers(self) -> dict:
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    def _rpc(self, method: str, params: dict | None = None) -> dict:
        self._request_id += 1
        body = {"jsonrpc": "2.0", "id": self._request_id, "method": method}
        if params is not None:
            body["params"] = params
        r = httpx.post(self._base, content=json.dumps(body), headers=self._headers(), timeout=60)
        r.raise_for_status()
        if not self._session_id and "Mcp-Session-Id" in r.headers:
            self._session_id = r.headers["Mcp-Session-Id"]
        data = r.json()
        if "error" in data:
            raise RuntimeError(f"Sulu-MCP-Fehler ({method}): {data['error']}")
        return data.get("result") or {}

    def call_tool(self, name: str, arguments: dict) -> dict:
        if name not in _ALLOWED_TOOLS:
            raise ValueError(f"Sulu-Tool '{name}' ist in agent1/sulu.py nicht freigegeben.")
        if not self._session_id:
            self._rpc(
                "initialize",
                {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "kaiguru-agent1", "version": "1"},
                },
            )
        result = self._rpc("tools/call", {"name": name, "arguments": arguments})
        if result.get("isError"):
            raise RuntimeError(f"Sulu-Tool-Fehler: {result}")
        if "structuredContent" in result:
            return result["structuredContent"]
        content = result.get("content")
        if isinstance(content, list) and content:
            text = content[0].get("text") if isinstance(content[0], dict) else None
            if text:
                return json.loads(text)
        return result


def resolve_cms_id(url: str, tenant: str, webspace: str, locale: str) -> str | None:
    """Loest die cms_id (Sulu-Seiten-UUID) aus einer Storefront-URL auf, per exaktem Abgleich
    gegen sulu_page_list.data.url -- siehe Modul-Docstring fuer die Begruendung. Liefert None
    wenn keine Seite mit exakt passender URL gefunden wird."""
    path = "/" + urlparse(url).path.strip("/")
    if path == "/":
        return None

    session = _McpSession(tenant)
    page = 1
    while page <= _MAX_PAGES_SCANNED:
        result = session.call_tool(
            "sulu_page_list",
            {
                "webspace": webspace,
                "locale": locale,
                "page": page,
                "limit": _PAGE_LIST_LIMIT,
            },
        )
        pages = result.get("pages") or []
        for p in pages:
            if (p.get("data") or {}).get("url") == path:
                return p.get("uuid")
        if len(pages) < _PAGE_LIST_LIMIT:
            return None
        page += 1
    return None
