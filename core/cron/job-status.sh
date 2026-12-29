# Sourced by the cron scripts in this folder: runs a job and records its state in shared.cf_cron_status,
# so the status page and the alarm mails (shared.due_alerts) see it like every pipeline job.

_status_sql() {
    psql -v ON_ERROR_STOP=1 -q -U "$POSTGRES_USER" -d "$POSTGRES_DB" "$@"
}

# Usage: run_job <job_name> <label> <ofelia schedule> <function>
run_job() {
    local job="$1" label="$2" schedule="$3" fn="$4" output rc status started=$SECONDS

    _status_sql -v job="$job" -v label="$label" -v schedule="$schedule" <<'SQL' || echo "status 'running' not written" >&2
INSERT INTO shared.cf_cron_status (job_name, label, schedule, status, started_at, finished_at, updated_at)
VALUES (:'job', :'label', :'schedule', 'running', clock_timestamp(), NULL, clock_timestamp())
ON CONFLICT (job_name) DO UPDATE SET
    label = excluded.label, schedule = excluded.schedule, status = 'running',
    started_at = clock_timestamp(), finished_at = NULL, last_error = NULL, updated_at = clock_timestamp();
SQL

    # No "if fn; then": bash would switch off "set -e" inside the function.
    set +e
    output="$(set -eo pipefail; "$fn" 2>&1)"
    rc=$?
    set -e
    printf '%s\n' "$output"

    status=success
    [ "$rc" -eq 0 ] || status=error
    _status_sql -v job="$job" -v status="$status" -v seconds="$((SECONDS - started))" \
        -v error="$([ "$rc" -eq 0 ] || printf '%s' "$output" | tail -n 3 | tail -c 1000)" <<'SQL' || echo "status '$status' not written" >&2
UPDATE shared.cf_cron_status
   SET status = :'status', finished_at = clock_timestamp(), last_error = nullif(:'error', ''),
       last_duration_seconds = :seconds, updated_at = clock_timestamp()
 WHERE job_name = :'job';
SQL
    return "$rc"
}
