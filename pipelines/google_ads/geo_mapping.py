"""
Geo-Target-Constant -> sales_channel-Ableitung (Issue #162).

Geo-Target-Constant-IDs sind oeffentliche, stabile Google-Konstanten
(https://developers.google.com/google-ads/api/data/geotargets), keine eigene API-Abfrage
zur Aufloesung noetig.

Live-Fund 2026-09-11 (docs/): aktuell zielt JEDE Kampagne im Demo-
Konto (aktiv, pausiert oder entfernt) ausschliesslich auf 2276 (DE) -- der "all"-Fallback
greift im echten Datenbestand derzeit nie, bleibt aber fuer kuenftige AT/CH-Kampagnen bestehen.
"""

GEO_TARGET_TO_CHANNEL = {
    2276: "de",
    2040: "at",
    2756: "ch",
    2250: "fr",
}


def parse_geo_target_id(resource_name: str | None) -> int | None:
    """'geoTargetConstants/2276' -> 2276. None bei leerem/fehlendem Resource-Namen."""
    if not resource_name:
        return None
    try:
        return int(resource_name.rsplit("/", 1)[-1])
    except ValueError:
        return None


def resolve_campaign_channel(geo_target_ids) -> str:
    """Genau ein Treffer unter den de/at/ch-Geo-Targets -> dieser Kanal. Mehrere
    unterschiedliche Kanaele ODER keiner der drei bekannten Targets (z.B. weltweit, ein
    anderes Land, oder eine Kampagne ganz ohne Standortkriterium) -> 'all'."""
    matched = {GEO_TARGET_TO_CHANNEL[gid] for gid in geo_target_ids if gid in GEO_TARGET_TO_CHANNEL}
    if len(matched) == 1:
        return matched.pop()
    return "all"
