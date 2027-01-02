#!/bin/sh

set -eu

. ./library_scripts.sh

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/nanolayer
# `ensure_nanolayer` is a POSIX function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
ensure_nanolayer nanolayer_location "v0.8.0"

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-features/pipx-package:1.1.17" \
    --option package='ansible-core' \
    --option injections="ansible${INJECTIONS:+ $INJECTIONS}" \
    --option version="${VERSION:-latest}" \
    --option includeDeps="true"

echo 'Done!'
