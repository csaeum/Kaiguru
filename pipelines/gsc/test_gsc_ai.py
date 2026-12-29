# This file is part of Kaiguru.
#
# (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
#
# Proprietary, all rights reserved (see LICENSE).
"""Tests fuer gsc_ai.py (Issue #215), ohne Netz und ohne Datenbank.

Aufruf ohne pytest: `python3 test_gsc_ai.py` (braucht psycopg2, google-auth und
google-api-python-client aus requirements.txt, dlt wird durch einen Stub ersetzt).
"""

import datetime as dt
import re
import sys
import types
from pathlib import Path
from typing import Any
from unittest import mock

from googleapiclient.errors import HttpError

sys.path.insert(0, str(Path(__file__).parent))

_tenant_config: Any = types.ModuleType("tenant_config")
_tenant_config.safe_slug = lambda slug: slug
sys.modules["tenant_config"] = _tenant_config
_gsc_pipeline: Any = types.ModuleType("gsc_pipeline")
_gsc_pipeline._service = lambda client_id, client_secret, refresh_token: None
sys.modules["gsc_pipeline"] = _gsc_pipeline
import gsc_ai  # noqa: E402

MIGRATION = Path(__file__).parents[2] / "core" / "init" / "001-baseline-schema.sql"


def _api_row(day="2026-12-01", page="https://x.de/a", country="deu", device="MOBILE", imp=10, clicks=1, ctr=0.1):
    row = {"keys": [day, page, country, device], "impressions": imp, "clicks": clicks}
    if ctr is not None:
        row["ctr"] = ctr
    return row


class FakeService:
    """Antwortet je Property mit einer Liste von Seiten (jede Seite eine Liste von API-Zeilen)."""

    def __init__(self, pages_by_site: dict[str, Any]):
        self.pages_by_site = pages_by_site
        self.calls: list[tuple[str, dict]] = []

    def searchanalytics(self):
        return self

    def query(self, siteUrl, body):  # noqa: N803 - name fixed by the API client
        self.calls.append((siteUrl, body))
        pages = self.pages_by_site[siteUrl]
        index = sum(1 for site, _ in self.calls if site == siteUrl) - 1

        def execute() -> dict:
            if isinstance(pages, Exception):
                raise pages
            rows = pages[index] if index < len(pages) else []
            return {"rows": rows} if rows else {}

        return types.SimpleNamespace(execute=execute)


def _http_error(status: int) -> HttpError:
    return HttpError(types.SimpleNamespace(status=status, reason="Forbidden"), b"{}")


def test_zeilen_werden_in_tabellenzeilen_umgewandelt():
    rows = gsc_ai.parse_rows("de", [_api_row(imp=7, clicks=2, ctr=0.2857)])
    assert rows == [("de", dt.date(2026, 12, 1), "https://x.de/a", "deu", "MOBILE", 7, 2, 0.2857)]


def test_fehlende_ctr_wird_null():
    assert gsc_ai.parse_rows("de", [_api_row(ctr=None)])[0][-1] is None


def test_doppelter_schluessel_behaelt_den_letzten_wert():
    rows = gsc_ai.parse_rows("de", [_api_row(imp=1), _api_row(imp=5), _api_row(device="DESKTOP", imp=3)])
    assert len(rows) == 2
    assert {r[4]: r[5] for r in rows} == {"MOBILE": 5, "DESKTOP": 3}


def test_fenster_des_taeglichen_laufs_und_des_backfills():
    today = dt.date(2026, 12, 15)
    assert gsc_ai.default_window(today) == ("2026-12-10", "2026-12-13")
    assert gsc_ai.backfill_window(today) == ("2026-05-18", "2026-12-12")


def test_abruf_fragt_nur_den_ki_scope_ohne_query_dimension():
    service = FakeService({"s": [[_api_row()]]})
    assert len(gsc_ai.fetch_rows(service, "s", "2026-12-01", "2026-12-10")) == 1
    assert len(service.calls) == 1
    site, body = service.calls[0]
    assert site == "s"
    assert body["scope"] == "generativeAi"
    assert body["dimensions"] == ["date", "page", "country", "device"]
    assert "query" not in body["dimensions"]
    assert (body["startDate"], body["endDate"], body["startRow"], body["rowLimit"]) == (
        "2026-12-01",
        "2026-12-10",
        0,
        25000,
    )


def test_abruf_blaettert_bis_eine_seite_nicht_mehr_voll_ist():
    full = [_api_row(page=f"https://x.de/{i}") for i in range(25000)]
    service = FakeService({"s": [full, [_api_row(page="https://x.de/last")]]})
    assert len(gsc_ai.fetch_rows(service, "s", "2026-12-01", "2026-12-10")) == 25001
    assert [body["startRow"] for _, body in service.calls] == [0, 25000]


def test_abruf_mit_genau_voller_letzter_seite_fragt_noch_einmal():
    full = [_api_row(page=f"https://x.de/{i}") for i in range(25000)]
    service = FakeService({"s": [full]})
    assert len(gsc_ai.fetch_rows(service, "s", "2026-12-01", "2026-12-10")) == 25000
    assert [body["startRow"] for _, body in service.calls] == [0, 25000]


def test_property_ohne_daten_ist_kein_fehler():
    service = FakeService({"s": []})
    assert gsc_ai.fetch_rows(service, "s", "2026-12-01", "2026-12-10") == []
    conn = mock.MagicMock()
    with mock.patch.object(gsc_ai, "upsert") as upsert:
        assert gsc_ai.import_property(conn, "t", "ch", service, "s", "2026-12-01", "2026-12-10") == 0
    upsert.assert_not_called()


def test_import_schreibt_die_zeilen_und_bestaetigt():
    service = FakeService({"s": [[_api_row(), _api_row(device="DESKTOP")]]})
    conn = mock.MagicMock()
    with mock.patch.object(gsc_ai, "upsert") as upsert:
        assert gsc_ai.import_property(conn, "t", "de", service, "s", "2026-12-01", "2026-12-10") == 2
    assert len(upsert.call_args[0][2]) == 2
    conn.commit.assert_called_once()


def test_upsert_nennt_tabelle_und_schluessel():
    with mock.patch("psycopg2.extras.execute_values") as execute_values:
        gsc_ai.upsert(mock.MagicMock(), "demo", [("de", dt.date(2026, 12, 1), "u", "deu", "MOBILE", 1, 0, None)])
    sql = execute_values.call_args[0][1]
    assert "INSERT INTO demo.gsc_ai_page_metrics" in sql
    assert "ON CONFLICT (sales_channel, date, url, country, device) DO UPDATE" in sql


def test_upsert_und_migration_stimmen_ueberein():
    migration = MIGRATION.read_text(encoding="utf-8")
    with mock.patch("psycopg2.extras.execute_values") as execute_values:
        gsc_ai.upsert(mock.MagicMock(), "t", [])
    sql = execute_values.call_args[0][1]
    match = re.search(r"\(([^)]*)\)\s*VALUES", sql)
    assert match is not None
    table = migration[migration.index("CREATE TABLE demo.gsc_ai_page_metrics (") :].split(");")[0]
    for column in (c.strip() for c in match.group(1).split(",")):
        assert re.search(rf"^\s+{column}\s", table, re.M), f"Spalte {column} fehlt in der Migration"
    assert "PRIMARY KEY (sales_channel, date, url, country, device)" in migration


def _run_with(sites: dict[str, Any]):
    """Ein Mandant mit den Properties aus `sites`, gibt (Fehler oder None, Verbindung, upsert) zurueck."""
    service = FakeService(sites)
    conn = mock.MagicMock()
    conn.__enter__.return_value = conn
    creds = {"client_id": "i", "client_secret": "s", "refresh_token": "r", "properties": {c: c for c in sites}}
    with (
        mock.patch.object(gsc_ai.tenant_config, "active_tenants", create=True, return_value=["t"]),
        mock.patch.object(gsc_ai.tenant_config, "get_credential", create=True, return_value=creds),
        mock.patch.object(gsc_ai.tenant_config, "connect", create=True, return_value=conn),
        mock.patch.object(gsc_ai, "_service", return_value=service),
        mock.patch.object(gsc_ai, "upsert") as upsert,
    ):
        try:
            gsc_ai.run("2026-12-01", "2026-12-10")
            error = None
        except RuntimeError as exc:
            error = str(exc)
    return error, conn, upsert


def test_fehler_einer_property_stoppt_die_anderen_nicht_und_endet_rot():
    error, conn, upsert = _run_with({"de": [[_api_row()]], "at": _http_error(403), "ch": []})
    assert error is not None and "t/at" in error and "t/de" not in error
    conn.rollback.assert_called_once()
    assert upsert.call_count == 1


def test_lauf_ohne_fehler_endet_ohne_ausnahme():
    error, _, upsert = _run_with({"de": [[_api_row()]], "ch": []})
    assert error is None
    assert upsert.call_count == 1


def test_mandant_ohne_zugangsdaten_wird_uebersprungen():
    with (
        mock.patch.object(gsc_ai.tenant_config, "active_tenants", create=True, return_value=["t"]),
        mock.patch.object(gsc_ai.tenant_config, "get_credential", create=True, return_value=None),
        mock.patch.object(gsc_ai.tenant_config, "connect", create=True) as connect,
    ):
        gsc_ai.run("2026-12-01", "2026-12-10")
    connect.assert_not_called()


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"ok  {test.__name__}")
    print(f"{len(tests)} Tests bestanden")
