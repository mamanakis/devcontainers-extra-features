#!/bin/sh

set -e

. ./library_scripts.sh

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/nanolayer
# `ensure_nanolayer` is a bash function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
ensure_nanolayer nanolayer_location "v0.8.0"

arch="$(uname -m)"
case "$arch" in
    x86_64|amd64) asset_arch="amd64" ;;
    aarch64|arm64) asset_arch="arm64" ;;
    i386|i686) asset_arch="386" ;;
    *) echo "Unsupported architecture: $arch" >&2; exit 1 ;;
esac

$nanolayer_location \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1.0.30" \
    --option repo='akamai/cli' --option binaryNames='akamai' --option version="$VERSION" --option assetRegex="^akamai-.*-linux${asset_arch}$"



echo 'Done!'
