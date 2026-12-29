# This file is part of Kaiguru.
#
# (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
#
# Proprietary, all rights reserved (see LICENSE).
"""Tests fuer sd_issues.py. Ohne pytest ausfuehrbar: `python3 test_sd_issues.py`."""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import sd_issues  # noqa: E402

BASE = "https://www.example.de"
MERCHANT = "Google Product Merchant Listings"
IMAGE = "'http://schema.org/image' is required to be 'http://schema.org/ImageObject' or 'http://schema.org/URL'"
GTIN = "'http://schema.org/gtin' property is recommended for 'Product'"


def _normalize(url: str) -> str:
    return url.split("#")[0].rstrip("/")


def _english_header(slots: int = 3) -> str:
    cols = ["URL", "Subject", "Predicate", "Object", "Errors", "Warnings"]
    for n in range(1, slots + 1):
        cols += [f"Validation Type {n}", f"Severity {n}", f"Issue {n}"]
    return ",".join(f'"{c}"' for c in cols) + "\n"


def _row(url, subject, obj, *triples, slots=3):
    cells = [url, subject, "JSON-LD", obj, "0", "0"]
    for n in range(slots):
        cells += list(triples[n]) if n < len(triples) else ["", "", ""]
    return ",".join('"' + c.replace('"', '""') + '"' for c in cells) + "\n"


def _write(outdir: Path, name: str, text: str) -> None:
    (outdir / name).write_text(text, encoding="utf-8-sig")


def test_verdichtet_je_url_schweregrad_und_meldung_mit_anzahl():
    with tempfile.TemporaryDirectory() as tmp:
        outdir = Path(tmp)
        _write(
            outdir,
            "validation_errors_detailed_report.csv",
            _english_header()
            + _row(f"{BASE}/p/a/", "subject0", "subject1")  # node without findings
            + _row(f"{BASE}/p/a/", "subject1", "subject2", (MERCHANT, "Error", IMAGE), (MERCHANT, "Warning", GTIN))
            + _row(f"{BASE}/p/a/", "subject1", "subject3", (MERCHANT, "Warning", GTIN)),
        )
        issues = sd_issues.read_issues(outdir, _normalize)
    assert issues == [
        {
            "url": f"{BASE}/p/a",
            "severity": "Fehler",
            "validation_type": MERCHANT,
            "problem": IMAGE,
            "occurrences": 1,
        },
        {
            "url": f"{BASE}/p/a",
            "severity": "Warnung",
            "validation_type": MERCHANT,
            "problem": GTIN,
            "occurrences": 2,
        },
    ]


def test_url_in_beiden_berichten_wird_nicht_doppelt_gezaehlt():
    # The spider lists all findings of a URL in the error report AND in the warning report.
    row = _row(f"{BASE}/p/a", "subject1", "subject2", (MERCHANT, "Error", IMAGE), (MERCHANT, "Warning", GTIN))
    with tempfile.TemporaryDirectory() as tmp:
        outdir = Path(tmp)
        _write(outdir, "validation_errors_detailed_report.csv", _english_header() + row)
        _write(outdir, "validation_warnings_detailed_report.csv", _english_header() + row)
        issues = sd_issues.read_issues(outdir, _normalize)
    assert [(i["severity"], i["occurrences"]) for i in issues] == [("Fehler", 1), ("Warnung", 1)]


def test_url_nur_im_warnungsbericht_wird_gelesen():
    with tempfile.TemporaryDirectory() as tmp:
        outdir = Path(tmp)
        _write(outdir, "validation_errors_detailed_report.csv", _english_header())
        _write(
            outdir,
            "validation_warnings_detailed_report.csv",
            _english_header() + _row(f"{BASE}/p/b", "subject1", "subject2", (MERCHANT, "Warning", GTIN)),
        )
        issues = sd_issues.read_issues(outdir, _normalize)
    assert [i["url"] for i in issues] == [f"{BASE}/p/b"]


def test_deutsche_spaltennamen_und_schweregrade():
    header = (
        '"URL","Subjekt","Prädikat","Objekt","Fehler","Warnungen",'
        '"Validierungstyp 1","Schweregrad 1","Problem 1","Validierungstyp 2","Schweregrad 2","Problem 2"\n'
    )
    line = f'"{BASE}/p/a","subject1","JSON-LD","subject2","1","1","{MERCHANT}","Fehler","{IMAGE}","","",""\n'
    with tempfile.TemporaryDirectory() as tmp:
        outdir = Path(tmp)
        _write(outdir, "validierungsfehler_detaillierter_bericht.csv", header + line)
        issues = sd_issues.read_issues(outdir, _normalize)
    assert len(issues) == 1 and issues[0]["severity"] == "Fehler" and issues[0]["problem"] == IMAGE


def test_fehler_stehen_vor_warnungen_dann_nach_url():
    with tempfile.TemporaryDirectory() as tmp:
        outdir = Path(tmp)
        _write(
            outdir,
            "validation_warnings_detailed_report.csv",
            _english_header()
            + _row(f"{BASE}/p/a", "s1", "s2", (MERCHANT, "Warning", GTIN))
            + _row(f"{BASE}/p/z", "s1", "s2", (MERCHANT, "Error", IMAGE))
            + _row(f"{BASE}/p/b", "s1", "s2", (MERCHANT, "Warning", GTIN)),
        )
        issues = sd_issues.read_issues(outdir, _normalize)
    assert [(i["severity"], i["url"][-1]) for i in issues] == [("Fehler", "z"), ("Warnung", "a"), ("Warnung", "b")]


def test_ohne_berichte_oder_ohne_url_keine_meldungen():
    with tempfile.TemporaryDirectory() as tmp:
        outdir = Path(tmp)
        assert sd_issues.read_issues(outdir, _normalize) == []
        # other CSV files of the export are not reports
        _write(outdir, "structured_data_all.csv", "Address,Errors\nx,1\n")
        _write(
            outdir,
            "validation_errors_detailed_report.csv",
            _english_header() + _row("", "s", "o", (MERCHANT, "Error", IMAGE)),
        )
        assert sd_issues.read_issues(outdir, _normalize) == []


def test_unbekannter_schweregrad_bleibt_erhalten_und_steht_zuletzt():
    with tempfile.TemporaryDirectory() as tmp:
        outdir = Path(tmp)
        _write(
            outdir,
            "validation_errors_detailed_report.csv",
            _english_header() + _row(f"{BASE}/p/a", "s1", "s2", (MERCHANT, "Info", GTIN), (MERCHANT, "Warning", IMAGE)),
        )
        issues = sd_issues.read_issues(outdir, _normalize)
    assert [i["severity"] for i in issues] == ["Warnung", "Info"]


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"ok  {test.__name__}")
    print(f"{len(tests)} Tests bestanden")
