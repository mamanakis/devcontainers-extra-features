#!/bin/sh


set -e

. ./library_scripts.sh

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/nanolayer
# `ensure_nanolayer` is a bash function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
ensure_nanolayer nanolayer_location "v0.8.0"




if [ -z "${PACKAGES:-}" ]; then
    echo "'packages' variable is empty, skipping"
    exit 0
fi

set -- install apt-get

if [ -n "${PPAS:-}" ]; then
    set -- "$@" --ppas "${PPAS}"
fi

if [ "${FORCE_PPAS_ON_NON_UBUNTU:-}" = "true" ]; then
    set -- "$@" --force-ppas-on-non-ubuntu
fi

set -- "$@" "$PACKAGES"

"$nanolayer_location" "$@"
