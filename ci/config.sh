#!/usr/bin/env bash
# Checks shared by the Forgejo and the GitHub workflows. Run from the repository root:
#   bash ci/config.sh <step>
set -eo pipefail

step="${1:?usage: config.sh <step>}"
case "$step" in
json)
    set -e
    for f in n8n/workflows/*.json; do
      python3 -m json.tool "$f" > /dev/null || { echo "FEHLER: $f ist kein valides JSON"; exit 1; }
    done
    echo "OK: alle Workflow-JSONs valide"
    ;;
compose)
    set -e
    cp .env.example .env
    for f in core/docker-compose.yml pipelines/docker-compose.yml agents/docker-compose.yml review/docker-compose.yml; do
      echo "=== $f ==="
      docker compose -f "$f" config -q
    done
    echo "OK: alle Compose-Dateien valide"
    ;;
*)
    echo "Unknown step: $step" >&2
    exit 2
    ;;
esac
