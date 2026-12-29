"""
Agent 3 – Dify-Workflow-Wrapper.
Ruft den konfigurierten Dify-Workflow (Mistral) auf und liefert geparsten JSON-Output.
"""

import json
import logging
import os
import threading
import time

import httpx

log = logging.getLogger("agent3.dify")

DIFY_BASE = os.environ.get("DIFY_API_BASE", "http://v2-dify-api:5001/v1").rstrip("/")
DIFY_TIMEOUT = int(os.environ.get("DIFY_TIMEOUT", "300"))
RATE_LIMIT_RETRY_DELAY = int(os.environ.get("DIFY_RATE_LIMIT_RETRY_DELAY", "15"))

# Mistral-Limit fuer mistral-large: 0.07 Anfragen/Sekunde (~14s/Call). Agent 3 feuert
# bei Social-Varianten bis zu 6 Calls in schneller Folge ab, was das Limit reproduzierbar
# beim letzten Call triggert. Erzwinge daher einen Mindestabstand zwischen Dify-Calls,
# prozessweit und thread-safe (FastAPI BackgroundTasks laufen im Threadpool).
MIN_CALL_INTERVAL = float(os.environ.get("DIFY_MIN_CALL_INTERVAL", "5"))
_pace_lock = threading.Lock()
_next_call_at = 0.0


def _throttle() -> None:
    global _next_call_at
    with _pace_lock:
        now = time.monotonic()
        wait = _next_call_at - now
        if wait > 0:
            time.sleep(wait)
            now = time.monotonic()
        _next_call_at = now + MIN_CALL_INTERVAL


def call_workflow(system_prompt: str, user_prompt: str, _retry: bool = True) -> dict:
    """
    Ruft den Dify-Workflow auf und gibt die rohe API-Antwort zurück.
    Wirft httpx.HTTPError oder ValueError bei Fehler.
    """
    _throttle()

    api_key = os.environ["DIFY_API_KEY"]
    url = f"{DIFY_BASE}/workflows/run"

    payload = {
        "inputs": {
            "system_prompt": system_prompt,
            "user_prompt": user_prompt,
        },
        "response_mode": "blocking",
        "user": "agent3-content-creator",
    }

    log.debug("Dify POST %s (system=%d chars, user=%d chars)", url, len(system_prompt), len(user_prompt))

    with httpx.Client(timeout=DIFY_TIMEOUT) as client:
        resp = client.post(
            url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        resp.raise_for_status()

    data = resp.json()
    run_data = data.get("data") or {}

    if run_data.get("status") != "succeeded":
        error = run_data.get("error") or data
        # Sicherheitsnetz falls trotz Drosselung ein Rate-Limit durchschlaegt
        # (z.B. gleichzeitige Aufrufe anderer Tenants/Agenten auf demselben Mistral-Konto).
        if _retry and "rate_limited" in str(error).lower():
            log.warning("Dify-Workflow rate-limited, retry nach %ds: %s", RATE_LIMIT_RETRY_DELAY, error)
            time.sleep(RATE_LIMIT_RETRY_DELAY)
            return call_workflow(system_prompt, user_prompt, _retry=False)
        raise ValueError(f"Dify-Workflow fehlgeschlagen: status={run_data.get('status')} error={error}")

    return data


def parse_llm_json(dify_response: dict) -> dict:
    """
    Extrahiert und parst den JSON-Output des LLM aus der Dify-Antwort.
    Toleriert Markdown-Codeblöcke (```json ... ```) um den JSON herum.
    """
    run_data = dify_response.get("data") or {}
    raw = (run_data.get("outputs") or {}).get("result") or ""
    text = raw.strip()

    # Markdown-Codeblock entfernen
    if text.startswith("```"):
        text = text.strip("`")
        if text[:4].lower() == "json":
            text = text[4:]
        text = text.strip()

    # Erstes { ... letztes } extrahieren (LLM schreibt manchmal Text davor/dahinter)
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"Kein JSON-Objekt im LLM-Output gefunden. Raw: {raw[:300]!r}")

    # strict=False: LLM-Output enthaelt teils unescapte Steuerzeichen (z.B. rohe
    # Zeilenumbrueche) in JSON-Strings, was der RFC-8259-strikte Parser ablehnt.
    return json.loads(text[start : end + 1], strict=False)


def get_run_meta(dify_response: dict) -> tuple[str | None, int | None]:
    """Gibt (workflow_run_id, tokens_completion) aus der Dify-Antwort zurück."""
    run_data = dify_response.get("data") or {}
    run_id = dify_response.get("workflow_run_id") or run_data.get("id")
    tokens = run_data.get("total_tokens")
    return run_id, tokens
