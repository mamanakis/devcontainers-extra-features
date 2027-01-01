#!/bin/sh
set -e

. ./library_scripts.sh

ensure_nanolayer nanolayer_location "v0.8.0"

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/asdf-package:1.1.1" \
    --option plugin='ccache' \
    --option version="${VERSION:-latest}" \
    --option buildDeps='build-essential,cmake'

echo 'Done!'
