#!/bin/sh
set -eu

if [ -z "${PACKAGES:-}" ]; then
    echo "'packages' variable is empty, skipping"
    exit 0
fi

. ./library_scripts.sh

validate_csv_tokens "packages" "$PACKAGES" "true"
if [ -n "${PPAS:-}" ]; then
    validate_csv_tokens "ppas" "$PPAS" "false"
fi

require_root

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/nanolayer
# `ensure_nanolayer` finds any existing nanolayer installation, and if missing,
# downloads a temporary copy that is automatically deleted when the script exits.
ensure_nanolayer nanolayer_location "v0.8.0"

set -- install apt-get

if [ -n "${PPAS:-}" ]; then
    set -- "$@" --ppas "$PPAS"
fi

if [ "${CLEAN_PPAS:-true}" = "false" ]; then
    set -- "$@" --no-clean-ppas
else
    set -- "$@" --clean-ppas
fi

if [ "${PRESERVE_APT_LIST:-true}" = "false" ]; then
    set -- "$@" --no-preserve-apt-list
else
    set -- "$@" --preserve-apt-list
fi

if [ "${FORCE_PPAS_ON_NON_UBUNTU:-false}" = "true" ]; then
    set -- "$@" --force-ppas-on-non-ubuntu
fi

set -- "$@" "$PACKAGES"

"$nanolayer_location" "$@"
