#!/bin/sh
set -e

. ./library_scripts.sh

ensure_nanolayer nanolayer_location "v0.8.0"

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-features/npm-package:1.1.4" \
    --option package='corepack' \
    --option version="${VERSION:-latest}" \
    --option force='true'

echo 'Done!'
