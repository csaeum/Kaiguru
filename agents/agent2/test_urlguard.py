"""Tests fuer die Zielpruefung von Agent 2 (Issue #319). Lokal: python -m pytest agents/agent2/test_urlguard.py"""

import os
import socket
import sys

import httpx
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import urlguard  # noqa: E402

PUBLIC = "93.184.216.34"


def _resolver(mapping: dict[str, list[str]]):
    """Ersatz fuer socket.getaddrinfo: Host -> Adressliste, unbekannte Hosts wie ein DNS-Fehler."""

    def fake(host, port, *args, **kwargs):
        if host in mapping:
            return [(socket.AF_INET6 if ":" in a else socket.AF_INET, 0, 0, "", (a, 0)) for a in mapping[host]]
        # Literale loest der echte Resolver ohne DNS auf.
        try:
            socket.inet_pton(socket.AF_INET, host)
            return [(socket.AF_INET, 0, 0, "", (host, 0))]
        except OSError:
            pass
        try:
            socket.inet_pton(socket.AF_INET6, host)
            return [(socket.AF_INET6, 0, 0, "", (host, 0, 0, 0))]
        except OSError:
            pass
        raise socket.gaierror("Name or service not known")

    return fake


@pytest.fixture(autouse=True)
def dns(monkeypatch):
    monkeypatch.setattr(
        urlguard.socket,
        "getaddrinfo",
        _resolver(
            {
                "example.com": [PUBLIC],
                "www.example.com": [PUBLIC],
                "intern.example.com": ["10.0.0.5"],
                "gemischt.example.com": [PUBLIC, "192.0.2.10"],
                "v6.example.com": ["::ffff:10.0.0.1"],
                "v2-n8n": ["172.18.0.5"],
                "2130706433": ["127.0.0.1"],
            }
        ),
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://127.0.0.1:5001/v1/",
        "http://10.1.2.3/",
        "http://172.16.0.1/",
        "http://172.31.255.255/",
        "http://192.0.2.10:5678/",
        "http://169.254.169.254/latest/meta-data/",
        "http://100.64.0.1/",
        "http://0.0.0.0/",
        "http://[::1]/",
        "http://[fc00::1]/",
        "http://[fe80::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://2130706433/",
        "http://intern.example.com/",
        "http://gemischt.example.com/",
        "http://v6.example.com/",
    ],
)
def test_private_targets_are_blocked(url: str) -> None:
    with pytest.raises(urlguard.BlockedUrlError):
        urlguard.check_url(url)


@pytest.mark.parametrize("url", ["http://localhost/", "http://v2-n8n:5678/", "http://v2-dify-api:5001/v1"])
def test_internal_names_are_blocked(url: str) -> None:
    with pytest.raises(urlguard.BlockedUrlError):
        urlguard.check_url(url)


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/x", "gopher://example.com/"])
def test_other_schemes_are_blocked(url: str) -> None:
    with pytest.raises(urlguard.BlockedUrlError):
        urlguard.check_url(url)


def test_unresolvable_host_is_blocked() -> None:
    with pytest.raises(urlguard.BlockedUrlError):
        urlguard.check_url("http://gibts-nicht.example.org/")


def test_public_hosts_are_allowed() -> None:
    urlguard.check_url("https://example.com/seite")
    urlguard.check_url("http://www.example.com:8080/x.pdf")
    urlguard.check_url(f"http://{PUBLIC}/")


def _client(routes: dict[str, httpx.Response]) -> tuple[httpx.Client, list[str]]:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return routes[str(request.url)]

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def test_redirect_to_private_host_is_blocked_before_the_request() -> None:
    client, seen = _client(
        {"https://example.com/": httpx.Response(302, headers={"location": "http://127.0.0.1:5001/v1/"})}
    )
    with pytest.raises(urlguard.BlockedUrlError):
        urlguard.fetch_checked(client, "https://example.com/")
    # Der zweite Request an den internen Host darf nie rausgehen.
    assert seen == ["https://example.com/"]


def test_relative_redirect_stays_on_the_public_host() -> None:
    client, seen = _client(
        {
            "https://example.com/a": httpx.Response(301, headers={"location": "/b"}),
            "https://example.com/b": httpx.Response(200, text="ok"),
        }
    )
    resp = urlguard.fetch_checked(client, "https://example.com/a")
    assert resp.status_code == 200
    assert seen == ["https://example.com/a", "https://example.com/b"]


def test_redirect_chain_is_limited() -> None:
    routes = {f"https://example.com/{i}": httpx.Response(302, headers={"location": f"/{i + 1}"}) for i in range(20)}
    client, _ = _client(routes)
    with pytest.raises(urlguard.BlockedUrlError):
        urlguard.fetch_checked(client, "https://example.com/0")


def test_redirect_without_location_returns_the_response() -> None:
    client, _ = _client({"https://example.com/": httpx.Response(302)})
    assert urlguard.fetch_checked(client, "https://example.com/").status_code == 302
