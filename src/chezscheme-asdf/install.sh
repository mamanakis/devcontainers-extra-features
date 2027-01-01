#!/bin/sh
set -e

. ./library_scripts.sh

ensure_nanolayer nanolayer_location "v0.8.0"

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/asdf-package:1.1.0" \
    --option plugin='chezscheme' \
    --option version="${VERSION:-latest}" \
    --option buildDeps='build-essential,uuid-dev,libncurses5-dev,libx11-dev'

echo 'Done!'
