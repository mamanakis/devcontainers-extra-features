#!/bin/sh
set -e

. ./library_scripts.sh

ensure_nanolayer nanolayer_location "v0.8.0"

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/asdf-package:1.1.0" \
    --option plugin='postgres' \
    --option version="${VERSION:-latest}" \
    --option buildDeps='build-essential,bison,flex,libssl-dev,libreadline-dev,zlib1g-dev,libcurl4-openssl-dev,uuid-dev,icu-devtools,libicu-dev,pkg-config'

echo 'Done!'
