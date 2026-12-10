#!/bin/sh
set -eu

if [ ! -f "./library_scripts.sh" ]; then
    echo "Error: ./library_scripts.sh not found in $(pwd)" >&2
    exit 1
fi

. ./library_scripts.sh

# nanolayer installs features/binaries with minimal container layer overhead.
# Source: https://github.com/devcontainers-extra/nanolayer
ensure_nanolayer nanolayer_location "v0.6.0rc4"

if [ -z "${nanolayer_location:-}" ] || [ ! -x "$nanolayer_location" ]; then
    echo "Error: failed to locate an executable nanolayer binary" >&2
    exit 1
fi

repo="${REPO:-cli/cli}"
binary_names="${BINARYNAMES:-gh}"
version="${VERSION:-latest}"
bin_location="${BINLOCATION:-/usr/local/bin}"
lib_location="${LIBLOCATION:-/usr/local/lib}"

set -- \
    install gh-release \
    "$repo" \
    "$binary_names" \
    --force \
    --version "$version" \
    --bin-location "$bin_location" \
    --lib-location "$lib_location"

if [ -n "${LIBNAME:-}" ]; then
    set -- "$@" --lib-name "${LIBNAME}"
fi

if [ -n "${ASSETREGEX:-}" ]; then
    set -- "$@" --asset-regex "${ASSETREGEX}"
fi

if [ -n "${RELEASETAGREGEX:-}" ]; then
    set -- "$@" --release-tag-regex "${RELEASETAGREGEX}"
fi

if [ -n "${ADDITIONALFLAGS:-}" ]; then
    # Word-split ADDITIONALFLAGS intentionally so multiple flags can be passed.
    # shellcheck disable=SC2086
    set -- "$@" ${ADDITIONALFLAGS}
fi

"$nanolayer_location" "$@"

echo "Done!"
