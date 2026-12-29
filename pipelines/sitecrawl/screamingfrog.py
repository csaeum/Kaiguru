"""
Screaming Frog SEO Spider (CLI, headless) als Crawler fuer den woechentlichen Sitecrawl
(Issue #455, ersetzt LibreCrawl aus Issue #95).

Nur Standardbibliothek, damit die Tests ohne dlt/httpx laufen. Ablauf je Domain:
  1. Lizenz aus der Umgebung in ~/.ScreamingFrogSEOSpider/licence.txt schreiben
  2. `screamingfrogseospider --crawl <url> --headless ...` in einen frischen Tempordner
     (ein nicht leerer --output-folder fuehrt sonst zu einem Crawl ohne Export, deshalb
     kein --timestamped-output: die CSV-Dateien landen direkt im leeren Tempordner)
  3. CSV-Exporte lesen: Canonicals, externe Links samt Status

Fehlerschutz wie bei LibreCrawl: schlaegt irgendetwas fehl (Lizenz fehlt oder ist abgelaufen,
Timeout, kein Export), liefert fetch_crawl() ein CrawlData ohne Canonicals (`canonicals is None`)
und mit Status und Grund des Fehlschlags. Der Aufrufer behaelt dann die zuletzt bekannten Werte,
es werden nie leere Ergebnisse geschrieben.

Lizenzwerte tauchen nie in Logs auf (siehe _scrub()).
"""

import csv
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlparse

from sd_issues import read_issues

BINARY = "screamingfrogseospider"
CONFIG_PATH = Path(__file__).with_name("sitecrawl.seospiderconfig.json")
# Eine Domain mit rund 2.700 Seiten braucht bei maxThreads = 2 (Config) etwa eine Stunde: gemessen am
# 2026-12-20 auf DEV 59:47 min fuer international, .at lief bei 3600 s in den Abbruch. 7200 s sind der
# doppelte Spielraum. Kein Timeout waere gefaehrlich: ein haengender Spider hielte die Sperrdatei fuer
# immer und blockierte den naechsten Wochen- und Monatslauf.
CRAWL_TIMEOUT_SECONDS = 7200

# Export-Namen: Tab "Internal:All" erzeugt internal_all.csv, Bulk-Export "Links:All Outlinks"
# erzeugt all_outlinks.csv. Die Tab-Namen sind per `--help export-tabs` / `--help bulk-export`
# im Image bestaetigt; Dateinamen und Spalten sind mit echten Crawls (v25.2) verifiziert.
EXPORT_TABS = "Internal:All,External:All,Structured Data:All"
# Die beiden Validierungsberichte enthalten je nur die URLs mit mindestens einem Fehler bzw. einer Warnung
# (dann aber alle Meldungen der URL), deshalb werden beide gebraucht. Auswertung: sd_issues.py.
BULK_EXPORTS = "Links:All Outlinks,Structured Data:Validation Errors,Structured Data:Validation Warnings"
FILE_INTERNAL = "internal_all.csv"
FILE_EXTERNAL = "external_all.csv"
FILE_OUTLINKS = "all_outlinks.csv"
# Structured-Data-Tab (Issue #170). Der Spider schreibt zusaetzlich je Segment eine Datei (..._produkt.csv u. a.),
# die wir nicht brauchen. Seiten ohne strukturierte Daten haben keine Zeile.
FILE_STRUCTURED = "structured_data_all.csv"

# Spaltennamen der CSV-Dateien, jeweils mit Ausweichnamen (Spider-Versionen benennen leicht um).
COL_ADDRESS = ("Address",)
COL_CANONICAL = ("Canonical Link Element 1", "Canonical Link Element")
COL_STATUS = ("Status Code",)
COL_TYPE = ("Type",)
COL_SOURCE = ("Source",)
COL_DESTINATION = ("Destination",)
COL_ANCHOR = ("Anchor",)
COL_INDEXABILITY = ("Indexability",)
COL_CRAWL_DEPTH = ("Crawl Depth",)
COL_UNIQUE_INLINKS = ("Unique Inlinks",)
COL_H1 = ("H1-1",)
# Seitentyp: Segment des Spiders (Config: Segmente nach Body-Klassen, siehe sitecrawl.seospiderconfig.json)
COL_SEGMENTS = ("Segments", "Segmente")
COL_SD_ERRORS = ("Errors",)
COL_SD_WARNINGS = ("Warnings",)
COL_SD_RICH_ERRORS = ("Rich Result Errors",)
COL_SD_RICH_WARNINGS = ("Rich Result Warnings",)
COL_SD_FEATURES = ("Feature-1", "Feature-2", "Feature-3", "Feature-4")


class LicenceError(Exception):
    """Lizenzwerte fehlen in der Umgebung."""


def _identity(url: str) -> str:
    return url


def _scrub(text: str, secrets: list[str]) -> str:
    """Entfernt Lizenzwerte aus Ausgaben, bevor sie in ein Log geraten."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return text


def _licence_values() -> tuple[str, str]:
    user = os.environ.get("SCREAMINGFROG_LICENCE_USER", "").strip()
    key = os.environ.get("SCREAMINGFROG_LICENCE_KEY", "").strip()
    if not user or not key:
        raise LicenceError("SCREAMINGFROG_LICENCE_USER/SCREAMINGFROG_LICENCE_KEY fehlen")
    return user, key


def ensure_licence(home: Path | None = None) -> Path:
    """Schreibt licence.txt (Zeile 1 Benutzername, Zeile 2 Schluessel) mit Rechten 0600.

    Die EULA-Annahme steht in `ensure_eula()` und passiert nur nach ausdruecklicher Entscheidung
    des Lizenznehmers.
    """
    user, key = _licence_values()
    directory = (home or Path.home()) / ".ScreamingFrogSEOSpider"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "licence.txt"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(f"{user}\n{key}\n")
    return path


def ensure_eula(home: Path | None = None) -> None:
    """Traegt die EULA-Annahme in spider.config ein, nur bei ausdruecklicher Freigabe.

    SCREAMINGFROG_EULA_ACCEPTED_VERSION muss die EULA-Version nennen, die der installierte Spider
    verlangt (Fehlermeldung "User has not accepted EULA. EULA version: 16"). Eine Versionsnummer
    statt "1", damit eine neue EULA nach einem Spider-Update nie automatisch mitakzeptiert wird:
    der Lizenznehmer liest sie und traegt die neue Nummer selbst ein.
    """
    version = os.environ.get("SCREAMINGFROG_EULA_ACCEPTED_VERSION", "").strip()
    if not version.isdigit():
        return
    directory = (home or Path.home()) / ".ScreamingFrogSEOSpider"
    directory.mkdir(parents=True, exist_ok=True)
    config = directory / "spider.config"
    lines = config.read_text().splitlines() if config.exists() else []
    lines = [line for line in lines if not line.startswith("eula.accepted=")]
    lines.append(f"eula.accepted={version}")
    config.write_text("\n".join(lines) + "\n")


def build_command(base_url: str, outdir: Path, config: Path | None = None) -> list[str]:
    command = [
        BINARY,
        "--crawl",
        base_url,
        "--headless",
        "--export-format",
        "csv",
        "--output-folder",
        str(outdir),
        "--export-tabs",
        EXPORT_TABS,
        "--bulk-export",
        BULK_EXPORTS,
    ]
    config = config or CONFIG_PATH
    if config.exists():
        command += ["--config", str(config)]
    return command


# Der Spider bricht mit Exit 0 ab, wenn sein Standard-Heap (2 GB) nicht zum verfuegbaren Speicher
# passt: er speichert sich einen kleineren Wert und verlangt einen neuen Start (ohne Crawl).
MEMORY_RETRY_HINT = "run again with updated memory"


# Gruende eines Spider-Laufs (Spalte site_crawl_runs.last_status). "no_export" und "licence" entstehen
# erst in fetch_crawl().
STATUS_OK = "ok"
STATUS_TIMEOUT = "timeout"
STATUS_ERROR = "error"
STATUS_NO_EXPORT = "no_export"
STATUS_LICENCE = "licence"
# Entsteht in sitecrawl.py: Spider lief, aber die Sitemap des Shops ist nicht ladbar (z. B. Wartungsmodus).
STATUS_NO_SITEMAP = "no_sitemap"


def run_crawl(base_url: str, outdir: Path, timeout: int = CRAWL_TIMEOUT_SECONDS) -> bool:
    """Startet den Crawl. True nur bei Exit-Code 0, Ausgaben werden ohne Lizenzwerte geloggt."""
    return _execute(build_command(base_url, outdir), base_url, timeout)[0]


def run_spider(command: list[str], label: str, timeout: int = CRAWL_TIMEOUT_SECONDS) -> bool:
    """Fuehrt einen fertigen Spider-Befehl aus (Crawl oder Listenlauf, Issue #171).

    True nur bei Exit-Code 0. `label` steht in den Fehlermeldungen. Ausgaben werden ohne
    Lizenzwerte geloggt, nach dem Speicherhinweis des Spiders folgt ein zweiter Start.
    """
    return _execute(command, label, timeout)[0]


def _execute(command: list[str], label: str, timeout: int) -> tuple[bool, str, str]:
    """Wie run_spider(), liefert aber `(ok, status, meldung)` mit dem Grund eines Fehlschlags."""
    secrets = list(_licence_values())
    for attempt in (1, 2):
        try:
            result = subprocess.run(  # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit
                command,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            message = f"Timeout nach {timeout}s"
            print(f"  !! Screaming Frog: {message} fuer {label}")
            return False, STATUS_TIMEOUT, message
        except OSError as exc:
            message = f"nicht startbar: {_scrub(str(exc), secrets)}"
            print(f"  !! Screaming Frog {message}")
            return False, STATUS_ERROR, message
        output = (result.stdout or "") + (result.stderr or "")
        if result.returncode == 0 and attempt == 1 and MEMORY_RETRY_HINT in output:
            print("  Screaming Frog hat den Speicher angepasst, neuer Start")
            continue
        if result.returncode != 0:
            tail = _scrub((result.stderr or result.stdout or "")[-500:], secrets)
            print(f"  !! Screaming Frog: Exit-Code {result.returncode} fuer {label}: {tail}")
            return False, STATUS_ERROR, f"Exit-Code {result.returncode}"
        return True, STATUS_OK, ""
    return False, STATUS_ERROR, "Speicheranpassung ohne Ergebnis"


def column(row: dict[str, str], names: tuple[str, ...]) -> str:
    for name in names:
        value = row.get(name)
        if value is not None:
            return value.strip()
    return ""


def read_csv(path: Path) -> list[dict[str, str]]:
    # utf-8-sig: der Spider schreibt je nach Version eine BOM
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def _status(value: str) -> int | None:
    """Leer oder 0 heisst: keine Antwort (DNS, Timeout), das zaehlt als nicht erreichbar."""
    try:
        code = int(value)
    except ValueError:
        return None
    return code or None


# 403 heisst meist Bot-Schutz der Fremdseite (live: PayPal, PETA), die Seite existiert. Das ist
# "nicht pruefbar", nicht "kaputt": sonst entstehen Fehlalarme, die niemand beheben kann.
UNVERIFIABLE_STATUSES = frozenset({403})


def is_broken_status(status: int | None) -> bool:
    """True bei keiner Antwort (None) oder Statuscode ab 400, ausser bei nicht pruefbaren Codes."""
    if status is None:
        return True
    return status >= 400 and status not in UNVERIFIABLE_STATUSES


def _host(url: str) -> str:
    """Host ohne "www.", damit Shop-Domain mit und ohne www als dieselbe Seite gelten."""
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def _int_or_none(value: str) -> int | None:
    try:
        return int(value)
    except ValueError:
        return None


def parse_exports(outdir: Path, base_url: str, normalize=_identity):
    """Liest die CSV-Dateien. Gibt (canonicals, external_links, statuses, page_facts) zurueck.

    page_facts bildet jede interne URL auf status_code, indexable, crawl_depth, unique_inlinks,
    h1, page_type und die Structured-Data-Felder (sd_*) ab. crawl_depth ist None bei Seiten ohne
    internen Link (nur in der Sitemap).

    canonicals ist None, wenn die Hauptdatei fehlt (kein Ergebnis, nicht "keine Canonicals").
    external_links hat dasselbe Format wie frueher aus LibreCrawl (source_url, target_url,
    anchor_text). statuses bildet jede externe Ziel-URL auf ihren Statuscode ab (None = keine
    Antwort); Ziele ohne Eintrag gelten als nicht geprueft und nie als kaputt.
    """
    internal_path = outdir / FILE_INTERNAL
    if not internal_path.exists():
        return None, [], {}, {}

    canonicals = {}
    page_facts = {}
    # Der Shop liefert oft ohne "www" aus, obwohl der Crawl mit "www" startet (Weiterleitung):
    # alle Hosts aus dem Internal-Export gelten als intern, nicht nur der Host der Start-URL.
    internal_hosts = {_host(base_url)}
    for row in read_csv(internal_path):
        address = column(row, COL_ADDRESS)
        canonical = column(row, COL_CANONICAL)
        if address:
            internal_hosts.add(_host(address))
        if address and canonical:
            canonicals[normalize(address)] = canonical
        if address:
            page_facts[normalize(address)] = {
                "status_code": _status(column(row, COL_STATUS)),
                "indexable": column(row, COL_INDEXABILITY).lower() == "indexable",
                "crawl_depth": _int_or_none(column(row, COL_CRAWL_DEPTH)),
                "unique_inlinks": _int_or_none(column(row, COL_UNIQUE_INLINKS)),
                "h1": column(row, COL_H1) or None,
                "page_type": column(row, COL_SEGMENTS) or None,
            }

    external_links = []
    outlinks_path = outdir / FILE_OUTLINKS
    if outlinks_path.exists():
        for row in read_csv(outlinks_path):
            if column(row, COL_TYPE).lower() != "hyperlink":
                continue
            source = column(row, COL_SOURCE)
            target = column(row, COL_DESTINATION)
            if not source or not target or _host(target) in internal_hosts or not urlparse(target).netloc:
                continue
            external_links.append(
                {
                    "source_url": normalize(source),
                    "target_url": normalize(target),
                    "anchor_text": column(row, COL_ANCHOR) or None,
                }
            )

    statuses = {}
    external_path = outdir / FILE_EXTERNAL
    if external_path.exists():
        for row in read_csv(external_path):
            address = column(row, COL_ADDRESS)
            if address:
                statuses[normalize(address)] = _status(column(row, COL_STATUS))

    structured_path = outdir / FILE_STRUCTURED
    if structured_path.exists():
        for row in read_csv(structured_path):
            address = normalize(column(row, COL_ADDRESS))
            if address not in page_facts:
                continue
            types = sorted({v.strip() for key, v in row.items() if key.startswith("Type-") and v and v.strip()})
            features = [f for f in (column(row, (name,)) for name in COL_SD_FEATURES) if f]
            page_facts[address].update(
                {
                    "sd_types": ", ".join(types) or None,
                    "sd_errors": _int_or_none(column(row, COL_SD_ERRORS)),
                    "sd_warnings": _int_or_none(column(row, COL_SD_WARNINGS)),
                    "sd_rich_errors": _int_or_none(column(row, COL_SD_RICH_ERRORS)),
                    "sd_rich_warnings": _int_or_none(column(row, COL_SD_RICH_WARNINGS)),
                    "sd_features": ", ".join(features) or None,
                }
            )
    return canonicals, external_links, statuses, page_facts


class CrawlData(NamedTuple):
    """Ergebnis eines Crawls je Domain. `canonicals is None` heisst: kein Ergebnis (siehe `status`)."""

    canonicals: dict | None
    external_links: list
    statuses: dict
    page_facts: dict
    issues: list
    status: str
    message: str
    seconds: int


def _failed(status: str, message: str, seconds: int = 0) -> CrawlData:
    return CrawlData(None, [], {}, {}, [], status, message, seconds)


def fetch_crawl(base_url: str, normalize=_identity) -> CrawlData:
    """Ein Crawl pro Sales-Channel-Domain. Bei jedem Fehler ein CrawlData ohne Canonicals."""
    try:
        ensure_licence()
        ensure_eula()
    except LicenceError as exc:
        print(f"  !! Screaming Frog: {exc}")
        return _failed(STATUS_LICENCE, str(exc))

    outdir = Path(tempfile.mkdtemp(prefix="sf-crawl-"))
    started = time.monotonic()
    try:
        ok, status, message = _execute(build_command(base_url, outdir), base_url, CRAWL_TIMEOUT_SECONDS)
        seconds = int(time.monotonic() - started)
        if not ok:
            return _failed(status, message, seconds)
        canonicals, external_links, statuses, page_facts = parse_exports(outdir, base_url, normalize)
        if canonicals is None:
            print(f"  !! Screaming Frog: kein Export {FILE_INTERNAL} fuer {base_url} gefunden")
            return _failed(STATUS_NO_EXPORT, f"kein Export {FILE_INTERNAL}", seconds)
        issues = read_issues(outdir, normalize)
        return CrawlData(canonicals, external_links, statuses, page_facts, issues, STATUS_OK, "", seconds)
    except Exception as exc:  # best effort: ein Fehler hier darf den Sitecrawl nie abbrechen
        print(f"  !! Screaming Frog-Auswertung fuer {base_url} fehlgeschlagen: {type(exc).__name__}")
        return _failed(
            STATUS_ERROR, f"Auswertung fehlgeschlagen: {type(exc).__name__}", int(time.monotonic() - started)
        )
    finally:
        shutil.rmtree(outdir, ignore_errors=True)
