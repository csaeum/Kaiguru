"""
Shopware Admin API — Lesen und Schreiben.
Lese- und Schreib-Integration sind getrennte OAuth-Clients (wie in V1).

Vererbungsregeln (gemessen, nicht geraten — docs/shopware-inheritance.md):
- Nur Felder mit Inhalt senden: leere Strings entkoppeln mit leerem Wert.
- Zurück auf DE koppeln: null senden (nicht "").
- customFields: pro Key vererbt — nur geänderte Keys senden, geschützte Prefixes nie überschreiben.
"""

import json


import db
import httpx

import shop_target

# Feldlisten kommen aus native_fields.py -- EINE Quelle fuer Discovery (was geschrieben wird)
# und Backup (was vorher gesichert wird), siehe Issue #276 Punkt 12. Die Namen bleiben hier
# als Modul-Attribute verfuegbar, weil main.py sie als shopware.BACKUP_NATIVE_MAP /
# shopware.BACKUP_NATIVE nutzt.
from native_fields import (  # noqa: F401  (Re-Export fuer bestehende Aufrufer)
    BACKUP_NATIVE,
    BACKUP_NATIVE_MAP,
    BLOG_BACKUP_NATIVE,
)


def match_language_ids(locales: list[str], languages: list[dict]) -> dict[str, str]:
    """
    Ordnet unsere Locales (de-DE, de-AT, ...) den Shopware-Sprach-UUIDs zu (Issue #284).

    Abgleich ueber `locale.code`, nicht ueber den frei vergebenen Anzeigenamen.

    Die Praefix-Regel gilt AUSSCHLIESSLICH fuer Locales mit der Pseudo-Region "INT" (unser
    `en-INT` = "International", das es in Shopware so nicht gibt — dort steht ein echter
    Laender-Code wie `en-GB`). Fuer echte Laender-Locales waere sie brandgefaehrlich: In einem
    Shop ohne eigene AT-Sprache wuerde `de-AT` sonst auf die DEUTSCHE UUID fallen, und Agent 5
    schriebe oesterreichischen Content in die deutsche Sprache — also mitten in den DE-Bestand.
    Lieber keine Zuordnung (Agent 5 bricht dann mit klarer Meldung ab) als die falsche.

    Gibt nur gefundene Zuordnungen zurueck; fehlende Locales fehlen im Ergebnis (der Aufrufer
    laesst deren bestehenden Wert unangetastet, statt ihn auf NULL zu setzen).
    """
    by_code = {(lang.get("code") or "").lower(): lang["id"] for lang in languages if lang.get("id")}
    found: dict[str, str] = {}
    for loc in locales:
        key = loc.lower()
        if key in by_code:
            found[loc] = by_code[key]
            continue
        sprache, _, region = key.partition("-")
        if region == "int":
            # "International" ist unsere eigene Bezeichnung -> erste passende Sprachvariante
            treffer = sorted(c for c in by_code if c.startswith(f"{sprache}-"))
            if treffer:
                found[loc] = by_code[treffer[0]]
    return found


def build_restore_payload(backup_data: dict, native_fields: tuple[str, ...]) -> tuple[dict, list[str]]:
    """
    Baut die nativen Felder der Restore-Payload aus einem Backup (Issue #273).

    Gibt (payload, wieder_gekoppelte_felder) zurueck. Felder, die zum Backup-Zeitpunkt von DE
    geerbt haben (in "_inherited" vermerkt), werden auf None gesetzt = wieder an DE gekoppelt.
    Alle anderen bekommen ihren gesicherten Wert zurueck.

    Alt-Backups von vor #273 haben kein "_inherited" -- dann verhaelt sich die Funktion wie
    zuvor (alle Werte hart zurueckschreiben). Der Aufrufer warnt in dem Fall, weil zuvor
    geerbte Felder danach nicht mehr erben; nachtraeglich rekonstruieren laesst sich das nicht.
    """
    inherited = set(backup_data.get("_inherited") or [])
    payload: dict = {}
    recoupled: list[str] = []
    for field in native_fields:
        if field in inherited:
            # null patchen = wieder an DE koppeln (NIE "" -- siehe Projektregel)
            payload[field] = None
            recoupled.append(field)
        else:
            payload[field] = backup_data.get(field)
    return payload, recoupled


# cms_type → Shopware-API-Entity. shopware_glossary (Issue #137-Folge) ist technisch dieselbe
# Category-Entity wie shopware_category - eigener cms_type nur fuer Agent 3s Prompt-Ausrichtung.
ENTITY_MAP: dict[str, str] = {
    "shopware_product": "product",
    "shopware_category": "category",
    "shopware_glossary": "category",
    "shopware_blog": "werkl-blog-entry",
}


def _get_credential(tenant: str, service: str) -> dict:
    """Loest shopware_read/shopware_write-Zugangsdaten fuer den Mandanten aus
    shared.tenant_credentials auf (Issue #250, ersetzt die frueheren flachen
    SW_BASE_URL/SW_READ_or_WRITE_CLIENT_ID/SECRET-Env-Vars). Wirft ValueError mit klarer
    Meldung wenn noch keine Zugangsdaten hinterlegt sind."""
    cred = db.get_shopware_credential(tenant, service)
    if not cred:
        raise ValueError(
            f"Keine {service}-Zugangsdaten fuer Mandant '{tenant}' in "
            "shared.tenant_credentials hinterlegt (Issue #250)."
        )
    return cred


def _token(base_url: str, client_id: str, client_secret: str, send=None) -> str:
    r = (send or shop_target.request)(
        "POST",
        f"{base_url}/api/oauth/token",
        json={"grant_type": "client_credentials", "client_id": client_id, "client_secret": client_secret},
        timeout=30,
    )
    r.raise_for_status()
    return r.json()["access_token"]


def _base_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def _attrs(response_data: dict) -> dict:
    """Shopware gibt je nach Format entweder JSON:API (data.attributes) oder flach zurück."""
    data = response_data.get("data", response_data)
    return data.get("attributes", data)


def _list_languages(send, base_url: str, headers: dict) -> list[dict]:
    """
    Alle Sprachen des Shops mit ihrem Locale-Code (Issue #284) —
    [{"id":..., "name":..., "code": "de-AT"}].

    Der Abgleich MUSS ueber `locale.code` laufen, nie ueber `language.name`: der Anzeigename wird
    pro Installation frei vergeben. `locale.code` ist ein normierter Wert, den Shopware selbst fuehrt.
    """
    r = send(
        "POST",
        f"{base_url}/api/search/language",
        json={"limit": 100, "associations": {"locale": {}}},
        headers=headers,
        timeout=30,
    )
    r.raise_for_status()
    return [
        {"id": it.get("id"), "name": it.get("name"), "code": (it.get("locale") or {}).get("code")}
        for it in r.json().get("data") or []
    ]


def list_shop_languages(tenant: str) -> list[dict]:
    """
    Sprachen fuer die Zuordnung Markt -> Sprach-UUID. Ist ein Schreibziel hinterlegt, gilt es, weil die
    UUIDs zu dem Shop passen muessen, in den geschrieben wird. Sonst wird mit shopware_read gelesen:
    das aendert nichts, deshalb ohne die Host-Liste des Schreibziels.
    """
    if db.get_shopware_credential(tenant, "shopware_write"):
        return ShopwareReader(tenant).list_languages()

    def send(method: str, url: str, **kwargs) -> httpx.Response:
        return httpx.request(method, url, verify=shop_target.ssl_context(), **kwargs)

    cred = _get_credential(tenant, "shopware_read")
    base_url = cred["api_url"].rstrip("/")
    token = _token(base_url, cred["client_id"], cred["client_secret"], send)
    return _list_languages(send, base_url, _base_headers(token))


class ShopwareReader:
    """Lesen am Schreibziel: Backup, Slot-Read-Merge, Restore, Sprachen, Erlebniswelten.

    Issue #355: Agent 5 liest dort, wo er schreibt -- mit den shopware_write-Zugangsdaten. Sonst
    saehe das Backup auf Kaiguru-DEV den echten Shop, geschrieben wuerde aber in den DDEV-Shop.
    Agent 1, die Discovery und die Pipelines lesen weiter mit shopware_read."""

    def __init__(self, tenant: str) -> None:
        cred = _get_credential(tenant, "shopware_write")
        self._base_url = cred["api_url"].rstrip("/")
        self._headers = _base_headers(_token(self._base_url, cred["client_id"], cred["client_secret"]))

    def read_cms_page_id(self, entity: str, entity_id: str) -> str | None:
        """Liest die aktuell zugewiesene cmsPageId (Issue #76) — ein Top-Level-Entity-Feld,
        NICHT unter translated.* (Shopping-Experience-Zuordnung ist nicht sprachabhaengig,
        siehe agents/agent5/discovery.py::_fetch_product())."""
        r = shop_target.request(
            "GET",
            f"{self._base_url}/api/{entity}/{entity_id}",
            headers=self._headers,
            timeout=30,
        )
        r.raise_for_status()
        return _attrs(r.json()).get("cmsPageId")

    def list_product_detail_pages(self) -> list[dict]:
        """Listet verfuegbare Shopping-Experiences vom Typ product_detail (Issue #76) -
        [{"id":..., "name":...}]. Filter-Feldname (type=product_detail) beim Bau live gegen
        die echte Shopware-Instanz verifizieren, nicht raten (siehe docs/shopware-inheritance.md
        Philosophie: gemessen, nicht geraten)."""
        r = shop_target.request(
            "POST",
            f"{self._base_url}/api/search/cms-page",
            json={
                "limit": 200,
                "filter": [{"type": "equals", "field": "type", "value": "product_detail"}],
            },
            headers=self._headers,
            timeout=30,
        )
        r.raise_for_status()
        items = r.json().get("data") or []
        return [{"id": it.get("id"), "name": it.get("name") or it.get("id")} for it in items]

    def list_languages(self) -> list[dict]:
        """Alle Sprachen des Schreibziels, siehe _list_languages()."""
        return _list_languages(shop_target.request, self._base_url, self._headers)

    def read_translated(
        self,
        entity: str,
        entity_id: str,
        language_id: str,
        native_fields: tuple[str, ...] = BACKUP_NATIVE,
    ) -> dict:
        """
        Liest translated.*-Felder — was die Storefront zeigt, inkl. vererbter DE-Werte.
        Gibt dict mit native Feldern + customFields zurück. native_fields steuert WELCHE
        nativen Felder gelesen werden (Issue #71: werkl_blog_entry braucht BLOG_BACKUP_NATIVE
        statt der Produkt/Kategorie-Feldnamen, siehe BACKUP_NATIVE_MAP).

        Zusaetzlich (Issue #273) wird unter "_inherited" festgehalten, WELCHE dieser Felder
        zum Lesezeitpunkt von DE geerbt haben. Das steht nur im ROHEN Top-Level-Feld
        (`null` = erbt, siehe docs/shopware-inheritance.md) und geht in translated.* verloren,
        weil dort bereits der aufgeloeste DE-Wert steht. Ohne diese Information schreibt ein
        Restore den DE-Text als eigenen, harten AT/CH-Wert zurueck und kappt die Vererbung
        dauerhaft — sichtbar identisch, strukturell falsch. Beide Ebenen stammen aus derselben
        API-Antwort, es ist kein zweiter Request noetig.
        """
        headers = {**self._headers, "sw-language-id": language_id}
        r = shop_target.request(
            "GET",
            f"{self._base_url}/api/{entity}/{entity_id}",
            headers=headers,
            timeout=30,
        )
        r.raise_for_status()
        attrs = _attrs(r.json())
        translated = attrs.get("translated") or {}
        # Bewusst konservativ: nur als "erbt" markieren, wenn das rohe Feld in der Antwort
        # vorhanden UND explizit null ist. Fehlt es ganz, wissen wir nichts -- dann lieber den
        # harten Wert zurueckschreiben (bisheriges Verhalten) als faelschlich null zu patchen
        # und damit einen echten eigenen Wert zu verlieren.
        inherited = [f for f in native_fields if f in attrs and attrs.get(f) is None]
        return {
            **{f: translated.get(f) for f in native_fields},
            "customFields": translated.get("customFields") or {},
            "_inherited": inherited,
        }

    def read_slot_config(self, slot_id: str, language_id: str) -> dict:
        """Liest die aktuelle config eines CMS-Text-Slots (Issue #71, editor_slot-Schreibpfad).
        config ist ein translatable json_object-Feld (gemessen: entity-schema.json
        cms_slot.config -> "translatable": true) - Shopware ersetzt json_object-Felder beim
        PATCH KOMPLETT statt sie zu mergen, daher muss vor jedem Slot-Schreibvorgang die
        volle aktuelle config gelesen und nur content.value darin ersetzt werden (Read-Merge)."""
        headers = {**self._headers, "sw-language-id": language_id}
        r = shop_target.request(
            "GET",
            f"{self._base_url}/api/cms-slot/{slot_id}",
            headers=headers,
            timeout=30,
        )
        r.raise_for_status()
        return _attrs(r.json()).get("config") or {}


class ShopwareWriter:
    """Schreib-Zugang (write Integration). Macht ausschliesslich den PATCH."""

    def __init__(self, tenant: str) -> None:
        cred = _get_credential(tenant, "shopware_write")
        self._base_url = cred["api_url"].rstrip("/")
        self._headers = _base_headers(_token(self._base_url, cred["client_id"], cred["client_secret"]))

    def patch(self, entity: str, entity_id: str, language_id: str, payload: dict) -> int:
        """PATCH — erwartet 204 No Content."""
        headers = {**self._headers, "sw-language-id": language_id}
        r = shop_target.request(
            "PATCH",
            f"{self._base_url}/api/{entity}/{entity_id}",
            content=json.dumps(payload),
            headers=headers,
            timeout=60,
        )
        r.raise_for_status()
        return r.status_code

    def patch_slot(self, slot_id: str, language_id: str, config: dict) -> int:
        """PATCH eines CMS-Text-Slots (Issue #71). config MUSS vollstaendig mitgeschickt
        werden (Read-Merge vorher via ShopwareReader.read_slot_config() - siehe dortigen
        Kommentar), sonst gehen andere config-Keys (z.B. content.source) verloren."""
        headers = {**self._headers, "sw-language-id": language_id}
        r = shop_target.request(
            "PATCH",
            f"{self._base_url}/api/cms-slot/{slot_id}",
            content=json.dumps({"config": config}),
            headers=headers,
            timeout=60,
        )
        r.raise_for_status()
        return r.status_code


def _draft_value(draft: dict, template: dict):
    store_as = template.get("store_as") or "extra"
    # "defined_terms_json" landet wie "extra" in content_drafts.extra[field_key] (Agent 3 schreibt
    # es dort hin, siehe agents/agent3/prompts.py::split_main_output) - es gibt keine eigene
    # content_drafts-Spalte dafuer, store_as ist hier nur ein Dispatch-Signal fuer Agent 3.
    if store_as in ("extra", "defined_terms_json"):
        return (draft.get("extra") or {}).get(template["field_key"])
    # Bug gefunden 2026-08-09 (live an Task #85 auf example.de): content_drafts hat KEINE
    # Spalte "keywords", das Feld heisst "target_keywords" (text[]) - draft.get("keywords") lieferte
    # seit Einfuehrung des Feldes (Migration 38, Issue #119) immer None, <meta name="keywords">
    # blieb auf JEDER Produkt-/Kategorieseite leer trotz aktiv generierter Keywords.
    if store_as == "keywords":
        kws = draft.get("target_keywords")
        return ", ".join(kws) if kws else None
    return draft.get(store_as)


def build_payload(draft: dict, templates: list[dict]) -> tuple[dict, list[str], list[dict]]:
    """
    Erstellt PATCH-Payload aus einem content_drafts-Row, gesteuert durch field_templates
    (Issue #45) — ersetzt das frueher hardcodierte DRAFT_TO_SW + draft.extra["cf:..."].
    Sendet nur Felder mit Inhalt — nie leere Strings (würden entkoppeln).
    Geschützte Felder (field_templates.protected, gespeist aus field_blocklist) werden
    uebersprungen — ersetzt die frühere separate PROTECTED_CF-Liste (eine Quelle der Wahrheit).
    Gibt (payload, fields_changed, slot_writes) zurück. slot_writes (Issue #71) sind
    editor_slot-Felder mit Inhalt — brauchen einen SEPARATEN Read-Merge-PATCH auf die
    cms-slot-Entity (main.py::_process()), nicht Teil von payload.
    """
    payload: dict = {}
    custom_fields: dict = {}
    changed: list[str] = []
    slot_writes: list[dict] = []

    for t in templates:
        if t.get("protected"):
            continue

        target_map = t.get("target_map") or {}
        kind = target_map.get("kind") or t.get("target_kind")
        field_key = t["field_key"]

        if kind in (None, "draft_only"):
            continue

        value = _draft_value(draft, t)
        if value in (None, "", []):
            continue

        if kind == "native":
            sw_field = target_map.get("field") or t.get("shopware_target")
            val = value.strip() if isinstance(value, str) else value
            if val:
                payload[sw_field] = val
                changed.append(sw_field)  # type: ignore[arg-type]  # see #345

        elif kind == "customfield":
            cf_name = target_map.get("text") or t.get("shopware_target")
            # Shopware speichert pipe_list-Customfields (z.B. highlights) als ein einzelnes
            # "a | b | c"-Textfeld, nicht als JSON-Array — live gemessen an einem echten
            # Produkt (Issue #45). Draft liefert eine Liste, hier wieder zusammenfuegen.
            if t.get("format") == "pipe_list" and isinstance(value, list):
                value = " | ".join(str(v) for v in value)
            custom_fields[cf_name] = value
            changed.append(f"cf:{cf_name}")
            enable_key = target_map.get("enable")
            if enable_key:
                custom_fields[enable_key] = True
                changed.append(f"cf:{enable_key}")

        elif kind == "customfield_faq":
            items = target_map.get("items") or []
            pairs = value if isinstance(value, list) else []
            for item, pair in zip(items, pairs):
                if item.get("frage"):
                    custom_fields[item["frage"]] = pair.get("q") or pair.get("frage")
                if item.get("antwort"):
                    custom_fields[item["antwort"]] = pair.get("a") or pair.get("antwort")
                if item.get("enable"):
                    custom_fields[item["enable"]] = True
            changed.append(f"cf:{field_key}")

        elif kind == "editor_slot":
            # Issue #71: Slot-Inhalt wird NICHT hier ins PATCH-Payload geschrieben (falscher
            # Entity-Typ - cms-slot statt product/category/werkl-blog-entry), sondern separat
            # gesammelt. main.py::_process() macht pro Eintrag einen eigenen Read-Merge-PATCH
            # via ShopwareWriter.patch_slot().
            slot_id = target_map.get("slot_id")
            val = value.strip() if isinstance(value, str) else value
            if slot_id and val:
                slot_writes.append({"field_key": field_key, "slot_id": slot_id, "html": val})
                changed.append(f"slot:{slot_id}")

    if custom_fields:
        payload["customFields"] = custom_fields

    return payload, changed, slot_writes
