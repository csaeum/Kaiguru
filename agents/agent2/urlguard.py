"""
Zielpruefung fuer Agent 2 (Issue #319).

Warum: Agent 2 laedt Konkurrenz-URLs (aus der Google-SERP, also fremdbestimmt, oder von Hand
kuratiert) und die PDF-Links, die in diesem FREMD-HTML stehen. Agent 2 haengt am Docker-Netz
`v2-net` und erreicht von dort `v2-dify-api`, `v2-n8n` und die Agent-Ports. Ohne
Pruefung kann eine fremde Seite per Link oder Redirect auf diese Dienste zeigen, die Antwort
landet im Briefing (sichtbar in der App, geht an das LLM).

Anders als Agent 1 (`agents/agent1/urlguard.py`, Domain-Allowlist der eigenen Shops) gibt es hier
keine Allowlist: Konkurrenz ist per Definition fremd. Stattdessen wird der Zielhost aufgeloest
und JEDE Adresse geprueft; private, Loopback-, Link-Local-, Multicast- und reservierte Adressen
sind gesperrt (damit auch Docker-interne Namen, die im Netz auf private Adressen zeigen).

Redirects werden SELBST verfolgt (`follow_redirects=False` + Schleife) und vor jedem Hop neu
geprueft: mit httpx' eigenem Folgen waere der Request an den internen Host schon raus.

Fail-closed: kann der Host nicht aufgeloest werden, wird blockiert, nie durchgelassen.

Bewusst NICHT abgedeckt: DNS-Rebinding bzw. Time-of-check/Time-of-use. Wer die DNS-Antwort
zwischen Pruefung und Verbindung wechseln kann, kommt durch. Eine Absicherung muesste die
Verbindung an die geprueft IP pinnen (eigener httpx-Transport mit SNI/Host-Header). Gleiche
bewusste Grenze wie bei Agent 1.

Agent-Verzeichnisse sind keine Python-Pakete: dieses Modul wird flach importiert.
"""

import ipaddress
import logging
import socket
from urllib.parse import urlsplit

log = logging.getLogger("agent2.urlguard")

_ALLOWED_SCHEMES = {"http", "https"}
MAX_REDIRECTS = 5

# Carrier-grade NAT (RFC 6598): is_private liefert dafuer False, ist aber nicht oeffentlich.
_CGNAT = ipaddress.ip_network("100.64.0.0/10")


class BlockedUrlError(RuntimeError):
    """Ziel-URL ist nicht erlaubt -- eigene Klasse, damit der Aufrufer sie von einem normalen
    Netzwerkfehler unterscheiden kann."""


def _is_blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    # IPv4-gemappte IPv6-Adresse (::ffff:10.0.0.1) auf die eingebettete IPv4 pruefen.
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT:
        return True
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified


def _resolve(host: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """Alle Adressen des Hosts. getaddrinfo versteht auch Dezimal-/Oktal-IP-Schreibweisen
    (http://2130706433) und liefert dafuer die echte Adresse."""
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    addresses = []
    for info in infos:
        raw = info[4][0]
        # Zonen-ID bei IPv6 (fe80::1%eth0) abschneiden.
        addresses.append(ipaddress.ip_address(str(raw).split("%", 1)[0]))
    return addresses


def check_url(url: str) -> None:
    """Wirft BlockedUrlError, wenn Schema oder Zieladresse nicht erlaubt sind."""
    parts = urlsplit(url)
    if parts.scheme.lower() not in _ALLOWED_SCHEMES:
        raise BlockedUrlError(f"Nicht erlaubtes Schema '{parts.scheme}' in {url} — nur http/https sind zulaessig.")

    host = (parts.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise BlockedUrlError(f"Kein Host in {url}.")
    # Namen ohne Punkt (localhost, v2-n8n, ...) sind nie oeffentlich; IP-Literale mit Doppelpunkt
    # (IPv6) und reine Ziffern/Punkte laufen unten durch die Adresspruefung.
    if "." not in host and ":" not in host and not host.isdigit():
        raise BlockedUrlError(f"Interner Hostname '{host}' ist nicht erlaubt.")

    try:
        addresses = _resolve(host)
    except (OSError, ValueError) as exc:
        # Fail-closed: ohne Aufloesung keine Pruefung moeglich.
        raise BlockedUrlError(f"Host '{host}' nicht aufloesbar ({exc}) — abgebrochen.") from exc
    if not addresses:
        raise BlockedUrlError(f"Host '{host}' liefert keine Adresse — abgebrochen.")

    for ip in addresses:
        if _is_blocked_ip(ip):
            raise BlockedUrlError(f"Host '{host}' zeigt auf eine nicht oeffentliche Adresse ({ip}) — abgebrochen.")


def fetch_checked(client, url: str, timeout: int = 30):
    """GET mit Zielpruefung vor dem Request UND vor jedem Redirect-Hop.

    Gibt die finale Response zurueck. `client` ist ein httpx.Client; der Parameter ist
    absichtlich untypisiert, damit dieses Modul httpx nicht importieren muss.
    """
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        check_url(current)
        resp = client.get(current, follow_redirects=False, timeout=timeout)

        if resp.status_code not in (301, 302, 303, 307, 308):
            return resp

        location = resp.headers.get("location")
        if not location:
            return resp

        # Relative Redirects gegen die aktuelle URL aufloesen, damit die Pruefung den
        # tatsaechlichen Zielhost sieht.
        nxt = str(resp.url.join(location))
        log.info("Redirect %s -> %s", current, nxt)
        current = nxt

    raise BlockedUrlError(f"Mehr als {MAX_REDIRECTS} Weiterleitungen ab {url} — abgebrochen.")
