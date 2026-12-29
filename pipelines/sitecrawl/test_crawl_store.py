# This file is part of Kaiguru.
#
# (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
#
# Proprietary, all rights reserved (see LICENSE).
"""Tests fuer crawl_store.py und den Fallback in sitecrawl._crawl_channel. Ohne pytest ausfuehrbar:
`python3 test_crawl_store.py`. Die Datenbank ist eine Attrappe, geprueft werden SQL-Texte und Parameter."""

import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import crawl_store  # noqa: E402
import screamingfrog as sf  # noqa: E402
from test_screamingfrog import _load_sitecrawl  # noqa: E402


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        if self.conn.fail_on and self.conn.fail_on in sql:
            raise RuntimeError("Datenbankfehler")
        self.conn.log.append(("execute", " ".join(sql.split()), params))

    def executemany(self, sql, rows):
        self.conn.log.append(("many", " ".join(sql.split()), list(rows)))

    def fetchall(self):
        return self.conn.rows


class FakeConn:
    def __init__(self, rows=(), fail_on=None):
        self.rows = list(rows)
        self.fail_on = fail_on
        self.log = []
        self.commits = 0
        self.rollbacks = 0

    def cursor(self):
        return FakeCursor(self)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *exc):
        if exc_type:
            self.rollbacks += 1
        else:
            self.commits += 1
        return False


def _issue(url="https://x/p/a", severity="Fehler", problem="Bild kaputt", occurrences=1):
    return {
        "url": url,
        "severity": severity,
        "validation_type": "Google Merchant",
        "problem": problem,
        "occurrences": occurrences,
    }


def _outcome(status=sf.STATUS_OK, issues=None, message=""):
    return {
        "sales_channel": "de",
        "status": status,
        "message": message,
        "seconds": 3500,
        "pages": 2662,
        "issues": [_issue()] if issues is None else issues,
    }


def test_alte_seitenfakten_werden_je_markt_und_url_gelesen():
    facts = (200, True, 2, 5, "Titel", "Produkt", "Product", 1, 0, 0, 0, None)
    conn = FakeConn(rows=[("de", "https://x/p/a", *facts), ("ch", "https://x/ch", *facts)])
    result = crawl_store.load_existing_facts(conn, "demo", ["de", "at"])
    assert set(result) == {"de", "at"} and result["at"] == {}
    assert result["de"]["https://x/p/a"]["page_type"] == "Produkt"
    assert result["de"]["https://x/p/a"]["sd_errors"] == 1
    sql = conn.log[0][1]
    assert "FROM demo.site_pages" in sql and "status_code IS NOT NULL" in sql


def test_ungueltiger_mandantenname_wird_abgelehnt():
    for name in ("x; DROP TABLE y", "Demo", "a-b", ""):
        try:
            crawl_store.load_existing_facts(FakeConn(), name, ["de"])
        except ValueError:
            continue
        raise AssertionError(f"{name!r} haette abgelehnt werden muessen")


def test_funktionierender_lauf_ersetzt_meldungen_und_schreibt_den_status_in_einer_transaktion():
    conn = FakeConn()
    crawl_store.store_channel_result(conn, "demo", _outcome())
    kinds = [(entry[0], entry[1].split(" ")[0]) for entry in conn.log]
    assert kinds == [("execute", "DELETE"), ("many", "INSERT"), ("execute", "INSERT")]
    assert conn.log[0][2] == ("de",)
    assert conn.log[1][2] == [("de", "https://x/p/a", "Fehler", "Google Merchant", "Bild kaputt", 1)]
    run = conn.log[2]
    assert (
        "site_crawl_runs" in run[1] and run[2]["status"] == "ok" and run[2]["ok"] is True and run[2]["message"] is None
    )
    assert conn.commits == 1 and conn.rollbacks == 0


def test_fehlgeschlagener_lauf_laesst_die_alten_meldungen_stehen():
    conn = FakeConn()
    crawl_store.store_channel_result(
        conn, "demo", _outcome(status=sf.STATUS_TIMEOUT, issues=[], message="Timeout nach 7200s")
    )
    assert [entry[1].split(" ")[0] for entry in conn.log] == ["INSERT"]  # only the run status
    assert "site_sd_issues" not in conn.log[0][1]
    assert conn.log[0][2]["status"] == "timeout" and conn.log[0][2]["ok"] is False
    assert conn.log[0][2]["message"] == "Timeout nach 7200s"
    # last_success_at keeps its old value when the new attempt did not work
    assert "COALESCE(EXCLUDED.last_success_at, r.last_success_at)" in conn.log[0][1]


def test_funktionierender_lauf_ohne_meldungen_leert_die_alten():
    conn = FakeConn()
    crawl_store.store_channel_result(conn, "demo", _outcome(issues=[]))
    assert [entry[0] for entry in conn.log] == ["execute", "execute"]
    assert conn.log[0][1].startswith("DELETE FROM demo.site_sd_issues")


def test_viele_meldungen_werden_in_bloecken_eingefuegt():
    conn = FakeConn()
    issues = [_issue(url=f"https://x/p/{n}") for n in range(4500)]
    crawl_store.store_channel_result(conn, "demo", _outcome(issues=issues))
    sizes = [len(entry[2]) for entry in conn.log if entry[0] == "many"]
    assert sizes == [2000, 2000, 500]


def test_datenbankfehler_rollt_die_transaktion_zurueck():
    conn = FakeConn(fail_on="site_crawl_runs")
    try:
        crawl_store.store_channel_result(conn, "demo", _outcome())
    except RuntimeError:
        pass
    else:
        raise AssertionError("Fehler muss weitergegeben werden")
    assert conn.rollbacks == 1 and conn.commits == 0


def _crawl_channel_with(sitecrawl, crawl, sitemap):
    """Runs _crawl_channel with fake spider result and fake sitemap/page fetching."""
    page = {"url": "https://x/p/a", "title": "T", "headings": [], "word_count": 1}
    client = mock.MagicMock()
    client.__enter__.return_value = client
    with (
        mock.patch.object(sitecrawl, "fetch_crawl", return_value=crawl),
        mock.patch.object(sitecrawl.httpx, "Client", create=True, return_value=client),
        mock.patch.object(sitecrawl, "_sitemap_urls", side_effect=sitemap),
        mock.patch.object(sitecrawl, "crawl_page", return_value=(page, [])),
        mock.patch.object(sitecrawl.time, "sleep"),
    ):
        return sitecrawl._crawl_channel(
            "at",
            "https://x",
            {"https://x/p/a": "https://x/p/a"},
            {"https://x/p/a": {"status_code": 200, "page_type": "Produkt", "sd_errors": 1}},
            "https://x/sitemap.xml",
        )


def test_ohne_spider_ergebnis_bleiben_seitenfakten_und_meldungen_vom_letzten_lauf():
    sitecrawl = _load_sitecrawl()
    failed = sf._failed(sf.STATUS_TIMEOUT, "Timeout nach 7200s", 7200)
    pages, _links, _broken, outcome = _crawl_channel_with(sitecrawl, failed, lambda *a: ["https://x/p/a"])
    assert pages[0]["status_code"] == 200 and pages[0]["page_type"] == "Produkt" and pages[0]["sd_errors"] == 1
    assert pages[0]["canonical_url"] == "https://x/p/a"
    assert outcome["status"] == "timeout" and outcome["issues"] == [] and outcome["pages"] == 1


def test_mit_spider_ergebnis_gelten_die_neuen_seitenfakten():
    sitecrawl = _load_sitecrawl()
    fresh = {"https://x/p/a": {"status_code": 404, "page_type": "Produkt"}}
    crawl = sf.CrawlData({"https://x/p/a": "https://x/p/a"}, [], {}, fresh, [_issue()], sf.STATUS_OK, "", 3500)
    pages, _links, _broken, outcome = _crawl_channel_with(sitecrawl, crawl, lambda *a: ["https://x/p/a"])
    assert pages[0]["status_code"] == 404
    assert outcome["status"] == "ok" and len(outcome["issues"]) == 1


def test_ohne_sitemap_wird_nichts_ersetzt_und_der_grund_steht_im_status():
    sitecrawl = _load_sitecrawl()
    crawl = sf.CrawlData({}, [], {}, {}, [_issue()], sf.STATUS_OK, "", 3500)
    pages, links, broken, outcome = _crawl_channel_with(sitecrawl, crawl, ValueError("307 Wartung"))
    assert (pages, links, broken) == ([], [], [])
    assert outcome["status"] == "no_sitemap" and "ValueError" in outcome["message"]


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"ok  {test.__name__}")
    print(f"{len(tests)} Tests bestanden")
