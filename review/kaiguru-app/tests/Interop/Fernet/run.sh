#!/usr/bin/env bash
# Fernet interop test PHP <-> Python (issue #337, step 0).
# Uses a throwaway key; never touches real credentials or the database.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
app="$(cd "$here/../../.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

PHP_IMAGE="${PHP_IMAGE:-php:8.4-cli}"
PY_IMAGE="${PY_IMAGE:-python:3.12-slim}"
# Same pin as review/cf-review/requirements.txt
CRYPTOGRAPHY_VERSION="50.0.2"

py() {
    docker run --rm -v "$here:/test:ro" -v "$work:/work" "$PY_IMAGE" \
        sh -c "pip install -q --disable-pip-version-check --root-user-action=ignore cryptography==$CRYPTOGRAPHY_VERSION && python3 -I /test/python_side.py $1 /work"
}

py make
docker run --rm -v "$app:/app:ro" -v "$work:/work" "$PHP_IMAGE" \
    php /app/tests/Interop/Fernet/php_side.php /app/src /work
py check
echo "Fernet interop: OK"
