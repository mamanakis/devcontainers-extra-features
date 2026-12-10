#!/bin/sh
set -eu

. ./library_scripts.sh

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/devcontainers-extra-nanolayer
# `ensure_nanolayer` is a bash function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
ensure_nanolayer nanolayer_location "v0.6.0rc4"

ARCH="$(uname -m)"
case "$ARCH" in
    x86_64|amd64)
        DEFAULT_ASSET_REGEX="^croc_.*_Linux-64bit\\.tar\\.gz$"
        ;;
    aarch64|arm64)
        DEFAULT_ASSET_REGEX="^croc_.*_Linux-ARM64\\.tar\\.gz$"
        ;;
    *)
        echo "Unsupported architecture for croc: $ARCH" >&2
        exit 1
        ;;
esac

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1" \
    --option repo='schollz/croc' \
    --option binaryNames='croc' \
    --option version="${VERSION:-latest}" \
    --option assetRegex="${ASSETREGEX:-$DEFAULT_ASSET_REGEX}"

echo 'Done!'
