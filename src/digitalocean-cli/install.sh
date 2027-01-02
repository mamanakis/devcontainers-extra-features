#!/bin/sh
set -eu

. ./library_scripts.sh

ensure_nanolayer nanolayer_location "v0.8.0"

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-features/gh-release:1.0.31" \
    --option repo='digitalocean/doctl' \
    --option binaryNames='doctl' \
    --option version="${VERSION:-latest}"

echo 'Done!'
