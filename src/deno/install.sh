#!/bin/sh
set -e

. ./library_scripts.sh

ensure_nanolayer nanolayer_location "v0.8.0"

$nanolayer_location \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1.0.29" \
    --option repo='denoland/deno' --option binaryNames='deno' --option version="$VERSION" --option assetRegex='^deno-.*\.zip$'

echo 'Done!'
