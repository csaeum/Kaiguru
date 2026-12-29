"""Vollstaendige DataForSEO-Antworten speichern (Issue #353).

Jede bezahlte Antwort landet unveraendert in shared.dataforseo_raw_responses. So kosten neue
Auswertungen spaeter keinen neuen Abruf. Nur Standardbibliothek, gleiches Muster wie
cost_tracking.py: Der Aufrufer reicht eine offene psycopg2-Connection herein, damit Pipelines,
Agent 2 und cf-review denselben Code nutzen koennen.
"""

import json
import re

# Postgres jsonb rejects \u0000. An escaped backslash in front ("\\u0000") is plain text and stays.
_NUL_ESCAPE = re.compile(r"(?<!\\)((?:\\\\)*)\\u0000")


def to_jsonb_text(value: object) -> str:
    """JSON-Text, den Postgres als jsonb annimmt. Echte NUL-Zeichen aus fremden Webseiten fallen weg."""
    return _NUL_ESCAPE.sub(r"\1", json.dumps(value))


def store_response(conn, tenant: str, endpoint: str, tasks: list[dict], response: dict) -> None:
    """Schreibt eine bezahlte Antwort und committet sie sofort.

    Bewusst nur ab Kosten > 0: Fehlerantworten und die Sandbox kosten nichts und enthalten keine
    verwertbaren Daten. Der Aufrufer sollte eine eigene Connection nutzen, damit ein Rollback
    seines Laufs die bereits bezahlte Antwort nicht mit verwirft.
    """
    cost = float(response.get("cost") or 0.0)
    if cost <= 0:
        return
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO shared.dataforseo_raw_responses
                (tenant_slug, endpoint, request, response, cost_usd)
            VALUES (%s, %s, %s::jsonb, %s::jsonb, %s)
            """,
            (tenant, endpoint, to_jsonb_text(tasks), to_jsonb_text(response), cost),
        )
    conn.commit()
