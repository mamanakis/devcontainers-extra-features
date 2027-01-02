#!/bin/sh

set -eu

. ./library_scripts.sh

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/nanolayer
# `ensure_nanolayer` is a POSIX function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
ensure_nanolayer nanolayer_location "v0.8.0"

VERSION="${VERSION:-latest}"

if ! type npm >/dev/null 2>&1 && [ -d /usr/local/share/nvm/current/bin ]; then
    export PATH="/usr/local/share/nvm/current/bin:$PATH"
fi

if ! type npm >/dev/null 2>&1; then
    "$nanolayer_location" \
        install \
        devcontainer-feature \
        "ghcr.io/devcontainers/features/node:1" \
        --option version='22'
    if [ -d /usr/local/share/nvm/current/bin ]; then
        export PATH="/usr/local/share/nvm/current/bin:$PATH"
    fi
fi

if [ "$VERSION" = "latest" ]; then
    pkg="meteor"
else
    pkg="meteor@${VERSION}"
fi

TARGET_HOME="${_REMOTE_USER_HOME:-${HOME:-/root}}"
if npm install -g --help 2>&1 | grep -q -- '--allow-scripts'; then
    HOME="$TARGET_HOME" METEOR_ALLOW_SUPERUSER=1 npm install -g --allow-scripts=meteor --omit=dev "$pkg"
else
    HOME="$TARGET_HOME" METEOR_ALLOW_SUPERUSER=1 npm install -g --omit=dev "$pkg"
fi

if [ -n "${_REMOTE_USER:-}" ] && [ "$_REMOTE_USER" != "root" ] && [ -d "${TARGET_HOME}/.meteor" ]; then
    chown -R "${_REMOTE_USER}:${_REMOTE_USER}" "${TARGET_HOME}/.meteor"
fi

if ! command -v meteor >/dev/null 2>&1 && [ -x "${TARGET_HOME}/.meteor/meteor" ]; then
    ln -sf "${TARGET_HOME}/.meteor/meteor" /usr/local/bin/meteor
fi



echo 'Done!'
