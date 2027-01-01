#!/bin/sh
set -eu

. ./library_scripts.sh

ensure_nanolayer nanolayer_location "v0.8.0"

if [ -f /etc/alpine-release ]; then
    ASSET_REGEX='^opengrep_(linux|musllinux)_(x86|aarch64)$'
else
    ASSET_REGEX='^opengrep_(linux|manylinux)_(x86|aarch64)$'
fi

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-features/gh-release:1.0.31" \
    --option repo='opengrep/opengrep' \
    --option binaryNames='opengrep' \
    --option version="${VERSION:-latest}" \
    --option assetRegex="$ASSET_REGEX"

echo 'Done!'
