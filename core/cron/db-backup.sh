#!/usr/bin/env bash
# Nightly logical backup of every database and of the roles (Issue #487). Runs inside v2-postgres.
# Layout: /backups/daily/YYYY-MM-DD and /backups/monthly/YYYY-MM, each with globals.sql, one
# <database>.dump per database (custom format) and SHA256SUMS. Restore test: deploy/restore-test.sh.
set -euo pipefail
. "$(dirname "$0")/job-status.sh"

BACKUP_ROOT="${BACKUP_ROOT:-/backups}"
KEEP_DAILY=14
KEEP_MONTHLY=6

# Removes all but the newest <keep> folders. The names are dates, so they sort by age.
prune() {
    local keep="$1"
    shift
    [ "$#" -le "$keep" ] && return 0
    rm -rf -- "${@:1:$(($# - keep))}"
}

backup() {
    # globals.sql holds the password hashes of the roles.
    umask 077
    mkdir -p "$BACKUP_ROOT/daily" "$BACKUP_ROOT/monthly"
    exec 9>"$BACKUP_ROOT/.lock"
    flock -n 9 || { echo "Eine andere Sicherung läuft noch"; return 1; }

    local day month partial databases db
    day="$(date -u +%F)"
    month="${day:0:7}"
    partial="$BACKUP_ROOT/.partial"
    rm -rf -- "$partial" "$partial-month"
    mkdir "$partial"

    pg_dumpall -U "$POSTGRES_USER" -l "$POSTGRES_DB" --globals-only -f "$partial/globals.sql"
    databases="$(psql -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
        -c 'SELECT datname FROM pg_database WHERE NOT datistemplate AND datallowconn ORDER BY datname')"
    for db in $databases; do
        pg_dump -U "$POSTGRES_USER" -Fc -f "$partial/$db.dump" "$db"
        # A truncated dump has no readable table of contents.
        pg_restore -l "$partial/$db.dump" >/dev/null
    done
    (cd "$partial" && sha256sum globals.sql ./*.dump >SHA256SUMS)

    # Only a complete backup replaces the one of the same day.
    rm -rf -- "${BACKUP_ROOT:?}/daily/$day"
    mv "$partial" "$BACKUP_ROOT/daily/$day"
    if [ ! -d "$BACKUP_ROOT/monthly/$month" ]; then
        cp -al "$BACKUP_ROOT/daily/$day" "$partial-month"
        mv "$partial-month" "$BACKUP_ROOT/monthly/$month"
    fi

    prune "$KEEP_DAILY" "$BACKUP_ROOT"/daily/????-??-??
    prune "$KEEP_MONTHLY" "$BACKUP_ROOT"/monthly/????-??
    echo "Gesichert: $(echo $databases) ($(du -sh --apparent-size "$BACKUP_ROOT/daily/$day" | cut -f1))"
}

run_job db-backup 'Datenbank-Sicherung (täglich)' '0 30 1 * * *' backup
