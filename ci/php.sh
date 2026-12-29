#!/usr/bin/env bash
# Checks shared by the Forgejo and the GitHub workflows. Run from the repository root:
#   bash ci/php.sh <step>
set -eo pipefail

step="${1:?usage: php.sh <step>}"
case "$step" in
install)
    cd review/kaiguru-app
    composer install --no-interaction --no-progress
    ;;
audit)
    cd review/kaiguru-app
    composer audit --locked
    ;;
style)
    cd review/kaiguru-app
    vendor/bin/php-cs-fixer fix --dry-run --diff
    ;;
analyse)
    cd review/kaiguru-app
    vendor/bin/phpstan analyse --no-progress --memory-limit=1G
    ;;
tailwind)
    cd review/kaiguru-app
    tools/tailwind_werkzeug.sh
    bin/console tailwind:build --minify
    # Classes from the Twig templates must end up in the built file.
    grep -q 'bg-slate-50' var/tailwind/app.built.css
    ;;
tests)
    cd review/kaiguru-app
    tools/schema_laden.sh
    vendor/bin/phpunit
    ;;
fernet)
    cd review/kaiguru-app
    set -e
    python3 -m venv /tmp/venv
    /tmp/venv/bin/pip install --quiet "cryptography==${CRYPTOGRAPHY_VERSION}"
    work="$(mktemp -d)"
    /tmp/venv/bin/python -I tests/Interop/Fernet/python_side.py make "$work"
    php tests/Interop/Fernet/php_side.php src "$work"
    /tmp/venv/bin/python -I tests/Interop/Fernet/python_side.py check "$work"
    ;;
*)
    echo "Unknown step: $step" >&2
    exit 2
    ;;
esac
