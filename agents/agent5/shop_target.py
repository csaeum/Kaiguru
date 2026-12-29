# Issue #355: Agent 5 talks to exactly one shop, the write target, and only if it is allowed.
"""
Schreibziel von Agent 5 absichern (Issue #355).

Agent 5 liest und schreibt ausschliesslich am Schreibziel (Zugangsdaten `shopware_write`). Damit
ein Bedienfehler bei den Zugangsdaten nie in einen fremden Shop schreibt, prueft jede Anfrage den
Host gegen `SHOPWARE_WRITE_ALLOWED_HOSTS` (kommagetrennt, exakte Hostnamen). Fehlt die Variable
oder ist sie leer, wird gar nicht zugegriffen -- bewusst fail-closed: auf Kaiguru-DEV steht dort
nur der DDEV-Shop, auf Live die echten Shop-Domains.

`SHOPWARE_EXTRA_CA_FILE` (optional) ergaenzt die System-CAs um ein weiteres Stammzertifikat,
z. B. die mkcert-CA des DDEV-Shops. Die TLS-Pruefung bleibt immer an.

Ist der Shop nicht erreichbar (bei DDEV: PC aus), gibt es eine klare Fehlermeldung statt eines
Ausweichens auf einen anderen Shop.
"""

import os
import ssl
from functools import lru_cache
from urllib.parse import urlsplit

import httpx


class WriteTargetBlocked(RuntimeError):
    """Host des Schreibziels steht nicht in SHOPWARE_WRITE_ALLOWED_HOSTS."""


class ShopUnreachable(RuntimeError):
    """Schreibziel antwortet nicht (Verbindung oder Zeitueberschreitung)."""


def allowed_hosts() -> set[str]:
    raw = os.environ.get("SHOPWARE_WRITE_ALLOWED_HOSTS", "")
    return {h.strip().lower() for h in raw.split(",") if h.strip()}


def check_host(url: str) -> str:
    """Gibt den Host zurueck, wenn er erlaubt ist, sonst WriteTargetBlocked."""
    # urlsplit().hostname also handles userinfo tricks like https://allowed@other/
    host = (urlsplit(url).hostname or "").lower()
    allowed = allowed_hosts()
    if not allowed:
        raise WriteTargetBlocked("SHOPWARE_WRITE_ALLOWED_HOSTS ist nicht gesetzt - Agent 5 greift auf keinen Shop zu.")
    if host not in allowed:
        raise WriteTargetBlocked(
            f"Schreibziel '{host}' ist nicht freigegeben (SHOPWARE_WRITE_ALLOWED_HOSTS: "
            f"{', '.join(sorted(allowed))}). Zugangsdaten shopware_write pruefen."
        )
    return host


@lru_cache(maxsize=1)
def ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    extra = os.environ.get("SHOPWARE_EXTRA_CA_FILE", "").strip()
    if extra:
        ctx.load_verify_locations(cafile=extra)
    return ctx


def request(method: str, url: str, **kwargs) -> httpx.Response:
    """httpx-Anfrage an das Schreibziel: Host pruefen, TLS mit ssl_context(), klare Meldung
    bei nicht erreichbarem Shop."""
    host = check_host(url)
    try:
        return httpx.request(method, url, verify=ssl_context(), **kwargs)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        # httpx reports TLS failures as ConnectError too; they need a different hint than "PC off"
        if "CERTIFICATE_VERIFY_FAILED" in str(exc):
            raise ShopUnreachable(
                f"TLS-Zertifikat von '{host}' wird nicht vertraut. Bei einem DDEV-Shop: "
                "SHOPWARE_EXTRA_CA_FILE auf die mkcert-rootCA.pem setzen."
            ) from exc
        raise ShopUnreachable(
            f"Shop '{host}' nicht erreichbar ({exc.__class__.__name__}). "
            "Bei einem DDEV-Shop: laeuft der PC und ist DDEV gestartet?"
        ) from exc
