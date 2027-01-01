#!/bin/sh
set -eu

. ./library_scripts.sh

ensure_nanolayer nanolayer_location "v0.8.0"

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1.0.30" \
    --option repo='aaif-goose/goose' \
    --option binaryNames="${BINARYNAMES:-goose}" \
    --option version="${VERSION:-latest}" \
    --option assetRegex="${ASSETREGEX:-^goose-[^-]+-unknown-linux-(gnu|musl)\\.tar\\.(gz|bz2)$}"

echo 'Done!'
