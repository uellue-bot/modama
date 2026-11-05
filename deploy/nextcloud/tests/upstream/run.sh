#!/bin/bash
# Upstream Nextcloud's test suites on the stock tree and on the tree with our patch parts
# (deploy/nextcloud/patches-35/), for the areas we touch; then the comparison.
#
#   ./run.sh [--version 35.0.2] [--variant stock|patched] [--out DIR] SUITE...
#   ./run.sh compare [--out DIR]      # tests that fail on patched but not on stock, and the reverse
#
# Suites: storage trashbin dav external webdav (see run-in-container.sh), default all five.
# Images: nctest/upstream:<version>-<variant>, built on first use (the clone of
# nextcloud/server and `composer install` take a few minutes). Results: DIR/<variant>/*.xml
# (JUnit) and *.log; default DIR is /tmp/nctest-upstream.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
NEXTCLOUD_DIR=$(cd "$HERE/../.." && pwd)
VERSION=35.0.2
VARIANT=patched
OUT=/tmp/nctest-upstream
if [ "${1:-}" = "compare" ]; then
    shift
    while [ $# -gt 0 ]; do case "$1" in --out) OUT=$2; shift 2 ;; *) echo "unknown option $1" >&2; exit 2 ;; esac; done
    exec python3 "$HERE/compare.py" "$OUT/stock" "$OUT/patched"
fi
while [ $# -gt 0 ]; do
    case "$1" in
        --version) VERSION=$2; shift 2 ;;
        --variant) VARIANT=$2; shift 2 ;;
        --out) OUT=$2; shift 2 ;;
        --*) echo "unknown option $1" >&2; exit 2 ;;
        *) break ;;
    esac
done
SUITES=("$@")
[ ${#SUITES[@]} -gt 0 ] || SUITES=(storage trashbin dav external webdav)

major=${VERSION%%.*}
PATCHES="$NEXTCLOUD_DIR/patches-$major"
[ -d "$PATCHES" ] || PATCHES="$NEXTCLOUD_DIR/patches"
case "$VARIANT" in
    stock) PARTS="" ;;
    # 00-version has no code and does not apply to the git tree (version.php is written
    # differently there than in the release tarball): left out
    patched) PARTS=$(cd "$PATCHES" && ls *.patch | grep -v '^00-' | sed 's/\.patch$//' | tr '\n' ' ') ;;
    *) echo "variant must be stock or patched" >&2; exit 2 ;;
esac
IMAGE="nctest/upstream:$VERSION-$VARIANT"
if ! docker image inspect "$IMAGE" > /dev/null 2>&1; then
    echo "building $IMAGE (parts: ${PARTS:-none})"
    docker build -q -f "$HERE/Dockerfile" --build-arg "NEXTCLOUD_VERSION=$VERSION" --build-arg "PARTS=$PARTS" \
        -t "$IMAGE" "$NEXTCLOUD_DIR" > /dev/null
fi
mkdir -p "$OUT/$VARIANT"
echo "== $VARIANT: ${SUITES[*]} -> $OUT/$VARIANT"
docker run --rm --tmpfs /dev/shm:size=1g -v "$OUT/$VARIANT:/out" -v "$HERE/run-in-container.sh:/run-in-container.sh:ro" \
    "$IMAGE" "${SUITES[@]}"
