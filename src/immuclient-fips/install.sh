#!/bin/sh

set -e

. ./library_scripts.sh

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/nanolayer
# `ensure_nanolayer` is a bash function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
ensure_nanolayer nanolayer_location "v0.7.0"

VERSION=${VERSION:-"latest"}
if [ "$VERSION" = "latest" ]; then
    VERSION="v1.10.0"
fi
"ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1.0.29"
$nanolayer_location \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1.0.29" \
    --option repo='codenotary/immudb' --option binaryNames='immuclient' --option version="$VERSION" --option assetRegex='.*(fips).*'



echo 'Done!'
