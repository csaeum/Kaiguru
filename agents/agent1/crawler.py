"""
Agent 1 – URL-Crawler.
Lädt eine einzelne Seite, extrahiert Inhalt und PDFs.
Kein Playwright – Shopware ist SSR, httpx reicht.
"""

import io
import logging
import re
from urllib.parse import urljoin

import httpx
import trafilatura
from bs4 import BeautifulSoup
from pdfminer.high_level import extract_text as pdf_extract_text

from urlguard import BlockedUrlError, fetch_checked

log = logging.getLogger("agent1.crawler")

UA = "SEO-ContentFactory/2.0 (+self-hosted; eigene Domains)"
SHOPWARE_SELECTOR = "main.content-main"
REMOVE_TAGS = ["script", "style", "noscript", "svg", "iframe", "form", "button", "input", "select"]
SHOPWARE_EXCLUDE = [".wsc-cart-hint--buy-widget"]

_PDF_MAX_BYTES = 5 * 1024 * 1024  # 5 MB
_PDF_MAX_CHARS = 8_000
_PDF_MAX_COUNT = 5


def _fetch(client: httpx.Client, url: str, allowed_hosts: set[str]) -> httpx.Response:
    # fetch_checked statt client.get(follow_redirects=True): die Allowlist muss VOR jedem
    # einzelnen Hop greifen, sonst ginge der Request an einen internen Dienst bereits raus
    # (Issue #275).
    resp = fetch_checked(client, url, allowed_hosts, timeout=30)
    resp.raise_for_status()
    return resp


def _extract_headings(soup: BeautifulSoup, selector: str | None) -> list[dict]:
    """Headings nur aus den Content-Containern, nicht von der ganzen Seite
    (Produktgrid/Cross-Selling/Footer haetten sonst eigene H-Tags dabei).
    select() statt select_one(): pro content_type koennen mehrere Bloecke
    denselben Selektor treffen (z. B. 7x .cms-block-moorl-twig auf einer
    Kategorieseite) - select_one wuerde nur den ersten Block sehen."""
    containers = soup.select(selector) if selector else []
    tags = []
    for container in containers:
        tags.extend(container.find_all(["h1", "h2", "h3", "h4", "h5", "h6"]))
    if not containers:
        tags = soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"])
    result = []
    for tag in tags:
        text = tag.get_text(separator=" ", strip=True)
        if text:
            result.append({"level": tag.name, "text": text})
    return result


def _extract_alt_texts(soup: BeautifulSoup) -> list[str]:
    return [img["alt"].strip() for img in soup.find_all("img", alt=True) if img["alt"].strip()]


def _extract_body_text(html: str, selector: str | None, exclude: list[str]) -> str:
    """Hauptinhalt per CSS-Selektor; trafilatura als Fallback.
    select() statt select_one(): mehrere Bloecke pro Selektor moeglich
    (siehe _extract_headings), alle werden zusammengefasst."""
    soup = BeautifulSoup(html, "lxml")
    containers = soup.select(selector) if selector else []

    if containers:
        parts = []
        for container in containers:
            for tag_name in REMOVE_TAGS:
                for el in container.find_all(tag_name):
                    el.decompose()
            for sel in exclude:
                for el in container.select(sel):
                    el.decompose()
            parts.append(container.get_text(separator="\n", strip=True))
        text = re.sub(r"\n{3,}", "\n\n", "\n\n".join(p for p in parts if p).strip())
        if len(text) > 100:
            return text

    # Fallback: trafilatura-Volltexterkennung
    result = trafilatura.extract(
        html,
        output_format="txt",
        favor_recall=True,
        include_links=False,
        include_images=False,
        include_comments=False,
    )
    return result or ""


def _find_pdf_links(soup: BeautifulSoup, base_url: str) -> list[str]:
    seen: set[str] = set()
    links: list[str] = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.lower().endswith(".pdf"):
            abs_url = urljoin(base_url, href)
            if abs_url not in seen:
                seen.add(abs_url)
                links.append(abs_url)
    return links


def _extract_pdf_text(client: httpx.Client, pdf_url: str, allowed_hosts: set[str]) -> dict:
    """PDF laden und Text extrahieren. Fehler werden als Hinweis zurückgegeben.

    Die PDF-Links stammen aus dem gecrawlten FREMD-HTML -- wer eine gecrawlte Seite
    kontrolliert, koennte hier sonst auf einen internen Dienst verlinken. Deshalb laeuft
    auch dieser Pfad ueber die Allowlist (Issue #275); ein geblockter Link wird wie ein
    nicht ladbares PDF behandelt und nur vermerkt, der Crawl laeuft weiter.
    """
    try:
        resp = fetch_checked(client, pdf_url, allowed_hosts, timeout=30)
        resp.raise_for_status()
        size_kb = len(resp.content) // 1024
        if len(resp.content) > _PDF_MAX_BYTES:
            return {"url": pdf_url, "error": f"PDF zu groß ({size_kb} KB, max 5 MB)"}
        text = pdf_extract_text(io.BytesIO(resp.content)) or ""
        text = re.sub(r"\s{3,}", "\n\n", text).strip()
        filename = pdf_url.rstrip("/").split("/")[-1]
        return {"url": pdf_url, "filename": filename, "text": text[:_PDF_MAX_CHARS]}
    except Exception as exc:
        log.warning("PDF nicht ladbar: %s — %s", pdf_url, exc)
        return {"url": pdf_url, "error": str(exc)}


def fetch_pdf_texts(urls: list[str], allowed_hosts: set[str]) -> list[dict]:
    """Laedt einzeln gepflegte PDFs. Fehler stehen wie beim Crawl als Hinweis im Ergebnis."""
    if not urls:
        return []
    with httpx.Client(headers={"User-Agent": UA}, timeout=30) as client:
        return [_extract_pdf_text(client, url, allowed_hosts) for url in urls[:_PDF_MAX_COUNT]]


def crawl(url: str, container_selector: str | None = None, allowed_hosts: set[str] | None = None) -> dict:
    """
    Lädt eine URL, extrahiert strukturierten Inhalt + PDFs.
    Wirft RuntimeError wenn die Seite nicht erreichbar ist.
    Alle anderen Fehler (PDFs etc.) werden als Hinweis in den Daten notiert.

    container_selector: CSS-Selektor des redaktionell editierbaren Bereichs
    (aus cf_crawl_selectors, Issue #48). Fallback auf SHOPWARE_SELECTOR wenn
    fuer den content_type kein Eintrag konfiguriert ist.

    allowed_hosts: Host-Allowlist gegen SSRF (Issue #275, aus db.get_allowed_hosts()).
    Ohne Angabe wird NICHTS gecrawlt -- eine fehlende Allowlist darf nie "alles erlaubt"
    bedeuten, sonst waere ein Aufrufer, der sie vergisst, still ungeschuetzt.
    """
    selector = container_selector or SHOPWARE_SELECTOR
    hosts = allowed_hosts or set()

    with httpx.Client(headers={"User-Agent": UA}, timeout=30) as client:
        try:
            resp = _fetch(client, url, hosts)
        except BlockedUrlError as exc:
            # Eigene Fehlerklasse: kein Netzwerkproblem, sondern bewusst abgelehnt --
            # die Meldung landet ueber _fail() in agent_errors.
            raise RuntimeError(f"URL nicht erlaubt: {exc}") from exc
        except Exception as exc:
            raise RuntimeError(f"Seite nicht erreichbar: {url} — {exc}") from exc

        html = resp.text
        soup = BeautifulSoup(html, "lxml")

        title_tag = soup.find("title")
        title = title_tag.get_text(strip=True) if title_tag else ""

        meta_tag = soup.find("meta", attrs={"name": re.compile("description", re.I)})
        meta_description = meta_tag.get("content", "").strip() if meta_tag else ""

        headings = _extract_headings(soup, selector)
        alt_texts = _extract_alt_texts(soup)
        body_text = _extract_body_text(html, selector, SHOPWARE_EXCLUDE)

        pdf_links = _find_pdf_links(soup, url)[:_PDF_MAX_COUNT]
        pdf_texts = [_extract_pdf_text(client, link, hosts) for link in pdf_links]

        return {
            "url": url,
            "http_status": resp.status_code,
            "title": title,
            "meta_description": meta_description,
            "headings": headings,
            "alt_texts": alt_texts,
            "body_text": body_text,
            "pdf_texts": pdf_texts,
        }
