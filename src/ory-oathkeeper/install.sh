#!/bin/sh

set -eu

. ./library_scripts.sh

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/nanolayer
# `ensure_nanolayer` is a bash function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
ensure_nanolayer nanolayer_location "v0.8.0"

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1.0.30" \
    --option repo='ory/oathkeeper' \
    --option binaryNames='oathkeeper' \
    --option version="${VERSION:-latest}" \
    --option assetRegex='^oathkeeper_.*-linux_sqlite_.*\.tar\.gz$'

echo 'Done!'
