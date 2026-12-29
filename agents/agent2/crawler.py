"""
Agent 2 – Konkurrenten-Crawler (Issue #35).
1:1 Kopie von agents/agent1/crawler.py (kein Shared-Code zwischen Agent-Containern - jeder
Agent hat eigenes Dockerfile/requirements.txt). Wird genutzt um Top-Konkurrenten-URLs (aus
competitor_keywords) zu crawlen: liefert Headings UND Volltext in einem Call, damit Agent 3
mehr als nur die Ueberschriften-Struktur der Konkurrenz als Referenz bekommt.
Kein Playwright – SSR reicht fuer die meisten Shop-/Blog-Seiten.
"""

import io
import logging
import re
from urllib.parse import urljoin

import httpx
import trafilatura
from bs4 import BeautifulSoup
from pdfminer.high_level import extract_text as pdf_extract_text
from urlguard import fetch_checked

log = logging.getLogger("agent2.crawler")

UA = "SEO-ContentFactory/2.0 (+self-hosted; eigene Domains)"
SHOPWARE_SELECTOR = "main.content-main"
REMOVE_TAGS = ["script", "style", "noscript", "svg", "iframe", "form", "button", "input", "select"]
SHOPWARE_EXCLUDE = [".wsc-cart-hint--buy-widget"]

_PDF_MAX_BYTES = 5 * 1024 * 1024  # 5 MB
_PDF_MAX_CHARS = 8_000
_PDF_MAX_COUNT = 5


def _fetch(client: httpx.Client, url: str) -> httpx.Response:
    # Issue #319: Zieladresse vor dem Request und vor jedem Redirect-Hop pruefen (kein httpx-Redirect).
    resp = fetch_checked(client, url, timeout=30)
    resp.raise_for_status()
    return resp


def _extract_headings(soup: BeautifulSoup) -> list[dict]:
    result = []
    for tag in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"]):
        text = tag.get_text(separator=" ", strip=True)
        if text:
            result.append({"level": tag.name, "text": text})
    return result


def _extract_alt_texts(soup: BeautifulSoup) -> list[str]:
    return [img["alt"].strip() for img in soup.find_all("img", alt=True) if img["alt"].strip()]


def _extract_body_text(html: str, selector: str | None, exclude: list[str]) -> str:
    """Hauptinhalt per CSS-Selektor; trafilatura als Fallback."""
    soup = BeautifulSoup(html, "lxml")
    container = soup.select_one(selector) if selector else None

    if container:
        for tag_name in REMOVE_TAGS:
            for el in container.find_all(tag_name):
                el.decompose()
        for sel in exclude:
            for el in container.select(sel):
                el.decompose()
        text = re.sub(r"\n{3,}", "\n\n", container.get_text(separator="\n", strip=True))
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


def _extract_pdf_text(client: httpx.Client, pdf_url: str) -> dict:
    """PDF laden und Text extrahieren. Fehler werden als Hinweis zurückgegeben."""
    try:
        # Issue #319: PDF-Links stammen aus fremdem HTML, gleiche Pruefung wie bei der Seite.
        resp = fetch_checked(client, pdf_url, timeout=30)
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


def crawl(url: str) -> dict:
    """
    Lädt eine URL, extrahiert strukturierten Inhalt + PDFs.
    Wirft RuntimeError wenn die Seite nicht erreichbar ist.
    Alle anderen Fehler (PDFs etc.) werden als Hinweis in den Daten notiert.
    """
    with httpx.Client(headers={"User-Agent": UA}, timeout=30) as client:
        try:
            resp = _fetch(client, url)
        except Exception as exc:
            raise RuntimeError(f"Seite nicht erreichbar: {url} — {exc}") from exc

        html = resp.text
        soup = BeautifulSoup(html, "lxml")

        title_tag = soup.find("title")
        title = title_tag.get_text(strip=True) if title_tag else ""

        meta_tag = soup.find("meta", attrs={"name": re.compile("description", re.I)})
        meta_description = meta_tag.get("content", "").strip() if meta_tag else ""

        headings = _extract_headings(soup)
        alt_texts = _extract_alt_texts(soup)
        body_text = _extract_body_text(html, SHOPWARE_SELECTOR, SHOPWARE_EXCLUDE)

        pdf_links = _find_pdf_links(soup, url)[:_PDF_MAX_COUNT]
        pdf_texts = [_extract_pdf_text(client, link) for link in pdf_links]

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
