"""
Issue #44 — Shopware-Discovery: Erlebniswelt + CustomFields erkennen,
field_templates mit target_map befüllen. Issue #71 erweitert dies um
cms_type=shopware_blog (werkl_blog_entry) — eigener Fetch-Pfad + native
Feld-Map, aber gleicher CMS-Page-Slot-Mechanismus wie bei Produkten.

Liest read-only aus der Shopware-Admin-API:
  - zugewiesene cms_page (= Erlebniswelt-Name bei Produkten, pro Artikel
    einmalig bei Blogposts)
  - alle CustomField-Sets + Felder der jeweiligen Entity (Key, Typ) — bei
    werkl_blog_entry live gemessen: keine (0 Custom-Field-Sets)
  - native Felder (Produkt: name/metaTitle/metaDescription/description;
    Blog: title/teaser/metaTitle/metaDescription)
  - freie Editor-Text-Slots der cms_page

Wendet field_blocklist an (→ protected=true) und befüllt field_templates
für (content_type, erlebniswelt) mit target_map, target_kind, shopware_target.

Re-Run-sicher: active + instruction (manuell gesetzt) bleiben erhalten.
"""

import logging
import os
import re

import httpx
import psycopg2
from psycopg2.extras import Json, RealDictCursor

import db
import shop_target

log = logging.getLogger("discovery")

# Feldlisten aus der gemeinsamen Quelle (Issue #276 Punkt 12) -- KNOWN_NATIVE ist der hier
# eingebuergerte Name fuer die Produkt-/Kategorie-Felder; ein neues Feld dort ergaenzt
# automatisch auch die Backup-Liste in shopware.py, sodass nichts geschrieben werden kann,
# was nicht vorher gesichert wurde.
from native_fields import BLOG_NATIVE, PRODUCT_NATIVE as KNOWN_NATIVE  # noqa: E402,F401

# Draft-Felder ohne Shopware-Schreibziel. "keywords" bleibt hier drin fuer content_types deren
# native_map es NICHT abdeckt (werkl_blog_entry hat kein keywords-Feld, live verifiziert) --
# build_rows() ueberspringt es dort, wo native_map bereits ein "keywords"-Mapping liefert
# (product_page/category via KNOWN_NATIVE), um keine doppelte Zeile zu erzeugen.
DRAFT_ONLY_KEYS = ("keywords", "internal_links")


# ---------------------------------------------------------------------------
# Shopware API helpers
# ---------------------------------------------------------------------------


def _sw_credential(tenant: str) -> dict:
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


def _sw_token(base_url: str, client_id: str, client_secret: str) -> str:
    r = httpx.post(
        f"{base_url}/api/oauth/token",
        verify=shop_target.ssl_context(),
        json={"grant_type": "client_credentials", "client_id": client_id, "client_secret": client_secret},
        timeout=30,
    )
    r.raise_for_status()
    return r.json()["access_token"]


def _sw_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def _fetch_product(base_url: str, token: str, product_id: str) -> dict:
    r = httpx.get(
        f"{base_url}/api/product/{product_id}",
        verify=shop_target.ssl_context(),
        headers=_sw_headers(token),
        timeout=30,
    )
    r.raise_for_status()
    data = r.json().get("data", {})
    return data.get("attributes", data)


def _fetch_category(base_url: str, token: str, category_id: str) -> dict:
    r = httpx.get(
        f"{base_url}/api/category/{category_id}",
        verify=shop_target.ssl_context(),
        headers=_sw_headers(token),
        timeout=30,
    )
    r.raise_for_status()
    data = r.json().get("data", {})
    return data.get("attributes", data)


def _fetch_blog_entry(base_url: str, token: str, blog_id: str) -> dict:
    """Issue #71 - werkl_blog_entry (Drittanbieter-Plugin, kebab-case API-Pfad, live gemessen)."""
    r = httpx.get(
        f"{base_url}/api/werkl-blog-entry/{blog_id}",
        verify=shop_target.ssl_context(),
        headers=_sw_headers(token),
        timeout=30,
    )
    r.raise_for_status()
    data = r.json().get("data", {})
    return data.get("attributes", data)


def _fetch_cms_page(base_url: str, token: str, cms_page_id: str) -> tuple[str, list[str]]:
    """Gibt (Erlebniswelt-Name, [text_slot_ids]) zurück."""
    r = httpx.post(
        f"{base_url}/api/search/cms-page",
        verify=shop_target.ssl_context(),
        json={
            "ids": [cms_page_id],
            "associations": {"sections": {"associations": {"blocks": {"associations": {"slots": {}}}}}},
        },
        headers=_sw_headers(token),
        timeout=30,
    )
    r.raise_for_status()
    items = r.json().get("data") or []
    if not items:
        return cms_page_id, []
    page = items[0]
    name = page.get("name") or cms_page_id
    slots: list[str] = []
    for sec in page.get("sections") or []:
        for blk in sec.get("blocks") or []:
            for sl in blk.get("slots") or []:
                if sl.get("type") == "text":
                    slots.append(sl["id"])
    return name, slots


def _fetch_custom_fields(base_url: str, token: str, entity_name: str = "product") -> dict[str, str]:
    """Alle CustomField-Definitionen die an einer Entity haengen: {name: type}.
    Issue #71: werkl_blog_entry hat live gemessen KEINE Custom-Field-Sets (0 Treffer) -
    liefert fuer diese Entity einfach ein leeres Dict, kein Sonderfall im Aufrufer noetig."""
    r = httpx.post(
        f"{base_url}/api/search/custom-field-set",
        verify=shop_target.ssl_context(),
        json={
            "limit": 200,
            "associations": {"relations": {}, "customFields": {}},
            "filter": [{"type": "equals", "field": "relations.entityName", "value": entity_name}],
        },
        headers=_sw_headers(token),
        timeout=30,
    )
    r.raise_for_status()
    result: dict[str, str] = {}
    for item in r.json().get("data") or []:
        for cf in item.get("customFields") or []:
            result[cf["name"]] = cf.get("type", "text")
    return result


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------


def _db_connect():
    return psycopg2.connect(
        host=os.environ.get("CF_DB_HOST", "v2-postgres"),
        port=int(os.environ.get("CF_DB_PORT", "5432")),
        dbname=os.environ["CF_DB_NAME"],
        user=os.environ["CF_DB_USER"],
        password=os.environ["CF_DB_PASSWORD"],
        connect_timeout=5,
    )


def _load_seed(conn, schema: str, content_type: str) -> dict[str, dict]:
    """Default-Seed (erlebniswelt='') als Vorlage je field_key."""
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            f"SELECT field_key, label, instruction, format, constraints, store_as, sort_order "
            f"FROM {schema}.field_templates WHERE content_type=%s AND erlebniswelt=''",
            (content_type,),
        )
        return {r["field_key"]: dict(r) for r in cur.fetchall()}


def _load_blocklist(conn, schema: str) -> list[dict]:
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(f"SELECT pattern, match_on FROM {schema}.field_blocklist WHERE active IS TRUE")
        return list(cur.fetchall())


def _upsert(conn, schema: str, content_type: str, erlebniswelt: str, rows: list[dict]) -> None:
    """Schreibt field_templates — idempotent, bewahrt manuell gesetzte active/instruction."""
    with conn.cursor() as cur:
        for r in rows:
            cur.execute(
                f"""
                INSERT INTO {schema}.field_templates
                    (content_type, erlebniswelt, field_key, label, instruction, format,
                     constraints, store_as, sort_order, active, protected,
                     auto_discovered, target_kind, shopware_target, target_map)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,true,%s,%s,%s)
                ON CONFLICT (content_type, erlebniswelt, field_key) DO UPDATE SET
                    label           = EXCLUDED.label,
                    protected       = EXCLUDED.protected,
                    target_kind     = EXCLUDED.target_kind,
                    shopware_target = EXCLUDED.shopware_target,
                    target_map      = EXCLUDED.target_map,
                    auto_discovered = true
            """,
                (
                    content_type,
                    erlebniswelt,
                    r["field_key"],
                    r.get("label"),
                    r["instruction"],
                    r["format"],
                    Json(r["constraints"]) if r["constraints"] is not None else None,
                    r["store_as"],
                    r["sort_order"],
                    r["active"],
                    r["protected"],
                    r["target_kind"],
                    r.get("shopware_target"),
                    Json(r["target_map"]),
                ),
            )
    conn.commit()


# ---------------------------------------------------------------------------
# Discovery-Logik
# ---------------------------------------------------------------------------


def _is_blocked(blocklist: list[dict], name: str, ftype: str | None) -> bool:
    for b in blocklist:
        core = b["pattern"].strip("%").lower()
        if b["match_on"] == "field_key" and core in (name or "").lower():
            return True
        if b["match_on"] == "type" and (ftype or "").lower() == b["pattern"].lower():
            return True
    return False


def _detect_faq_groups(cf_names: set[str]) -> list[dict]:
    """Erkennt FAQ-Slot-Gruppen: Pattern *_faqs_{n}_frage / *_faqs_{n}_antwort."""
    slots: dict[str, dict] = {}
    faq_re = re.compile(r"^(.+)_faqs_(\d+)_(frage|antwort)$")
    for name in cf_names:
        m = faq_re.match(name)
        if not m:
            continue
        prefix, idx, role = m.group(1), int(m.group(2)), m.group(3)
        key = (prefix, idx)
        slots.setdefault(key, {})[role] = name  # type: ignore[arg-type]  # see #345

    items = []
    for prefix, idx in sorted(slots):  # type: ignore[assignment,str-unpack]  # see #345
        slot = slots[(prefix, idx)]  # type: ignore[index]  # see #345
        if "frage" in slot and "antwort" in slot:
            enable_cand = f"{prefix}_faqs_{idx}_aktiv"
            items.append(
                {
                    "frage": slot["frage"],
                    "antwort": slot["antwort"],
                    "enable": enable_cand if enable_cand in cf_names else None,
                }
            )
    return items


def _from_seed(seed: dict, field_key: str, default_format: str = "plaintext") -> dict:
    s = seed.get(field_key, {})
    return {
        "label": s.get("label"),
        "instruction": s.get("instruction", "Discovery: Instruction ergänzen, bevor aktiviert wird."),
        "format": s.get("format", default_format),
        "constraints": s.get("constraints"),
        "store_as": s.get("store_as", "extra"),
        "sort_order": s.get("sort_order", 500),
    }


def build_rows(
    seed: dict,
    blocklist: list[dict],
    cf_defs: dict[str, str],
    erlebniswelt: str,
    slot_ids: list[str],
    native_map: dict[str, tuple[str, bool]] = KNOWN_NATIVE,
) -> list[dict]:
    rows: list[dict] = []
    cf_names = set(cf_defs)

    # --- native Felder ---
    for sw_field, (field_key, default_active) in native_map.items():
        # Bug gefunden 2026-07-05: die Default-Vorlage (erlebniswelt='') speichert das
        # Hauptcontent-Feld unter field_key="description" (Shopware-Feldname), waehrend
        # KNOWN_NATIVE hier field_key="body" verwendet -- der Seed-Lookup fand die
        # store_as/format/instruction-Metadaten dadurch nie und fiel auf "extra" zurueck,
        # wodurch der generierte Haupttext nie in content_drafts.body landete (lief lange
        # unbemerkt, weil cf_tasks.cms_id vorher so gut wie nie gesetzt war). Fallback auf
        # den Shopware-Feldnamen deckt diesen Fall ab, ohne die Default-Vorlage umzubenennen.
        seed_key = field_key if field_key in seed else sw_field
        s = _from_seed(seed, seed_key)
        rows.append(
            {
                **s,
                "field_key": field_key,
                "active": default_active,
                "protected": False,
                "target_kind": "native",
                "shopware_target": sw_field,
                "target_map": {"kind": "native", "field": sw_field},
            }
        )

    # --- Draft-only Felder ---
    native_field_keys = {fk for fk, _ in native_map.values()}
    for field_key in DRAFT_ONLY_KEYS:
        if field_key in native_field_keys:
            continue  # bereits oben ueber native_map abgedeckt (z.B. "keywords" bei product/category)
        if field_key not in seed:
            continue
        s = _from_seed(seed, field_key)
        rows.append(
            {
                **s,
                "field_key": field_key,
                "active": True,
                "protected": False,
                "target_kind": None,
                "shopware_target": None,
                "target_map": {"kind": "draft_only"},
            }
        )

    # --- FAQ-Gruppen ---
    faq_items = _detect_faq_groups(cf_names)
    faq_members: set[str] = set()
    if faq_items:
        faq_members = (
            {it["frage"] for it in faq_items}
            | {it["antwort"] for it in faq_items}
            | {it["enable"] for it in faq_items if it["enable"]}
        )
        s = _from_seed(seed, "faq")
        sw_target = faq_items[0]["frage"].rsplit("_", 2)[0] + "_*"
        rows.append(
            {
                **s,
                "field_key": "faq",
                "active": True,
                "protected": False,
                "target_kind": "customfield",
                "shopware_target": sw_target,
                "target_map": {"kind": "customfield_faq", "items": faq_items},
            }
        )

    # --- restliche text/html-CustomFields ---
    for name, ftype in sorted(cf_defs.items()):
        if name in faq_members:
            continue
        if ftype not in ("text", "html"):
            continue
        if name.endswith("_aktiv"):
            continue

        blocked = _is_blocked(blocklist, name, ftype)
        enable_base = name[:-5] if name.endswith("_text") else name
        enable_cand = enable_base + "_aktiv"
        tmap: dict = {"kind": "customfield", "text": name}
        if enable_cand in cf_names:
            tmap["enable"] = enable_cand

        # field_key: bekannten Seed-Key suchen, sonst aus CF-Name ableiten
        field_key = _derive_field_key(name, seed)
        # Bug gefunden 2026-07-15: ohne kuratierte Seed-Zeile fiel format IMMER auf "plaintext"
        # zurueck, obwohl Shopware selbst per ftype ("text"/"html") bereits verrät, ob das Feld
        # ein Rich-Text-Editor ist -- live an Kategorie-Feldern custom_..._seo_footertext/
        # _seo_zusatztext gefunden (echtes HTML-Feld, aber als plaintext discovert, kein
        # Quelltext/Vorschau-Umschalter im Feldvergleich, Agent 3 bekam falsches Format-Ziel).
        # Shopwares ftype ("text"/"html") ist kein gueltiger field_templates.format-Wert (Constraint
        # kennt nur "plaintext"/"html") - "text" muss auf "plaintext" gemappt werden, "html" bleibt.
        s = _from_seed(seed, field_key, default_format=("html" if ftype == "html" else "plaintext"))
        rows.append(
            {
                **s,
                "field_key": field_key,
                "active": not blocked,
                "protected": bool(blocked),
                "target_kind": "customfield",
                "shopware_target": name,
                "target_map": tmap,
            }
        )

    # --- freie Editor-Text-Slots ---
    for idx, sid in enumerate(slot_ids, 1):
        rows.append(
            {
                "field_key": f"slot_text_{idx}",
                "label": f"Editor-Slot {idx}",
                "instruction": "Freier Editor-Slot der Erlebniswelt. Ggf. seitenübergreifend — Vorsicht!",
                "format": "html",
                "constraints": None,
                "store_as": "extra",
                "sort_order": 700 + idx,
                "active": False,
                "protected": False,
                "target_kind": "editor_slot",
                "shopware_target": f"cms_slot:{sid}",
                "target_map": {"kind": "editor_slot", "cms_page": erlebniswelt, "slot_id": sid},
            }
        )

    return rows


def _derive_field_key(cf_name: str, seed: dict) -> str:
    """
    Leitet einen field_key aus dem CF-Namen ab.
    Sucht zuerst in bekannten Seed-Keys nach einem passenden Treffer (z.B. 'highlights').
    Fallback: cf_ + letzter Namens-Teil ohne Prefix.
    """
    # bekannte Seed-Keys die einen passenden Substring im CF-Namen haben
    for key in seed:
        if key in cf_name:
            return key
    # Fallback: letzten segment nach custom_*_*_ nehmen
    parts = cf_name.split("_")
    suffix = "_".join(parts[3:]) if len(parts) > 3 else cf_name
    suffix = suffix.removesuffix("_text")
    return f"cf_{suffix}" if suffix else f"cf_{cf_name}"


# ---------------------------------------------------------------------------
# Öffentliche Funktion
# ---------------------------------------------------------------------------


def run_discovery(
    tenant: str,
    cms_id: str,
    content_type: str,
    cms_type: str = "shopware_product",
    dry_run: bool = False,
) -> dict:
    """
    Hauptfunktion für den FastAPI-Endpoint und Standalone-Aufruf.
    Gibt Summary-Dict zurück: {erlebniswelt, cms_page_id, total, active, protected, dry_run}
    """
    schema = db.cf_schema(tenant)
    cred = _sw_credential(tenant)
    base_url = cred["api_url"].rstrip("/")
    token = _sw_token(base_url, cred["client_id"], cred["client_secret"])

    if cms_type == "shopware_blog":
        # Issue #71: werkl_blog_entry hat PRO ARTIKEL eine eigene, einmalige cmsPageId (nicht
        # wie bei Produkten geteiltes Layout ueber viele Entities) - "erlebniswelt" ist hier also
        # faktisch immer neu/einmalig statt wiederverwendet, das field_templates-Modell traegt
        # das bereits (jeder Task bekommt ohnehin seine eigene erlebniswelt-Zeilengruppe).
        entry = _fetch_blog_entry(base_url, token, cms_id)
        cms_page_id = entry.get("cmsPageId")
        if not cms_page_id:
            raise ValueError(f"Blogartikel {cms_id} hat keine cmsPageId.")
        native_map = BLOG_NATIVE
        cf_entity_name = "werkl_blog_entry"
    elif cms_type in ("shopware_category", "shopware_glossary"):
        # shopware_glossary (Issue #137-Folge) ist dieselbe Category-Entity wie
        # shopware_category - identischer Discovery-Pfad, nur eine andere Agent-3-Prompt-
        # Ausrichtung (siehe agents/agent3/prompts.py::_TASK_FILE_OVERRIDE).
        # Bug gefunden 2026-07-05: vorher landete JEDE nicht-Blog-Aufgabe hier im
        # Produkt-Zweig (_fetch_product), auch Kategorien -- lief lange unbemerkt, weil
        # cf_tasks.cms_id fuer Kategorien so gut wie nie gesetzt war (siehe Issue #109-
        # Nachtrag, resolve_cms_id). Seit cms_id fuer Kategorien zuverlaessig aufgeloest
        # wird, schlug der Produkt-Fetch mit der Kategorie-UUID prompt mit 404 fehl.
        category = _fetch_category(base_url, token, cms_id)
        cms_page_id = category.get("cmsPageId")
        if not cms_page_id:
            raise ValueError(f"Kategorie {cms_id} hat keine cmsPageId — Erlebniswelt nicht zugewiesen.")
        native_map = KNOWN_NATIVE
        cf_entity_name = "category"
    else:
        product = _fetch_product(base_url, token, cms_id)
        cms_page_id = product.get("cmsPageId")
        if not cms_page_id:
            raise ValueError(f"Produkt {cms_id} hat keine cmsPageId — Erlebniswelt nicht zugewiesen.")
        native_map = KNOWN_NATIVE
        cf_entity_name = "product"

    cms_name, slot_ids = _fetch_cms_page(base_url, token, cms_page_id)
    erlebniswelt = cms_name or cms_page_id

    cf_defs = _fetch_custom_fields(base_url, token, cf_entity_name)

    conn = _db_connect()
    try:
        seed = _load_seed(conn, schema, content_type)
        blocklist = _load_blocklist(conn, schema)
        rows = build_rows(seed, blocklist, cf_defs, erlebniswelt, slot_ids, native_map)

        if not dry_run:
            _upsert(conn, schema, content_type, erlebniswelt, rows)
            log.info(
                "Discovery: %d Zeilen in %s.field_templates (erlebniswelt='%s') upserted.",
                len(rows),
                schema,
                erlebniswelt,
            )
    finally:
        conn.close()

    return {
        "erlebniswelt": erlebniswelt,
        "cms_page_id": cms_page_id,
        "total": len(rows),
        "active": sum(1 for r in rows if r["active"]),
        "protected": sum(1 for r in rows if r["protected"]),
        "dry_run": dry_run,
        "fields": [
            {
                "field_key": r["field_key"],
                "active": r["active"],
                "protected": r["protected"],
                "target_kind": r.get("target_kind"),
            }
            for r in rows
        ],
    }
