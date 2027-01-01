#!/bin/sh


set -e

. ./library_scripts.sh

# nanolayer is a CLI utility which keeps container layers as small as possible.

ensure_nanolayer nanolayer_location "v0.7.0"

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1.0.29" \
    --option repo='outagedeck/cli' \
    --option binaryNames='outagedeck' \
    --option version="$VERSION"

echo 'Done!'
