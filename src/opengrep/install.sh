#!/bin/sh
set -e

. ./library_scripts.sh

ensure_nanolayer nanolayer_location "v0.7.0"

ARCH="$(uname -m)"
case "$ARCH" in
    x86_64|amd64)
        DEFAULT_ASSET_REGEX="^opengrep_(manylinux|linux)_x86$"
        ;;
    aarch64|arm64)
        DEFAULT_ASSET_REGEX="^opengrep_(manylinux|linux)_aarch64$"
        ;;
    *)
        echo "Unsupported architecture for opengrep: $ARCH" >&2
        exit 1
        ;;
esac

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1.0.29" \
    --option repo='opengrep/opengrep' \
    --option binaryNames='opengrep' \
    --option version="${VERSION:-latest}" \
    --option assetRegex="${ASSETREGEX:-$DEFAULT_ASSET_REGEX}" \
    --option additionalFlags='--no-filter-assets-by-architecture --no-filter-assets-by-bitness'

echo 'Done!'
