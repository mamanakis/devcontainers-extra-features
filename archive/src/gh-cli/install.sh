#!/bin/sh
set -eu

if [ ! -f "./library_scripts.sh" ]; then
    echo "Missing ./library_scripts.sh" >&2
    exit 1
fi

. ./library_scripts.sh

# nanolayer is a CLI utility that keeps container layers as small as possible.
# Source: https://github.com/devcontainers-extra/nanolayer
ensure_nanolayer nanolayer_location "v0.6.0rc4"

if [ -z "${nanolayer_location:-}" ] || [ ! -x "$nanolayer_location" ]; then
    echo "Failed to resolve nanolayer binary" >&2
    exit 1
fi

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1" \
    --option repo='cli/cli' --option binaryNames='gh' --option version="${VERSION:-latest}"

echo 'Done!'
