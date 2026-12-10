#!/bin/sh

set -e

. ./library_scripts.sh

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/devcontainers-extra-nanolayer
# `ensure_nanolayer` is a bash function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
ensure_nanolayer nanolayer_location "v0.6.0rc4"

case "$(uname -m)" in
    x86_64|amd64)
        ASSET_REGEX='^opencode-linux-x64\.tar\.gz$'
        ;;
    aarch64|arm64)
        ASSET_REGEX='^opencode-linux-arm64\.tar\.gz$'
        ;;
    *)
        echo "Unsupported architecture for opencode: '$(uname -m)'" >&2
        exit 1
        ;;
esac

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1" \
    --option repo='sst/opencode' \
    --option binaryNames='opencode' \
    --option releaseTagRegex='^v[0-9]+\.[0-9]+\.[0-9]+$' \
    --option assetRegex="$ASSET_REGEX" \
    --option version="$VERSION"

echo 'Done!'
