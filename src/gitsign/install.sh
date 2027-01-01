#!/bin/sh
set -eu

. ./library_scripts.sh

ensure_nanolayer nanolayer_location "v0.8.0"

ARCH="$(uname -m)"
case "$ARCH" in
    x86_64|amd64)
        DEFAULT_ASSET_REGEX="^gitsign_.*_linux_amd64$"
        ;;
    aarch64|arm64)
        DEFAULT_ASSET_REGEX="^gitsign_.*_linux_arm64$"
        ;;
    *)
        echo "Unsupported architecture for gitsign: $ARCH" >&2
        exit 1
        ;;
esac

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1.0.29" \
    --option repo='sigstore/gitsign' \
    --option binaryNames='gitsign' \
    --option version="${VERSION:-latest}" \
    --option assetRegex="${ASSETREGEX:-$DEFAULT_ASSET_REGEX}"
