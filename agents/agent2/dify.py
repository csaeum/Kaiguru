"""
Agent 2 – Dify-Workflow-Wrapper (Issue #110, Gap-Analyse-Stufe).
Ruft denselben generischen Dify-Workflow wie Agent 3 auf (nimmt beliebige system_prompt/
user_prompt-Paare entgegen, kein eigener neuer Workflow noetig) und liefert geparsten
JSON-Output. Identisch zu agents/agent3/dify.py -- bewusst dupliziert statt geteilt
(Projekt-Konvention: kleine Helfer pro Agent, kein gemeinsames Package).
"""

import json
import logging
import os
import threading
import time

import httpx

log = logging.getLogger("agent2.dify")

DIFY_BASE = os.environ.get("DIFY_API_BASE", "http://v2-dify-api:5001/v1").rstrip("/")
DIFY_TIMEOUT = int(os.environ.get("DIFY_TIMEOUT", "300"))
RATE_LIMIT_RETRY_DELAY = int(os.environ.get("DIFY_RATE_LIMIT_RETRY_DELAY", "15"))

# Siehe agents/agent3/dify.py -- Agent 2 ruft pro Konkurrent einen eigenen Gap-Analyse-Call
# ab (bis zu COMPETITOR_CRAWL_LIMIT Calls in Folge), was denselben Mistral-Rate-Limit
# reproduzierbar treffen kann. Gleiche Drosselung wie Agent 3.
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
        "user": "agent2-gap-analysis",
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

    if text.startswith("```"):
        text = text.strip("`")
        if text[:4].lower() == "json":
            text = text[4:]
        text = text.strip()

    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"Kein JSON-Objekt im LLM-Output gefunden. Raw: {raw[:300]!r}")

    return json.loads(text[start : end + 1], strict=False)
