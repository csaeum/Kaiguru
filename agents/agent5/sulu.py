"""
Sulu-MCP-Client (Issue #265 Phase 3) — Lesen/Schreiben ueber den offiziellen
sulu/mcp-bundle-Server (JSON-RPC 2.0 ueber Streamable HTTP, /admin/mcp).

Analog zu shopware.py (Backup-vor-Schreiben-Invariant, Reader/Writer-Gedanke), aber technisch
anders: kein REST-PATCH, sondern MCP-Tool-Aufrufe; Auth per OAuth-2.1-Refresh-Token statt
client_credentials (das MCP-Bundle unterstuetzt client_credentials nicht, siehe Issue-#265-
Recherche/Plan).

Sicherheits-Haertung (bestaetigt 2026-09-21, siehe Issue-265-Kommentar):
- SuluClient ruft NUR die unten whitelisteten Tools auf — kein generischer Tool-Passthrough,
  obwohl der Server 35 Tools anbietet.
- dangerous_tools.publish muss auf der Sulu-Instanz aktiv gesetzt sein
  (config/packages/sulu_mcp.yaml), sonst schlaegt sulu_content_publish serverseitig fehl.

Block-Support (Punkte 1-3 aus Issue #265 Kommentar #4718, umgesetzt 2026-09-21): einige
Sulu-Templates (z.B. iw_theme_default, shop-page) haben statt/zusaetzlich zu einem einzelnen
Body-Feld eine Liste zuweisbarer Content-BLOECKE (sulu_block_add/_update/_list/_reorder).
Dieses Modul stellt den Block-Mechanismus als Capability bereit (SuluClient-Methoden +
resolve_block_field_schema()/filter_content_fields() als schema-getriebene Content-vs-Layout-
Trennung, siehe dort) -- ist aber BEWUSST NICHT in _process_sulu() (agents/agent5/main.py)
verdrahtet. Zwei Dinge fehlen dafuer noch (siehe Issue-265-Kommentar, dort Punkte 4+5):
Agent 3 muesste Content in mehrere benannte Bloecke statt Flieaesstext aufteilen (groessere
Prompt-/Draft-Format-Aenderung), und es gibt noch kein entschiedenes Produktiv-Template, gegen
das sich diese Aufteilung sinnvoll designen liesse -- die DDEV-Instanz zeigt nur, dass der
Mechanismus technisch funktioniert.
"""

import json

import httpx

import db

# cms_type -> Sulu-Entity-Typ. Sulu kennt technisch nur "pages" -- ein eigener Artikel-Typ
# existiert im MCP-Tool-Katalog zwar (sulu_article_*), die Test-Instanz hat aber keine
# Artikel-Bundle-Konfiguration. sulu_blog wird deshalb (Phase 3) als normale Sulu-Seite mit
# Blog-Template behandelt, kein sulu_article_* Zugriff.
ENTITY_MAP: dict[str, str] = {
    "sulu_page": "page",
    "sulu_blog": "page",
}

# Whitelist der tatsaechlich aufgerufenen MCP-Tools (Haertung, siehe Issue-265-Kommentar) --
# der Server bietet 35 Tools an (Medien, Snippets, Tags, Kategorien, ...), Agent 5 braucht nur
# diese acht (drei aus Phase 3 + fuenf fuer den Block-Support-Mechanismus).
_ALLOWED_TOOLS = frozenset(
    {
        "sulu_page_get",
        "sulu_page_update",
        "sulu_content_publish",
        "sulu_get_context",
        "sulu_block_list",
        "sulu_block_add",
        "sulu_block_update",
        "sulu_block_reorder",
    }
)

# Feldnamen, die live gegen die DDEV-Instanz an den Blocktypen "text"/"text_images" als reine
# Layout-/Design-Felder identifiziert wurden (Issue #265, 2026-09-21) -- stammen erkennbar aus
# einer gemeinsamen "appearance"/"settings"-XML-Section, die sulu_get_context NICHT von den
# echten Content-Feldern trennt (siehe Modul-Docstring/Issue-Kommentar #4718). Diese Namen
# wiederholen sich pro Konvention ueber (vermutlich) alle Blocktypen des iw-Theme-Bundles --
# als blocktyp-uebergreifende Deny-List gepflegt statt einer Pro-Blocktyp-Allowlist (bei 15
# Blocktypen allein in iw_theme_default unpraktikabel). Bei einem neuen, abweichend benannten
# Blocktyp hier ergaenzen, falls filter_content_fields() ein Layout-Feld durchlaesst.
_KNOWN_LAYOUT_FIELD_NAMES: frozenset[str] = frozenset(
    {
        "variant",
        "style",
        "marginTop",
        "marginBottom",
        "lateralMargins",
        "paddingTop",
        "paddingBottom",
        "paddingLateral",
        "blockRadius",
        "paragraphImageRadius",
        "customId",
        "customClasses",
    }
)

# field_key (aus content_drafts) -> Sulu-Property, PRO cms_type. seo.title/description/keywords
# sind stabile, template-unabhaengige Sulu-API-Felder. Der Body-Property-Name ("article") ist
# dagegen TEMPLATE-abhaengig -- Sulu-Templates definieren ihre content-Properties frei, das ist
# kein von Sulu selbst vorgegebener Name. Aktuell auf das generische "default"-Template der
# DDEV-Testinstanz (sulu/skeleton) gemappt, siehe config/templates/pages/default.xml dort.
# MUSS angepasst werden, sobald ein echtes Produktiv-Blog-/Seiten-Template in Sulu angelegt
# wird (kein Blocker fuer Phase 3 -- es gibt noch keine Produktivinstanz zu beschreiben).
SULU_TEMPLATE_MAP: dict[str, dict] = {
    "sulu_blog": {"template": "default", "body_property": "article"},
    "sulu_page": {"template": "default", "body_property": "article"},
}


def _get_credential(tenant: str) -> dict:
    """Nutzt db.get_shopware_credential() mit service='sulu' -- die Funktion ist trotz ihres
    Namens generisch (fragt shared.tenant_credentials nach tenant_slug+service ab, siehe
    Docstring dort)."""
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
    """Tauscht den dauerhaften refresh_token gegen ein frisches Access-Token (OAuth-2.1
    Authorization-Code-Flow, einmaliger Consent vorab -- siehe Wiki, administration/zugangsdaten-externe-dienste).

    Manche OAuth-2.1-Server -- u.a. league/oauth2-server-bundle, die Basis von sulu/mcp-bundle
    -- rotieren den refresh_token bei jedem Tausch. Ein neu ausgestellter Token wird deshalb
    sofort zurueckgeschrieben (db.update_sulu_refresh_token), sonst scheitert der naechste
    Agent-5-Lauf mit dem dann ungueltigen alten Wert."""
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


def _unwrap_tool_result(result: dict):
    """MCP-tools/call-Antworten kapseln das eigentliche Tool-Ergebnis je nach Server
    unterschiedlich: strukturiert unter 'structuredContent', als JSON-String im ersten
    'content'-Textblock, oder (einfache Server) direkt als 'result'. Live gegen die echte
    DDEV-Instanz verifiziert (2026-09-21, sulu_page_get/_update/_content_publish): der
    sulu/mcp-bundle-Server liefert 'structuredContent' IMMER zusaetzlich zu 'content[0].text'
    (identischer Inhalt, doppelt) -- der erste Zweig greift also in der Praxis stets, die
    beiden Fallbacks bleiben als Haertung fuer andere/kuenftige Server-Versionen."""
    if result.get("isError"):
        raise RuntimeError(f"Sulu-Tool-Fehler: {result}")
    if "structuredContent" in result:
        return result["structuredContent"]
    content = result.get("content")
    if isinstance(content, list) and content:
        first = content[0]
        text = first.get("text") if isinstance(first, dict) else None
        if text:
            try:
                return json.loads(text)
            except (TypeError, ValueError):
                return {"_raw_text": text}
    return result


class SuluClient:
    """MCP-JSON-RPC-Client. Ein Aufruf = initialize (Session eroeffnen) + ein bis zwei
    tools/call, danach wird die Session verworfen -- kein Session-Pooling noetig bei Agent 5s
    Aufrufmuster (ein Task-Lauf macht hoechstens einen get_page + einen update_page + einen
    publish, kein Dauerbetrieb)."""

    def __init__(self, tenant: str) -> None:
        self._tenant = tenant
        self._cred = _get_credential(tenant)
        self._base = self._cred["mcp_server_url"].rstrip("/")
        self._token = _refresh_access_token(tenant, self._cred)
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

    def _ensure_session(self) -> None:
        if not self._session_id:
            self._rpc(
                "initialize",
                {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "kaiguru-agent5", "version": "1"},
                },
            )

    def _call_tool(self, name: str, arguments: dict) -> dict:
        if name not in _ALLOWED_TOOLS:
            raise ValueError(f"Sulu-Tool '{name}' ist nicht freigegeben (Whitelist, Issue #265).")
        self._ensure_session()
        result = self._rpc("tools/call", {"name": name, "arguments": arguments})
        return _unwrap_tool_result(result)

    def get_page(self, webspace: str, locale: str, uuid: str) -> dict:
        return self._call_tool("sulu_page_get", {"webspace": webspace, "locale": locale, "uuid": uuid})

    def update_page(self, uuid: str, locale: str, **fields) -> dict:
        args = {"uuid": uuid, "locale": locale, **{k: v for k, v in fields.items() if v is not None}}
        return self._call_tool("sulu_page_update", args)

    def publish(self, uuid: str, locale: str, entity_type: str = "page") -> dict:
        return self._call_tool("sulu_content_publish", {"type": entity_type, "uuid": uuid, "locale": locale})

    def get_context(self) -> dict:
        """Liefert das vollstaendige Feldschema aller Templates dieser Instanz (inkl.
        globalBlocks-Definitionen) -- Grundlage fuer resolve_block_field_schema(). Keine
        Argumente noetig (live verifiziert, Issue #265)."""
        return self._call_tool("sulu_get_context", {})

    def list_blocks(
        self,
        entity_type: str,
        uuid: str,
        locale: str,
        block_property: str,
        page: int = 1,
        limit: int = 100,
        parent_block_id: str | None = None,
    ) -> dict:
        args = {
            "type": entity_type,
            "uuid": uuid,
            "locale": locale,
            "blockProperty": block_property,
            "page": page,
            "limit": limit,
        }
        if parent_block_id is not None:
            args["parentBlockId"] = parent_block_id
        return self._call_tool("sulu_block_list", args)

    def add_block(
        self,
        entity_type: str,
        uuid: str,
        locale: str,
        block_property: str,
        block_type: str,
        block_data: dict,
        position: int | None = None,
        parent_block_id: str | None = None,
    ) -> dict:
        args = {
            "type": entity_type,
            "uuid": uuid,
            "locale": locale,
            "blockProperty": block_property,
            "blockType": block_type,
            "blockData": block_data,
        }
        if position is not None:
            args["position"] = position  # type: ignore[assignment]  # see #345
        if parent_block_id is not None:
            args["parentBlockId"] = parent_block_id
        return self._call_tool("sulu_block_add", args)

    def update_block(
        self,
        entity_type: str,
        uuid: str,
        locale: str,
        block_data: dict,
        block_id: str | None = None,
        block_index: int | None = None,
        block_property: str | None = None,
    ) -> dict:
        if block_id is None and block_index is None:
            raise ValueError("update_block() braucht entweder block_id oder block_index.")
        args = {"type": entity_type, "uuid": uuid, "locale": locale, "blockData": block_data}
        if block_id is not None:
            args["blockId"] = block_id
        if block_index is not None:
            args["blockIndex"] = block_index  # type: ignore[assignment]  # see #345
        if block_property is not None:
            args["blockProperty"] = block_property
        return self._call_tool("sulu_block_update", args)

    def reorder_block(self, entity_type: str, uuid: str, locale: str, block_property: str, new_order: list) -> dict:
        return self._call_tool(
            "sulu_block_reorder",
            {
                "type": entity_type,
                "uuid": uuid,
                "locale": locale,
                "blockProperty": block_property,
                "newOrder": new_order,
            },
        )


def resolve_block_field_schema(context: dict, template: str, block_type: str, entity_type: str = "page") -> dict:
    """Loest das Feldschema eines Blocktyps innerhalb eines Templates auf. Live-verifizierte
    Struktur von sulu_get_context (Issue #265, 2026-09-21): context['templates'] ist NACH
    entity_type geschachtelt (context['templates']['page'][template] = {key, fields: [...]}),
    context['globalBlocks'] ist eine LISTE wiederverwendbarer Blocktyp-Definitionen
    ({key, label, fields: [...]}) -- ein Template referenziert einen Blocktyp nur ueber dessen
    globalBlock-key (siehe 'blocks'-Feld eines Templates, dort types[block_type]['globalBlock']).
    Gibt die Feldliste als dict field_name -> Felddefinition zurueck (Keys direkt fuer
    filter_content_fields() als Set nutzbar). Wirft ValueError mit sprechender Meldung statt
    still leerzulaufen, wenn Template oder Blocktyp nicht existieren."""
    entities = context.get("templates") or {}
    templates = entities.get(entity_type) or {}
    tpl = templates.get(template)
    if tpl is None:
        raise ValueError(
            f"Template '{template}' (entity_type={entity_type!r}) nicht in sulu_get_context "
            f"gefunden (bekannt: {sorted(templates)})."
        )
    global_blocks = context.get("globalBlocks") or []
    block_def = next((b for b in global_blocks if b.get("key") == block_type), None)
    if block_def is None:
        raise ValueError(
            f"Blocktyp '{block_type}' nicht in context['globalBlocks'] gefunden "
            f"(bekannt: {sorted(b.get('key') for b in global_blocks)})."
        )
    return {f["name"]: f for f in (block_def.get("fields") or [])}


def filter_content_fields(context: dict, template: str, block_type: str, data: dict, entity_type: str = "page") -> dict:
    """Schutz gegen versehentliches Schreiben in Layout-/Design-Felder eines Blocktyps (Issue
    #265 Kommentar #4718, Punkt 3): reduziert `data` auf die Schnittmenge aus (a) echten
    Feldern des Blocktyp-Schemas (resolve_block_field_schema(), schema-getrieben statt
    hartkodiert -- Punkt 2) und (b) Feldern, die NICHT in _KNOWN_LAYOUT_FIELD_NAMES stehen.
    Keys in `data`, die dadurch herausfallen, werden nicht stillschweigend verworfen, sondern
    im Rueckgabewert weggelassen -- ein Aufrufer der pruefen will was verworfen wurde, kann
    `set(data) - set(filter_content_fields(...))` bilden."""
    schema_fields = set(resolve_block_field_schema(context, template, block_type, entity_type))
    content_fields = schema_fields - _KNOWN_LAYOUT_FIELD_NAMES
    return {k: v for k, v in data.items() if k in content_fields}


def build_payload(draft: dict, cms_type: str) -> tuple[dict, list[str]]:
    """Baut die sulu_page_update-Argumente direkt aus dem content_drafts-Row — bewusst OHNE
    field_templates/target_map: Shopwares native/customfield/editor_slot-System bildet
    CustomFields ab, die es in Sulu so nicht gibt (Template-Properties sind naeher an
    Shopwares "native"-Konzept, aber der Property-Name ist frei/template-definiert). Agent 3
    schreibt fuer content_type='blog' immer in dieselben content_drafts-Spalten
    (meta_title/meta_description/h1/body/target_keywords), unabhaengig vom Ziel-CMS — das
    reicht als stabile Quelle.

    Gibt (payload, fields_changed) zurueck."""
    cfg = SULU_TEMPLATE_MAP.get(cms_type)
    if not cfg:
        raise ValueError(f"Kein Sulu-Template-Mapping fuer cms_type={cms_type!r} (SULU_TEMPLATE_MAP).")

    changed: list[str] = []
    payload: dict = {"template": cfg["template"]}

    if draft.get("h1"):
        payload["title"] = draft["h1"]
        changed.append("title")

    if draft.get("body"):
        payload["content"] = {cfg["body_property"]: draft["body"]}
        changed.append(f"content.{cfg['body_property']}")

    seo: dict = {}
    if draft.get("meta_title"):
        seo["title"] = draft["meta_title"]
    if draft.get("meta_description"):
        seo["description"] = draft["meta_description"]
    keywords = draft.get("target_keywords")
    if keywords:
        seo["keywords"] = ", ".join(keywords)
    if seo:
        payload["seo"] = seo
        changed.extend(f"seo.{k}" for k in seo)

    return payload, changed
