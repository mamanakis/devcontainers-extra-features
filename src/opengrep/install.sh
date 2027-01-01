#!/bin/sh
set -eu

. ./library_scripts.sh

ensure_nanolayer nanolayer_location "v0.8.0"

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1.0.30" \
    --option repo='opengrep/opengrep' \
    --option binaryNames='opengrep' \
    --option version="${VERSION:-latest}"

echo 'Done!'
