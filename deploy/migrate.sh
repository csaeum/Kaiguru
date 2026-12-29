#!/usr/bin/env bash
# Shows and applies the migration files of core/init/ that ran on this database, Issue #321.
# rollout.sh never applies migrations (it aborts on new files), this script is the deliberate step.
#
# Usage: deploy/migrate.sh [--baseline | --apply]
#   (no option)  list the files that are not recorded in shared.schema_migrations yet
#   --apply      run those files in order, one by one, and record each. Stops at the first error.
#   --baseline   record all existing files as applied WITHOUT running them. For a database that was
#                built or migrated by hand before shared.schema_migrations existed (once per database).
#
# Environment:
#   PSQL_CMD   how to reach the database (default: docker exec -i v2-postgres psql -U seo_dwh -d seo_warehouse)
#   PSQL_VARS  extra psql options, e.g. "-v cf_review_password='...'" for old files that need passwords
#
# Files that touch tenant schemas must loop over shared.migration_targets() (docs/datamodel.md).
set -euo pipefail

cd "$(dirname "$0")/.."
PSQL_CMD="${PSQL_CMD:-docker exec -i v2-postgres psql -U seo_dwh -d seo_warehouse}"
PSQL_VARS="${PSQL_VARS:-}"

mode="list"
case "${1:-}" in
    "") ;;
    --apply) mode="apply" ;;
    --baseline) mode="baseline" ;;
    *) echo "Usage: deploy/migrate.sh [--baseline | --apply]" >&2; exit 2 ;;
esac

# shellcheck disable=SC2086
q() { $PSQL_CMD -v ON_ERROR_STOP=1 -qAt "$@"; }

[ "$(q -c "SELECT to_regclass('shared.schema_migrations') IS NOT NULL")" = "t" ] || {
    echo "shared.schema_migrations does not exist. Set up the database from core/init first." >&2
    exit 1
}

# Same order as docker-entrypoint-initdb.d. After 99- comes z01-, never 100- (docs/).
files="$(LC_ALL=C ls core/init/*.sql | xargs -n1 basename | LC_ALL=C sort)"
recorded="$(q -c "SELECT filename FROM shared.schema_migrations" | LC_ALL=C sort)"
pending="$(comm -23 <(printf '%s\n' "$files") <(printf '%s\n' "$recorded"))"

if [ "$mode" = "baseline" ]; then
    for f in $files; do
        q -c "INSERT INTO shared.schema_migrations (filename) VALUES ('$f') ON CONFLICT DO NOTHING"
    done
    echo "Baseline: $(printf '%s\n' "$files" | wc -l) files recorded as applied, none was run."
    exit 0
fi

if [ -z "$pending" ]; then
    echo "Nothing to do, all $(printf '%s\n' "$files" | wc -l) files are recorded."
    exit 0
fi

echo "Pending files:"
printf '  %s\n' $pending
[ "$mode" = "apply" ] || { echo "Run with --apply to execute them."; exit 0; }

for f in $pending; do
    echo "Applying $f ..."
    # shellcheck disable=SC2086
    $PSQL_CMD -v ON_ERROR_STOP=1 -q $PSQL_VARS < "core/init/$f" > /dev/null
    q -c "INSERT INTO shared.schema_migrations (filename) VALUES ('$f')"
done
echo "Done."
