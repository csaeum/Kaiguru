"""
Gemeinsamer DataForSEO-API-Client (Issue #152) -- Fundament fuer die schrittweise XOVI-Abloesung
(#153 eigene Domain-Rankings, #154 Sichtbarkeitsindex, #155 Konkurrenzanalyse, #156 Datenqualitaet).

DataForSEO-API-Vertrag (https://docs.dataforseo.com/): POST gegen
https://api.dataforseo.com/v3/{endpoint} mit HTTP Basic Auth (login/password) und einer JSON-Liste
von Task-Objekten als Body. Response hat eine zweistufige status_code/status_message-Huelle:
einmal auf oberster Ebene (echter API-Fehler, z.B. Auth) und einmal pro Task (einzelner Task
fehlgeschlagen, Rest der Response bleibt gueltig).
"""

import sys

import requests

sys.path.insert(0, "/app_shared")
import dataforseo_raw  # noqa: E402
import tenant_config  # noqa: E402

_BASE_URL = "https://api.dataforseo.com/v3"
_OK_STATUS = 20000


class DataForSEOError(Exception):
    """Echter API-Fehler auf oberster Ebene (z.B. Auth, ungueltiger Endpoint)."""


def _store_raw(tenant: str, endpoint: str, tasks: list[dict], data: dict) -> None:
    """Eigene Connection (Issue #353), damit ein Rollback des Aufrufers die bezahlte Antwort nicht
    verwirft. Best effort: Ein Speicherfehler darf die bereits gelieferten Daten nicht verwerfen."""
    try:
        conn = tenant_config.connect()
        try:
            dataforseo_raw.store_response(conn, tenant, endpoint, tasks, data)
        finally:
            conn.close()
    except Exception as exc:
        print(f"[dataforseo] FEHLER: Rohantwort nicht gespeichert ({endpoint}): {exc}")


def call(
    endpoint: str,
    tasks: list[dict],
    login: str,
    password: str,
    *,
    tenant: str,
    cost_callback=None,
) -> dict:
    """POST gegen einen DataForSEO-Endpoint. Wirft DataForSEOError nur bei einem Fehler auf
    oberster Ebene. Fehler innerhalb einzelner Tasks (tasks[].status_code != 20000) werden NICHT
    geworfen, nur geloggt -- Agent-Pipeline-Konvention "best effort, nie hart abbrechen"
    (analog agents/agent2/xovi.py).

    tenant (Issue #353): Pflichtangabe, jede bezahlte Antwort wird diesem Mandanten zugeordnet und
    vollstaendig gespeichert. cost_callback (Issue #195): optionaler Callback, der nach einem erfolgreichen Call mit den
    tatsaechlichen Kosten (float, USD) aufgerufen wird. Zentraler Erfassungspunkt fuer alle
    Call-Sites in diesem Container -- dieses Modul importiert bewusst keine DB-Anbindung selbst
    (Pipelines- und Agent-Container haben unterschiedliche DB-Verbindungswege, siehe
    docs/), der Callback kapselt das beim jeweiligen Aufrufer."""
    resp = requests.post(
        f"{_BASE_URL}/{endpoint}",
        auth=(login, password),
        json=tasks,
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    _store_raw(tenant, endpoint, tasks, data)

    if data.get("status_code") != _OK_STATUS:
        raise DataForSEOError(data.get("status_message", "unbekannter DataForSEO-Fehler"))

    for task in data.get("tasks") or []:
        if task.get("status_code") != _OK_STATUS:
            print(f"[dataforseo] Task-Fehler ({endpoint}): {task.get('status_message')}")

    if cost_callback is not None:
        cost_callback(cost_of(data))

    return data


def cost_of(response: dict) -> float:
    """Realer Preis des Calls laut DataForSEO-Response (kein eigenes Preisschema noetig --
    DataForSEO rechnet den tatsaechlichen Preis pro Call in der Antwort selbst zurueck)."""
    return float(response.get("cost", 0.0))


def capped_limit(requested: int, hard_cap: int = 1000) -> int:
    """Kosten-Guardrail (#152-Akzeptanzkriterium): `limit` ist im DataForSEO-Request ein echter
    Gesamt-Deckel, KEIN Pagination-Parameter. Beim V1-XOVI-Aufbau wurde ein `limit`-Parameter
    versehentlich als Seitengroesse behandelt und hat das Kostenlimit ausgehebelt (siehe
    docs/, XOVI-Abschnitt) -- jeder Aufrufer MUSS diese Funktion nutzen statt
    selbst zu paginieren."""
    return max(0, min(requested, hard_cap))
