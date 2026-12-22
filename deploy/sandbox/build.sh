#!/usr/bin/env bash
# Build the sandbox image and save it to a file for the (offline) server.
#   ./build.sh                   podman, tag localhost/lumina-sandbox:1
#   ENGINE=docker TAG=... ./build.sh
set -euo pipefail
ENGINE="${ENGINE:-podman}"
TAG="${TAG:-localhost/lumina-sandbox:1}"
OUT="${OUT:-lumina-sandbox-${TAG##*:}.tar}"
cd "$(dirname "$0")"
"$ENGINE" build ${BASE:+--build-arg BASE="$BASE"} -t "$TAG" -f Containerfile .
"$ENGINE" save -o "$OUT" "$TAG"
echo "Saved $OUT ($TAG)."
echo "On the server, as the user LUMINA runs as: podman load -i $OUT"
