#!/usr/bin/env bash
# Checks shared by the Forgejo and the GitHub workflows. Run from the repository root:
#   bash ci/security.sh <step>
set -eo pipefail

step="${1:?usage: security.sh <step>}"
case "$step" in
gitleaks)
    set -e
    file="gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz"
    bash ci/werkzeug_laden.sh "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/$file" "${GITLEAKS_SHA256}" "/tmp/$file"
    tar -xzf "/tmp/$file" -C /usr/local/bin gitleaks
    gitleaks git . --no-banner --redact
    ;;
trivy)
    set -e
    file="trivy_${TRIVY_VERSION}_Linux-64bit.tar.gz"
    bash ci/werkzeug_laden.sh "https://github.com/aquasecurity/trivy/releases/download/v${TRIVY_VERSION}/$file" "${TRIVY_SHA256}" "/tmp/$file"
    tar -xzf "/tmp/$file" -C /usr/local/bin trivy
    # The database stays in the volume, Trivy only downloads it again when it is outdated.
    trivy fs --cache-dir "${WERKZEUG_CACHE}/trivy" --scanners vuln,misconfig --severity HIGH,CRITICAL --ignorefile .trivyignore --exit-code 1 --no-progress .
    ;;
semgrep)
    set -e
    pip install --quiet "semgrep==${SEMGREP_VERSION}"
    semgrep scan --metrics=off --config p/python --config p/security-audit --config p/dockerfile --config p/php --timeout 60 --error .
    ;;
pip-audit)
    set -e
    pip install --quiet "pip-audit==${PIP_AUDIT_VERSION}"
    # grep exits 1 when the list has no entries (it is empty on purpose); that must not stop the job
    ignores=$( { grep -vE '^(#|$)' .pip-audit-ignore || true; } | sed 's/^/--ignore-vuln /')
    rc=0
    for req in $(find agents pipelines review -name requirements.txt | sort); do
      echo "=== $req ==="
      # shellcheck disable=SC2086
      pip-audit -r "$req" --progress-spinner off $ignores || rc=1
    done
    exit "$rc"
    ;;
*)
    echo "Unknown step: $step" >&2
    exit 2
    ;;
esac
