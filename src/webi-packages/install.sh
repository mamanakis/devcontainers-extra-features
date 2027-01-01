#!/bin/sh


set -e

USERNAME="${USERNAME:-"${_REMOTE_USER:-"automatic"}"}"
PACKAGES="${PACKAGES:-""}"

if [ "$(id -u)" -ne 0 ]; then
    echo "Script must be run as root. Use sudo, su, or add \"USER root\" to your Dockerfile before running this script."
    exit 1
fi

. ./library_scripts.sh

ensure_nanolayer nanolayer_location "v0.8.0"

. ./utils.sh

install_webi "$(determine_user "$USERNAME")" "$PACKAGES"
