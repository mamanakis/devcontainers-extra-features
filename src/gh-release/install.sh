#!/bin/sh
# shellcheck shell=sh
set -eu

if [ ! -f "./library_scripts.sh" ]; then
    echo "Error: ./library_scripts.sh not found in $(pwd)" >&2
    exit 1
fi

. ./library_scripts.sh

require_root

repo="${REPO:-cli/cli}"
binary_names="${BINARYNAMES:-gh}"
version="${VERSION:-latest}"
bin_location="${BINLOCATION:-/usr/local/bin}"
lib_location="${LIBLOCATION:-/usr/local/lib}"

case "$repo" in
    -* | *[[:space:]]* | /* | */ | */*/* )
        echo "(!) Invalid repo value (expected owner/repo): ${repo}" >&2
        exit 1
        ;;
    */* ) ;;
    * )
        echo "(!) Invalid repo value (expected owner/repo): ${repo}" >&2
        exit 1
        ;;
esac

case "$binary_names" in
    *[[:space:]]* )
        echo "(!) Invalid binaryNames value (must be comma-separated without spaces): ${binary_names}" >&2
        exit 1
        ;;
esac
validate_csv_tokens "binaryNames" "$binary_names" "false"

case "$version" in
    "" | -* | *[[:space:]]* )
        echo "(!) Invalid version value: ${version}" >&2
        exit 1
        ;;
esac

case "$bin_location" in
    "" | -* | *[[:space:]]* )
        echo "(!) Invalid binLocation value: ${bin_location}" >&2
        exit 1
        ;;
esac

case "$lib_location" in
    "" | -* | *[[:space:]]* )
        echo "(!) Invalid libLocation value: ${lib_location}" >&2
        exit 1
        ;;
esac

if [ -n "${LIBNAME:-}" ]; then
    case "${LIBNAME}" in
        -* | *[[:space:]]* )
            echo "(!) Invalid libName value: ${LIBNAME}" >&2
            exit 1
            ;;
    esac
fi

ensure_nanolayer nanolayer_location "v0.8.0"

if [ -z "${nanolayer_location:-}" ] || { [ ! -x "$nanolayer_location" ] && ! command -v "$nanolayer_location" >/dev/null 2>&1; }; then
    echo "Error: failed to locate an executable nanolayer binary" >&2
    exit 1
fi

if [ -f /etc/alpine-release ] && [ ! -f /etc/ssl/certs/ca-certificates.crt ]; then
    "$nanolayer_location" install apk ca-certificates
fi

set -- \
    install gh-release \
    "$repo" \
    "$binary_names" \
    --force \
    --version="$version" \
    --bin-location="$bin_location" \
    --lib-location="$lib_location"

if [ -n "${LIBNAME:-}" ]; then
    set -- "$@" --lib-name="${LIBNAME}"
fi

if [ -n "${ASSETREGEX:-}" ]; then
    set -- "$@" --asset-regex="${ASSETREGEX}"
fi

if [ -n "${RELEASETAGREGEX:-}" ]; then
    set -- "$@" --release-tag-regex="${RELEASETAGREGEX}"
fi

if [ -n "${ADDITIONALFLAGS:-}" ]; then
    # Word-split ADDITIONALFLAGS intentionally (with globbing disabled) so multiple flags can be passed.
    set -f
    # shellcheck disable=SC2086
    set -- "$@" ${ADDITIONALFLAGS}
    set +f
fi

"$nanolayer_location" "$@"

echo "Done!"
