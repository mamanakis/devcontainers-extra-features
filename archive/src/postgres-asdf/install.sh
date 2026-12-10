#!/bin/sh


set -e

. ./library_scripts.sh

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/devcontainers-extra-nanolayer
# `ensure_nanolayer` is a bash function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
ensure_nanolayer nanolayer_location "v0.6.0rc4"


$nanolayer_location \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/apt-get-packages:1.0.6" \
    --option packages='build-essential,libssl-dev,libreadline-dev,zlib1g-dev,libcurl4-openssl-dev,uuid-dev,icu-devtools'



$nanolayer_location \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/asdf-package:1.0.8" \
    --option plugin='postgres' --option version="$VERSION"



echo 'Done!'
