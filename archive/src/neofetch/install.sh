#!/bin/sh


set -e

. ./library_scripts.sh

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/nanolayer
# `ensure_nanolayer` is a bash function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
ensure_nanolayer nanolayer_location "v0.7.0"


if ! $nanolayer_location \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/apt-get-packages:1.0.10" \
    --option packages='neofetch'; then
    $nanolayer_location \
        install \
        devcontainer-feature \
        "ghcr.io/mamanakis/devcontainers-extra-features/apt-get-packages:1.0.10" \
        --option packages='curl,ca-certificates'
    curl -fsSL "https://raw.githubusercontent.com/dylanaraps/neofetch/7.1.0/neofetch" -o /usr/local/bin/neofetch
    chmod +x /usr/local/bin/neofetch
fi


echo 'Done!'
