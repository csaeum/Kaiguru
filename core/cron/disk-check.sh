#!/usr/bin/env bash
# Reports a nearly full disk through the cron alarm (Issue #487). Runs inside v2-postgres: the data
# directory is a bind mount from the root disk of the host, /backups may be a disk of its own.
set -euo pipefail
. "$(dirname "$0")/job-status.sh"

check() {
    local limit="${DISK_ALERT_PERCENT:-85}" full="" path percent
    for path in ${DISK_CHECK_PATHS:-/var/lib/postgresql /backups}; do
        percent="$(df -P "$path" | awk 'NR == 2 { sub("%", "", $5); print $5 }')"
        echo "$path: $percent % belegt"
        if [ "$percent" -ge "$limit" ]; then
            full="$full $path ($percent %)"
        fi
    done
    [ -z "$full" ] || { echo "Speicherplatz knapp (Grenze $limit %):$full"; return 1; }
}

run_job disk-check 'Speicherplatz-Prüfung (stündlich)' '0 15 * * * *' check
