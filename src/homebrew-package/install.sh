#!/bin/sh
# shellcheck shell=sh
set -eu

. ./library_scripts.sh

PACKAGE="${PACKAGE:-}"
VERSION="${VERSION:-latest}"
INSTALLATION_FLAGS="${INSTALLATION_FLAGS:-}"

if [ -z "$PACKAGE" ]; then
	echo "'package' variable is empty, skipping"
	exit 0
fi

require_root
resolve_remote_user_home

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

install_via_homebrew() {
	package=$1
	version=$2
	installation_flags=$3

	# install Homebrew if it does not exist
	if ! command -v brew >/dev/null 2>&1; then
		echo "Installing Homebrew..."

		# nanolayer is a cli utility which keeps container layers as small as possible
		# source code: https://github.com/mamanakis/nanolayer
		# `ensure_nanolayer` finds any existing nanolayer installation, and if missing,
		# downloads a temporary copy that is automatically deleted when the script exits.
		ensure_nanolayer nanolayer_location "v0.8.0"

		if ! command -v bash >/dev/null 2>&1; then
			"$nanolayer_location" install pkg bash
		fi

		"$nanolayer_location" \
			install \
			devcontainer-feature \
			"ghcr.io/meaningful-ooo/devcontainer-features/homebrew:2.0.3" \
			--option shallow_clone='true' --option update="true"
		if [ -d /home/linuxbrew/.linuxbrew/bin ] && [ -d /etc/profile.d ]; then
			cat <<'BREW_PROFILE_EOF' >/etc/profile.d/nanolayer-homebrew.sh
export HOMEBREW_PREFIX="/home/linuxbrew/.linuxbrew"
export HOMEBREW_CELLAR="/home/linuxbrew/.linuxbrew/Cellar"
export HOMEBREW_REPOSITORY="/home/linuxbrew/.linuxbrew/Homebrew"
export PATH="/home/linuxbrew/.linuxbrew/bin:/home/linuxbrew/.linuxbrew/sbin:${PATH}"
export MANPATH="/home/linuxbrew/.linuxbrew/share/man:${MANPATH:-}"
export INFOPATH="/home/linuxbrew/.linuxbrew/share/info:${INFOPATH:-}"
BREW_PROFILE_EOF
			chmod 0644 /etc/profile.d/nanolayer-homebrew.sh
		fi
		if [ -s /etc/profile.d/nanolayer-homebrew.sh ]; then
			# shellcheck disable=SC1091
			. /etc/profile.d/nanolayer-homebrew.sh
		fi
	fi

	brew_prefix="${HOMEBREW_PREFIX:-/home/linuxbrew/.linuxbrew}"
	if [ ! -d "${brew_prefix}/Homebrew" ] && command -v brew >/dev/null 2>&1; then
		brew_bin=$(command -v brew)
		brew_prefix=$(dirname "$(dirname "$brew_bin")")
	fi

	if [ "$version" = "latest" ]; then
		package_full="$package"
	else
		package_full="${package}@${version}"
	fi
	# Solves CVE-2022-24767 mitigation in Git >2.35.2
	# For more information: https://github.blog/2022-04-12-git-security-vulnerability-announced/
	git config --system --add safe.directory "${brew_prefix}/Homebrew/Library/Taps/homebrew/homebrew-core"

	su - "$_REMOTE_USER" <<EOF
		set -eu

		brew_safe_install() {
			local pkg="\$1"

			# The reason for "--overwrite" flag is to not fail when a similarly
			# named binary is already linked
			brew install $installation_flags --overwrite "\$pkg" --only-dependencies

			# The reason we first installing dependencies and only then the main
			# package is that some packages are big enough to reach the linux
			# open file limit. While normally this limit can be changed, the current
			# devcontainer feature building phase run unprivileged and therfore
			# cannot change the hard nofile limit from host machine during feature
			# build time.
			brew install $installation_flags --overwrite "\$pkg"
		}

		if [ "$version" = "latest" ] || brew info --formula "$package_full" >/dev/null 2>&1; then
			# If installing latest or the versioned formula exists, install the regular way
			brew_safe_install "$package_full"
			brew link --overwrite --force "$package_full"
		else
			# Unshallow and extract into a temporary local tap as last resort
			core_tap="\$(brew --prefix)/Homebrew/Library/Taps/homebrew/homebrew-core"
			if [ ! -d "\$core_tap" ]; then
				brew tap homebrew/core
			else
				echo "Unshallowing homebrew-core. This could take a while."
				git -C "\$core_tap" fetch --unshallow
			fi
			brew tap-new --no-git local/extract
			brew extract --force --version="$version" "$package" local/extract

			brew_safe_install "local/extract/$package_full"
			brew link --overwrite --force "local/extract/$package_full"

			# attempt to remove temporary tap in order to save disk space
			set +e
			brew untap local/extract --force
			set -e
		fi
EOF
}

install_via_homebrew "$PACKAGE" "$VERSION" "$INSTALLATION_FLAGS"
