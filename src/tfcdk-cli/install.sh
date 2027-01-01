#!/bin/sh
set -e

. ./library_scripts.sh

ensure_nanolayer nanolayer_location "v0.7.0"

build_deps=""
if command -v apt-get >/dev/null 2>&1; then
    build_deps="python3,build-essential"
elif command -v apk >/dev/null 2>&1; then
    build_deps="python3,build-base"
fi

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/npm-package:1.1.0" \
    --option package='cdktf-cli' \
    --option version="${VERSION:-latest}" \
    --option buildDeps="$build_deps"

echo 'Done!'
