# This file is part of Kaiguru.
#
# (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
#
# This source file is subject to the GNU Affero General Public License v3
# that is bundled with this source code in the file LICENSE.
"""Tests ohne Datenbank und Shop: Mandanten-Trennung im Fehlerfall und zusaetzliche CA."""

import sys
import types
from pathlib import Path

import pytest

sys.modules.setdefault("tenant_config", types.ModuleType("tenant_config"))
cron_status = types.ModuleType("cron_status")
setattr(cron_status, "track", lambda *args: lambda fn: fn)
sys.modules.setdefault("cron_status", cron_status)

import shopware_import  # noqa: E402

CREDS = {"api_url": "u", "client_id": "i", "client_secret": "s", "domain_markets": {"a": "de"}}


def test_failing_tenant_does_not_stop_the_others(monkeypatch):
    seen = []

    def run_tenant(tenant, creds):
        seen.append(tenant)
        if tenant == "a_broken":
            raise ConnectionError("refused")

    config = shopware_import.tenant_config
    monkeypatch.setattr(config, "active_tenants", lambda: ["a_broken", "b_ok"], raising=False)
    monkeypatch.setattr(config, "get_credential", lambda t, s: CREDS, raising=False)
    monkeypatch.setattr(config, "safe_slug", lambda t: t, raising=False)
    monkeypatch.setattr(shopware_import, "run_tenant", run_tenant)

    with pytest.raises(RuntimeError, match="a_broken \\(refused\\)"):
        shopware_import.main()

    assert seen == ["a_broken", "b_ok"]


def test_extra_ca_is_added_to_the_public_ones(monkeypatch, tmp_path):
    extra = tmp_path / "rootCA.pem"
    extra.write_text("EXTRA-CA\n")
    monkeypatch.setenv("SHOPWARE_EXTRA_CA_FILE", str(extra))
    shopware_import.ca_bundle.cache_clear()

    content = Path(shopware_import.ca_bundle()).read_text()

    assert "EXTRA-CA" in content and "BEGIN CERTIFICATE" in content


def test_without_extra_ca_the_default_check_applies(monkeypatch):
    monkeypatch.delenv("SHOPWARE_EXTRA_CA_FILE", raising=False)
    shopware_import.ca_bundle.cache_clear()

    assert shopware_import.ca_bundle() is True
