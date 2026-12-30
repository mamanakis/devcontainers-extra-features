#!/bin/sh


set -e

. ./library_scripts.sh

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/nanolayer
# `ensure_nanolayer` is a bash function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
ensure_nanolayer nanolayer_location "v0.7.0"




set -- install apt-get "$PACKAGES"

if [ -n "${PPAS:-}" ]; then
    set -- "$@" --ppas "${PPAS}"
fi

if [ "${FORCE_PPAS_ON_NON_UBUNTU:-}" = "true" ]; then
    set -- "$@" --force-ppas-on-non-ubuntu
else
    set -- "$@" --no-force-ppas-on-non-ubuntu
fi

if [ "${CLEAN_PPAS:-}" = "true" ]; then
    set -- "$@" --clean-ppas
else
    set -- "$@" --no-clean-ppas
fi

if [ "${PRESERVE_APT_LIST:-}" = "true" ]; then
    set -- "$@" --preserve-apt-list
else
    set -- "$@" --no-preserve-apt-list
fi

"$nanolayer_location" "$@"
