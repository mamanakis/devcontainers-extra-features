#!/bin/sh

set -e

. ./library_scripts.sh

PACKAGE=${PACKAGE:-""}
VERSION=${VERSION:-"latest"}
BUILDDEPS=${BUILDDEPS:-""}
NODEVERSION=${NODEVERSION:-"lts"}
FORCE=${FORCE:-"false"}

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
			ensure_nanolayer nanolayer_location "v0.8.0"
			"$nanolayer_location" install apt-get "$BUILDDEPS"
			;;
		apk)
			apk_deps=$(printf '%s' "$BUILDDEPS" | tr ',' ' ')
			set --
			# shellcheck disable=SC2086 # Intentional word-splitting of space-converted package list
			for dep in $apk_deps; do
				if [ "$dep" = "build-essential" ]; then
					set -- "$@" build-base
				else
					set -- "$@" "$dep"
				fi
			done
			if [ "$#" -gt 0 ]; then
				apk add --no-cache "$@"
			fi
			;;
	esac
}

activate_nvm_path() {
	if [ -d /usr/local/share/nvm/current/bin ]; then
		case ":$PATH:" in
			*:/usr/local/share/nvm/current/bin:*) ;;
			*) export PATH="/usr/local/share/nvm/current/bin:$PATH" ;;
		esac
	fi
	export NVM_DIR=/usr/local/share/nvm
	# shellcheck disable=SC1091
	[ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh"
	# shellcheck disable=SC1091
	[ -s "$NVM_DIR/bash_completion" ] && . "$NVM_DIR/bash_completion"
	return 0
}

ensure_node_and_npm() {
	if ! type npm >/dev/null 2>&1; then
		activate_nvm_path
	fi

	need_node=0
	if ! type npm >/dev/null 2>&1; then
		need_node=1
	elif [ -n "$NODEVERSION" ] && [ "$NODEVERSION" != "lts" ] && [ "$NODEVERSION" != "latest" ]; then
		current_node=$(node -v 2>/dev/null || true)
		case "$current_node" in
			"v${NODEVERSION}" | "v${NODEVERSION}."*) ;;
			*) need_node=1 ;;
		esac
	fi

	if [ "$need_node" -eq 1 ]; then
		echo "Installing node (${NODEVERSION}) and npm..."
		ensure_nanolayer nanolayer_location "v0.8.0"
		"$nanolayer_location" install devcontainer-feature \
			"ghcr.io/devcontainers/features/node:2" --option version="$NODEVERSION"
		activate_nvm_path
	fi
}

expose_nvm_bins() {
	if [ -d /usr/local/share/nvm/current/bin ]; then
		for bin_path in /usr/local/share/nvm/current/bin/*; do
			[ -e "$bin_path" ] || continue
			bin_name=$(basename "$bin_path")
			if [ ! -e "/usr/local/bin/$bin_name" ]; then
				ln -s "$bin_path" "/usr/local/bin/$bin_name"
			fi
		done
	fi
}

install_via_npm() {
	PACKAGE=$1

	install_build_deps
	ensure_node_and_npm

	if [ "$VERSION" = "latest" ] || [ -z "$VERSION" ]; then
		npm_installation="$PACKAGE"
	else
		npm_installation="${PACKAGE}@${VERSION}"
	fi

	if [ "$FORCE" != "true" ] && npm list --global --depth 0 --omit dev 2>/dev/null | grep -Fq "$npm_installation"; then
		echo "$PACKAGE already exists - skipping installation"
		expose_nvm_bins
		exit 0
	fi

	if [ "$FORCE" = "true" ]; then
		npm install -g --force --omit=dev "$npm_installation"
	else
		npm install -g --omit=dev "$npm_installation"
	fi

	expose_nvm_bins
}

install_via_npm "$PACKAGE" "$VERSION"
