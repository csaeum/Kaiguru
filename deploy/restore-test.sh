#!/usr/bin/env bash
# Restores a backup of core/cron/db-backup.sh into a throwaway Postgres container and checks that the
# stored tenant credentials can be decrypted (Issue #487). Nothing of the running system is changed.
# Usage: deploy/restore-test.sh [backup-directory]   (default: newest daily backup)
#
# Environment: BACKUP_DIR, TENANT_CREDENTIALS_ENCRYPTION_KEY (default: from .env), RESTORE_PG_IMAGE,
# RESTORE_PYTHON_IMAGE (needs "cryptography", default: image of v2-shopware-pipeline).
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"

root="${BACKUP_DIR:-/mnt/docker/SEO-CF-v2/backups}"
if [ -n "${1:-}" ]; then
    backup="$1"
else
    backups=("$root"/daily/????-??-??)
    backup="${backups[-1]}"
fi
[ -f "$backup/SHA256SUMS" ] || { echo "No backup found in $backup" >&2; exit 1; }
backup="$(realpath "$backup")"
echo "Backup: $backup"
(cd "$backup" && sha256sum --quiet -c SHA256SUMS)

name="kaiguru-restore-test-$$"
trap 'docker rm -f -v "$name" >/dev/null 2>&1 || true' EXIT
started=$SECONDS
# A superuser that does not exist in the source, so globals.sql creates every role without conflicts.
POSTGRES_PASSWORD="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')" docker run -d --name "$name" --network none \
    -e POSTGRES_USER=restore_admin -e POSTGRES_PASSWORD -v "$backup:/restore:ro" \
    "${RESTORE_PG_IMAGE:-pgvector/pgvector:pg18}" >/dev/null

# TCP only answers once the init server of the entrypoint is gone.
for attempt in $(seq 60); do
    docker exec "$name" pg_isready -q -h 127.0.0.1 -U restore_admin && break
    [ "$attempt" = 60 ] && { docker logs "$name" >&2; exit 1; }
    sleep 1
done

sql() {
    docker exec "$name" psql -v ON_ERROR_STOP=1 -U restore_admin "$@"
}

sql -d postgres -q -o /dev/null -f /restore/globals.sql
for dump in "$backup"/*.dump; do
    db="$(basename "$dump" .dump)"
    create=(--create)
    [ "$db" = postgres ] && create=()
    docker exec "$name" pg_restore -U restore_admin -d postgres "${create[@]}" --exit-on-error "/restore/$db.dump"
    tables="$(sql -d "$db" -At -c "SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema')")"
    echo "Restored $db: $tables tables"
done

warehouse="${WAREHOUSE_DB:-seo_warehouse}"
echo "Tenants: $(sql -d "$warehouse" -At -c 'SELECT count(*) FROM shared.tenants')"

values="$(sql -d "$warehouse" -At -c "SELECT replace(encode(encrypted_value, 'base64'), E'\n', '') FROM shared.tenant_credentials")"
if [ -z "$values" ]; then
    echo "WARNING: no stored credentials, the encryption key was not checked"
else
    key="${TENANT_CREDENTIALS_ENCRYPTION_KEY:-}"
    if [ -z "$key" ] && [ -f "$repo/.env" ]; then
        key="$(sed -n 's/^TENANT_CREDENTIALS_ENCRYPTION_KEY=//p' "$repo/.env" | tail -n 1 | tr -d "\"'")"
    fi
    [ -n "$key" ] || { echo "TENANT_CREDENTIALS_ENCRYPTION_KEY is not set" >&2; exit 1; }
    image="${RESTORE_PYTHON_IMAGE:-$(docker inspect -f '{{.Config.Image}}' v2-shopware-pipeline)}"
    # Only counts are printed, never a value or the key.
    printf '%s\n' "$values" | TENANT_CREDENTIALS_ENCRYPTION_KEY="$key" docker run --rm -i --network none \
        -e TENANT_CREDENTIALS_ENCRYPTION_KEY --entrypoint python3 "$image" -c '
import base64, os, sys
from cryptography.fernet import Fernet, InvalidToken

fernet = Fernet(os.environ["TENANT_CREDENTIALS_ENCRYPTION_KEY"].encode())
ok = failed = 0
for line in sys.stdin:
    try:
        fernet.decrypt(base64.b64decode(line))
        ok += 1
    except InvalidToken:
        failed += 1
print(f"Credentials decrypted: {ok}, failed: {failed}")
sys.exit(1 if failed else 0)
'
fi
echo "Restore test passed in $((SECONDS - started)) s"
