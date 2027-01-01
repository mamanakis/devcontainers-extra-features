#!/bin/sh
# shellcheck shell=sh
set -eu

. ./library_scripts.sh

require_root

ensure_nanolayer nanolayer_location "v0.8.0"
"$nanolayer_location" install pkg 'curl,ca-certificates'

installer=$(mktemp)
if ! clean_download "https://tailscale.com/install.sh" "${installer}"; then
    rm -f "${installer}"
    exit 1
fi
if ! sh "${installer}"; then
    rm -f "${installer}"
    exit 1
fi
rm -f "${installer}"

echo "Done!"
