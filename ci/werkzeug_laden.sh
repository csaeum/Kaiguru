#!/usr/bin/env bash
# Lädt eine Release-Datei mit fest eingetragener Prüfsumme, nutzt dabei das Runner-Volume
# forgejo-tools-cache (WERKZEUG_CACHE, #382) und prüft die Prüfsumme bei jedem Lauf.
#
# Aufruf: werkzeug_laden.sh <URL> <SHA256> <Zieldatei>
# Ohne WERKZEUG_CACHE lädt das Skript einfach direkt herunter.
set -euo pipefail

URL="$1"
SHA256="$2"
ZIEL="$3"
NAME="$(basename "${URL}")"
CACHE="${WERKZEUG_CACHE:-}"

if [ -n "${CACHE}" ] && [ -f "${CACHE}/${NAME}" ]; then
    if echo "${SHA256}  ${CACHE}/${NAME}" | sha256sum -c --quiet >/dev/null 2>&1; then
        echo "==> ${NAME} aus dem Cache" >&2
        cp "${CACHE}/${NAME}" "${ZIEL}"
    else
        # a broken cache file must not block every later run
        echo "==> ${NAME} im Cache ist ungültig, wird verworfen" >&2
        rm -f "${CACHE}/${NAME}"
    fi
fi

if [ ! -f "${ZIEL}" ]; then
    echo "==> Lade ${NAME}" >&2
    # abort only a stalled download and retry, GitHub answers 503/504 now and then
    curl -fsSL --connect-timeout 20 --speed-limit 10240 --speed-time 60 --retry 5 --retry-delay 5 --retry-all-errors \
        -o "${ZIEL}" "${URL}"
fi

# Always verify, also a copy from the cache.
echo "${SHA256}  ${ZIEL}" | sha256sum -c --quiet

if [ -n "${CACHE}" ] && [ ! -f "${CACHE}/${NAME}" ]; then
    mkdir -p "${CACHE}"
    cp "${ZIEL}" "${CACHE}/${NAME}.tmp.$$"
    mv "${CACHE}/${NAME}.tmp.$$" "${CACHE}/${NAME}"
fi
