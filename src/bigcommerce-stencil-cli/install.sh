#!/bin/sh

set -e

. ./library_scripts.sh

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/nanolayer
# `ensure_nanolayer` is a bash function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
ensure_nanolayer nanolayer_location "v0.7.0"


$nanolayer_location \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/apt-get-packages:1.0.10" \
    --option packages='python3,make,g++'

$nanolayer_location \
    install \
    devcontainer-feature \
    "ghcr.io/devcontainers/features/node:1" \
    --option version='20'

$nanolayer_location \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/npm-package:1.0.7" \
    --option package='@bigcommerce/stencil-cli' --option version="$VERSION"



echo 'Done!'
