#!/bin/sh

set -e

. ./library_scripts.sh

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/devcontainers-extra-nanolayer
# `ensure_nanolayer` is a bash function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
ensure_nanolayer nanolayer_location "v0.6.0rc4"

if [ -z "${VERSION:-}" ] || [ "$VERSION" = "latest" ]; then
    VERSION="latest"
    ASSET_REGEX='^ko_Linux_|^ko_Darwin_'
else
    clean_ver="${VERSION#v}"
    ASSET_REGEX="^ko_${clean_ver}_"
fi

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1" \
    --option repo='ko-build/ko' \
    --option binaryNames='ko' \
    --option assetRegex="$ASSET_REGEX" \
    --option version="$VERSION"

echo 'Done!'
