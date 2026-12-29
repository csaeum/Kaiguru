#!/usr/bin/env bash
# Spielt core/init/*.sql in eine frische lokale Datenbank ein, wie der CI-Job migrations-fresh-bootstrap.
#
# Nur für die lokale DDEV-Datenbank und die Wegwerf-Datenbank der CI. Läuft nichts, wenn das
# Schema schon da ist. Aufruf: ddev exec tools/schema_laden.sh
set -euo pipefail

cd "$(dirname "$0")/.."
INIT_DIR="${INIT_DIR:-/kaiguru-init}"
ADMIN_USER="${ADMIN_USER:-db}"
ADMIN_DB="${ADMIN_DB:-db}"
export PGHOST="${PGHOST:-db}"
export PGPASSWORD="${PGPASSWORD:-db}"

psql -v ON_ERROR_STOP=1 -qAt -U "$ADMIN_USER" -d "$ADMIN_DB" <<'SQL'
SELECT 'CREATE ROLE seo_dwh SUPERUSER LOGIN PASSWORD ''seo_dwh'''
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'seo_dwh') \gexec
SELECT 'CREATE DATABASE seo_warehouse OWNER seo_dwh'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'seo_warehouse') \gexec
SQL

export PGPASSWORD="${SEO_DWH_PASSWORD:-seo_dwh}"

if [ "$(psql -qAt -U seo_dwh -d seo_warehouse -c "SELECT to_regclass('shared.tenants') IS NOT NULL")" = "t" ]; then
    echo "Schema ist bereits vorhanden."
    exit 0
fi

for file in "$INIT_DIR"/*.sql; do
    psql -v ON_ERROR_STOP=1 -q \
        -v n8n_app_db_password="'local_only'" \
        -v cf_review_password="'local_only'" \
        -v cf_app_password="'local_only'" \
        -U seo_dwh -d seo_warehouse -f "$file" >/dev/null
done
echo "Schema eingespielt."
