#!/usr/bin/env bash
# Checks shared by the Forgejo and the GitHub workflows. Run from the repository root:
#   bash ci/python.sh <step>
set -eo pipefail

step="${1:?usage: python.sh <step>}"
case "$step" in
black)
    git ls-files '*.py' | xargs black --check
    ;;
flake8)
    git ls-files '*.py' | xargs flake8
    ;;
mypy)
    root="$PWD"
    rc=0
    for dir in agents/agent[0-9] pipelines/*/; do
      [ -n "$(find "$dir" -maxdepth 2 -name '*.py' -print -quit)" ] || continue
      echo "=== $dir ==="
      (cd "$dir" && MYPYPATH="$root/pipelines/_shared" mypy --config-file "$root/pyproject.toml" .) || rc=1
    done
    exit "$rc"
    ;;
syntax)
    set -e
    files=$(find pipelines agents -name "*.py" -not -path "*/__pycache__/*")
    python3 -m py_compile $files
    echo "OK: $(echo "$files" | wc -l) Dateien kompiliert"
    ;;
cms-types)
    python3 ci/check_cms_type_maps.py
    ;;
*)
    echo "Unknown step: $step" >&2
    exit 2
    ;;
esac
