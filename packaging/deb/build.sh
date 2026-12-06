#!/bin/sh
# Builds the .deb in a clean Ubuntu 24.04 container from the committed HEAD.
# Usage: packaging/deb/build.sh [output-dir]      (default: dist/)
set -eu
ROOT=$(cd "$(dirname "$0")/../.." && pwd -P)
OUT=${1:-$ROOT/dist}
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd -P)
command -v docker >/dev/null || { echo "docker is required" >&2; exit 1; }
[ -z "$(git -C "$ROOT" status --porcelain)" ] || echo "warning: uncommitted changes are NOT included (building HEAD)" >&2
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
mkdir "$TMP/src"
git -C "$ROOT" archive HEAD | tar -x -C "$TMP/src"
docker build -q -t logi-deb-builder -f "$ROOT/packaging/deb/Dockerfile" "$ROOT/packaging/deb" >/dev/null
docker run --rm -v "$TMP/src:/src:ro" -v "$OUT:/out" \
    -e HOST_UID="$(id -u)" -e HOST_GID="$(id -g)" \
    ${VERSION:+-e VERSION="$VERSION"} ${REV:+-e REV="$REV"} \
    logi-deb-builder sh /src/packaging/deb/build-in-container.sh
ls -l "$OUT"/*.deb
