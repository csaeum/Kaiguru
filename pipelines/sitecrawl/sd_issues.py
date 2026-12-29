# This file is part of Kaiguru.
#
# (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
#
# Proprietary, all rights reserved (see LICENSE).
"""Messages of the structured-data validation from the Screaming Frog bulk exports.

The spider writes two detailed reports per crawl (checked on 2026-12-21 with v25.2):

  validation_errors_detailed_report.csv    (German UI: validierungsfehler_detaillierter_bericht.csv)
  validation_warnings_detailed_report.csv  (German UI: validierungswarnungen_detaillierter_bericht.csv)

Each file holds only the URLs that have at least one error or at least one warning, but then ALL
findings of that URL (errors and warnings alike), so a URL with both kinds appears in both files.
That is why both files are read and the rows are deduplicated.

The format is wide: one row per subject node of the JSON-LD graph (a variant product easily has 400
of them) with up to ten triples "Validation Type N / Severity N / Issue N". For about 2,700 pages
that is more than a million rows and a few hundred MB, mostly empty. This module reads the files row
by row (never as a list) and condenses them to one entry per URL, severity, validation type and
message with a count of how often it occurred.

Column and severity names exist in English (container, locale of the process) and in German
(desktop). Only the standard library, so the tests run without dlt or httpx.
"""

import csv
from collections import Counter
from pathlib import Path

# A file name counts as a validation report if it contains one of these parts.
REPORT_NAME_PARTS = ("validation_errors", "validation_warnings", "validierungsfehler", "validierungswarnungen")

COL_URL = ("URL", "Address", "Adresse")
COL_SUBJECT = ("Subject", "Subjekt")
COL_PREDICATE = ("Predicate", "Prädikat")
COL_OBJECT = ("Object", "Objekt")
# The numbered columns come as "<name> <n>", n = 1..10.
COL_TYPE = ("Validation Type", "Validierungstyp")
COL_SEVERITY = ("Severity", "Schweregrad")
COL_ISSUE = ("Issue", "Problem")

SEVERITY_ERROR = "Fehler"
SEVERITY_WARNING = "Warnung"
_SEVERITY_NAMES = {
    "error": SEVERITY_ERROR,
    "fehler": SEVERITY_ERROR,
    "warning": SEVERITY_WARNING,
    "warnung": SEVERITY_WARNING,
}


def normalize_severity(value: str) -> str:
    """German canonical name ("Fehler", "Warnung"); an unknown value stays as the spider wrote it."""
    value = value.strip()
    return _SEVERITY_NAMES.get(value.lower(), value)


def report_files(outdir: Path) -> list[Path]:
    """The validation reports in an export folder, sorted by name for a stable order."""
    return sorted(path for path in outdir.glob("*.csv") if any(part in path.name.lower() for part in REPORT_NAME_PARTS))


def _first(row: dict[str, str], names: tuple[str, ...]) -> str:
    for name in names:
        value = row.get(name)
        if value is not None:
            return value.strip()
    return ""


def _slots(fieldnames: list[str]) -> list[tuple[str, str, str]]:
    """The numbered (type, severity, issue) column triples of a header, in order."""
    slots = []
    for number in range(1, 100):
        issue = next((f"{name} {number}" for name in COL_ISSUE if f"{name} {number}" in fieldnames), None)
        if issue is None:
            break
        type_col = next((f"{name} {number}" for name in COL_TYPE if f"{name} {number}" in fieldnames), "")
        severity_col = next((f"{name} {number}" for name in COL_SEVERITY if f"{name} {number}" in fieldnames), "")
        slots.append((type_col, severity_col, issue))
    return slots


def read_issues(outdir: Path, normalize=lambda url: url) -> list[dict]:
    """Condensed findings of all reports in `outdir`.

    One dict per (url, severity, validation_type, problem) with `occurrences`: the number of distinct
    graph nodes (subject, predicate, object) the finding occurred on. Errors come first, then
    by URL and message. A missing or empty report gives an empty list, no exception.
    """
    seen: set[tuple[str, ...]] = set()
    counts: Counter[tuple[str, str, str, str]] = Counter()
    for path in report_files(outdir):
        # utf-8-sig: the spider writes a BOM
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            slots = _slots(list(reader.fieldnames or []))
            for row in reader:
                url = normalize(_first(row, COL_URL))
                if not url:
                    continue
                node = (url, _first(row, COL_SUBJECT), _first(row, COL_PREDICATE), _first(row, COL_OBJECT))
                for type_col, severity_col, issue_col in slots:
                    problem = (row.get(issue_col) or "").strip()
                    if not problem:
                        continue
                    severity = normalize_severity(row.get(severity_col) or "")
                    validation_type = (row.get(type_col) or "").strip()
                    key = (*node, severity, validation_type, problem)
                    if key in seen:
                        continue
                    seen.add(key)
                    counts[(url, severity, validation_type, problem)] += 1

    # Errors before warnings, then URL and message; anything else (unknown severity) at the end.
    order = {SEVERITY_ERROR: 0, SEVERITY_WARNING: 1}
    return [
        {
            "url": url,
            "severity": severity,
            "validation_type": validation_type or None,
            "problem": problem,
            "occurrences": occurrences,
        }
        for (url, severity, validation_type, problem), occurrences in sorted(
            counts.items(), key=lambda item: (order.get(item[0][1], 2), item[0][0], item[0][3])
        )
    ]
