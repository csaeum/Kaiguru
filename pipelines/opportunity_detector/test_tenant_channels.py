# This file is part of Kaiguru.
#
# (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
#
# Proprietary, all rights reserved (see LICENSE).
"""Tests fuer tenant_channels() (Issue #489), ohne Datenbank. Aufruf: `python3 test_tenant_channels.py`
(braucht psycopg2 aus requirements.txt, tenant_config und cron_status werden durch Stubs ersetzt)."""

import sys
import types
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

_tenant_config: Any = types.ModuleType("tenant_config")
sys.modules["tenant_config"] = _tenant_config
_cron_status: Any = types.ModuleType("cron_status")
_cron_status.track = lambda *a, **k: (lambda fn: fn)
sys.modules["cron_status"] = _cron_status
import opportunity_detector as od  # noqa: E402

ALL = ["de", "at", "ch", "international", "fr"]


class FakeCursor:
    """Antwortet auf die zwei Abfragen von tenant_channels(): Tabelle vorhanden? und die Locales."""

    def __init__(self, table_exists: bool, locales: list[str]) -> None:
        self.table_exists = table_exists
        self.locales = locales
        self._rows: list[tuple[Any, ...]] = []

    def execute(self, sql: str, params: Any = None) -> None:
        if "information_schema.tables" in sql:
            self._rows = [(1,)] if self.table_exists else []
        else:
            assert "cf_locale_map" in sql
            self._rows = [(locale,) for locale in self.locales]

    def fetchone(self) -> Any:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._rows


def test_one_market_tenant_gets_only_its_market() -> None:
    assert od.tenant_channels(FakeCursor(True, ["de-DE"]), "ein_markt") == ["de"]


def test_order_follows_the_known_markets_not_the_table() -> None:
    assert od.tenant_channels(FakeCursor(True, ["en-INT", "de-DE"]), "t") == ["de", "international"]


def test_empty_map_means_all_known_markets() -> None:
    assert od.tenant_channels(FakeCursor(True, []), "t") == ALL


def test_missing_table_means_all_known_markets() -> None:
    assert od.tenant_channels(FakeCursor(False, []), "t") == ALL


def test_unknown_locale_is_ignored_and_does_not_empty_the_list() -> None:
    assert od.tenant_channels(FakeCursor(True, ["xx-XX"]), "t") == ALL
    assert od.tenant_channels(FakeCursor(True, ["xx-XX", "de-AT"]), "t") == ["at"]


def test_french_tenant_gets_only_france() -> None:
    assert od.tenant_channels(FakeCursor(True, ["fr-FR"]), "kunde_b") == ["fr"]
    assert od.tenant_channels(FakeCursor(True, ["fr-FR", "de-DE"]), "t") == ["de", "fr"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
