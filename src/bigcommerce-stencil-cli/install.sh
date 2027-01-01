#!/bin/sh
set -e

. ./library_scripts.sh

ensure_nanolayer nanolayer_location "v0.8.0"

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/npm-package:1.1.1" \
    --option package='@bigcommerce/stencil-cli' \
    --option version="${VERSION:-latest}" \
    --option buildDeps='python3,make,g++' \
    --option nodeVersion='20'

echo 'Done!'
