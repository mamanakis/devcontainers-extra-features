#!/bin/sh
set -e

. ./library_scripts.sh

ensure_nanolayer nanolayer_location "v0.8.0"

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/asdf-package:1.1.1" \
    --option plugin='erlang' \
    --option version="${ERLANGVERSION:-latest}" \
    --option buildDeps='build-essential,autoconf,m4,libssl-dev,libgl1-mesa-dev,libglu1-mesa-dev,libpng-dev,libssh-dev,unixodbc-dev,xsltproc,fop,libxml2-utils,libncurses-dev,default-jdk,procps'

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/asdf-package:1.1.1" \
    --option plugin='rabbitmq' \
    --option version="${VERSION:-latest}" \
    --option latestVersionPattern='v' \
    --option buildDeps='xz-utils'

echo 'Done!'
