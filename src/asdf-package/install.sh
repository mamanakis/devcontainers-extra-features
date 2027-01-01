#!/bin/sh

# This is part of devcontainers-extra script library
# source: https://github.com/devcontainers-extra/features
set -ex

. ./library_scripts.sh

PLUGIN=${PLUGIN:-""}
VERSION=${VERSION:-"latest"}
PLUGINREPO=${PLUGINREPO:-""}
LATESTVERSIONPATTERN=${LATESTVERSIONPATTERN:-""}
BUILDDEPS=${BUILDDEPS:-""}

if [ -z "$PLUGIN" ]; then
	echo "'plugin' variable is empty, skipping"
	exit 0
fi

require_root

check_alpine_packages() {
    apk add -v --no-cache "$@"
}

install_via_asdf() {
	PLUGIN=$1
	VERSION=$2
	REPO=$3

	# install git, curl, and optional native build dependencies
	if grep -Eq '^(ID|ID_LIKE)=.*alpine' /etc/os-release 2>/dev/null; then
		if [ -n "$BUILDDEPS" ]; then
			# shellcheck disable=SC2046 # Intentional word-splitting of space-converted package list
			check_alpine_packages curl git ca-certificates $(printf '%s' "$BUILDDEPS" | tr ',' ' ')
		else
			check_alpine_packages curl git ca-certificates
		fi
	elif grep -Eq '^(ID|ID_LIKE)=.*debian' /etc/os-release 2>/dev/null; then
		apt_pkgs="curl,git,ca-certificates"
		if [ -n "$BUILDDEPS" ]; then
			apt_pkgs="${apt_pkgs},${BUILDDEPS}"
		fi
		ensure_nanolayer nanolayer_location "v0.7.0"
		"$nanolayer_location" install apt-get "$apt_pkgs"
	fi


	# asdf may be installed somewhere on the machine, but we need it to be accessible to the remote user
	# the code bellow will return 2 only when asdf is available, and 1 otherwise
	set +e
	su - "$_REMOTE_USER" <<EOF
		if type asdf >/dev/null 2>&1; then
			exit 2
		fi
		exit 1
EOF
	exit_code=$?
	set -e

	if [ "${exit_code}" -eq 2 ]; then
		# asdf already available to remote user, use it
		su - "$_REMOTE_USER" <<EOF

			if asdf list "$PLUGIN" >/dev/null 2>&1; then
				echo "$PLUGIN  already exists - skipping adding it"
			else
				asdf plugin add "$PLUGIN" "$REPO"
			fi

 			if [ "${VERSION}" = "latest" ] ; then
				resolved_version=$(asdf latest "$PLUGIN" "$LATESTVERSIONPATTERN")
			else
				resolved_version=$VERSION
			fi

			asdf install "$PLUGIN" "$resolved_version"
			asdf global "$PLUGIN" "$resolved_version"
EOF
	else
		# asdf is not available to remote user, install it, then update rc files


		su - "$_REMOTE_USER" <<EOF
			git clone --depth=1 \
					-c core.eol=lf \
					-c core.autocrlf=false \
					-c fsck.zeroPaddedFilemode=ignore \
					-c fetch.fsck.zeroPaddedFilemode=ignore \
					-c receive.fsck.zeroPaddedFilemode=ignore \
					"https://github.com/asdf-vm/asdf.git" --branch v0.12.0 $_REMOTE_USER_HOME/.asdf 2>&1

			. $_REMOTE_USER_HOME/.asdf/asdf.sh
			if asdf list "$PLUGIN" >/dev/null 2>&1; then
				echo "$PLUGIN  already exists - skipping adding it"
			else
				asdf plugin add "$PLUGIN" "$REPO"
			fi

EOF


		# I resolve the version like this because in bash resolving
		# a subshell take prevedent to su, so we must resolve variables
		# pre using them in final su clause.
		# I hate bash.
		resolved_version=$(su - "$_REMOTE_USER" <<EOF
			. $_REMOTE_USER_HOME/.asdf/asdf.sh > /dev/null 2>&1

			if [ "${VERSION}" = "latest" ] ; then
				asdf latest "$PLUGIN" "$LATESTVERSIONPATTERN"
			else
				echo $VERSION
			fi
EOF
)
		su - "$_REMOTE_USER" <<EOF
			. $_REMOTE_USER_HOME/.asdf/asdf.sh
			asdf install "$PLUGIN" "$resolved_version"
			asdf global "$PLUGIN" "$resolved_version"

EOF
		updaterc ". $_REMOTE_USER_HOME/.asdf/asdf.sh"
	fi
}

install_via_asdf "$PLUGIN" "$VERSION" "$PLUGINREPO"
