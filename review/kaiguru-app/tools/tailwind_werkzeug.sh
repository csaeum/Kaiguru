#!/usr/bin/env bash
# Lädt das Tailwind-Programm (feste Version, geprüfte SHA256).
#
# Einzige Stelle für Version und Prüfsumme. Das Werkzeug landet in var/werkzeuge/
# (nicht im Git); config/packages/symfonycasts_tailwind.yaml zeigt auf
# var/werkzeuge/tailwindcss. Aufruf in DDEV automatisch beim Start, sonst:
#   ddev exec tools/tailwind_werkzeug.sh
set -euo pipefail

VERSION="v4.3.3"
SHA256="dc61b3ac6b8c9ca874c0cc4c57b2409791a64c5540404ca5f5367360babc313a"

cd "$(dirname "$0")/.."
ZIEL="var/werkzeuge/tailwindcss-${VERSION}"

mkdir -p var/werkzeuge

# Optional cache directory shared between CI runs (runner volume forgejo-tools-cache, #382).
CACHE="${WERKZEUG_CACHE:-}"
if [ ! -x "${ZIEL}" ] && [ -n "${CACHE}" ] && [ -f "${CACHE}/tailwindcss-${VERSION}" ]; then
    echo "==> Tailwind ${VERSION} aus dem Cache" >&2
    cp "${CACHE}/tailwindcss-${VERSION}" "${ZIEL}"
fi

if [ ! -x "${ZIEL}" ]; then
    echo "==> Lade Tailwind ${VERSION}" >&2
    # abort only a stalled download (< 10 KB/s for 60 s) and retry; slow but running downloads (111 MB) may take minutes
    curl -fsSL --connect-timeout 20 --speed-limit 10240 --speed-time 60 --retry 4 --retry-delay 5 --retry-all-errors -o "${ZIEL}.tmp" \
        "https://github.com/tailwindlabs/tailwindcss/releases/download/${VERSION}/tailwindcss-linux-x64"
    echo "${SHA256}  ${ZIEL}.tmp" | sha256sum -c --quiet
    mv "${ZIEL}.tmp" "${ZIEL}"
fi

# Always verify, also a copy from the cache or an older local download.
echo "${SHA256}  ${ZIEL}" | sha256sum -c --quiet
chmod +x "${ZIEL}"

if [ -n "${CACHE}" ] && [ ! -f "${CACHE}/tailwindcss-${VERSION}" ]; then
    mkdir -p "${CACHE}"
    cp "${ZIEL}" "${CACHE}/tailwindcss-${VERSION}.tmp.$$"
    mv "${CACHE}/tailwindcss-${VERSION}.tmp.$$" "${CACHE}/tailwindcss-${VERSION}"
fi
ln -sfn "tailwindcss-${VERSION}" var/werkzeuge/tailwindcss
