#!/bin/sh
# shellcheck shell=sh
set -eu

. ./library_scripts.sh

require_root

ensure_nanolayer nanolayer_location "v0.8.0"
"$nanolayer_location" install pkg 'curl,ca-certificates'

installer=$(mktemp)
if ! clean_download "https://install-cli.jfrog.io" "${installer}"; then
    rm -f "${installer}"
    exit 1
fi
if ! sh "${installer}"; then
    rm -f "${installer}"
    exit 1
fi
rm -f "${installer}"

resolve_remote_user_home
if id -u "${_REMOTE_USER}" >/dev/null 2>&1; then
    chown "${_REMOTE_USER}" /usr/local/bin/jf
fi
chmod a+rx /usr/local/bin/jf

echo "Done!"
