#!/bin/sh
set -eu

. ./library_scripts.sh

ensure_nanolayer nanolayer_location "v0.7.0"

if [ -n "${ASSETREGEX:-}" ]; then
    RESOLVED_ASSET_REGEX="$ASSETREGEX"
else
    ARCH="$(uname -m)"
    case "$ARCH" in
        x86_64|amd64)
            RESOLVED_ASSET_REGEX="^goose-x86_64-unknown-linux-gnu\\.tar\\.bz2$"
            ;;
        aarch64|arm64)
            RESOLVED_ASSET_REGEX="^goose-aarch64-unknown-linux-gnu\\.tar\\.bz2$"
            ;;
        *)
            echo "Unsupported architecture for goose: $ARCH" >&2
            exit 1
            ;;
    esac
fi

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1.0.29" \
    --option repo='aaif-goose/goose' \
    --option binaryNames="${BINARYNAMES:-goose}" \
    --option version="${VERSION:-latest}" \
    --option assetRegex="$RESOLVED_ASSET_REGEX"
