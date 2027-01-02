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

# Upstream tags use a non-standard "bazel-compile-commands-v<ver>" format. Normalise
# any plain version (e.g. "0.22.4" or "v0.22.4") so nanolayer can match it exactly.
if [ "$VERSION" != "latest" ]; then
    case "$VERSION" in
        bazel-compile-commands-*) ;;
        *) VERSION="bazel-compile-commands-v${VERSION#v}" ;;
    esac
fi

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-features/gh-release:1.0.31" \
    --option repo='kiron1/bazel-compile-commands' \
    --option binaryNames='bazel-compile-commands' \
    --option version="$VERSION" \
    --option assetRegex='linux_' \
    --option releaseTagRegex='bazel-compile-commands-v'

echo 'Done!'
