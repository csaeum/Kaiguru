"""
Shopware Admin API — nur Lesen (Issue #48: Feld-vs-Quellcode-Abgleich,
Issue #45: Vorher-Rohzustand fuers Review).

Liefert zwei Dinge aus denselben Rohdaten:
- Vergleicht Headings aus dem gecrawlten Content-Container gegen die
  tatsaechlich von Agent 3/5 editierbaren Rohfelder, um headings_reserved
  (fest verankertes Twig-/Snippet-Markup) von headings_editable (wird von
  Agent 3 sowieso neu geschrieben) zu trennen (Issue #48).
- Speichert den aktuellen Shopware-Rohzustand (native Felder + customFields)
  als "Vorher"-Snapshot im Briefing, fuer die Vorher/Nachher-Anzeige in
  cf-review (Issue #45).

Read-only Integration, analog agents/agent5/shopware.py.
"""

from urllib.parse import urlparse

import httpx

import db

# cms_type -> Shopware-API-Entity (identisch zu agents/agent5/shopware.py)
# shopware_glossary (Issue #137-Folge, Glossar-Seiten) ist TECHNISCH dieselbe Shopware-Category-
# Entity wie shopware_category - eigener cms_type nur fuer eine andere Agent-3-Prompt-Ausrichtung
# ("erklaeren statt verkaufen"), kein eigenes Shopware-Entity noetig.
ENTITY_MAP: dict[str, str] = {
    "shopware_product": "product",
    "shopware_category": "category",
    "shopware_glossary": "category",
    "shopware_blog": "werkl-blog-entry",
}

# seo-url routeName -> cms_type (gemessen, nicht geraten -- live gegen die echte Shopware
# Admin API verifiziert 2026-07-05). Grundlage fuer resolve_cms_id().
# Shopware selbst kennt "shopware_glossary" nicht (gleiche Route wie jede andere Kategorie) -
# GLOSSARY_ROUTE_ALIAS in main.py gleicht den cms_type-Vergleich entsprechend an, bevor er
# gegen dieses Mapping geprueft wird.
ROUTE_TO_CMS_TYPE: dict[str, str] = {
    "frontend.detail.page": "shopware_product",
    "frontend.navigation.page": "shopware_category",
    "werkl.frontend.blog.detail": "shopware_blog",
}

# native Feldnamen fuer read_translated() je cms_type - werkl_blog_entry nutzt title/teaser
# statt name/description (Issue #71, identisch zu agents/agent5/shopware.py::BACKUP_NATIVE_MAP).
# "keywords" bei product/category (Issue #119 Punkt 15-Nachtrag, 2026-07-15): echtes natives
# Feld, live gegen die Admin-API verifiziert (translated.keywords, speist den
# <meta name="keywords">-Tag) -- werkl_blog_entry hat KEIN keywords-Feld (ebenfalls live
# verifiziert), deshalb bewusst nicht bei shopware_blog ergaenzt.
NATIVE_FIELDS_MAP: dict[str, tuple[str, ...]] = {
    "shopware_product": ("name", "metaTitle", "metaDescription", "description", "keywords"),
    "shopware_category": ("name", "metaTitle", "metaDescription", "description", "keywords"),
    "shopware_glossary": ("name", "metaTitle", "metaDescription", "description", "keywords"),
    "shopware_blog": ("title", "teaser", "metaTitle", "metaDescription"),
}


def _get_read_credential(tenant: str) -> dict:
    """Loest die shopware_read-Zugangsdaten fuer den Mandanten aus shared.tenant_credentials
    auf (Issue #250, ersetzt die frueheren flachen SW_BASE_URL/SW_READ_CLIENT_ID/SECRET-Env-
    Vars). Wirft ValueError mit klarer Meldung wenn noch keine Zugangsdaten hinterlegt sind."""
    cred = db.get_shopware_credential(tenant, "shopware_read")
    if not cred:
        raise ValueError(
            f"Keine shopware_read-Zugangsdaten fuer Mandant '{tenant}' in "
            "shared.tenant_credentials hinterlegt (Issue #250)."
        )
    return cred


def _token(base_url: str, client_id: str, client_secret: str) -> str:
    r = httpx.post(
        f"{base_url}/api/oauth/token",
        json={"grant_type": "client_credentials", "client_id": client_id, "client_secret": client_secret},
        timeout=30,
    )
    r.raise_for_status()
    return r.json()["access_token"]


def _headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def _attrs(response_data: dict) -> dict:
    """Shopware gibt je nach Format entweder JSON:API (data.attributes) oder flach zurück."""
    data = response_data.get("data", response_data)
    return data.get("attributes", data)


def resolve_cms_id(url: str, tenant: str) -> tuple[str, str] | None:
    """Loest cms_type + cms_id (die echte Shopware-Entity-UUID) aus einer beliebigen
    Storefront-URL auf, ueber die Shopware Admin API seo-url-Suche -- unabhaengig davon ob
    ein DWH-Import die URL kennt (shopware_products hat z.B. gar keine url-Spalte). cf_tasks
    .cms_id wird sonst so gut wie nie automatisch gesetzt (nur wenn die zugrundeliegende
    Opportunity es zufaellig schon hatte), was u.a. das Lesen der Shopware-CustomFields unten
    (read_translated) und die Erlebniswelt-Erkennung in Agent 5 komplett blockiert hat.
    Liefert None wenn keine kanonische seo-url gefunden wird (z.B. Seite existiert nicht mehr)."""
    path = urlparse(url).path.lstrip("/")
    if not path:
        return None
    cred = _get_read_credential(tenant)
    base_url = cred["api_url"].rstrip("/")
    token = _token(base_url, cred["client_id"], cred["client_secret"])
    r = httpx.post(
        f"{base_url}/api/search/seo-url",
        headers=_headers(token),
        json={
            "filter": [
                {"type": "equals", "field": "seoPathInfo", "value": path},
                {"type": "equals", "field": "isCanonical", "value": True},
            ],
            "limit": 1,
        },
        timeout=30,
    )
    r.raise_for_status()
    items = r.json().get("data") or []
    if not items:
        return None
    cms_type = ROUTE_TO_CMS_TYPE.get(items[0].get("routeName"))
    foreign_key = items[0].get("foreignKey")
    if not cms_type or not foreign_key:
        return None
    return cms_type, foreign_key


class ShopwareReader:
    """Read-only Integration — liest Rohfelder fuer den Headings-Abgleich (Issue #48)."""

    def __init__(self, tenant: str) -> None:
        cred = _get_read_credential(tenant)
        self._base_url = cred["api_url"].rstrip("/")
        self._headers = _headers(_token(self._base_url, cred["client_id"], cred["client_secret"]))

    def read_cms_page_id(self, entity: str, entity_id: str) -> str | None:
        r = httpx.get(f"{self._base_url}/api/{entity}/{entity_id}", headers=self._headers, timeout=30)
        r.raise_for_status()
        return _attrs(r.json()).get("cmsPageId")

    def read_translated(
        self,
        entity: str,
        entity_id: str,
        language_id: str,
        native_fields: tuple[str, ...] = ("name", "metaTitle", "metaDescription", "description"),
    ) -> dict:
        """translated.*-Felder inkl. customFields, wie von der Storefront gezeigt (inkl. Vererbung).
        Gleiche Form wie agents/agent5/shopware.py::ShopwareReader.read_translated() (Issue #45
        Teil 1) — wird als "Vorher"-Rohzustand fuers Review-Vorher/Nachher gespeichert.
        native_fields steuert WELCHE nativen Felder gelesen werden (Issue #71: siehe
        NATIVE_FIELDS_MAP)."""
        headers = {**self._headers, "sw-language-id": language_id}
        r = httpx.get(f"{self._base_url}/api/{entity}/{entity_id}", headers=headers, timeout=30)
        r.raise_for_status()
        translated = _attrs(r.json()).get("translated") or {}
        return {
            **{f: translated.get(f) or "" for f in native_fields},
            "customFields": translated.get("customFields") or {},
        }

    def read_variants(self, product_id: str, limit: int = 500) -> dict[str, list[str]]:
        """Variantenoptionen eines Produkts, gruppiert nach Optionsgruppe (Issue #397).

        Beispiel: {"Farben ALCANTARA Pannel": ["blue navy | 6609", "crema | 1594", ...]}.
        Ist `product_id` selbst eine Variante, werden ueber `parentId` die Optionen des ganzen
        Artikels gelesen, nicht nur die der einen Variante. Liefert ein leeres Dict, wenn das
        Produkt keine Varianten hat.
        """
        r = httpx.get(f"{self._base_url}/api/product/{product_id}", headers=self._headers, timeout=30)
        r.raise_for_status()
        parent_id = _attrs(r.json()).get("parentId") or product_id
        r = httpx.post(
            f"{self._base_url}/api/search/product",
            json={
                "filter": [{"type": "equals", "field": "parentId", "value": parent_id}],
                "associations": {"options": {"associations": {"group": {}}}},
                "limit": limit,
            },
            headers=self._headers,
            timeout=60,
        )
        r.raise_for_status()
        groups: dict[str, list[str]] = {}
        for item in r.json().get("data") or []:
            for opt in item.get("options") or []:
                name = (opt.get("translated") or {}).get("name") or opt.get("name")
                group = opt.get("group") or {}
                group_name = (group.get("translated") or {}).get("name") or group.get("name") or ""
                if name and name not in groups.setdefault(group_name, []):
                    groups[group_name].append(name)
        return groups

    def read_editor_slots(self, cms_page_id: str) -> dict[str, str]:
        """{slot_id: html_value} aller Text-Slots einer cms_page (Muster aus agent5/discovery.py,
        hier zusaetzlich der Inhalt selbst statt nur der Slot-IDs)."""
        r = httpx.post(
            f"{self._base_url}/api/search/cms-page",
            json={
                "ids": [cms_page_id],
                "associations": {"sections": {"associations": {"blocks": {"associations": {"slots": {}}}}}},
            },
            headers=self._headers,
            timeout=30,
        )
        r.raise_for_status()
        items = r.json().get("data") or []
        result: dict[str, str] = {}
        if not items:
            return result
        for sec in items[0].get("sections") or []:
            for blk in sec.get("blocks") or []:
                for sl in blk.get("slots") or []:
                    if sl.get("type") == "text":
                        result[sl["id"]] = ((sl.get("config") or {}).get("content") or {}).get("value") or ""
        return result
