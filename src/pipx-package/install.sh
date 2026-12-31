#!/usr/bin/env bash

set -e

. ./library_scripts.sh

PACKAGE=${PACKAGE:-""}
VERSION=${VERSION:-"latest"}
INJECTIONS=${INJECTIONS:-""}
INCLUDEDEPS=${INCLUDEDEPS:-"false"}
INTERPRETER=${INTERPRETER:-""}

#  PEP 668  compatibility
export PIP_BREAK_SYSTEM_PACKAGES=1

if [ -z "$PACKAGE" ]; then
	echo -e "'package' variable is empty, skipping"
	exit 0
fi

if [ "$(id -u)" -ne 0 ]; then
	echo -e 'Script must be run as
    root. Use sudo, su, or add "USER root" to your Dockerfile before running this script.'
	exit 1
fi

updaterc() {
	if cat /etc/os-release | grep "ID_LIKE=.*alpine.*\|ID=.*alpine.*"; then
		echo "Updating /etc/profile"
		echo -e "$1" >>/etc/profile
	fi
	if [[ "$(cat /etc/bash.bashrc)" != *"$1"* ]]; then
		echo "Updating /etc/bash.bashrc"
		echo -e "$1" >>/etc/bash.bashrc
	fi
	if [ -f "/etc/zsh/zshrc" ] && [[ "$(cat /etc/zsh/zshrc)" != *"$1"* ]]; then
		echo "Updating /etc/zsh/zshrc"
		echo -e "$1" >>/etc/zsh/zshrc
	fi
}

install_via_pipx() {
	local INTERPRETER=$1
	local PACKAGE=$2
	local VERSION=$3
	local INJECTIONS=$4
	local INCLUDEDEPS=$5

	if [ -n "$INTERPRETER" ]; then
		if ! type $INTERPRETER >/dev/null 2>&1; then
			echo "interpreter given is invalid: $INTERPRETER"
			exit 1
		fi
		local _interpreter=$INTERPRETER
	else
		local _interpreter="python3"
	fi

	if [ -z "$INTERPRETER" ]; then # if interpreter selected manually - it should exists (validated above)

		if [ "$_interpreter" = "python3" ]; then
			apt_packages=""

			# if no python - install it
			if ! type python3 >/dev/null 2>&1; then
				echo "installing python3-minimal"
				apt_packages="${apt_packages:+${apt_packages},}python3-minimal"
			fi

			# if no pip - install it
			if ! type pip3 >/dev/null 2>&1; then
				echo "installing libffi-dev python3-pip"
				apt_packages="${apt_packages:+${apt_packages},}libffi-dev,python3-pip"
			fi

			if ! python3 -Im ensurepip --version >/dev/null 2>&1; then
				echo "installing python3-venv"
				apt_packages="${apt_packages:+${apt_packages},}python3-venv"
			fi

			if [ -n "$apt_packages" ]; then
				ensure_nanolayer nanolayer_location "v0.7.0"
				"$nanolayer_location" install apt-get "$apt_packages"
			fi
		fi
	fi

	export PYTHONUSERBASE=/tmp/pip-tmp
	export PIP_CACHE_DIR=/tmp/pip-tmp/cache

	export PIPX_HOME=${PIPX_HOME:-"/usr/local/py-utils"}
	export PIPX_BIN_DIR="${PIPX_HOME}/bin"
	mkdir -p "${PIPX_HOME}"

	# pipx >= 1.22 refuses to trust a Python interpreter if it or any parent directory is group/other-writable
	# (e.g. /usr/local/python installed by ghcr.io/devcontainers/features/python has g+w).
	_harden_interpreter_ancestors() {
		local target="$1"
		[ -n "$target" ] || return 0
		if [ -e "$target" ] && [ ! -L "$target" ]; then
			chmod g-w,o-w "$target" 2>/dev/null || true
		fi
		local dir
		dir="$(dirname "$target")"
		while [ -n "$dir" ]; do
			case "$dir" in
				/|.|/tmp|/var/tmp) break ;;
			esac
			if [ -d "$dir" ] && [ ! -L "$dir" ]; then
				chmod g-w,o-w "$dir" 2>/dev/null || true
			fi
			dir="$(dirname "$dir")"
		done
	}

	_interpreter_path="$(command -v "$_interpreter" 2>/dev/null || true)"
	if [ -n "$_interpreter_path" ]; then
		_harden_interpreter_ancestors "$_interpreter_path"
		_interpreter_realpath="$(readlink -f "$_interpreter_path" 2>/dev/null || true)"
		if [ -n "$_interpreter_realpath" ] && [ "$_interpreter_realpath" != "$_interpreter_path" ]; then
			_harden_interpreter_ancestors "$_interpreter_realpath"
		fi
	fi

	_install_pipx() {
		PATH="${PATH}:${PIPX_BIN_DIR}"

		# Create pipx group, dir, and set sticky bit
		if ! cat /etc/group | grep -e "^pipx:" >/dev/null 2>&1; then
			groupadd -r pipx
		fi
		usermod -a -G pipx "${_REMOTE_USER}"
		umask 0022
		mkdir -p "${PIPX_BIN_DIR}"
		chown -R root:pipx "${PIPX_HOME}"
		chmod -R g+r,g-w,o-w "${PIPX_HOME}"

		$_interpreter -m pip install --disable-pip-version-check --no-cache-dir --user pipx 2>&1
		$PYTHONUSERBASE/bin/pipx install --pip-args=--no-cache-dir --force pipx
		pipx_bin=$PYTHONUSERBASE/bin/pipx

		updaterc "export PIPX_HOME=\"${PIPX_HOME}\""
		updaterc "export PIPX_BIN_DIR=\"${PIPX_BIN_DIR}\""
		updaterc "if [[ \"\${PATH}\" != *\"\${PIPX_BIN_DIR}\"* ]]; then export PATH=\"\${PATH}:\${PIPX_BIN_DIR}\"; fi"
	}

	if $_interpreter -m pip list | grep pipx >/dev/null 2>&1; then
		# if pipx exists in the selected interpreter - use it
		pipx_bin="$_interpreter -m pipx"
	elif [ -n "$INTERPRETER" ]; then
		# if interpreter was *explicitely* selected,
		# and pipx is not installed with it - install it
		_install_pipx
		pipx_bin="$_interpreter -m pipx"
	elif type pipx >/dev/null 2>&1; then
		# if a global pipx is install - use it
		pipx_bin="pipx"
	else
		# if no pipx installed what so ever - install it
		_install_pipx
		pipx_bin=$PYTHONUSERBASE/bin/pipx
	fi

	# pipx >= 1.22 refuses to write shared libraries if PIPX_HOME is owned by another user or group/other-writable
	umask 0022
	chown -R root "${PIPX_HOME}"
	chmod -R g+r,g-w,o-w "${PIPX_HOME}"

	if [ "$(${pipx_bin} list --short | grep "$PACKAGE")" != "" ]; then
		echo "$PACKAGE  already exists - skipping installation"
	else
		if [ "$VERSION" = "latest" ]; then
			pipx_installation="$PACKAGE"
		else
			pipx_installation="$PACKAGE==$VERSION"
		fi

		include_deps_cmd=$(if [[ $INCLUDEDEPS == "true" ]]; then echo --include-deps; fi)
		# install main package
		${pipx_bin} install --pip-args '--no-cache-dir --force-reinstall' -f "$pipx_installation" $include_deps_cmd

		# install injections (if provided)
		injections_array=($INJECTIONS)
		injections_array_length="${#injections_array[@]}"

		if [ "${injections_array_length}" -gt 0 ]; then
			# Use a pip constraint file (not -r / --force-reinstall) so pipx >= 1.22
			# does not reject the inject for replacing the managed main package.
			inject_pip_args="--no-cache-dir"
			tmp_constraints_file=""
			if [ "$VERSION" != "latest" ]; then
				tmp_constraints_file="/tmp/pipx-constraints.txt"
				echo "$pipx_installation" >"$tmp_constraints_file"
				inject_pip_args="${inject_pip_args} -c ${tmp_constraints_file}"
			fi

			for ((i = 0; i < ${injections_array_length}; i++)); do
				${pipx_bin} inject --pip-args="${inject_pip_args}" -f "$PACKAGE" "${injections_array[$i]}"
			done

			if [ -n "$tmp_constraints_file" ]; then
				rm -f "$tmp_constraints_file"
			fi
		fi

		# cleaning pipx to save disk space
		rm -rf $PYTHONUSERBASE
	fi

	if [ -n "${_REMOTE_USER:-}" ] && [ "${_REMOTE_USER}" != "root" ]; then
		if getent group pipx >/dev/null 2>&1; then
			chown -R "${_REMOTE_USER}:pipx" "${PIPX_HOME}"
		else
			chown -R "${_REMOTE_USER}" "${PIPX_HOME}"
		fi
		chmod -R g+r,g-w,o-w "${PIPX_HOME}"
	fi
}

install_via_pipx "$INTERPRETER" "$PACKAGE" "$VERSION" "$INJECTIONS" "$INCLUDEDEPS"
