"""
Manueller Live-Test fuer Issue #152 -- kein Cronjob, kein @track(...). Verifiziert Auth +
Response-Form gegen die echte DataForSEO-API mit einem einzelnen, bewusst kleinen Call
(limit=5, Kosten ca. $0,0126). Aufruf: docker exec v2-dataforseo-pipeline python3
dataforseo_smoke_test.py [tenant] [target]
"""

import json
import sys

sys.path.insert(0, "/app_shared")
import tenant_config  # noqa: E402

from dataforseo_client import DataForSEOError, call, capped_limit, cost_of  # noqa: E402


def main(tenant: str = "demo", target: str = "example.de") -> None:
    creds = tenant_config.get_credential(tenant, "dataforseo")
    if not creds:
        print(f"[{tenant}] keine DataForSEO-Zugangsdaten hinterlegt, breche ab.")
        return

    tasks = [
        {
            "target": target,
            "location_name": "Germany",
            "language_name": "German",
            "limit": capped_limit(5),
        }
    ]

    try:
        resp = call(
            "dataforseo_labs/google/ranked_keywords/live",
            tasks,
            creds["login"],
            creds["password"],
            tenant=tenant,
        )
    except DataForSEOError as exc:
        print(f"[{tenant}] DataForSEO-Fehler: {exc}")
        return

    print(f"cost: {cost_of(resp)} USD, status: {resp.get('status_message')}")
    print(json.dumps(resp, indent=2, ensure_ascii=False)[:3000])


if __name__ == "__main__":
    args = sys.argv[1:]
    main(*args)
