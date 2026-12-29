# This file is part of Kaiguru.
#
# (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
#
# Proprietary, all rights reserved (see LICENSE).
"""Content hierarchy check (issue #171): where on the rendered page do the key elements sit?

The Screaming Frog spider renders each URL of a sample in headless Chromium and runs a custom
JavaScript snippet that reads the vertical position (getBoundingClientRect, in CSS pixels from the
top of the page) of the H1, the first paragraph, price, buy button, FAQ and product listing. The
position cannot be derived from the HTML source, only from a real rendering.

Only the standard library, so the tests run without dlt, psycopg2 or the spider. This module knows
nothing about the database, the job in content_positions.py picks the sample and stores the result.

The selectors describe the Shopware theme of the current tenant. A new tenant with another theme
needs its own set (see wiki analyse/content-hierarchie).
"""

import copy
import json
import shutil
import tempfile
from pathlib import Path

from screamingfrog import BINARY, CONFIG_PATH, column, read_csv, run_spider

SNIPPET_NAME = "kaiguru_positions"
FILE_CUSTOM_JS = "custom_javascript_all.csv"
RUN_TIMEOUT_SECONDS = 3600

# Fixed viewports, because y positions differ a lot between desktop and mobile (the layout reflows).
VIEWPORTS: dict[str, dict] = {
    "desktop": {"width": 1366, "height": 768, "isMobile": False, "touchEnabled": False},
    "mobile": {"width": 411, "height": 731, "isMobile": True, "touchEnabled": True},
}

# Elements per page type, in the order of the page. A missing element is stored as "not found"
# (y_position NULL), so the page can show "expected but not on the page".
EXPECTED_ELEMENTS: dict[str, tuple[str, ...]] = {
    "Produkt": ("h1", "first_paragraph", "price", "buy_button", "faq"),
    "Kategorie": ("h1", "first_paragraph", "listing", "faq"),
    "Glossar": ("h1", "first_paragraph", "faq"),
    "Blog-Beitrag": ("h1", "first_paragraph", "faq"),
}

# Elements that can sit above the real content but are not it: slogan in the header, product cards
# in listings, the table of contents (accordion), cookie banner and cart hints. Cards are excluded
# except "card-tabs": on product pages the whole description tab area is such a card.
PARAGRAPH_EXCLUDE = (
    "header, footer, nav, .card:not(.card-tabs), .product-info, .accordion, " "[class*='cookie'], .wsc-cart-hint"
)
PARAGRAPH_MIN_LENGTH = 60

ELEMENT_SPECS: dict[str, dict] = {
    "h1": {"selectors": ["h1"]},
    "first_paragraph": {"paragraph": {"min_length": PARAGRAPH_MIN_LENGTH, "exclude": PARAGRAPH_EXCLUDE}},
    "price": {"selectors": [".product-detail-price"]},
    "buy_button": {"selectors": ["button.btn-buy", ".buy-widget button[type='submit']"]},
    # FAQ block of the product page, FAQPage microdata, or else a heading like "FAQ's zu ..."
    "faq": {
        "selectors": [".wsc-product-faqs", "[itemtype*='FAQPage']"],
        "heading_pattern": "\\bfaq|h\u00e4ufig\\w* fragen|fragen und antworten",
    },
    "listing": {"selectors": [".cms-element-product-listing", ".cms-block-product-listing"]},
}

# The snippet is the body of a function; the spider shows what is passed to seoSpider.data() in the
# column "<name> 1" of the export. The property is "javascript" (lowercase) in the config.
_SNIPPET_TEMPLATE = """
const spec = __SPEC__;
const offset = window.pageYOffset || 0;
function visible(el) {
  const r = el.getBoundingClientRect();
  if (r.width <= 0 || r.height <= 0) { return false; }
  const s = window.getComputedStyle(el);
  return s.visibility !== 'hidden' && s.display !== 'none';
}
function top(el) { return Math.round(el.getBoundingClientRect().top + offset); }
function firstVisible(nodes) {
  for (const n of nodes) { if (visible(n)) { return n; } }
  return null;
}
const root = document.querySelector('main') || document.body;
const found = {};
for (const key of Object.keys(spec)) {
  const s = spec[key];
  let el = null;
  for (const sel of (s.selectors || [])) {
    el = firstVisible(document.querySelectorAll(sel));
    if (el) { break; }
  }
  if (!el && s.heading_pattern) {
    const re = new RegExp(s.heading_pattern, 'i');
    const headings = Array.from(root.querySelectorAll('h2, h3, h4'));
    el = firstVisible(headings.filter(function (h) { return re.test(h.textContent); }));
  }
  if (!el && s.paragraph) {
    el = firstVisible(Array.from(root.querySelectorAll('p')).filter(function (p) {
      return p.textContent.trim().length >= s.paragraph.min_length && !p.closest(s.paragraph.exclude);
    }));
  }
  found[key] = el ? top(el) : null;
}
return seoSpider.data(JSON.stringify({
  vw: window.innerWidth,
  vh: window.innerHeight,
  height: Math.max(document.documentElement.scrollHeight, document.body.scrollHeight),
  el: found
}));
"""


def build_snippet() -> str:
    """JavaScript function body with the element specs embedded as JSON."""
    return _SNIPPET_TEMPLATE.replace("__SPEC__", json.dumps(ELEMENT_SPECS, sort_keys=True)).strip()


def build_config(base: dict, viewport: str, url_count: int) -> dict:
    """Copy of the weekly crawl config, changed for a rendered measurement of a URL list.

    The weekly crawl runs without CSS, JavaScript and images and in standard mode, which would render
    the page unstyled (H1 at y 2970 instead of 443). Here the page is rendered like in a browser,
    in a window of fixed size (resizeToContent off, otherwise the window grows with the page).
    """
    if viewport not in VIEWPORTS:
        raise ValueError(f"Unbekannter Viewport: {viewport!r}")
    spec = VIEWPORTS[viewport]
    config = copy.deepcopy(base)
    crawl = config.setdefault("crawlConfig", {})
    crawl.update(
        {
            "crawlerMode": "RENDER",
            "crawlCSS": True,
            "crawlJavaScript": True,
            "crawlImages": True,
            "crawlExternalLinks": False,
            "storeExternalLinks": False,
            "crawlSitemaps": False,
            "autoDiscoverSitemaps": False,
            # Only the listed URLs: depth 0 keeps the spider from following links in list mode
            "limitSearchDepth": True,
            "searchDepthLimit": 0,
            "limitCrawlTotal": True,
            "crawlTotalLimit": url_count + 10,
        }
    )
    window = crawl.setdefault("renderWindowConfig", {})
    window.update(
        {
            "width": spec["width"],
            "height": spec["height"],
            "deviceScaleFactor": 1.0,
            "isMobile": spec["isMobile"],
            "touchEnabled": spec["touchEnabled"],
            "resizeToContent": False,
        }
    )
    config["customJavaScriptConfig"] = {
        "jsSnippets": [
            {
                "name": SNIPPET_NAME,
                "type": "EXTRACTION",
                "javascript": build_snippet(),
                "contentTypes": "text/html",
            }
        ]
    }
    return config


def build_list_command(list_file: Path, outdir: Path, config_file: Path) -> list[str]:
    return [
        BINARY,
        "--crawl-list",
        str(list_file),
        "--headless",
        "--export-format",
        "csv",
        "--output-folder",
        str(outdir),
        "--export-tabs",
        "Custom JavaScript:All",
        "--config",
        str(config_file),
    ]


def normalize(url: str) -> str:
    """Same form as site_pages.url (no fragment, no trailing slash), so results match the sample."""
    return url.split("#")[0].rstrip("/")


def parse_positions(csv_path: Path) -> dict[str, dict]:
    """Reads the custom JavaScript export. Maps the normalized URL to the measurement.

    A URL is left out when the status is not 200, the snippet returned nothing ("No data returned")
    or the value is not the expected JSON. The result of such a URL is "not measured", never zero.
    """
    if not csv_path.exists():
        return {}
    measured: dict[str, dict] = {}
    for row in read_csv(csv_path):
        address = column(row, ("Address",))
        if not address or column(row, ("Status Code",)) != "200":
            continue
        raw = column(row, (f"{SNIPPET_NAME} 1", SNIPPET_NAME))
        try:
            data = json.loads(raw)
            elements = data["el"]
            if not isinstance(elements, dict):
                raise TypeError("el")
            measured[normalize(address)] = {
                "page_height": _int(data.get("height")),
                "viewport_height": _int(data.get("vh")),
                "elements": {key: _int(value) for key, value in elements.items()},
            }
        except (ValueError, KeyError, TypeError):
            continue
    return measured


def _int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def measure(urls: list[str], viewport: str, base_config: Path | None = None) -> dict[str, dict] | None:
    """Renders the URLs in the given viewport and returns the positions per normalized URL.

    None if the spider failed or wrote no export (not "empty result"), so the caller never stores
    an outage as "no element found". Needs a valid licence in the environment (see screamingfrog.py).
    """
    if not urls:
        return {}
    base_path = base_config or CONFIG_PATH
    base = json.loads(base_path.read_text()) if base_path.exists() else {}
    workdir = Path(tempfile.mkdtemp(prefix="sf-positions-"))
    try:
        list_file = workdir / "urls.txt"
        list_file.write_text("\n".join(urls) + "\n", encoding="utf-8")
        config_file = workdir / "config.seospiderconfig.json"
        config_file.write_text(json.dumps(build_config(base, viewport, len(urls))), encoding="utf-8")
        outdir = workdir / "out"
        outdir.mkdir()
        command = build_list_command(list_file, outdir, config_file)
        if not run_spider(command, f"Messung {viewport}", RUN_TIMEOUT_SECONDS):
            return None
        export = outdir / FILE_CUSTOM_JS
        if not export.exists():
            print(f"  !! Screaming Frog: kein Export {FILE_CUSTOM_JS} fuer die Messung {viewport}")
            return None
        return parse_positions(export)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
