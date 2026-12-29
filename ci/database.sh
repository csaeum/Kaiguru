#!/usr/bin/env bash
# Checks shared by the Forgejo and the GitHub workflows. Run from the repository root:
#   bash ci/database.sh <step>
set -eo pipefail

step="${1:?usage: database.sh <step>}"
case "$step" in
entrypoint)
    set -e
    NAME="ci-pg-entry-${GITHUB_RUN_ID:-local}"
    docker create --name "$NAME" \
      -e POSTGRES_USER=seo_dwh -e POSTGRES_PASSWORD=ci_test_only -e POSTGRES_DB=seo_warehouse \
      pgvector/pgvector:pg18 > /dev/null
    docker cp core/init/. "$NAME":/docker-entrypoint-initdb.d/
    docker start "$NAME" > /dev/null
    ok=0
    for i in $(seq 1 120); do
      if [ "$(docker inspect -f '{{.State.Status}}' "$NAME")" != "running" ]; then break; fi
      if docker logs "$NAME" 2>&1 | grep -q "PostgreSQL init process complete"; then ok=1; break; fi
      sleep 2
    done
    if [ "$ok" != 1 ]; then
      echo "Init ist nicht durchgelaufen:"; docker logs "$NAME" 2>&1 | tail -30; exit 1
    fi
    ran=$(docker logs "$NAME" 2>&1 | grep -c "running /docker-entrypoint-initdb.d/.*\.sql")
    expected=$(ls core/init/*.sql | wc -l)
    if [ "$ran" != "$expected" ]; then
      echo "Nur $ran von $expected Dateien gelaufen"; exit 1
    fi
    echo "OK: alle $expected Dateien liefen beim ersten Start ohne Passwort-Variablen durch"
    ;;
apply)
    set -e
    NAME="ci-pg-${GITHUB_RUN_ID:-local}"
    docker run -d --name "$NAME" \
      -e POSTGRES_USER=seo_dwh -e POSTGRES_PASSWORD=ci_test_only -e POSTGRES_DB=seo_warehouse \
      pgvector/pgvector:pg18

    # Bewusst eine echte Query gegen die Zieldatenbank statt pg_isready: der offizielle
    # Postgres-Entrypoint startet den Server erst temporaer nur auf dem Unix-Socket, um
    # initdb/CREATE DATABASE/Init-Skripte auszufuehren, und erst danach final. In dieser
    # ersten Phase antwortet pg_isready bereits mit "accepting connections", waehrend
    # seo_warehouse noch gar nicht existiert -- die Warteschleife bricht dann zu frueh ab
    # und die erste Migration scheitert mit 'database "seo_warehouse" does not exist'
    # (live so passiert, PR #287, 2026-09-17: Abbruch 2,4s nach Containerstart). Lokal mit
    # demselben Image nicht reproduzierbar (5/5 Laeufe sauber) -- unter Last des Runners
    # mit mehreren parallelen Jobs trifft das Zeitfenster aber offenbar zu. "SELECT 1"
    # gegen seo_warehouse prueft genau die Bedingung, die der Job tatsaechlich braucht.
    for i in $(seq 1 30); do
      docker exec "$NAME" psql -U seo_dwh -d seo_warehouse -c "SELECT 1" > /dev/null 2>&1 && break
      sleep 2
    done

    for f in core/init/*.sql; do
      echo "=== $f ==="
      docker exec -i "$NAME" psql -v ON_ERROR_STOP=1 \
        -v n8n_app_db_password="'ci_test_only'" \
        -v cf_review_password="'ci_test_only'" \
        -v cf_app_password="'ci_test_only'" \
        -U seo_dwh -d seo_warehouse < "$f"
    done
    echo "OK: alle $(ls core/init/*.sql | wc -l) Migrationen auf frischer Instanz durchgelaufen"
    ;;
live)
    set -e
    NAME="ci-pg-${GITHUB_RUN_ID:-local}"
    # docker:27-cli is Alpine and has no bash, deploy/migrate.sh needs it.
    if command -v apk >/dev/null; then apk add --no-cache bash >/dev/null; fi
    q() { docker exec -i "$NAME" psql -v ON_ERROR_STOP=1 -U seo_dwh -d seo_warehouse -qAt "$@"; }
    targets() { q -c "SELECT string_agg(dwh_schema, ',' ORDER BY dwh_schema) FROM shared.migration_targets()"; }

    # Vor der Vorlage sind die initialen Schemas das einzige Migrationsziel.
    [ "$(targets)" = "demo" ]

    docker exec -i "$NAME" bash -s < deploy/build-tenant-template.sh
    [ "$(targets)" = "demo,tenant_template" ]

    # Ein zweiter Lauf ohne --rebuild muss scheitern, mit --rebuild klappt er.
    if docker exec -i "$NAME" bash -s < deploy/build-tenant-template.sh > /dev/null 2>&1; then
      echo "Zweiter Lauf ohne --rebuild haette scheitern muessen"; exit 1
    fi
    docker exec -i "$NAME" bash -s -- --rebuild < deploy/build-tenant-template.sh

    docker exec -i "$NAME" bash -s -- --drop-reference < deploy/build-tenant-template.sh
    [ "$(targets)" = "tenant_template" ]

    export PSQL_CMD="docker exec -i $NAME psql -U seo_dwh -d seo_warehouse"
    bash deploy/migrate.sh --baseline
    bash deploy/migrate.sh | grep -q "Nothing to do"
    echo "OK: Vorlage gebaut, initiale Schemas entfernt, Migrationen eingetragen"

    # Issue #505: the app runs as cf_review in production, a missing SELECT shows up nowhere else
    # (DDEV and CI use a superuser). Every table and view of the DWH schemas must be readable.
    missing=$(q -c "SELECT n.nspname || '.' || c.relname
                      FROM shared.migration_targets() t
                      JOIN pg_namespace n ON n.nspname = t.dwh_schema
                      JOIN pg_class c ON c.relnamespace = n.oid AND c.relkind IN ('r', 'v', 'm', 'p')
                     WHERE NOT has_table_privilege('cf_review', c.oid, 'SELECT')
                     ORDER BY 1")
    if [ -n "$missing" ]; then
      echo "cf_review hat kein SELECT auf:"; echo "$missing"; exit 1
    fi
    echo "OK: cf_review liest alle Tabellen und Views der DWH-Schemas"

    # Issue #532: alert queries of the n8n workflow, run as n8n_app with two tenants.
    docker exec -i "$NAME" psql -v ON_ERROR_STOP=1 -U seo_dwh -d seo_warehouse -q < ci/test_alerts.sql
    echo "OK: Alarmfunktionen"

    # Trash cleanup over all tenants: setup and checks surround the real cron script.
    cat ci/test_trash_setup.sql core/cron/trash-cleanup-delete.sql ci/test_trash_assert.sql \
      | docker exec -i "$NAME" psql -v ON_ERROR_STOP=1 -U seo_dwh -d seo_warehouse -q
    echo "OK: Papierkorb-Bereinigung"

    # Issue #487: the backup and disk check jobs, run like Ofelia does. The restore test itself needs
    # host paths and runs on the server (deploy/restore-test.sh).
    docker exec "$NAME" mkdir /backups
    docker cp core/cron "$NAME":/cron
    docker exec "$NAME" bash /cron/db-backup.sh
    docker exec "$NAME" bash -c 'cd /backups/daily/* && sha256sum --quiet -c SHA256SUMS && test -s seo_warehouse.dump'
    docker exec -e DISK_ALERT_PERCENT=101 "$NAME" bash /cron/disk-check.sh
    if docker exec -e DISK_ALERT_PERCENT=0 "$NAME" bash /cron/disk-check.sh; then
      echo "disk-check meldet eine volle Platte nicht"; exit 1
    fi
    state=$(q -c "SELECT string_agg(job_name || '=' || status, ',' ORDER BY job_name)
                    FROM shared.cf_cron_status WHERE job_name IN ('db-backup', 'disk-check')")
    [ "$state" = "db-backup=success,disk-check=error" ] || { echo "Unerwarteter Status: $state"; exit 1; }
    echo "OK: Sicherung und Speicherplatz-Pruefung"
    ;;
cleanup)
    docker rm -f -v "ci-pg-${GITHUB_RUN_ID:-local}" || true
    docker rm -f -v "ci-pg-entry-${GITHUB_RUN_ID:-local}" || true
    ;;
*)
    echo "Unknown step: $step" >&2
    exit 2
    ;;
esac
