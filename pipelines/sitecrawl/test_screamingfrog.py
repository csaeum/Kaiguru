"""Tests fuer screamingfrog.py (Issue #455). Ohne pytest ausfuehrbar: `python3 test_screamingfrog.py`."""

import os
import stat
import sys
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import screamingfrog as sf  # noqa: E402

BASE = "https://www.example.de"


def _normalize(url: str) -> str:
    return url.split("#")[0].rstrip("/")


def _write(outdir: Path, name: str, text: str) -> None:
    (outdir / name).write_text(text, encoding="utf-8-sig")


def _export(outdir: Path) -> None:
    _write(
        outdir,
        sf.FILE_INTERNAL,
        "Address,Status Code,Indexability,Crawl Depth,Unique Inlinks,H1-1,Canonical Link Element 1,Segments\n"
        f"{BASE}/a/,200,Indexable,2,5,Titel A,{BASE}/a,Produkt\n"
        f"{BASE}/b,200,Non-Indexable,,0,,,\n"
        f"{BASE}/c#frag,200,Indexable,3,1,,{BASE}/c-neu,Kategorie\n",
    )
    _write(
        outdir,
        sf.FILE_OUTLINKS,
        "Type,Source,Destination,Anchor,Status Code\n"
        f"Hyperlink,{BASE}/a,{BASE}/b,intern,200\n"
        f"Hyperlink,{BASE}/a,https://fremd.example.org/x/,Fremd,\n"
        f"Image,{BASE}/a,https://cdn.example.org/bild.png,,200\n"
        f"Hyperlink,{BASE}/b,https://tot.example.org/,,0\n",
    )
    _write(
        outdir,
        sf.FILE_EXTERNAL,
        "Address,Status Code\n" "https://fremd.example.org/x/,200\n" "https://tot.example.org/,0\n",
    )


def test_parse_exports_liefert_canonicals_links_und_status():
    with tempfile.TemporaryDirectory() as tmp:
        outdir = Path(tmp)
        _export(outdir)
        canonicals, links, statuses, _ = sf.parse_exports(outdir, BASE, _normalize)
    assert canonicals == {f"{BASE}/a": f"{BASE}/a", f"{BASE}/c": f"{BASE}/c-neu"}
    # nur externe Hyperlinks, keine internen Links und keine Bilder
    assert [(row["source_url"], row["target_url"]) for row in links] == [
        (f"{BASE}/a", "https://fremd.example.org/x"),
        (f"{BASE}/b", "https://tot.example.org"),
    ]
    assert links[0]["anchor_text"] == "Fremd"
    assert links[1]["anchor_text"] is None
    # Status 0 (keine Antwort) wird None, nicht 0
    assert statuses == {"https://fremd.example.org/x": 200, "https://tot.example.org": None}


def test_parse_exports_behandelt_host_mit_und_ohne_www_als_intern():
    # Start-URL mit www, der Shop liefert aber ohne www aus (Weiterleitung, wie bei example.de)
    with tempfile.TemporaryDirectory() as tmp:
        outdir = Path(tmp)
        _write(
            outdir,
            sf.FILE_INTERNAL,
            "Address,Status Code,Canonical Link Element 1\n" "https://example.de/a,200,https://example.de/a\n",
        )
        _write(
            outdir,
            sf.FILE_OUTLINKS,
            "Type,Source,Destination,Anchor,Status Code\n"
            "Hyperlink,https://example.de/a,https://example.de/account/login,Login,200\n"
            "Hyperlink,https://example.de/a,https://www.example.de/k/stoffe,Stoffe,200\n"
            "Hyperlink,https://example.de/a,https://example.at/,Oesterreich,200\n",
        )
        _, links, _, _ = sf.parse_exports(outdir, BASE, _normalize)
    assert [row["target_url"] for row in links] == ["https://example.at"]


def test_parse_exports_ohne_hauptdatei_ist_kein_ergebnis():
    with tempfile.TemporaryDirectory() as tmp:
        assert sf.parse_exports(Path(tmp), BASE, _normalize) == (None, [], {}, {})


def test_parse_exports_ohne_externe_dateien_ist_trotzdem_gueltig():
    with tempfile.TemporaryDirectory() as tmp:
        outdir = Path(tmp)
        _write(outdir, sf.FILE_INTERNAL, f"Address,Canonical Link Element 1\n{BASE}/a,{BASE}/a\n")
        canonicals, links, statuses, _ = sf.parse_exports(outdir, BASE, _normalize)
    assert canonicals == {f"{BASE}/a": f"{BASE}/a"}
    assert links == [] and statuses == {}


def test_licence_datei_hat_rechte_0600_und_zwei_zeilen():
    with tempfile.TemporaryDirectory() as tmp:
        with mock.patch.dict(
            os.environ, {"SCREAMINGFROG_LICENCE_USER": "nutzer", "SCREAMINGFROG_LICENCE_KEY": "geheim-123"}
        ):
            path = sf.ensure_licence(Path(tmp))
        assert path.read_text() == "nutzer\ngeheim-123\n"
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_fehlende_lizenz_liefert_kein_ergebnis_und_startet_nichts():
    env = {k: v for k, v in os.environ.items() if not k.startswith("SCREAMINGFROG_")}
    with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sf.subprocess, "run") as run:
        result = sf.fetch_crawl(BASE, _normalize)
        assert result.canonicals is None and result.status == sf.STATUS_LICENCE
        run.assert_not_called()


def test_eula_nur_mit_ausdruecklicher_versionsnummer():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        config = home / ".ScreamingFrogSEOSpider" / "spider.config"
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SCREAMINGFROG_EULA_ACCEPTED_VERSION", None)
            sf.ensure_eula(home)
            assert not config.exists()
        with mock.patch.dict(os.environ, {"SCREAMINGFROG_EULA_ACCEPTED_VERSION": "1"}):
            # "1" ist keine gueltige Zustimmung zu einer bestimmten Version, aber eine Zahl: wird geschrieben
            sf.ensure_eula(home)
        with mock.patch.dict(os.environ, {"SCREAMINGFROG_EULA_ACCEPTED_VERSION": "16"}):
            sf.ensure_eula(home)
            sf.ensure_eula(home)
        assert config.read_text().splitlines() == ["eula.accepted=16"]
        with mock.patch.dict(os.environ, {"SCREAMINGFROG_EULA_ACCEPTED_VERSION": "ja"}):
            sf.ensure_eula(home)
        assert config.read_text().splitlines() == ["eula.accepted=16"]


def test_fehlerausgabe_enthaelt_keine_lizenzwerte(capsys=None):
    failed = mock.Mock(returncode=2, stdout="", stderr="Lizenz geheim-123 fuer nutzer abgelehnt")
    printed = []
    with (
        mock.patch.dict(
            os.environ, {"SCREAMINGFROG_LICENCE_USER": "nutzer", "SCREAMINGFROG_LICENCE_KEY": "geheim-123"}
        ),
        mock.patch.object(sf.subprocess, "run", return_value=failed),
        mock.patch("builtins.print", printed.append),
    ):
        with tempfile.TemporaryDirectory() as tmp:
            assert sf.run_crawl(BASE, Path(tmp)) is False
    output = " ".join(printed)
    assert "geheim-123" not in output and "nutzer" not in output and "***" in output


def test_timeout_und_fehlender_export_liefern_kein_ergebnis():
    env = {"SCREAMINGFROG_LICENCE_USER": "nutzer", "SCREAMINGFROG_LICENCE_KEY": "geheim-123"}
    with mock.patch.dict(os.environ, env), mock.patch.object(sf, "ensure_licence"):
        with mock.patch.object(sf.subprocess, "run", side_effect=sf.subprocess.TimeoutExpired("sf", 1)):
            result = sf.fetch_crawl(BASE, _normalize)
        assert result.canonicals is None and result.issues == []
        assert result.status == sf.STATUS_TIMEOUT and str(sf.CRAWL_TIMEOUT_SECONDS) in result.message
        ok = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(sf.subprocess, "run", return_value=ok):
            result = sf.fetch_crawl(BASE, _normalize)
        assert result.canonicals is None and result.status == sf.STATUS_NO_EXPORT


def test_befehl_enthaelt_headless_und_neuen_ausgabeordner():
    command = sf.build_command(BASE, Path("/tmp/sf-x"), config=Path("/nicht/vorhanden"))
    assert command[:3] == [sf.BINARY, "--crawl", BASE]
    assert "--headless" in command and command[command.index("--output-folder") + 1] == "/tmp/sf-x"
    assert "--config" not in command


def test_speicherhinweis_fuehrt_zu_einem_zweiten_start():
    env = {"SCREAMINGFROG_LICENCE_USER": "nutzer", "SCREAMINGFROG_LICENCE_KEY": "geheim-123"}
    first = mock.Mock(returncode=0, stdout="Please run again with updated memory of 1GB", stderr="")
    second = mock.Mock(returncode=0, stdout="", stderr="")
    with mock.patch.dict(os.environ, env), mock.patch.object(sf.subprocess, "run", side_effect=[first, second]) as run:
        with tempfile.TemporaryDirectory() as tmp:
            assert sf.run_crawl(BASE, Path(tmp)) is True
        assert run.call_count == 2


def test_exit_code_ungleich_null_ist_ein_fehler_mit_grund():
    env = {"SCREAMINGFROG_LICENCE_USER": "nutzer", "SCREAMINGFROG_LICENCE_KEY": "geheim-123"}
    failed = mock.Mock(returncode=3, stdout="", stderr="kaputt")
    with mock.patch.dict(os.environ, env), mock.patch.object(sf, "ensure_licence"):
        with mock.patch.object(sf.subprocess, "run", return_value=failed):
            result = sf.fetch_crawl(BASE, _normalize)
    assert result.canonicals is None and result.status == sf.STATUS_ERROR and "3" in result.message


def test_erfolgreicher_crawl_liefert_ergebnis_meldungen_und_dauer():
    env = {"SCREAMINGFROG_LICENCE_USER": "nutzer", "SCREAMINGFROG_LICENCE_KEY": "geheim-123"}
    ok = mock.Mock(returncode=0, stdout="", stderr="")

    def fake_run(command, **kwargs):
        outdir = Path(command[command.index("--output-folder") + 1])
        _export(outdir)
        _write(
            outdir,
            "validation_errors_detailed_report.csv",
            '"URL","Subject","Predicate","Object","Errors","Warnings","Validation Type 1","Severity 1","Issue 1"\n'
            f'"{BASE}/a/","s1","JSON-LD","s2","1","0","Google Product Merchant Listings","Error","Bild kaputt"\n',
        )
        return ok

    with mock.patch.dict(os.environ, env), mock.patch.object(sf, "ensure_licence"):
        with mock.patch.object(sf.subprocess, "run", side_effect=fake_run):
            result = sf.fetch_crawl(BASE, _normalize)
    assert result.status == sf.STATUS_OK and result.message == ""
    assert result.canonicals == {f"{BASE}/a": f"{BASE}/a", f"{BASE}/c": f"{BASE}/c-neu"}
    assert [(i["url"], i["severity"], i["problem"]) for i in result.issues] == [(f"{BASE}/a", "Fehler", "Bild kaputt")]
    assert result.seconds >= 0


def test_befehl_exportiert_beide_validierungsberichte_und_timeout_ist_zwei_stunden():
    command = sf.build_command(BASE, Path("/tmp/sf-x"), config=Path("/nicht/vorhanden"))
    exports = command[command.index("--bulk-export") + 1].split(",")
    assert "Structured Data:Validation Errors" in exports and "Structured Data:Validation Warnings" in exports
    assert "Links:All Outlinks" in exports
    assert sf.CRAWL_TIMEOUT_SECONDS == 7200


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"ok  {test.__name__}")
    print(f"{len(tests)} Tests bestanden")


def test_status_403_gilt_nicht_als_kaputt():
    assert sf.is_broken_status(None) is True
    assert sf.is_broken_status(404) is True
    assert sf.is_broken_status(500) is True
    assert sf.is_broken_status(403) is False
    assert sf.is_broken_status(200) is False
    assert sf.is_broken_status(301) is False


def _load_sitecrawl():
    """Importiert sitecrawl.py mit Attrappen fuer dlt/httpx/bs4 (nur die reine Logik wird getestet)."""
    import types

    for name in ("dlt", "httpx", "bs4", "tenant_config", "cron_status"):
        module = types.ModuleType(name)
        if name == "bs4":
            module.BeautifulSoup = object
        if name == "cron_status":
            module.track = lambda *args, **kwargs: (lambda func: func)
        sys.modules.setdefault(name, module)
    sys.modules["dlt"].resource = lambda *a, **k: (lambda func: func)
    sys.modules["dlt"].source = lambda *a, **k: (lambda func: func)
    import sitecrawl

    return sitecrawl


def test_ziele_ohne_antwort_werden_gegengeprueft_und_403_ist_nicht_kaputt():
    sitecrawl = _load_sitecrawl()
    links = [
        {"source_url": "s", "target_url": "https://tot.example.org", "anchor_text": None},
        {"source_url": "s", "target_url": "https://stumm.example.org", "anchor_text": None},
        {"source_url": "s", "target_url": "https://paypal.example.org", "anchor_text": None},
        {"source_url": "s", "target_url": "https://ungeprueft.example.org", "anchor_text": None},
    ]
    statuses = {
        "https://tot.example.org": 404,
        "https://stumm.example.org": None,  # Spider bekam keine Antwort, eigener Request schon
        "https://paypal.example.org": 403,
    }
    with mock.patch.object(sitecrawl, "_check_external_link_statuses", return_value={"https://stumm.example.org": 200}):
        broken = sitecrawl._broken_external_links(links, statuses)
    assert [(row["target_url"], row["target_status"]) for row in broken] == [("https://tot.example.org", 404)]


def test_zweiter_start_bei_belegter_sperre_startet_keinen_crawl(tmp_path):
    from crawl_lock import CrawlLocked, crawl_lock

    lock = str(tmp_path / "crawl.lock")
    with crawl_lock(lock):
        try:
            with crawl_lock(lock):
                raise AssertionError("zweite Sperre darf nicht gelingen")
        except CrawlLocked:
            pass
    with crawl_lock(lock):  # nach Freigabe wieder moeglich
        pass


def test_main_bricht_bei_belegter_sperre_ab_ohne_zu_crawlen(tmp_path):
    from crawl_lock import crawl_lock

    sitecrawl = _load_sitecrawl()
    lock = str(tmp_path / "crawl.lock")
    with (
        mock.patch.object(sitecrawl, "_run_all_tenants") as run,
        mock.patch.object(sitecrawl, "crawl_lock", lambda: crawl_lock(lock)),
    ):
        with crawl_lock(lock):
            try:
                sitecrawl.main()
                raise AssertionError("SystemExit erwartet")
            except SystemExit as exc:
                assert exc.code == 1
        run.assert_not_called()


def test_fehler_bei_einem_mandanten_stoppt_die_uebrigen_nicht():
    sitecrawl = _load_sitecrawl()
    tc = sitecrawl.tenant_config
    tc.active_tenants = lambda: ["a", "b"]
    tc.get_credential = lambda tenant, service: {"domains": {"de": "https://x"}}
    tc.safe_slug = lambda tenant: tenant
    calls = []

    def fake_run(tenant, domains, sitemaps):
        calls.append(tenant)
        if tenant == "a":
            raise ValueError("kaputt")

    with mock.patch.object(sitecrawl, "run_tenant", fake_run):
        try:
            sitecrawl._run_all_tenants()
            raise AssertionError("RuntimeError erwartet")
        except RuntimeError as exc:
            assert "a: kaputt" in str(exc)
    assert calls == ["a", "b"]


def test_parse_exports_liefert_seitenwerte_und_leere_klicktiefe_als_none():
    with tempfile.TemporaryDirectory() as tmp:
        outdir = Path(tmp)
        _export(outdir)
        _, _, _, facts = sf.parse_exports(outdir, BASE, _normalize)
    assert facts[f"{BASE}/a"] == {
        "status_code": 200,
        "indexable": True,
        "crawl_depth": 2,
        "unique_inlinks": 5,
        "h1": "Titel A",
        "page_type": "Produkt",
    }
    # nur in der Sitemap, kein interner Link: keine Klicktiefe, nicht indexierbar
    assert facts[f"{BASE}/b"]["crawl_depth"] is None
    assert facts[f"{BASE}/b"]["indexable"] is False
    assert facts[f"{BASE}/b"]["h1"] is None
    # ohne Segment (z. B. Weiterleitung): kein Seitentyp
    assert facts[f"{BASE}/b"]["page_type"] is None


def test_parse_exports_liest_structured_data_je_seite():
    with tempfile.TemporaryDirectory() as tmp:
        outdir = Path(tmp)
        _export(outdir)
        _write(
            outdir,
            sf.FILE_STRUCTURED,
            "Address,Segments,Errors,Warnings,Rich Result Errors,Rich Result Warnings,"
            "Feature-1,Feature-2,Type-1,Type-2,Type-3\n"
            f"{BASE}/a/,Produkt,1,2,0,3,Google Breadcrumb,Google Product,Product,BreadcrumbList,Product\n"
            f"{BASE}/fremd-der-nicht-im-crawl-ist,Produkt,0,0,0,0,,,Product,,\n",
        )
        _, _, _, facts = sf.parse_exports(outdir, BASE, _normalize)
    a = facts[f"{BASE}/a"]
    assert a["sd_types"] == "BreadcrumbList, Product"
    assert (a["sd_errors"], a["sd_warnings"], a["sd_rich_errors"], a["sd_rich_warnings"]) == (1, 2, 0, 3)
    assert a["sd_features"] == "Google Breadcrumb, Google Product"
    # no row in the structured data export: the keys stay unset (EMPTY_PAGE_FACTS fills them with None)
    assert "sd_types" not in facts[f"{BASE}/b"]
    # URLs the internal export does not know are ignored
    assert f"{BASE}/fremd-der-nicht-im-crawl-ist" not in facts


def test_befehl_exportiert_structured_data():
    assert "Structured Data:All" in sf.EXPORT_TABS
