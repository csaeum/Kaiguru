# This file is part of Kaiguru.
#
# (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
#
# Proprietary, all rights reserved (see LICENSE).
"""Tests for content_position.py and content_hierarchy.py (issue #171).

Run without pytest: `python3 test_content_position.py`.
"""

import json
import sys
import types
from datetime import date
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import content_position as cp  # noqa: E402

for _name in ("tenant_config", "cron_status"):
    _module: Any = types.ModuleType(_name)
    if _name == "cron_status":
        _module.track = lambda *args, **kwargs: (lambda func: func)
    else:
        _module.safe_slug = lambda slug: slug
    sys.modules.setdefault(_name, _module)
import content_hierarchy as ch  # noqa: E402

DAY = date(2026, 12, 1)


def _export(outdir: Path, rows: list[tuple[str, str, str]]) -> Path:
    path = outdir / cp.FILE_CUSTOM_JS
    lines = [f"Address,Status Code,{cp.SNIPPET_NAME} 1"]
    for address, status, value in rows:
        escaped = value.replace('"', '""')
        lines.append(f'{address},{status},"{escaped}"')
    path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    return path


def _measurement(**elements: int | None) -> str:
    return json.dumps({"vw": 1366, "vh": 768, "height": 4831, "el": elements})


def test_snippet_misst_alle_elemente_und_gibt_json_zurueck():
    snippet = cp.build_snippet()
    for key in cp.ELEMENT_SPECS:
        assert f'"{key}"' in snippet
    assert "seoSpider.data(JSON.stringify(" in snippet
    assert "__SPEC__" not in snippet
    assert ".btn-buy" in snippet and ".product-detail-price" in snippet


def test_jede_erwartete_position_hat_eine_selektor_beschreibung():
    for page_type, elements in cp.EXPECTED_ELEMENTS.items():
        for element in elements:
            assert element in cp.ELEMENT_SPECS, (page_type, element)


def test_config_rendert_mit_festem_fenster_und_nur_der_liste():
    base = {"crawlConfig": {"crawlerMode": "STANDARD", "crawlCSS": False, "searchDepthLimit": 5}, "other": 1}
    config = cp.build_config(base, "mobile", 120)
    crawl = config["crawlConfig"]
    assert crawl["crawlerMode"] == "RENDER"
    assert crawl["crawlCSS"] and crawl["crawlJavaScript"] and crawl["crawlImages"]
    assert crawl["searchDepthLimit"] == 0 and crawl["limitSearchDepth"] is True
    assert crawl["crawlTotalLimit"] == 130
    window = crawl["renderWindowConfig"]
    assert (window["width"], window["height"], window["isMobile"], window["resizeToContent"]) == (411, 731, True, False)
    snippet = config["customJavaScriptConfig"]["jsSnippets"][0]
    assert snippet["name"] == cp.SNIPPET_NAME and snippet["type"] == "EXTRACTION"
    assert snippet["javascript"] and "javaScript" not in snippet
    assert config["other"] == 1


def test_config_veraendert_die_basis_nicht_und_kennt_desktop():
    base = {"crawlConfig": {"crawlerMode": "STANDARD"}}
    config = cp.build_config(base, "desktop", 5)
    assert base == {"crawlConfig": {"crawlerMode": "STANDARD"}}
    window = config["crawlConfig"]["renderWindowConfig"]
    assert (window["width"], window["isMobile"]) == (1366, False)


def test_config_lehnt_unbekannten_viewport_ab():
    try:
        cp.build_config({}, "tablet", 1)
    except ValueError:
        return
    raise AssertionError("unbekannter Viewport muss abgelehnt werden")


def test_listenbefehl_exportiert_nur_den_custom_javascript_tab():
    command = cp.build_list_command(Path("/t/urls.txt"), Path("/t/out"), Path("/t/c.json"))
    assert command[:3] == [cp.BINARY, "--crawl-list", "/t/urls.txt"]
    assert command[command.index("--export-tabs") + 1] == "Custom JavaScript:All"
    assert command[command.index("--config") + 1] == "/t/c.json"
    assert "--headless" in command


def test_auswertung_liest_gueltige_zeilen_und_normalisiert_die_url():
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        path = _export(Path(tmp), [("https://shop.test/p/a/", "200", _measurement(h1=443, price=659, faq=None))])
        result = cp.parse_positions(path)
    entry = result["https://shop.test/p/a"]
    assert entry["page_height"] == 4831 and entry["viewport_height"] == 768
    assert entry["elements"] == {"h1": 443, "price": 659, "faq": None}


def test_auswertung_ueberspringt_kaputte_und_nicht_200_zeilen():
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        path = _export(
            Path(tmp),
            [
                ("https://shop.test/ok", "200", _measurement(h1=1)),
                ("https://shop.test/weiter", "301", _measurement(h1=1)),
                ("https://shop.test/leer", "200", "No data returned"),
                ("https://shop.test/kein-json", "200", "{kaputt"),
                ("https://shop.test/falsche-form", "200", json.dumps({"el": [1, 2]})),
            ],
        )
        assert list(cp.parse_positions(path)) == ["https://shop.test/ok"]


def test_auswertung_ohne_datei_ist_leer():
    assert cp.parse_positions(Path("/nicht/vorhanden.csv")) == {}


def test_messung_gibt_none_zurueck_wenn_der_spider_scheitert():
    with mock.patch.object(cp, "run_spider", return_value=False):
        assert cp.measure(["https://shop.test/a"], "desktop") is None


def test_messung_ohne_exportdatei_ist_ein_fehler_und_kein_leeres_ergebnis():
    with mock.patch.object(cp, "run_spider", return_value=True):
        assert cp.measure(["https://shop.test/a"], "desktop") is None


def test_messung_liest_den_export_und_raeumt_auf():
    seen = {}

    def fake_run(command, label, timeout):
        outdir = Path(command[command.index("--output-folder") + 1])
        seen["workdir"] = outdir.parent
        seen["urls"] = Path(command[command.index("--crawl-list") + 1]).read_text().split()
        _export(outdir, [("https://shop.test/a", "200", _measurement(h1=10))])
        return True

    with mock.patch.object(cp, "run_spider", side_effect=fake_run):
        result = cp.measure(["https://shop.test/a"], "mobile")
    assert result == {"https://shop.test/a": {"page_height": 4831, "viewport_height": 768, "elements": {"h1": 10}}}
    assert seen["urls"] == ["https://shop.test/a"]
    assert not seen["workdir"].exists()


def test_messung_ohne_urls_startet_nichts():
    with mock.patch.object(cp, "run_spider") as run:
        assert cp.measure([], "desktop") == {}
    run.assert_not_called()


SAMPLE = [
    ("de", "Produkt", "https://shop.test/p/a"),
    ("de", "Kategorie", "https://shop.test/k/b"),
    ("de", "Blog-Beitrag", "https://shop.test/blog/c"),
]


def test_zeilen_haben_je_seitentyp_die_erwarteten_elemente():
    measured = {
        "https://shop.test/p/a": {"page_height": 4000, "viewport_height": 768, "elements": {"h1": 100, "price": 200}},
        "https://shop.test/k/b": {"page_height": 9000, "viewport_height": 768, "elements": {"h1": 5000}},
    }
    rows = ch.build_rows(SAMPLE, "desktop", measured, DAY)
    by_url = {}
    for channel, url, page_type, viewport, element, y, height, vh, on in rows:
        by_url.setdefault(url, {})[element] = y
        assert (channel, viewport, on) == ("de", "desktop", DAY)
    # product: all five expected elements, missing ones are stored as "not found" (None)
    product = {"h1": 100, "first_paragraph": None, "price": 200, "buy_button": None, "faq": None}
    assert by_url["https://shop.test/p/a"] == product
    assert list(by_url["https://shop.test/k/b"]) == ["h1", "first_paragraph", "listing", "faq"]
    # no measurement at all: no rows, "not measured" is not "not found"
    assert "https://shop.test/blog/c" not in by_url


def test_stichprobe_nutzt_nur_erwartete_seitentypen_und_das_limit():
    cur = mock.Mock()
    cur.fetchall.return_value = [("de", "Produkt", "https://shop.test/p/a")]
    assert ch.select_sample(cur, "demo", 7) == [("de", "Produkt", "https://shop.test/p/a")]
    sql, params = cur.execute.call_args[0]
    assert "demo.site_pages" in sql and "ORDER BY md5(url)" in sql
    assert "status_code = 200 AND indexable" in sql
    assert params == (list(cp.EXPECTED_ELEMENTS), 7)


def test_speichern_ist_ein_upsert_auf_den_messtag():
    cur = mock.Mock()
    rows = [("de", "https://shop.test/p/a", "Produkt", "desktop", "h1", 100, 4000, 768, DAY)]
    ch.store_rows(cur, "demo", rows)
    sql, stored = cur.executemany.call_args[0]
    assert "INSERT INTO demo.site_content_positions" in sql
    assert "ON CONFLICT (sales_channel, url, viewport, element, measured_on) DO UPDATE" in sql
    assert stored == rows


def _run_tenant_with(measure_results: dict[str, dict | None], dry_run: bool):
    conn = mock.MagicMock()
    sample = [("de", "Produkt", f"https://shop.test/p/{i}") for i in range(4)]
    measured_ok = {url: {"page_height": 1, "viewport_height": 1, "elements": {"h1": 5}} for _, _, url in sample}

    def fake_measure(urls, viewport):
        result = measure_results[viewport]
        return measured_ok if result == "ok" else result

    tenant_config: Any = sys.modules["tenant_config"]
    tenant_config.connect = lambda: conn
    with (
        mock.patch.object(ch, "select_sample", return_value=sample),
        mock.patch.object(ch, "measure", side_effect=fake_measure),
        mock.patch.object(ch, "store_rows") as store,
    ):
        error = None
        try:
            ch.run_tenant("demo", 10, dry_run)
        except RuntimeError as exc:
            error = str(exc)
    return store, conn, error


def test_lauf_speichert_beide_viewports():
    store, conn, error = _run_tenant_with({"desktop": "ok", "mobile": "ok"}, dry_run=False)
    assert error is None
    stored_rows = store.call_args[0][2]
    assert {row[3] for row in stored_rows} == {"desktop", "mobile"}
    conn.commit.assert_called_once()
    conn.close.assert_called_once()


def test_probelauf_speichert_nichts():
    store, conn, error = _run_tenant_with({"desktop": "ok", "mobile": "ok"}, dry_run=True)
    assert error is None
    store.assert_not_called()
    conn.commit.assert_not_called()


def test_ausfall_eines_viewports_speichert_den_anderen_und_meldet_den_fehler():
    store, conn, error = _run_tenant_with({"desktop": "ok", "mobile": None}, dry_run=False)
    assert error is not None and "mobile" in error
    assert {row[3] for row in store.call_args[0][2]} == {"desktop"}


def test_zu_wenige_gemessene_seiten_sind_ein_fehler():
    store, conn, error = _run_tenant_with({"desktop": {}, "mobile": {}}, dry_run=False)
    assert error is not None and "desktop" in error
    store.assert_not_called()


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"ok  {test.__name__}")
    print(f"{len(tests)} Tests bestanden")
