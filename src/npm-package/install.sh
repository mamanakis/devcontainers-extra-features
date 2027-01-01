#!/bin/sh

set -e

. ./library_scripts.sh

PACKAGE=${PACKAGE:-""}
VERSION=${VERSION:-"latest"}
BUILDDEPS=${BUILDDEPS:-""}

if [ -z "$PACKAGE" ]; then
	echo "'package' variable is empty, skipping"
	exit 0
fi

require_root

install_build_deps() {
	if [ -z "$BUILDDEPS" ]; then
		return 0
	fi
	pkg_mgr=$(detect_pkg_manager || true)
	case "$pkg_mgr" in
		apt-get)
			ensure_nanolayer nanolayer_location "v0.7.0"
			"$nanolayer_location" install apt-get "$BUILDDEPS"
			;;
		apk)
			# shellcheck disable=SC2046 # Intentional word-splitting of space-converted package list
			apk add --no-cache $(printf '%s' "$BUILDDEPS" | tr ',' ' ')
			;;
	esac
}

install_via_npm() {
	PACKAGE=$1

	install_build_deps

	# install node+npm if does not exist
	if ! type npm >/dev/null 2>&1; then
		echo "Installing node and npm..."
		ensure_nanolayer nanolayer_location "v0.7.0"
		"$nanolayer_location" install devcontainer-feature \
			"ghcr.io/devcontainers/features/node:2" --option version="lts"
		export NVM_DIR=/usr/local/share/nvm
		[ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh"
		[ -s "$NVM_DIR/bash_completion" ] && . "$NVM_DIR/bash_completion"
	fi

	if [ "$VERSION" = "latest" ]; then
		npm_installation="$PACKAGE"
	else
		npm_installation="${PACKAGE}@${VERSION}"
	fi

	if npm list --global --depth 0 --omit dev 2>/dev/null | grep -Fq "$npm_installation"; then
		echo "$PACKAGE already exists - skipping installation"
		exit 0
	fi

	npm install -g --omit=dev "$npm_installation"
}

install_via_npm "$PACKAGE" "$VERSION"
