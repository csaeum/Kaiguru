#!/bin/sh
# Builds own images from a list file (default deploy/images.txt). Tags are given as arguments.
# PUSH=1 pushes every tag, REMOVE=1 deletes the local copies afterwards (shared runner daemon).
#
# IMAGE_LIST selects another list. REGISTRY overrides the registry prefix: an empty REGISTRY gives
# local names (kaiguru-<name>:<tag>) and is used for deploy/images-local.txt, whose images are built
# on the target system and never uploaded (#486). Pushing without a registry is refused.
# SOURCE_URL adds the OCI source label, GHCR links the package to that repository.
# SKIP_EXISTING=1 keeps an image that already exists locally with every given tag.
set -eu

registry="${REGISTRY-ghcr.io/csaeum}"
list="${IMAGE_LIST:-deploy/images.txt}"
prefix=""
[ -z "$registry" ] || prefix="$registry/"

[ "$#" -ge 1 ] || { echo "usage: build-images.sh <tag> [<tag>...]" >&2; exit 2; }
[ -f "$list" ] || { echo "Image list not found: $list" >&2; exit 2; }
if [ "${PUSH:-0}" = "1" ] && [ -z "$registry" ]; then
    echo "Refusing to push: REGISTRY is empty, these images stay local" >&2
    exit 2
fi

grep -vE '^(#|$)' "$list" | while read -r name dir shared; do
    echo "=== $name ==="
    if [ "${SKIP_EXISTING:-0}" = "1" ]; then
        missing=0
        for tag in "$@"; do
            docker image inspect "${prefix}kaiguru-$name:$tag" >/dev/null 2>&1 || missing=1
        done
        if [ "$missing" = "0" ]; then
            echo "already built, kept"
            continue
        fi
    fi
    tag_args=""
    for tag in "$@"; do
        tag_args="$tag_args -t ${prefix}kaiguru-$name:$tag"
    done
    context_arg=""
    [ "$shared" = "-" ] || context_arg="--build-context shared=$shared"
    # Images with a "cache" stage get the runner caches (Composer, Tailwind) when BUILD_CACHE_DIR is set
    if [ -n "${BUILD_CACHE_DIR:-}" ] && grep -q '^FROM scratch AS cache' "$dir/Dockerfile"; then
        context_arg="$context_arg --build-context cache=$BUILD_CACHE_DIR"
    fi
    [ -z "${SOURCE_URL:-}" ] || context_arg="$context_arg --label org.opencontainers.image.source=$SOURCE_URL"
    # shellcheck disable=SC2086
    docker buildx build --load --pull $context_arg $tag_args "$dir"
    if [ "${PUSH:-0}" = "1" ]; then
        for tag in "$@"; do
            docker push --quiet "${prefix}kaiguru-$name:$tag"
        done
    fi
    if [ "${REMOVE:-0}" = "1" ]; then
        for tag in "$@"; do
            docker image rm "${prefix}kaiguru-$name:$tag" >/dev/null
        done
    fi
done
