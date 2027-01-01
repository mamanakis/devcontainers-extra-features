#!/bin/sh
set -eu

. ./library_scripts.sh

ensure_nanolayer nanolayer_location "v0.7.0"

ARCH="$(uname -m)"
case "$ARCH" in
    x86_64|amd64)
        ASSET_REGEX="^cmctl_linux_amd64\\.tar\\.gz$"
        ;;
    aarch64|arm64)
        ASSET_REGEX="^cmctl_linux_arm64\\.tar\\.gz$"
        ;;
    *)
        echo "Unsupported architecture: $ARCH" >&2
        exit 1
        ;;
esac

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1.0.29" \
    --option repo='cert-manager/cmctl' \
    --option binaryNames='cmctl' \
    --option version="${VERSION:-latest}" \
    --option assetRegex="${ASSETREGEX:-$ASSET_REGEX}"
