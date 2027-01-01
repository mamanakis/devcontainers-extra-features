#!/bin/sh
set -e

. ./library_scripts.sh

ensure_nanolayer nanolayer_location "v0.7.0"

$nanolayer_location \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1.0.29" \
    --option repo='argoproj/argo-workflows' --option binaryNames='argo' --option version="$VERSION"

echo 'Done!'
