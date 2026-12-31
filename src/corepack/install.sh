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

if ! type npm >/dev/null 2>&1 && [ -d /usr/local/share/nvm/current/bin ]; then
    export PATH="/usr/local/share/nvm/current/bin:$PATH"
fi

if ! type npm >/dev/null 2>&1; then
    $nanolayer_location \
        install \
        devcontainer-feature \
        "ghcr.io/devcontainers/features/node:1"
    if [ -d /usr/local/share/nvm/current/bin ]; then
        export PATH="/usr/local/share/nvm/current/bin:$PATH"
    fi
fi

if [ "$VERSION" = "latest" ]; then
    pkg="corepack"
else
    pkg="corepack@${VERSION}"
fi

npm install -g --force --omit=dev "$pkg"



echo 'Done!'
