"""
Google-Ads-API-Client-Wrapper (Issue #162).

Nutzt die offizielle google-ads-python-Bibliothek (Version in requirements.txt gepinnt).
API-Version-Falle, live 2026-09-11 gegen die echte API verifiziert (siehe
docs/): Google Ads API v17-v21 sind mittlerweile gesunsettet und liefern
pauschal 404 (generische Google-Frontend-Fehlerseite statt einer sprechenden JSON-
Fehlermeldung) -- erst v22+ funktioniert. Die google-ads-Bibliothek waehlt ihre unterstuetzte
API-Version selbst (an die jeweilige Release-Version gebunden, siehe deren Changelog) --
requirements.txt MUSS deshalb regelmaessig aktuell gehalten werden, ein alter Pin faellt sonst
irgendwann lautlos auf eine gesunsettete Version zurueck.
"""

from google.ads.googleads.client import GoogleAdsClient
from google.ads.googleads.errors import GoogleAdsException


class GoogleAdsError(Exception):
    """Echter API-Fehler (GoogleAdsException gekapselt, damit Aufrufer nicht die
    google-ads-Bibliothek selbst importieren muessen -- analog zu
    pipelines/dataforseo/dataforseo_client.py::DataForSEOError)."""


def build_client(creds: dict) -> GoogleAdsClient:
    """Baut einen GoogleAdsClient aus dem entschluesselten shared.tenant_credentials-Dict
    (service='google_ads'). login_customer_id ist die MCC-ID (Pflicht bei Demo --
    das Konto haengt unter der MCC 718-338-2576, siehe STATUS.md), optional falls ein
    Konto direkt ohne MCC verwaltet wird."""
    config = {
        "developer_token": creds["developer_token"],
        "client_id": creds["client_id"],
        "client_secret": creds["client_secret"],
        "refresh_token": creds["refresh_token"],
        "use_proto_plus": True,
    }
    if creds.get("login_customer_id"):
        config["login_customer_id"] = creds["login_customer_id"]
    return GoogleAdsClient.load_from_dict(config)


def search_stream(client: GoogleAdsClient, customer_id: str, gaql: str):
    """Iterator ueber alle Ergebniszeilen eines GAQL-Query (ueber alle Stream-Batches
    hinweg flachgeklopft). Wirft GoogleAdsError bei einem echten API-Fehler (Auth,
    ungueltiges GAQL, ...) -- Aufrufer entscheidet je Query, ob das den Lauf abbricht oder
    nur diese eine Query uebersprungen wird (best effort, analog DataForSEO-Client)."""
    ga_service = client.get_service("GoogleAdsService")
    try:
        for batch in ga_service.search_stream(customer_id=customer_id, query=gaql):
            yield from batch.results
    except GoogleAdsException as exc:
        raise GoogleAdsError(str(exc)) from exc
