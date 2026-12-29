"""
Host-Allowlist fuer Agent 1 (Issue #275).

Warum: `cf_tasks.url` ist ein freies Formularfeld in cf-review (Reviewer-Rolle genuegt, kein
Admin). Agent 1 haengt am Docker-Netz `v2-net` und erreicht von dort `v2-n8n:5678`,
`v2-dify-api:5001` und die Agent-Ports. Ohne Pruefung ist jede dieser
internen Adressen crawlbar, und die Antwort landet als `briefing_data.live_content` in der UI.

Geprueft werden ZWEI Einstiegspunkte, nicht nur der offensichtliche:
  1. die Task-URL selbst (`crawler._fetch`)
  2. die PDF-Links, die aus dem gecrawlten FREMD-HTML stammen (`crawler._extract_pdf_text`) --
     wer eine gecrawlte Seite kontrolliert, kann dort sonst einen Link auf einen internen
     Dienst platzieren.

Redirects werden bewusst SELBST verfolgt (`follow_redirects=False` + Schleife): mit httpx'
eigenem Folgen waere der Request an den internen Host laengst raus, bevor man `resp.history`
auswerten koennte -- die Antwort ist dann zwar verworfen, der Seiteneffekt aber passiert.

Bewusst NICHT abgedeckt: DNS-Rebinding, also ein erlaubter Hostname, der auf eine interne IP
zeigt. Das setzt Kontrolle ueber unser DNS voraus und damit ein anderes Angreifermodell als
den authentifizierten Reviewer, um den es hier geht. Eine Absicherung muesste den Host
aufloesen, die IP pruefen und die Verbindung an genau diese IP pinnen (sonst bleibt ein
Time-of-check/Time-of-use-Fenster).
"""

import logging
from urllib.parse import urlsplit

log = logging.getLogger("agent1.urlguard")

_ALLOWED_SCHEMES = {"http", "https"}
MAX_REDIRECTS = 5


class BlockedUrlError(RuntimeError):
    """Ziel-URL ist nicht erlaubt -- bewusst eine eigene Klasse, damit der Aufrufer sie von
    einem normalen Netzwerkfehler unterscheiden und klar protokollieren kann."""


def normalize_host(host: str) -> str:
    """Kleinschreibung, Port ab, abschliessender Punkt weg (FQDN-Schreibweise 'example.com.')."""
    host = (host or "").strip().lower()
    if host.startswith("[") and "]" in host:  # IPv6-Literal: [::1]:8080
        host = host[1 : host.index("]")]
    elif ":" in host:
        host = host.split(":", 1)[0]
    return host.rstrip(".")


def host_allowed(host: str, allowed_hosts: set[str]) -> bool:
    """Exakter Treffer oder echte Subdomain eines erlaubten Hosts.

    Die Subdomain-Regel deckt `www.example.de` ab, ohne jede Variante pflegen zu muessen.
    Sie prueft auf das Suffix ".<erlaubt>" -- ein blosses endswith("example.de") wuerde
    sonst auch "boeseexample.de" durchlassen.
    """
    host = normalize_host(host)
    if not host:
        return False
    return any(host == a or host.endswith("." + a) for a in allowed_hosts)


def check_url(url: str, allowed_hosts: set[str]) -> None:
    """Wirft BlockedUrlError, wenn Schema oder Host nicht erlaubt sind."""
    if not allowed_hosts:
        # Leere Allowlist heisst NICHT "alles erlaubt" -- sonst waere ein Ausfall der
        # Domain-Abfrage stillschweigend ein kompletter Schutzverlust.
        raise BlockedUrlError(
            "Keine erlaubten Domains bekannt — Crawl abgebrochen. "
            "Pruefen: dataforseo_own_domains bzw. shopware_pages des Mandanten."
        )

    parts = urlsplit(url)
    if parts.scheme.lower() not in _ALLOWED_SCHEMES:
        raise BlockedUrlError(f"Nicht erlaubtes Schema '{parts.scheme}' in {url} — nur http/https sind zulaessig.")

    host = normalize_host(parts.hostname or "")
    if not host_allowed(host, allowed_hosts):
        raise BlockedUrlError(
            f"Host '{host}' steht nicht auf der Allowlist — Crawl abgebrochen. "
            f"Erlaubt sind: {', '.join(sorted(allowed_hosts))} (inkl. Subdomains)."
        )


def fetch_checked(client, url: str, allowed_hosts: set[str], timeout: int = 30):
    """GET mit Allowlist-Pruefung vor dem Request UND vor jedem Redirect-Hop.

    Gibt die finale Response zurueck. `client` ist ein httpx.Client; der Parameter ist
    absichtlich untypisiert, damit dieses Modul httpx nicht importieren muss (haelt es
    isoliert testbar).
    """
    current = url
    for hop in range(MAX_REDIRECTS + 1):
        check_url(current, allowed_hosts)
        resp = client.get(current, follow_redirects=False, timeout=timeout)

        if resp.status_code not in (301, 302, 303, 307, 308):
            return resp

        location = resp.headers.get("location")
        if not location:
            return resp

        # Relative Redirects gegen die aktuelle URL aufloesen, damit die Host-Pruefung
        # unten den tatsaechlichen Zielhost sieht (und nicht einen leeren).
        nxt = str(resp.url.join(location))
        log.info("Redirect %s -> %s", current, nxt)
        current = nxt

    raise BlockedUrlError(f"Mehr als {MAX_REDIRECTS} Weiterleitungen ab {url} — abgebrochen.")
