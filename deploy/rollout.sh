#!/usr/bin/env bash
# Rolls out a release tag on the Kaiguru host: same Git tag for config and images.
# Usage: deploy/rollout.sh vJJJJ-MM-X [--migrations-done]
set -euo pipefail

tag="${1:?usage: rollout.sh vJJJJ-MM-X [--migrations-done]}"
cd "$(dirname "$0")/.."

# A checkout keeps local changes, so stale compose files would be rolled out without any error.
git rev-parse --quiet --verify HEAD >/dev/null || { echo "No commit checked out yet, see docs/kaiguru/deployment.md" >&2; exit 1; }
git diff --quiet HEAD || { echo "Tracked files differ from HEAD, resolve this first:" >&2; git status --short >&2; exit 1; }

git fetch --quiet --tags origin
git rev-parse --quiet --verify "refs/tags/$tag" >/dev/null || { echo "Unknown tag: $tag" >&2; exit 1; }

# Migrations are never applied here. They need an explicit decision by a human.
new_migrations="$(git diff --name-only --diff-filter=A HEAD "$tag" -- core/init)"
if [ -n "$new_migrations" ] && [ "${2:-}" != "--migrations-done" ]; then
    echo "New migrations in $tag. Apply them first, then repeat with --migrations-done:" >&2
    echo "$new_migrations" >&2
    exit 1
fi

git checkout --quiet --detach "$tag"

# Images that must never be uploaded (Screaming Frog spider, #486) are built here from the checked-out tag.
# This runs before .env is touched: a failing build (for example a changed download) leaves the running
# system as it is. An image that already exists for this tag is kept, so a repeated rollout is quick.
IMAGE_LIST=deploy/images-local.txt REGISTRY= SKIP_EXISTING=1 sh deploy/build-images.sh "$tag"

# Same lock as the tenant onboarding, which rewrites .env as well.
env_file="$(realpath .env)"
flock .env.lock sed -i "s|^KAIGURU_IMAGE_TAG=.*|KAIGURU_IMAGE_TAG=$tag|" "$env_file"
grep -qx "KAIGURU_IMAGE_TAG=$tag" "$env_file" || { echo "KAIGURU_IMAGE_TAG is missing in .env" >&2; exit 1; }

# The Dify services (agents stack) sit behind the compose profile "dify" and would otherwise never be
# started on a fresh server. They need agents/dify/.env. Stacks without this profile are not affected.
export COMPOSE_PROFILES=dify

# A failing pull of a third-party image must not stop the rollout. A really missing image of ours still
# stops it at "up --no-build" below.
for stack in pipelines agents review; do
    docker compose -f "$stack/docker-compose.yml" pull --ignore-pull-failures
done

# --no-build: a missing image must fail, never be rebuilt silently from this checkout.
for stack in pipelines agents review; do
    docker compose -f "$stack/docker-compose.yml" up -d --no-build
done
docker compose -f core/docker-compose.yml up -d --no-build

# Ofelia reads job labels only at start, recreated containers would never run again.
docker restart v2-ofelia >/dev/null

echo "Rollout finished: $tag ($(cat VERSION))"
