"""
Gepflegte Produktdaten aus cf_product_data fuer das Briefing.

Bilder, PDFs und Notiz gelten je Markt. PDF-Adressen laufen ueber dieselbe Host-Allowlist wie der
Crawl: Das Formular nimmt freie Texte an, ein Reviewer koennte sonst interne Dienste abfragen.
"""

import crawler
import db


def load(
    tenant: str,
    product_id: str,
    sales_channel: str,
    allowed_hosts: set[str],
    page_pdfs: list[dict],
) -> dict | None:
    """Liefert die Daten fuer briefing_data.product_data, oder None wenn nichts gepflegt ist."""
    row = db.get_product_data(tenant, product_id, sales_channel)
    if not row:
        return None

    notes = (row.get("notes") or "").strip()
    image_urls = list(row.get("image_urls") or [])
    pdf_paths = list(row.get("pdf_paths") or [])
    if not (notes or image_urls or pdf_paths):
        return None

    # A PDF that is also linked on the page was already read by the crawl.
    known = {pdf.get("url") for pdf in page_pdfs}
    to_fetch = [path for path in pdf_paths if path not in known]

    return {
        "notes": notes or None,
        "image_urls": image_urls,
        "pdf_paths": pdf_paths,
        "pdf_texts": crawler.fetch_pdf_texts(to_fetch, allowed_hosts),
    }
