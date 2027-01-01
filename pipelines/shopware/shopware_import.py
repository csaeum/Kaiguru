"""
Shopware Admin-API -> PostgreSQL V2-DWH, pro Mandant (Issue #158 Baustein 5).

Laeuft fuer jeden aktiven Mandanten mit hinterlegtem shopware_read-Credential
(shared.tenant_credentials, siehe pipelines/_shared/tenant_config.py). Eine Shopware-Installation
pro Mandant, Sales-Channels/Maerkte werden ueber das Credential-Feld domain_markets (Domain-
Substring -> Marktcode, z.B. {"example.de": "de", ".at": "at", ...) zugeordnet -- ersetzt die
frueher hartkodierte Demo-Domain-Zuordnung in host_to_market().

Pro Mandant:
  - Sales channels + domains -> channel UUID to market + base URL + currency mapping
  - Products (paginated)    -> master data, price, stock, visibility per channel
  - SEO URLs (canonical)    -> full product URL per product x channel
  - Order line items        -> orders/qty/revenue per product x channel (real + samples)

Schreibt je Mandant in dessen eigenes Schema:
  <tenant>.shopware_products  -- flat product catalog (grain: sales_channel x product_id)
  <tenant>.shopware_pages     -- parent/single-product pages with aggregated order data
                                 (grain: sales_channel x page_product_id, URL required)
  <tenant>.shopware_categories -- category master data + canonical URL (Issue #38, source
                                 for cms_id-matching on category opportunities/tasks)
"""

import os
import sys
import tempfile
import time
import traceback
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

import certifi
import requests
from psycopg2.extras import execute_values

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402

from cron_status import track  # noqa: E402

PAGE_SIZE = 100

# Shopware-Server war wiederholt kurz nach 05:00 Uhr per 502 nicht erreichbar (vermutlich
# eigenes Wartungsfenster). Bei einem transienten Gateway-Fehler lieber 15 Min warten und
# erneut versuchen statt den ganzen Tagesimport sofort abzubrechen.
# Issue #241 (2026-09-11): im Ofelia-Log desselben Laufs bestaetigt, dass der zunaechst als
# eigener Bug vermutete 404 auf /api/oauth/token direkt NACH einem 502 im selben Wartungsfenster
# auftrat (Versuch 1 = 502, 15 Min. Wartezeit, Versuch 2 = 404) -- also derselbe transiente
# Vorfall, nicht ein zweiter, unabhaengiger Fehler. 404 deshalb ergaenzt.
MAX_ATTEMPTS = 4
RETRY_WAIT_SECONDS = 900
RETRYABLE_STATUS_CODES = {404, 502, 503, 504}


def host_to_market(host: str, domain_markets: dict) -> str | None:
    """domain_markets: {domain-substring: market-code}, aus dem shopware_read-Credential des
    Mandanten (Issue #158 Baustein 5) -- ersetzt die frueher hartkodierte Demo-Domain-
    Zuordnung. Substring-Match (nicht exakter Vergleich), damit z.B. 'example.de' auch
    'shop.example.de' trifft."""
    h = host.lower()
    for domain, market in domain_markets.items():
        if domain.lower() in h:
            return market
    return None


@lru_cache(maxsize=1)
def ca_bundle() -> str | bool:
    """Wert fuer `Session.verify`: die oeffentlichen CAs, bei gesetztem SHOPWARE_EXTRA_CA_FILE
    zusaetzlich dieses Stammzertifikat (DDEV-Testshop auf Kaiguru-DEV)."""
    extra = os.environ.get("SHOPWARE_EXTRA_CA_FILE", "").strip()
    if not extra:
        return True
    # requests accepts a single bundle file, so both sources are written into one.
    with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False) as bundle:
        bundle.write(Path(certifi.where()).read_text() + "\n" + Path(extra).read_text())
    return bundle.name


class Shop:
    def __init__(self, api_url: str, client_id: str, client_secret: str):
        self.api_url = api_url.rstrip("/")
        self.client_id = client_id
        self.client_secret = client_secret
        self.s = requests.Session()
        self.s.verify = ca_bundle()

    def _post_with_retry(self, url: str, **kwargs) -> requests.Response:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            r = self.s.post(url, **kwargs)
            if r.status_code not in RETRYABLE_STATUS_CODES or attempt == MAX_ATTEMPTS:
                r.raise_for_status()
                return r
            print(
                f"[shopware] {url} -> HTTP {r.status_code} (Versuch {attempt}/{MAX_ATTEMPTS}), "
                f"warte {RETRY_WAIT_SECONDS // 60} Min. und versuche es erneut"
            )
            time.sleep(RETRY_WAIT_SECONDS)

    def auth(self):
        r = self._post_with_retry(
            f"{self.api_url}/api/oauth/token",
            json={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            },
            timeout=30,
        )
        self.s.headers.update(
            {
                "Authorization": f"Bearer {r.json()['access_token']}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            }
        )

    def search_all(self, entity: str, body: dict) -> list:
        out = []
        page = 1
        body = dict(body)
        body["limit"] = PAGE_SIZE
        while True:
            body["page"] = page
            r = self._post_with_retry(f"{self.api_url}/api/search/{entity}", json=body, timeout=60)
            rows = r.json().get("data", [])
            out.extend(rows)
            if len(rows) < PAGE_SIZE:
                break
            page += 1
        return out


def load_channels(shop: Shop, domain_markets: dict) -> dict:
    """Returns channel_id -> {market, base_url, currency_id}."""
    domains = shop.search_all(
        "sales-channel-domain",
        {
            "includes": {"sales_channel_domain": ["url", "salesChannelId", "currencyId"]},
        },
    )
    channels = {}
    for d in domains:
        url = d.get("url") or ""
        host = urlparse(url).netloc or url
        market = host_to_market(host, domain_markets)
        if not market:
            continue
        base = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
        cid = d["salesChannelId"]
        if cid not in channels or url.startswith("https"):
            channels[cid] = {
                "market": market,
                "base_url": base,
                "currency_id": d.get("currencyId"),
            }
    return channels


def load_seo_urls(shop: Shop) -> dict:
    """Returns (product_id, channel_id) -> seo_path."""
    rows = shop.search_all(
        "seo-url",
        {
            "filter": [
                {"type": "equals", "field": "routeName", "value": "frontend.detail.page"},
                {"type": "equals", "field": "isCanonical", "value": True},
            ],
            "includes": {"seo_url": ["foreignKey", "salesChannelId", "seoPathInfo"]},
        },
    )
    seo = {}
    for r in rows:
        pid, cid, path = r.get("foreignKey"), r.get("salesChannelId"), r.get("seoPathInfo")
        if pid and cid and path:
            seo[(pid, cid)] = path.lstrip("/")
    return seo


def load_category_seo_urls(shop: Shop) -> dict:
    """Returns (category_id, channel_id) -> seo_path. Kategorie-Aequivalent zu load_seo_urls()
    (Issue #38) -- gleiches Muster, andere routeName (live gemessen, nicht geraten)."""
    rows = shop.search_all(
        "seo-url",
        {
            "filter": [
                {"type": "equals", "field": "routeName", "value": "frontend.navigation.page"},
                {"type": "equals", "field": "isCanonical", "value": True},
            ],
            "includes": {"seo_url": ["foreignKey", "salesChannelId", "seoPathInfo"]},
        },
    )
    seo = {}
    for r in rows:
        cid_cat, cid_ch, path = r.get("foreignKey"), r.get("salesChannelId"), r.get("seoPathInfo")
        if cid_cat and cid_ch and path:
            seo[(cid_cat, cid_ch)] = path.lstrip("/")
    return seo


def load_categories(shop: Shop) -> list:
    """Nur type='page' -- Shopware hat daneben 'link'-Kategorien: reine Navigations-/
    Footer-Ordner ohne eigene Inhaltsseite (z.B. AGB, Impressum, Kontakt) UND Footer-Duplikate
    echter Kategorien (z.B. eine zweite 'Rindstahl'-Zeile unter 'Footer > Stahlarten', die nur
    auf die echte 'page'-Kategorie zurueckverweist, live gemessen: 41 von 110 Kategorien,
    UX-Feedback 2026-07-13). Die sollen nie als SEO-Opportunity/Aufgabe auftauchen."""
    return shop.search_all(
        "category",
        {
            "filter": [{"type": "equals", "field": "type", "value": "page"}],
            "includes": {"category": ["id", "name", "translated", "active"]},
        },
    )


def upsert_categories(cur, tenant: str, categories: list, channels: dict, cat_seo: dict) -> int:
    """Populates shopware_categories (grain: sales_channel x category, URL required, Issue #38)."""
    rows = []
    for cat in categories:
        cid = cat["id"]
        name = (cat.get("translated") or {}).get("name") or cat.get("name")
        active = cat.get("active")
        for channel_id, ch in channels.items():
            path = cat_seo.get((cid, channel_id))
            if not path:
                continue  # keine indexierbare URL in diesem Sales-Channel -- ueberspringen
            url = f"{ch['base_url']}/{path}"
            rows.append((ch["market"], cid, name, url, active))

    if not rows:
        return 0

    execute_values(
        cur,
        f"""
        INSERT INTO {tenant}.shopware_categories
            (sales_channel, category_id, name, url, active, updated_at)
        VALUES %s
        ON CONFLICT (sales_channel, url) DO UPDATE SET
            category_id = EXCLUDED.category_id,
            name        = EXCLUDED.name,
            active      = EXCLUDED.active,
            updated_at  = clock_timestamp()
    """,
        rows,
        template="(%s,%s,%s,%s,%s,clock_timestamp())",
        page_size=500,
    )
    return len(rows)


def is_sample(label: str) -> bool:
    return (label or "").strip().lower().startswith("muster -")


def load_orders(shop: Shop) -> dict:
    """Returns (product_id, channel_id) -> {orders, quantity_sold, revenue_gross, sample_orders, sample_quantity}."""
    rows = shop.search_all(
        "order-line-item",
        {
            "filter": [{"type": "equals", "field": "type", "value": "product"}],
            "associations": {"order": {"includes": {"order": ["id", "salesChannelId"]}}},
            "includes": {
                "order_line_item": ["productId", "referencedId", "label", "quantity", "totalPrice", "order"],
                "order": ["id", "salesChannelId"],
            },
        },
    )
    real_oids: dict = defaultdict(set)
    real_qty: dict = defaultdict(int)
    real_rev: dict = defaultdict(float)
    smpl_oids: dict = defaultdict(set)
    smpl_qty: dict = defaultdict(int)
    for li in rows:
        pid = li.get("productId") or li.get("referencedId")
        order = li.get("order") or {}
        cid = order.get("salesChannelId")
        oid = order.get("id")
        if not pid or not cid:
            continue
        key = (pid, cid)
        if is_sample(li.get("label")):
            smpl_oids[key].add(oid)
            smpl_qty[key] += li.get("quantity") or 0
        else:
            real_oids[key].add(oid)
            real_qty[key] += li.get("quantity") or 0
            real_rev[key] += float(li.get("totalPrice") or 0)
    agg = {}
    for key in set(real_oids) | set(smpl_oids):
        agg[key] = {
            "orders": len(real_oids.get(key, set())),
            "quantity_sold": real_qty.get(key, 0),
            "revenue_gross": real_rev.get(key, 0.0),
            "sample_orders": len(smpl_oids.get(key, set())),
            "sample_quantity": smpl_qty.get(key, 0),
        }
    return agg


def load_products(shop: Shop) -> list:
    return shop.search_all(
        "product",
        {
            "associations": {"visibilities": {}},
            "includes": {
                "product": [
                    "id",
                    "parentId",
                    "productNumber",
                    "name",
                    "translated",
                    "active",
                    "stock",
                    "price",
                    "purchasePrices",
                    "visibilities",
                ],
                "product_visibility": ["salesChannelId"],
            },
        },
    )


def price_gross(price_list: list, currency_id: str):
    if not price_list:
        return None
    for p in price_list:
        if currency_id and p.get("currencyId") == currency_id:
            return p.get("gross")
    return price_list[0].get("gross")


def upsert_products(cur, tenant: str, products: list, channels: dict):
    """Populates shopware_products (flat, one row per sales_channel x product_id)."""
    rows = []
    known = set(channels)
    for prod in products:
        pid = prod["id"]
        number = prod.get("productNumber")
        name = (prod.get("translated") or {}).get("name") or prod.get("name")
        active = prod.get("active")
        stock = prod.get("stock")
        vis = {v["salesChannelId"] for v in (prod.get("visibilities") or [])}
        for cid in vis & known:
            ch = channels[cid]
            gross = price_gross(prod.get("price"), ch["currency_id"])
            pgross = price_gross(prod.get("purchasePrices"), ch["currency_id"])
            rows.append((ch["market"], pid, number, name, active, stock, gross, pgross))

    execute_values(
        cur,
        f"""
        INSERT INTO {tenant}.shopware_products
            (sales_channel, product_id, product_number, name, active, stock,
             price_gross, purchase_price_gross, updated_at)
        VALUES %s
        ON CONFLICT (sales_channel, product_id) DO UPDATE SET
            product_number       = EXCLUDED.product_number,
            name                 = EXCLUDED.name,
            active               = EXCLUDED.active,
            stock                = EXCLUDED.stock,
            price_gross          = EXCLUDED.price_gross,
            purchase_price_gross = EXCLUDED.purchase_price_gross,
            updated_at           = clock_timestamp()
    """,
        rows,
        template="(%s,%s,%s,%s,%s,%s,%s,%s,clock_timestamp())",
        page_size=500,
    )
    return len(rows)


def upsert_pages(cur, tenant: str, products: list, channels: dict, seo: dict, orders: dict):
    """Populates shopware_pages (parent/single-product pages, URL required)."""
    # Aggregate variants onto parent: group by (sales_channel, parent_id or product_id)
    agg: dict = {}  # (market, page_product_id) -> accumulated data
    known = set(channels)
    # A variant without own visibilities inherits them from its parent, the API returns them empty
    visibilities = {p["id"]: {v["salesChannelId"] for v in (p.get("visibilities") or [])} for p in products}

    for prod in products:
        pid = prod["id"]
        parent_id = prod.get("parentId")
        page_pid = parent_id or pid
        number = prod.get("productNumber")
        name = (prod.get("translated") or {}).get("name") or prod.get("name")
        active = prod.get("active")
        vis = visibilities[pid] or visibilities.get(parent_id, set())

        for cid in vis & known:
            ch = channels[cid]
            market = ch["market"]
            key = (market, page_pid, cid)

            # SEO URL only on the parent/single product
            path = seo.get((page_pid, cid))
            url = f"{ch['base_url']}/{path}" if path else None
            if url is None:
                continue  # pages without URL are not indexable — skip

            o = orders.get((pid, cid), {})
            if key not in agg:
                agg[key] = {
                    "market": market,
                    "page_product_id": page_pid,
                    "product_number": number if product_id_equals_page(pid, page_pid) else None,
                    "name": name if product_id_equals_page(pid, page_pid) else None,
                    "url": url,
                    "active": active if product_id_equals_page(pid, page_pid) else None,
                    "orders": 0,
                    "quantity_sold": 0,
                    "revenue_gross": 0.0,
                    "sample_quantity": 0,
                }
            entry = agg[key]
            entry["orders"] += o.get("orders", 0)
            entry["quantity_sold"] += o.get("quantity_sold", 0)
            entry["revenue_gross"] += o.get("revenue_gross", 0.0)
            entry["sample_quantity"] += o.get("sample_quantity", 0)
            # Parent/single product sets the display fields
            if product_id_equals_page(pid, page_pid):
                entry["product_number"] = number
                entry["name"] = name
                entry["active"] = active

    rows = []
    for entry in agg.values():
        qty = entry["quantity_sold"]
        smpl = entry["sample_quantity"]
        ratio = round(smpl / qty, 2) if qty else None
        rows.append(
            (
                entry["market"],
                entry["page_product_id"],
                entry["product_number"],
                entry["name"],
                entry["url"],
                entry["active"],
                entry["orders"],
                entry["quantity_sold"],
                entry["revenue_gross"],
                entry["sample_quantity"],
                ratio,
            )
        )

    execute_values(
        cur,
        f"""
        INSERT INTO {tenant}.shopware_pages
            (sales_channel, page_product_id, product_number, name, url, active,
             orders, quantity_sold, revenue_gross, sample_quantity, sample_ratio)
        VALUES %s
        ON CONFLICT (sales_channel, url) DO UPDATE SET
            page_product_id = EXCLUDED.page_product_id,
            product_number  = EXCLUDED.product_number,
            name            = EXCLUDED.name,
            active          = EXCLUDED.active,
            orders          = EXCLUDED.orders,
            quantity_sold   = EXCLUDED.quantity_sold,
            revenue_gross   = EXCLUDED.revenue_gross,
            sample_quantity = EXCLUDED.sample_quantity,
            sample_ratio    = EXCLUDED.sample_ratio
    """,
        rows,
        page_size=500,
    )
    return len(rows)


def product_id_equals_page(pid: str, page_pid: str) -> bool:
    return pid == page_pid


REQUIRED_CREDENTIAL_FIELDS = ("api_url", "client_id", "client_secret", "domain_markets")


@track("shopware-daily", "Shopware-Import (taeglich)", "0 0 5 * * *")
def main() -> None:
    incomplete = []
    failed = []
    for tenant in tenant_config.active_tenants():
        creds = tenant_config.get_credential(tenant, "shopware_read")
        if not creds:
            print(f"[{tenant}] keine Shopware-Zugangsdaten hinterlegt, ueberspringe.")
            continue
        missing = [field for field in REQUIRED_CREDENTIAL_FIELDS if not creds.get(field)]
        if missing:
            # One incomplete tenant must not stop the import of the others.
            incomplete.append(f"{tenant} ({', '.join(missing)})")
            print(f"[{tenant}] Shopware-Zugangsdaten unvollstaendig ({', '.join(missing)}), ueberspringe.")
            continue
        tenant_config.safe_slug(tenant)
        try:
            run_tenant(tenant, creds)
        except Exception as exc:
            # One unreachable shop must not stop the import of the others.
            traceback.print_exc()
            failed.append(f"{tenant} ({exc})")
    problems = []
    if incomplete:
        problems.append("Shopware-Zugangsdaten unvollstaendig: " + "; ".join(incomplete))
    if failed:
        problems.append("Shopware-Import fehlgeschlagen: " + "; ".join(failed))
    if problems:
        raise RuntimeError(" | ".join(problems))


def run_tenant(tenant: str, creds: dict) -> None:
    domain_markets = creds["domain_markets"]

    shop = Shop(creds["api_url"], creds["client_id"], creds["client_secret"])
    shop.auth()
    print(f"[{tenant}] OAuth ok.")

    channels = load_channels(shop, domain_markets)
    print(f"[{tenant}] Sales-Channels: {len(channels)} -> " + ", ".join(sorted(c["market"] for c in channels.values())))
    if not channels:
        print(f"[{tenant}] Keine Channels gemappt — ueberspringe.", file=sys.stderr)
        return

    seo = load_seo_urls(shop)
    print(f"[{tenant}] SEO-URLs (canonical, Produkt): {len(seo)}")

    orders = load_orders(shop)
    print(f"[{tenant}] Bestellpositionen aggregiert: {len(orders)} (Produkt x Channel)")

    products = load_products(shop)
    print(f"[{tenant}] Produkte: {len(products)}")

    cat_seo = load_category_seo_urls(shop)
    print(f"[{tenant}] SEO-URLs (canonical, Kategorie): {len(cat_seo)}")

    categories = load_categories(shop)
    print(f"[{tenant}] Kategorien: {len(categories)}")

    conn = tenant_config.connect()
    conn.autocommit = False
    try:
        with conn.cursor() as cur:
            n_products = upsert_products(cur, tenant, products, channels)
            n_pages = upsert_pages(cur, tenant, products, channels, seo, orders)
            n_categories = upsert_categories(cur, tenant, categories, channels, cat_seo)
            # cms_id-Backfill fuer Kategorie-Opportunities (Issue #38, analog #37 fuer Produkte)
            cur.execute(f"""
                UPDATE {tenant}_cf.cf_seo_opportunities o
                SET    cms_id = c.category_id
                FROM   {tenant}.shopware_categories c
                WHERE  o.url = c.url
                  AND  o.cms_id IS NULL
                  AND  c.category_id IS NOT NULL
            """)
            n_backfilled = cur.rowcount
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    print(f"[{tenant}] shopware_products:   {n_products} Zeilen geschrieben/aktualisiert.")
    print(f"[{tenant}] shopware_pages:      {n_pages} Zeilen geschrieben/aktualisiert.")
    print(f"[{tenant}] shopware_categories: {n_categories} Zeilen geschrieben/aktualisiert.")
    print(f"[{tenant}] cms_id-Backfill (Kategorie-Opportunities): {n_backfilled} Zeilen.")


if __name__ == "__main__":
    main()
