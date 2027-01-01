#!/bin/sh

set -e

. ./library_scripts.sh

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/nanolayer
# `ensure_nanolayer` is a bash function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
ensure_nanolayer nanolayer_location "v0.7.0"


arch="$(uname -m)"
case "$arch" in
    x86_64|amd64) asset_arch="64bit" ;;
    aarch64|arm64) asset_arch="arm64" ;;
    *) echo "Unsupported architecture: $arch" >&2; exit 1 ;;
esac

if [ -x "/sbin/apk" ]; then
    asset_variant="sqlite_libmusl"
else
    asset_variant="sqlite"
fi

$nanolayer_location \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1.0.29" \
    --option repo='ory/oathkeeper' --option binaryNames='oathkeeper' --option version="$VERSION" --option assetRegex="^oathkeeper_.*-linux_${asset_variant}_${asset_arch}\.tar\.gz$"



echo 'Done!'
