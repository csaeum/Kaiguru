"""Gemeinsame DataForSEO-Kostenerfassung (Issue #195): EZB-Tageskurs-Cache (shared.
ecb_exchange_rates) + Kosten-Persistierung (shared.dataforseo_api_costs).

Nutzt nur die Python-Standardbibliothek (urllib statt requests/httpx), damit dieses Modul
unveraendert sowohl von den Pipelines-Containern (haben requests) als auch von Agent 2 (hat
weder requests noch dieses Modul bisher gemountet) importiert werden kann -- gleiches
Mount-Muster wie url_utils.py (Issue #178, siehe docs/).

Alle Funktionen nehmen eine bereits offene psycopg2-Connection entgegen (kein eigenes
Connect-Handling) -- Pipelines nutzen tenant_config.connect(), Agent 2 seine eigene
_connect()-Funktion (agents/agent2/db.py), beide verbinden zur selben Postgres-Instanz, in der
auch das 'shared'-Schema liegt."""

import json
from datetime import date, datetime, timezone
from urllib.parse import urlencode
from urllib.request import Request, urlopen

_FRANKFURTER_URL = "https://api.frankfurter.app/{date}"


def _fetch_ecb_rate(rate_date: date) -> float:
    """Holt den EZB-Referenzkurs USD->EUR fuer ein Datum von frankfurter.app (kostenlos, kein
    API-Key, basiert direkt auf EZB-Daten). An Wochenenden/Feiertagen liefert die EZB den
    zuletzt gueltigen Kurs zurueck, frankfurter.app reicht das unveraendert durch.

    Braucht zwingend einen Browser-artigen User-Agent -- live verifiziert (Issue #195):
    urllibs Default-User-Agent ("Python-urllib/3.x") wird von frankfurter.app mit 403 Forbidden
    abgewiesen (nach einem 302-Redirect), ein gesetzter User-Agent-Header behebt es."""
    url = f"{_FRANKFURTER_URL.format(date=rate_date.isoformat())}?{urlencode({'from': 'USD', 'to': 'EUR'})}"
    req = Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; Kaiguru-CostTracking/1.0)"})
    # URL is the fixed frankfurter.app https endpoint plus an ISO date.
    # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
    with urlopen(req, timeout=10) as resp:
        data = json.load(resp)
    return float(data["rates"]["EUR"])


def get_eur_rate(conn, rate_date: date) -> float | None:
    """Liest den EZB-Tageskurs aus dem DB-Cache, holt ihn bei fehlendem Eintrag von
    frankfurter.app nach und cached ihn dauerhaft -- vermeidet einen externen HTTP-Call pro
    einzelnem DataForSEO-Call.

    Ist frankfurter.app nicht erreichbar (Netzwerkfehler, 403/5xx, Timeout): faellt auf den
    zuletzt gecachten Kurs zurueck (beliebiges frueheres Datum), statt zu scheitern -- passend
    zum eigenen Verhalten der EZB selbst, die an Wochenenden/Feiertagen ebenfalls den letzten
    gueltigen Kurs weiterfuehrt. Nur wenn ueberhaupt noch nie ein Kurs gecacht wurde (allererster
    Call nach Deployment UND frankfurter.app gleichzeitig down), gibt es keinen sinnvollen
    Rueckfallwert -- dann None statt einer erfundenen 0 (0 wuerde cost_eur=0 vortaeuschen)."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT usd_eur_rate FROM shared.ecb_exchange_rates WHERE rate_date = %s",
            (rate_date,),
        )
        row = cur.fetchone()
        if row:
            return float(row[0])

        try:
            rate = _fetch_ecb_rate(rate_date)
        except Exception as exc:
            cur.execute(
                "SELECT rate_date, usd_eur_rate FROM shared.ecb_exchange_rates " "ORDER BY rate_date DESC LIMIT 1"
            )
            fallback = cur.fetchone()
            if not fallback:
                print(
                    f"[cost_tracking] EZB-Kurs nicht abrufbar ({exc}) und kein gecachter "
                    "Kurs vorhanden -- Kosten fuer diesen Call werden NICHT persistiert."
                )
                return None
            print(
                f"[cost_tracking] EZB-Kurs fuer {rate_date} nicht abrufbar ({exc}), "
                f"nutze letzten bekannten Kurs vom {fallback[0]} ({fallback[1]})."
            )
            return float(fallback[1])

        cur.execute(
            "INSERT INTO shared.ecb_exchange_rates (rate_date, usd_eur_rate) VALUES (%s, %s) "
            "ON CONFLICT (rate_date) DO NOTHING",
            (rate_date, rate),
        )
    conn.commit()
    return rate


def record_dataforseo_cost(conn, tenant_slug: str, call_type: str, cost_usd: float) -> None:
    """Persistiert einen DataForSEO-API-Call mit tatsaechlichen Kosten in USD + EUR (Issue #195).
    Kein-Op bei cost_usd == 0 -- ein fehlgeschlagener Call mit ungueltigem Request-Schema ist laut
    DataForSEO kostenlos (siehe docs/, DataForSEO-Abschnitt zu llm_mentions),
    solche Zeilen wuerden die Kostenuebersicht nur unnoetig fuellen. eur_rate/cost_eur werden
    zum Zeitpunkt DIESES Calls berechnet und fest gespeichert, nicht nachtraeglich mit einem
    spaeteren Kurs neu berechnet.

    Faengt JEDE Ausnahme ab und loggt nur (Issue #195-Nachtrag, live gefunden 2026-08-24): ohne
    dieses Netz liess ein 403 von frankfurter.app ueber den ungeschuetzten cost_callback in
    dataforseo_client.py::call() den KOMPLETTEN DataForSEO-Call scheitern, obwohl die eigentlichen
    Daten schon erfolgreich da waren -- widerspricht der in call() selbst dokumentierten
    Konvention "best effort, nie hart abbrechen". Eine fehlgeschlagene Kostenerfassung darf nie
    wichtiger sein als die Daten, die sie eigentlich nur begleitet.

    Wenn get_eur_rate() None liefert (weder Cache noch EZB erreichbar, praktisch nur beim
    allerersten Call denkbar): Zeile wird TROTZDEM angelegt, mit eur_rate=1.0 (1:1-Platzhalter,
    kein erfundener 0-Wert -- der wuerde die realen USD-Kosten verschleiern) und
    eur_rate_estimated=true, statt den Call stillschweigend aus der Kostenuebersicht zu lassen
    (Nutzer-Feedback #195). UI zeigt bei eur_rate_estimated ein Badge, analog zum bestehenden
    "≈ geschätzt"-Muster fuer DataForSEO-Schaetzwerte (Issue #164)."""
    if not cost_usd:
        return
    try:
        now = datetime.now(timezone.utc)
        rate = get_eur_rate(conn, now.date())
        estimated = rate is None
        if estimated:
            rate = 1.0
        cost_eur = round(cost_usd * rate, 4)  # type: ignore[operator]  # see #345
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO shared.dataforseo_api_costs "
                "(tenant_slug, call_type, cost_usd, eur_rate, cost_eur, called_at, "
                " eur_rate_estimated) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (tenant_slug, call_type, cost_usd, rate, cost_eur, now, estimated),
            )
        conn.commit()
    except Exception as exc:
        print(f"[cost_tracking] Kostenerfassung fehlgeschlagen ({tenant_slug}/{call_type}): {exc}")
