"""
Woechentlicher Sitecrawl (Issue #51): Sitemap-basierte Vollerfassung der eigenen
Website-Struktur + interner Verlinkung. Liefert die Datengrundlage fuer
Orphan-Page-Erkennung (pipelines/opportunity_detector) und kuenftige interne
Linkvorschlaege (Agent 3, nicht Teil dieses Issues).

Ablauf je Sales-Channel:
  1. Sitemap laden (sitemapindex -> rekursiv alle Sub-Sitemaps -> URL-Liste) -- Standardpfad
     "<domain>/sitemap.xml", optional pro Markt ueberschreibbar via credential-Feld
     "sitemap_urls" (Service "sitecrawl"), falls eine Domain die Sitemap unter einem
     abweichenden Pfad ausliefert.
  2. jede Seite crawlen: Titel, H1-H6, Wortanzahl, Meta-Keywords/-Description (Issue #150),
     interne ausgehende Links (Anchor-Text)
  3. Canonical-Tags und externe Linkziele je Domain per Screaming Frog (Issue #455, siehe
     screamingfrog.py): ein Crawl pro Sales-Channel, keine Rekursion in fremde Domains. Der
     Status externer Ziele kommt aus dem Crawl, Ziele ohne Antwort werden einmal per eigenem
     Request gegengeprueft (siehe _broken_external_links()).
  4. voller Snapshot in site_pages / site_internal_links / site_broken_external_links
     (write_disposition="replace")

dlt-Pipeline mit HTML-Crawl statt JSON-API (anders als die uebrigen Pipelines).
"""

import gzip
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

# Parses only sitemaps of the tenant's own shop; Python's bundled expat limits entity expansion.
# nosemgrep: python.lang.security.use-defused-xml.use-defused-xml
from xml.etree import ElementTree as ET

import dlt
import httpx
from bs4 import BeautifulSoup

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402

from cron_status import track  # noqa: E402
from crawl_lock import CrawlLocked, crawl_lock  # noqa: E402
from crawl_store import load_existing_facts, store_channel_result  # noqa: E402
from screamingfrog import STATUS_NO_SITEMAP, fetch_crawl, is_broken_status  # noqa: E402

UA = "SEO-ContentFactory/2.0 (+self-hosted; woechentlicher Sitecrawl, Issue #51)"
SITEMAP_NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}

CRAWL_DELAY_SECONDS = 0.3
SKIP_EXTENSIONS = (".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".zip", ".xml")

# Zweitpruefung externer Linkziele ohne Antwort im Screaming-Frog-Crawl (Issue #455): ein HEAD-Request
# je Ziel-URL (GET-Fallback), kein Rekursion. Manche Fremdseiten antworten dem Spider nicht, einem
# einfachen Request aber schon (live: fairness-im-handel.de).
EXTERNAL_LINK_CHECK_TIMEOUT_SECONDS = 8
EXTERNAL_LINK_CHECK_WORKERS = 8
EMPTY_PAGE_FACTS = {
    "status_code": None,
    "indexable": None,
    "crawl_depth": None,
    "unique_inlinks": None,
    "h1": None,
    "page_type": None,
    "sd_types": None,
    "sd_errors": None,
    "sd_warnings": None,
    "sd_rich_errors": None,
    "sd_rich_warnings": None,
    "sd_features": None,
}


def _load_existing_canonicals(tenant: str, domains: dict[str, str]) -> dict[str, dict[str, str]]:
    """Zuletzt bekannte canonical_url je (sales_channel, url) aus der DB - Fallback fuer
    den Fall, dass der Crawler fuer einen Channel in diesem Lauf kein Ergebnis liefert
    (Issue #116: verhindert, dass ein Crawler-Ausfall alle Seiten eines Channels
    faelschlich als "kein Canonical" erscheinen laesst und Orphan-Opportunities
    fehlauslöst)."""
    result: dict[str, dict[str, str]] = {channel: {} for channel in domains}
    conn = tenant_config.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT sales_channel, url, canonical_url FROM {tenant}.site_pages " "WHERE canonical_url IS NOT NULL"
            )
            for channel, url, canonical_url in cur.fetchall():
                if channel in result:
                    result[channel][url] = canonical_url
    finally:
        conn.close()
    return result


def _fetch_xml(client: httpx.Client, url: str) -> bytes:
    r = client.get(url, timeout=30)
    r.raise_for_status()
    if url.endswith(".gz"):
        return gzip.decompress(r.content)
    return r.content


def _sitemap_urls(client: httpx.Client, sitemap_url: str) -> list[str]:
    """Loest eine sitemap.xml (sitemapindex ODER direktes urlset) rekursiv zu einer
    Liste tatsaechlicher Seiten-URLs auf. Live gemessen: Shopware liefert einen
    sitemapindex mit einem gzippten Sub-Sitemap-Eintrag pro Sales-Channel."""
    data = _fetch_xml(client, sitemap_url)
    root = ET.fromstring(data)
    tag = root.tag.split("}")[-1]

    if tag == "sitemapindex":
        urls: list[str] = []
        for loc in root.findall("sm:sitemap/sm:loc", SITEMAP_NS):
            if loc.text:
                urls.extend(_sitemap_urls(client, loc.text.strip()))
        return urls

    return [loc.text.strip() for loc in root.findall("sm:url/sm:loc", SITEMAP_NS) if loc.text]


def _normalize(url: str) -> str:
    """Fragment abschneiden + trailing slash entfernen - muss auf BEIDEN Seiten (site_pages.url
    und site_internal_links.target_url) identisch angewendet werden, sonst matcht die
    Orphan-Page-Erkennung (opportunity_detector) durch reine Slash-Differenzen nicht."""
    return url.split("#")[0].rstrip("/")


def _check_external_link_statuses(urls: set[str]) -> dict[str, int | None]:
    """Prueft jede eindeutige externe Ziel-URL GENAU EINMAL per eigenem HEAD-Request (GET-Fallback
    bei HEAD-Fehlern, manche Server lehnen HEAD ab), keine Rekursion in die Zielseite. Dient nur
    als Zweitpruefung fuer Ziele ohne Antwort im Screaming-Frog-Crawl."""
    statuses: dict[str, int | None] = {}
    if not urls:
        return statuses

    def _check(url: str) -> None:
        try:
            with httpx.Client(
                headers={"User-Agent": UA}, follow_redirects=True, timeout=EXTERNAL_LINK_CHECK_TIMEOUT_SECONDS
            ) as client:
                r = client.head(url)
                if r.status_code >= 400:
                    r = client.get(url)
                statuses[url] = r.status_code
        except Exception:
            statuses[url] = None

    with ThreadPoolExecutor(max_workers=EXTERNAL_LINK_CHECK_WORKERS) as pool:
        pool.map(_check, urls)
    return statuses


def _broken_external_links(external_links: list[dict], statuses: dict[str, int | None]) -> list[dict]:
    """Liefert nur die kaputten externen Links (keine Antwort oder >=400, 403 = Bot-Schutz
    zaehlt nicht, siehe is_broken_status).

    `statuses` stammt aus dem Screaming-Frog-Crawl (Issue #455). Ein Ziel ohne Eintrag gilt als nicht
    geprueft und wird NICHT als kaputt gemeldet. Ziele ohne Antwort (None) werden einmal per eigenem
    Request gegengeprueft, denn manche Seiten antworten nur dem Spider nicht."""
    if not external_links:
        return []
    statuses = dict(statuses)
    silent = {target for target, status in statuses.items() if status is None}
    if silent:
        statuses.update(_check_external_link_statuses(silent))
    broken = []
    for row in external_links:
        target = row["target_url"]
        if target not in statuses:
            continue
        status = statuses[target]
        if is_broken_status(status):
            broken.append({**row, "target_status": status})
    return broken


def crawl_page(client: httpx.Client, url: str, base_netloc: str) -> tuple[dict, list[dict]]:
    """Crawlt eine einzelne Seite. Gibt (page_row, internal_links) zurueck -
    internal_links nur auf dieselbe Domain (Issue #51: interne Verlinkung)."""
    r = client.get(url, timeout=30, follow_redirects=True)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")

    title_tag = soup.find("title")
    title = title_tag.get_text(strip=True) if title_tag else ""
    headings = [
        {"level": tag.name, "text": tag.get_text(separator=" ", strip=True)}
        for tag in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"])
        if tag.get_text(strip=True)
    ]

    # Issue #150: rohe Meta-Keywords/-Description mitcrawlen, Grundlage fuer eine
    # dritte Matching-Dimension in agent3/db.py::get_internal_link_candidates().
    meta_keywords_tag = soup.find("meta", attrs={"name": "keywords"})
    meta_keywords = (meta_keywords_tag.get("content") or "").strip() if meta_keywords_tag else ""
    meta_description_tag = soup.find("meta", attrs={"name": "description"})
    meta_description = (meta_description_tag.get("content") or "").strip() if meta_description_tag else ""

    for tag_name in ("script", "style", "noscript"):
        for el in soup.find_all(tag_name):
            el.decompose()
    word_count = len(soup.get_text(separator=" ", strip=True).split())

    links: list[dict] = []
    seen_targets: set[str] = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        abs_url = urljoin(url, href)
        parsed = urlparse(abs_url)
        if parsed.netloc != base_netloc:
            continue
        target = _normalize(abs_url)
        if target.lower().endswith(SKIP_EXTENSIONS) or target in seen_targets:
            continue
        seen_targets.add(target)
        links.append({"target_url": target, "anchor_text": a.get_text(strip=True)})

    return {
        "url": _normalize(url),
        "title": title,
        "headings": headings,
        "word_count": word_count,
        "meta_keywords": meta_keywords or None,
        "meta_description": meta_description or None,
    }, links


def _crawl_channel(
    channel: str,
    base_url: str,
    existing_canonicals: dict[str, str],
    existing_facts: dict[str, dict],
    sitemap_url: str,
) -> tuple[list[dict], list[dict], list[dict], dict]:
    """Crawlt einen Markt. Das vierte Element ist das Ergebnis des Spider-Laufs fuer crawl_store
    (Status, Grund, Dauer, Meldungen der strukturierten Daten)."""
    base_netloc = urlparse(base_url).netloc
    pages: list[dict] = []
    links: list[dict] = []

    # Screaming Frog separat PRO Domain abfragen (Issue #116) - dieselbe Domain-Trennung wie
    # beim GSC-/Matomo-Import, kein Wert wird zwischen Sales-Channels wiederverwendet.
    crawl = fetch_crawl(base_url, _normalize)
    canonicals, external_links = crawl.canonicals, crawl.external_links
    external_statuses, page_facts = crawl.statuses, crawl.page_facts
    outcome = {
        "sales_channel": channel,
        "status": crawl.status,
        "message": crawl.message,
        "seconds": crawl.seconds,
        "pages": 0,
        "issues": crawl.issues,
    }
    if external_links:
        print(
            f"  -> {channel}: {len(external_links)} externe Links gefunden "
            f"({len({row['target_url'] for row in external_links})} eindeutige Ziele)"
        )
    broken_external_links = _broken_external_links(external_links, external_statuses)
    if broken_external_links:
        print(f"  -> {channel}: {len(broken_external_links)} kaputte externe Links erkannt")
    if canonicals is None:
        print(
            f"  !! {channel}: keine Canonical-Daten vom Crawler (Screaming Frog) erhalten - "
            f"fallback auf zuletzt bekannte Werte aus der DB ({len(existing_canonicals)} "
            f"Seiten mit bekanntem Canonical)"
        )
        canonicals = existing_canonicals
        # Dasselbe fuer Status, Seitentyp und strukturierte Daten: site_pages wird als Ganzes ersetzt, ohne
        # den alten Stand stuenden diese Felder nach einem Fehlschlag fuer den ganzen Markt auf NULL.
        page_facts = existing_facts
        print(f"  !! {channel}: letzte bekannte Seitenfakten bleiben erhalten ({len(existing_facts)} Seiten)")
    else:
        print(f"  -> {channel}: {len(canonicals)} Canonical-Tags von Screaming Frog erhalten")
        print(f"  -> {channel}: {len(crawl.issues)} Meldungen der strukturierten Daten")

    with httpx.Client(headers={"User-Agent": UA}) as client:
        try:
            urls = _sitemap_urls(client, sitemap_url)
        except Exception as exc:
            print(f"  !! {channel}: Sitemap nicht ladbar ({exc}) - uebersprungen")
            # Ein Spider-Ergebnis fuer einen Shop ohne Sitemap (Wartungsmodus) ist wertlos und ersetzt nichts.
            outcome.update({"status": STATUS_NO_SITEMAP, "message": f"Sitemap nicht ladbar: {type(exc).__name__}"})
            return pages, links, [], outcome
        print(f"  -> {channel}: {len(urls)} URLs in Sitemap")

        for i, url in enumerate(urls, 1):
            try:
                page, page_links = crawl_page(client, url, base_netloc)
            except Exception as exc:
                print(f"  !! {channel} {url}: {exc}")
                continue
            page["canonical_url"] = canonicals.get(page["url"])
            # Unbekannte Seiten (nicht im Export oder Crawl ausgefallen) bekommen NULL-Werte.
            page.update({**EMPTY_PAGE_FACTS, **page_facts.get(page["url"], {})})
            pages.append({**page, "sales_channel": channel})
            for link in page_links:
                links.append({**link, "source_url": page["url"], "sales_channel": channel})
            if i % 50 == 0:
                print(f"  -> {channel}: {i}/{len(urls)} gecrawlt")
            time.sleep(CRAWL_DELAY_SECONDS)

    broken_links_with_channel = [{**row, "sales_channel": channel} for row in broken_external_links]
    outcome["pages"] = len(pages)
    return pages, links, broken_links_with_channel, outcome


@dlt.source
def sitecrawl_source(pages: list[dict], links: list[dict], broken_external_links: list[dict]):
    now = datetime.now(timezone.utc)

    @dlt.resource(
        name="site_pages",
        write_disposition="replace",
        # headings bleibt EINE jsonb-Spalte (H1-H6-Liste) statt von dlt in eine eigene
        # Kind-Tabelle "site_pages__headings" normalisiert zu werden (dlt-Standardverhalten
        # fuer verschachtelte Listen) - siehe Stolperfalle in STATUS.md.
        columns={
            "headings": {"data_type": "json"},
            # Typen fest, weil dlt sie sonst aus dem ersten Wert ableitet (leere Spalten haetten keinen Typ)
            "status_code": {"data_type": "bigint"},
            "indexable": {"data_type": "bool"},
            "crawl_depth": {"data_type": "bigint"},
            "unique_inlinks": {"data_type": "bigint"},
            "h1": {"data_type": "text"},
            "page_type": {"data_type": "text"},
            "sd_types": {"data_type": "text"},
            "sd_errors": {"data_type": "bigint"},
            "sd_warnings": {"data_type": "bigint"},
            "sd_rich_errors": {"data_type": "bigint"},
            "sd_rich_warnings": {"data_type": "bigint"},
            "sd_features": {"data_type": "text"},
        },
    )
    def site_pages_resource():
        for row in pages:
            yield {**row, "crawled_at": now}

    @dlt.resource(name="site_internal_links", write_disposition="replace")
    def site_internal_links_resource():
        for row in links:
            yield {**row, "crawled_at": now}

    @dlt.resource(name="site_broken_external_links", write_disposition="replace")
    def site_broken_external_links_resource():
        for row in broken_external_links:
            yield {**row, "crawled_at": now}

    return site_pages_resource(), site_internal_links_resource(), site_broken_external_links_resource()


def main() -> None:
    # The lock sits outside track(): a run aborted by the lock must not overwrite the
    # cf_cron_status entry of the run that is actually still working.
    try:
        with crawl_lock():
            _run_all_tenants()
    except CrawlLocked as exc:
        print(f"ABBRUCH: {exc}")
        sys.exit(1)


@track("sitecrawl-weekly", "Website-Sitecrawl (woechentlich)", "0 0 4 * * 0")
def _run_all_tenants() -> None:
    failed: list[str] = []
    for tenant in tenant_config.active_tenants():
        try:
            creds = tenant_config.get_credential(tenant, "sitecrawl")
            if not creds:
                print(f"[{tenant}] keine Sitecrawl-Domain-Konfiguration hinterlegt, ueberspringe.")
                continue
            tenant_config.safe_slug(tenant)
            run_tenant(tenant, creds["domains"], creds.get("sitemap_urls", {}))
        except Exception as exc:  # one tenant must not stop the queue
            print(f"[{tenant}] FEHLER: {exc}")
            failed.append(f"{tenant}: {str(exc)[:200]}")
    if failed:
        raise RuntimeError("Sitecrawl fehlgeschlagen fuer " + "; ".join(failed))


def run_tenant(tenant: str, domains: dict[str, str], sitemap_urls: dict[str, str] | None = None) -> None:
    sitemap_urls = sitemap_urls or {}
    existing_canonicals = _load_existing_canonicals(tenant, domains)
    conn = tenant_config.connect()
    try:
        existing_facts = load_existing_facts(conn, tenant, list(domains))
    finally:
        conn.close()

    all_pages: list[dict] = []
    all_links: list[dict] = []
    all_broken_links: list[dict] = []
    outcomes: list[dict] = []
    for channel, base_url in domains.items():
        sitemap_url = sitemap_urls.get(channel) or f"{base_url}/sitemap.xml"
        pages, links, broken_links, outcome = _crawl_channel(
            channel, base_url, existing_canonicals[channel], existing_facts[channel], sitemap_url
        )
        all_pages.extend(pages)
        all_links.extend(links)
        all_broken_links.extend(broken_links)
        outcomes.append(outcome)
        print(
            f"[{tenant}] {channel}: {len(pages)} Seiten, {len(links)} interne Links, "
            f"{len(broken_links)} kaputte externe Links, Spider: {outcome['status']}"
        )

    pipeline = dlt.pipeline(
        pipeline_name=f"sitecrawl_{tenant}",
        destination=dlt.destinations.postgres(credentials=dlt.secrets["destination.postgres.credentials"]),
        dataset_name=tenant,
    )
    info = pipeline.run(sitecrawl_source(all_pages, all_links, all_broken_links))
    print(f"[{tenant}] {info}")

    # Meldungen und Lauf-Status erst nach dem erfolgreichen Laden: je Markt eine Transaktion, ein Markt
    # ohne Spider-Ergebnis behaelt seine alten Meldungen.
    conn = tenant_config.connect()
    try:
        for outcome in outcomes:
            store_channel_result(conn, tenant, outcome)
    finally:
        conn.close()
    print(
        f"[{tenant}] Fertig. {len(all_pages)} Seiten, {len(all_links)} interne Links, "
        f"{len(all_broken_links)} kaputte externe Links gesamt."
    )


if __name__ == "__main__":
    main()
