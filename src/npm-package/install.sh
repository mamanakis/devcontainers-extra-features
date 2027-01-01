#!/bin/sh
# shellcheck shell=sh
set -eu

. ./library_scripts.sh

PACKAGE="${PACKAGE:-}"
VERSION="${VERSION:-latest}"
BUILDDEPS="${BUILDDEPS:-}"
NODEVERSION="${NODEVERSION:-lts}"
FORCE="${FORCE:-false}"

if [ -z "$PACKAGE" ]; then
	echo "'package' variable is empty, skipping"
	exit 0
fi

require_root

case "$PACKAGE" in
	-* | *[[:space:]]* )
		echo "(!) Invalid package value: ${PACKAGE}" >&2
		exit 1
		;;
esac

case "$VERSION" in
	"" | -* | *[[:space:]]* )
		echo "(!) Invalid version value: ${VERSION}" >&2
		exit 1
		;;
esac

case "$NODEVERSION" in
	"" | -* | *[[:space:]]* )
		echo "(!) Invalid nodeVersion value: ${NODEVERSION}" >&2
		exit 1
		;;
esac

normalize_build_deps() {
	_rest="$1"
	_out=""
	while [ -n "$_rest" ]; do
		case "$_rest" in
			*,*)
				_group="${_rest%%,*}"
				_rest="${_rest#*,}"
				;;
			*)
				_group="$_rest"
				_rest=""
				;;
		esac
		if [ "$_group" = "build-essential" ]; then
			_group="build-essential|build-base"
		fi
		if [ -z "$_out" ]; then
			_out="$_group"
		else
			_out="${_out},${_group}"
		fi
	done
	printf '%s\n' "$_out"
}

install_build_deps() {
	if [ -z "$BUILDDEPS" ]; then
		return 0
	fi
	validate_csv_tokens "buildDeps" "$BUILDDEPS" "true"
	normalized_deps=$(normalize_build_deps "$BUILDDEPS")
	ensure_nanolayer nanolayer_location "v0.8.0"
	"$nanolayer_location" install pkg "$normalized_deps"
}

activate_nvm_path() {
	if [ -d /usr/local/share/nvm/current/bin ]; then
		case ":$PATH:" in
			*:/usr/local/share/nvm/current/bin:*) ;;
			*) export PATH="/usr/local/share/nvm/current/bin:$PATH" ;;
		esac
	fi
	export NVM_DIR=/usr/local/share/nvm
	if [ -s "$NVM_DIR/nvm.sh" ]; then
		set +u
		# shellcheck disable=SC1091
		. "$NVM_DIR/nvm.sh"
		set -u
	fi
	if [ -s "$NVM_DIR/bash_completion" ]; then
		set +u
		# shellcheck disable=SC1091
		. "$NVM_DIR/bash_completion"
		set -u
	fi
	return 0
}

ensure_node_and_npm() {
	if ! command -v npm >/dev/null 2>&1; then
		activate_nvm_path
	fi

	need_node=0
	if ! command -v npm >/dev/null 2>&1; then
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
		if ! command -v bash >/dev/null 2>&1; then
			"$nanolayer_location" install pkg bash
		fi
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
