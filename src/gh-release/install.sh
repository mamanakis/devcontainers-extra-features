#!/bin/sh
set -eu

if [ ! -f "./library_scripts.sh" ]; then
    echo "Missing ./library_scripts.sh" >&2
    exit 1
fi

. ./library_scripts.sh

# nanolayer is a CLI utility that keeps container layers small.
# Source: https://github.com/devcontainers-extra/nanolayer
ensure_nanolayer nanolayer_location "v0.6.0rc4"

if [ -z "${nanolayer_location:-}" ] || [ ! -x "$nanolayer_location" ]; then
    echo "Failed to resolve nanolayer binary" >&2
    exit 1
fi

release_tag_regex=""
if [ -n "${RELEASETAGREGEX:-}" ]; then
    release_tag_regex="--release-tag-regex=${RELEASETAGREGEX}"
fi

asset_regex_cmd=""
if [ -n "${ASSETREGEX:-}" ]; then
    asset_regex_cmd="--asset-regex=${ASSETREGEX}"
fi

lib_name_cmd=""
if [ -n "${LIBNAME:-}" ]; then
    lib_name_cmd="--lib-name=${LIBNAME}"
fi

# Note: ADDITIONALFLAGS is intentionally word-split so multiple CLI flags can be passed.
# shellcheck disable=SC2086
"$nanolayer_location" \
    install gh-release \
    "${REPO:-cli/cli}" \
    "${BINARYNAMES:-gh}" --force \
    --version "${VERSION:-latest}" \
    --bin-location "${BINLOCATION:-/usr/local/bin}" \
    --lib-location "${LIBLOCATION:-/usr/local/lib}" \
    $asset_regex_cmd \
    $lib_name_cmd \
    $release_tag_regex \
    ${ADDITIONALFLAGS:-}
