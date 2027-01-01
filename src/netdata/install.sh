#!/bin/sh
# shellcheck shell=sh
set -eu

. ./library_scripts.sh

require_root

ensure_nanolayer nanolayer_location "v0.8.0"
"$nanolayer_location" install pkg 'curl,ca-certificates'

kickstart=$(mktemp)
if ! clean_download "https://get.netdata.cloud/kickstart.sh" "${kickstart}"; then
    rm -f "${kickstart}"
    exit 1
fi
if ! sh "${kickstart}" --no-updates --stable-channel --disable-telemetry; then
    rm -f "${kickstart}"
    exit 1
fi
rm -f "${kickstart}"

echo "Done!"
