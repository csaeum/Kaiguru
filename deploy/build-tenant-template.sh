#!/usr/bin/env bash
# Builds the clone template for new tenants (schemas tenant_template and tenant_template_cf), Issue #321.
#
# The template holds the table structure plus generic start data. The tenant wizard clones it, never a
# real tenant. It must run with an admin role (default seo_dwh): the web app role cf_review may not read
# every table of a real tenant, so it could not build the template itself.
#
# Usage on a host (psql and pg_dump come from the Postgres container, trust on the local socket):
#   docker exec -i v2-postgres bash -s -- [--rebuild] < deploy/build-tenant-template.sh
#   docker exec -i v2-postgres bash -s -- --drop-reference < deploy/build-tenant-template.sh
# Elsewhere (CI, DDEV): set PGHOST, PGUSER, PGPASSWORD, PGDATABASE and run the script directly.
#
#   (no option)       build the template, stop if it exists
#   --rebuild         drop the template and build it again (tenants already created are independent copies)
#   --drop-reference  drop the initial schemas demo and demo_cf of a FRESH database, so
#                     the wizard can create the tenant "demo" itself. Refuses unless the template
#                     exists, demo is not a registered tenant and the schemas hold no real data.
#
# Environment: SOURCE_DWH / SOURCE_CF (default demo / demo_cf), PGUSER (default seo_dwh),
# PGDATABASE (default seo_warehouse), TEMPLATE_READER (default cf_review, role that may read the template).
set -euo pipefail

SOURCE_DWH="${SOURCE_DWH:-demo}"
SOURCE_CF="${SOURCE_CF:-demo_cf}"
TEMPLATE_READER="${TEMPLATE_READER:-cf_review}"
export PGUSER="${PGUSER:-seo_dwh}"
export PGDATABASE="${PGDATABASE:-seo_warehouse}"
# DROP SCHEMA ... CASCADE otherwise prints one NOTICE per dropped table.
export PGOPTIONS="${PGOPTIONS:-} -c client_min_messages=warning"

TEMPLATE_DWH="tenant_template"
TEMPLATE_CF="tenant_template_cf"

# Tables whose rows become the start data of every new tenant. Everything else stays empty.
#   prompt_texts, field_blocklist, cf_crawl_selectors: all rows
#   field_templates: only the defaults (erlebniswelt = ''), never templates discovered in a real shop
#   market_profiles: without the glossary (market words belong to the customer)
#   cf_locale_map: without the Shopware language id (it belongs to the shop of the real tenant)

mode="build"
for arg in "$@"; do
    case "$arg" in
        --rebuild) mode="rebuild" ;;
        --drop-reference) mode="drop-reference" ;;
        -h|--help) echo "Usage: build-tenant-template.sh [--rebuild | --drop-reference] (see the header of the script)"; exit 0 ;;
        *) echo "Unknown option: $arg" >&2; exit 2 ;;
    esac
done

for name in "$SOURCE_DWH" "$SOURCE_CF" "$TEMPLATE_READER"; do
    [[ "$name" =~ ^[a-z_][a-z0-9_]*$ ]] || { echo "Not a plain identifier: $name" >&2; exit 2; }
done

q() { psql -v ON_ERROR_STOP=1 -qAt "$@"; }
# A failed query must not look like "schema missing", so the connection is checked once up front.
q -c "SELECT 1" > /dev/null || { echo "No connection as $PGUSER to $PGDATABASE (see PGHOST, PGUSER, PGPASSWORD)." >&2; exit 1; }
schema_exists() { [ "$(q -c "SELECT count(*) FROM pg_namespace WHERE nspname = '$1'")" = "1" ]; }

if [ "$mode" = "drop-reference" ]; then
    schema_exists "$TEMPLATE_DWH" && schema_exists "$TEMPLATE_CF" || { echo "The template does not exist yet, build it first." >&2; exit 1; }
    schema_exists "$SOURCE_DWH" || { echo "Schema $SOURCE_DWH does not exist, nothing to drop."; exit 0; }
    if [ "$(q -c "SELECT count(*) FROM shared.tenants WHERE slug = '$SOURCE_DWH'")" != "0" ]; then
        echo "$SOURCE_DWH is a registered tenant, refusing to drop it." >&2; exit 1
    fi
    # Real data would show up here. The start data in the cf tables does not count.
    rows=0
    for t in "$SOURCE_CF.cf_tasks" "$SOURCE_CF.content_drafts" "$SOURCE_CF.content_backups" "$SOURCE_CF.cf_seo_opportunities" "$SOURCE_DWH.gsc_page_metrics" "$SOURCE_DWH.site_pages" "$SOURCE_DWH.shopware_products"; do
        n="$(q -c "SELECT count(*) FROM $t")"
        rows=$((rows + n))
    done
    if [ "$rows" -ne 0 ]; then
        echo "$SOURCE_DWH / $SOURCE_CF hold $rows rows of real data, refusing to drop them." >&2; exit 1
    fi
    q -c "DROP SCHEMA $SOURCE_CF CASCADE" -c "DROP SCHEMA $SOURCE_DWH CASCADE"
    echo "Dropped the initial schemas $SOURCE_DWH and $SOURCE_CF. The wizard can now create the tenant $SOURCE_DWH."
    exit 0
fi

schema_exists "$SOURCE_DWH" && schema_exists "$SOURCE_CF" || { echo "Source schemas $SOURCE_DWH / $SOURCE_CF do not exist." >&2; exit 1; }

if schema_exists "$TEMPLATE_DWH" || schema_exists "$TEMPLATE_CF"; then
    if [ "$mode" != "rebuild" ]; then
        echo "The template exists already. Use --rebuild to build it again." >&2; exit 1
    fi
    q -c "DROP SCHEMA IF EXISTS $TEMPLATE_CF CASCADE" -c "DROP SCHEMA IF EXISTS $TEMPLATE_DWH CASCADE"
fi

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# 1. Structure. Dumped to a file first, so a failed pg_dump never leaves a half template behind.
pg_dump --schema-only --no-owner -n "$SOURCE_DWH" -n "$SOURCE_CF" -f "$work/structure.sql"
[ -s "$work/structure.sql" ] || { echo "pg_dump returned nothing." >&2; exit 1; }
# Same rule as TenantProvisioner::rewriteSchemaNames(): the underscore is a word character, so
# \bdemo\b never touches demo_cf.
sed -E "s/\b${SOURCE_CF}\b/${TEMPLATE_CF}/g; s/\b${SOURCE_DWH}\b/${TEMPLATE_DWH}/g" "$work/structure.sql" > "$work/template.sql"
psql -v ON_ERROR_STOP=1 --single-transaction -q -f "$work/template.sql" > /dev/null

# 2. Start data. The column list comes from the template itself and leaves out serial columns, so the
# new rows get fresh ids and no sequence has to be adjusted.
columns() {
    q -c "SELECT string_agg(quote_ident(column_name), ', ' ORDER BY ordinal_position)
          FROM information_schema.columns
          WHERE table_schema = '$TEMPLATE_CF' AND table_name = '$1' AND is_identity = 'NO'
            AND (column_default IS NULL OR column_default NOT LIKE 'nextval(%')"
}
copy_rows() { # table [where clause]
    local c
    c="$(columns "$1")"
    [ -n "$c" ] || { echo "Table $TEMPLATE_CF.$1 not found in the template." >&2; exit 1; }
    echo "INSERT INTO $TEMPLATE_CF.$1 ($c) SELECT $c FROM $SOURCE_CF.$1 ${2:-};"
}
{
    copy_rows prompt_texts
    copy_rows field_blocklist
    copy_rows cf_crawl_selectors
    copy_rows field_templates "WHERE erlebniswelt = ''"
    copy_rows market_profiles
    echo "UPDATE $TEMPLATE_CF.market_profiles SET glossary = '{}';"
    copy_rows cf_locale_map
    echo "UPDATE $TEMPLATE_CF.cf_locale_map SET sw_language_id = NULL;"
    # Known markets the source tenant does not have (Issue #490, same rows as core/init/002-baseline-seed.sql): without
    # them a template built after z23 on a fresh database would not offer the market in the wizard.
    echo "INSERT INTO $TEMPLATE_CF.cf_locale_map (locale, sulu_locale, label) VALUES ('fr-FR', 'fr', 'Français (France)') ON CONFLICT (locale) DO NOTHING;"
    echo "INSERT INTO $TEMPLATE_CF.market_profiles (locale, sales_channel, extra_prompt, glossary) VALUES ('fr-FR', 'fr', 'Inhalt auf Französisch (Frankreich) schreiben, den Leser mit \"vous\" ansprechen, Preise in EUR, französische Typografie verwenden (Leerzeichen vor ; : ! ?).', '{}'::jsonb) ON CONFLICT (locale) DO NOTHING;"
} > "$work/seed.sql"
psql -v ON_ERROR_STOP=1 --single-transaction -q -f "$work/seed.sql" > /dev/null

# 3. The web app role clones the template, so it needs to read it. The template holds no customer data.
q -c "GRANT USAGE ON SCHEMA $TEMPLATE_DWH, $TEMPLATE_CF TO $TEMPLATE_READER" \
  -c "GRANT SELECT ON ALL TABLES IN SCHEMA $TEMPLATE_DWH, $TEMPLATE_CF TO $TEMPLATE_READER" \
  -c "GRANT SELECT ON ALL SEQUENCES IN SCHEMA $TEMPLATE_DWH, $TEMPLATE_CF TO $TEMPLATE_READER"

echo "Template built from $SOURCE_DWH / $SOURCE_CF:"
for t in prompt_texts field_templates field_blocklist cf_crawl_selectors market_profiles cf_locale_map; do
    printf '  %-20s %s rows\n' "$t" "$(q -c "SELECT count(*) FROM $TEMPLATE_CF.$t")"
done
