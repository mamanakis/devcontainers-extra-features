#!/usr/bin/env bash
set -eu

. ./library_scripts.sh

PACKAGE="${PACKAGE:-}"
VERSION="${VERSION:-latest}"
INJECTIONS="${INJECTIONS:-}"
INCLUDEDEPS="${INCLUDEDEPS:-false}"
INTERPRETER="${INTERPRETER:-}"

# PEP 668 compatibility
export PIP_BREAK_SYSTEM_PACKAGES=1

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

if [ -n "$INTERPRETER" ]; then
	case "$INTERPRETER" in
		-* | *[[:space:]]* )
			echo "(!) Invalid interpreter value: ${INTERPRETER}" >&2
			exit 1
			;;
	esac
fi

install_via_pipx() {
	local INTERPRETER=$1
	local PACKAGE=$2
	local VERSION=$3
	local INJECTIONS=$4
	local INCLUDEDEPS=$5

	if [ -n "$INTERPRETER" ]; then
		if ! command -v "$INTERPRETER" >/dev/null 2>&1; then
			echo "interpreter given is invalid: $INTERPRETER" >&2
			exit 1
		fi
		local _interpreter=$INTERPRETER
	else
		local _interpreter="python3"
	fi

	if [ -z "$INTERPRETER" ]; then # if interpreter selected manually - it should exist (validated above)

		if [ "$_interpreter" = "python3" ]; then
			local sys_packages=""

			# if no python - install it
			if ! command -v python3 >/dev/null 2>&1; then
				echo "installing python3"
				sys_packages="${sys_packages:+${sys_packages},}python3-minimal|python3"
			fi

			# if no pip - install it
			if ! command -v pip3 >/dev/null 2>&1; then
				echo "installing libffi and pip"
				sys_packages="${sys_packages:+${sys_packages},}libffi-dev|libffi-devel,python3-pip|py3-pip"
			fi

			if ! python3 -Im ensurepip --version >/dev/null 2>&1; then
				echo "installing python3-venv"
				sys_packages="${sys_packages:+${sys_packages},}python3-venv|python3"
			fi

			if [ -n "$sys_packages" ]; then
				ensure_nanolayer nanolayer_location "v0.8.0"
				"$nanolayer_location" install pkg "$sys_packages"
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

		# Create pipx group, dir, and set permissions
		if ! grep -q "^pipx:" /etc/group 2>/dev/null; then
			if command -v groupadd >/dev/null 2>&1; then
				groupadd -r pipx
			elif command -v addgroup >/dev/null 2>&1; then
				addgroup -S pipx
			fi
		fi
		if command -v usermod >/dev/null 2>&1; then
			usermod -a -G pipx "${_REMOTE_USER}"
		elif command -v addgroup >/dev/null 2>&1; then
			addgroup "${_REMOTE_USER}" pipx 2>/dev/null || true
		fi
		umask 0022
		mkdir -p "${PIPX_BIN_DIR}"
		if getent group pipx >/dev/null 2>&1; then
			chown -R root:pipx "${PIPX_HOME}"
		else
			chown -R root "${PIPX_HOME}"
		fi
		chmod -R g+r,g-w,o-w "${PIPX_HOME}"

		"$_interpreter" -m pip install --disable-pip-version-check --no-cache-dir --user pipx 2>&1
		"${PYTHONUSERBASE}/bin/pipx" install --pip-args=--no-cache-dir --force pipx

		updaterc "export PIPX_HOME=\"${PIPX_HOME}\""
		updaterc "export PIPX_BIN_DIR=\"${PIPX_BIN_DIR}\""
		updaterc "if [[ \"\${PATH}\" != *\"\${PIPX_BIN_DIR}\"* ]]; then export PATH=\"\${PATH}:\${PIPX_BIN_DIR}\"; fi"
	}

	local pipx_mode="bin"
	local pipx_bin="pipx"

	if "$_interpreter" -m pip list 2>/dev/null | grep -Fq pipx; then
		# if pipx exists in the selected interpreter - use it
		pipx_mode="module"
	elif [ -n "$INTERPRETER" ]; then
		# if interpreter was explicitly selected, and pipx is not installed with it - install it
		_install_pipx
		pipx_mode="module"
	elif command -v pipx >/dev/null 2>&1; then
		# if a global pipx is installed - use it
		pipx_mode="bin"
		pipx_bin="pipx"
	else
		# if no pipx installed whatsoever - install it
		_install_pipx
		pipx_mode="bin"
		pipx_bin="${PYTHONUSERBASE}/bin/pipx"
	fi

	_run_pipx() {
		if [ "$pipx_mode" = "module" ]; then
			"$_interpreter" -m pipx "$@"
		else
			"$pipx_bin" "$@"
		fi
	}

	# pipx >= 1.22 refuses to write shared libraries if PIPX_HOME is owned by another user or group/other-writable
	umask 0022
	chown -R root "${PIPX_HOME}"
	chmod -R g+r,g-w,o-w "${PIPX_HOME}"

	if _run_pipx list --short 2>/dev/null | grep -Fq "$PACKAGE"; then
		echo "$PACKAGE already exists - skipping installation"
	else
		if [ "$VERSION" = "latest" ]; then
			pipx_installation="$PACKAGE"
		else
			pipx_installation="$PACKAGE==$VERSION"
		fi

		# install main package
		if [ "$INCLUDEDEPS" = "true" ]; then
			_run_pipx install --pip-args '--no-cache-dir --force-reinstall' -f "$pipx_installation" --include-deps
		else
			_run_pipx install --pip-args '--no-cache-dir --force-reinstall' -f "$pipx_installation"
		fi

		# install injections (if provided)
		if [ -n "$INJECTIONS" ]; then
			local -a injections_array=()
			read -r -a injections_array <<< "$INJECTIONS"

			for inj in "${injections_array[@]}"; do
				case "$inj" in
					-* )
						echo "(!) Invalid injection token: ${inj}" >&2
						exit 1
						;;
				esac
			done

			# Use a pip constraint file (not -r / --force-reinstall) so pipx >= 1.22
			# does not reject the inject for replacing the managed main package.
			inject_pip_args="--no-cache-dir"
			tmp_constraints_file=""
			if [ "$VERSION" != "latest" ]; then
				tmp_constraints_file="/tmp/pipx-constraints.txt"
				echo "$pipx_installation" >"$tmp_constraints_file"
				inject_pip_args="${inject_pip_args} -c ${tmp_constraints_file}"
			fi

			for inj in "${injections_array[@]}"; do
				_run_pipx inject --pip-args="${inject_pip_args}" -f "$PACKAGE" "$inj"
			done

			if [ -n "$tmp_constraints_file" ]; then
				rm -f "$tmp_constraints_file"
			fi
		fi

		# cleaning pipx to save disk space
		rm -rf "$PYTHONUSERBASE"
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
