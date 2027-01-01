#!/bin/sh
# shellcheck shell=sh
# Unified POSIX shell helper library for devcontainer features.
# Canonical source: scripts/library_scripts.sh (sync via scripts/sync_library_scripts.py).

__NANOLAYER_CLEANUP_DIRS="${__NANOLAYER_CLEANUP_DIRS:-}"

# Normalize CPU architecture names ("x86_64", "aarch64", "armv7l", "i386").
detect_arch() {
    _nl_raw_arch="${1:-$(uname -m)}"
    case "$_nl_raw_arch" in
        x86_64 | amd64)
            printf '%s\n' "x86_64"
            return 0
            ;;
        aarch64 | arm64)
            printf '%s\n' "aarch64"
            return 0
            ;;
        armv7l | armv7 | armhf | arm)
            printf '%s\n' "armv7l"
            return 0
            ;;
        i386 | i686)
            printf '%s\n' "i386"
            return 0
            ;;
        *)
            printf '%s\n' "$_nl_raw_arch"
            return 1
            ;;
    esac
}

_has_musl_loader() {
    for _nl_loader in /lib/ld-musl-*.so.1 /usr/lib/ld-musl-*.so.1; do
        if [ -e "$_nl_loader" ]; then
            return 0
        fi
    done
    return 1
}

# Detect C standard library implementation on Linux ("musl" or "gnu").
detect_libc() {
    if _has_musl_loader || [ -f /etc/alpine-release ]; then
        printf '%s\n' "musl"
        return 0
    fi
    if command -v ldd >/dev/null 2>&1 && ldd --version 2>&1 | grep -qi musl; then
        printf '%s\n' "musl"
        return 0
    fi
    printf '%s\n' "gnu"
}

# Detect the available system package manager.
detect_pkg_manager() {
    for _nl_pm in apt-get apk microdnf dnf yum tdnf zypper pacman; do
        if command -v "$_nl_pm" >/dev/null 2>&1; then
            printf '%s\n' "$_nl_pm"
            return 0
        fi
    done
    return 1
}

# Ensure the current script is running as root (UID 0).
require_root() {
    if [ "$(id -u)" -ne 0 ]; then
        echo 'Script must be run as root. Use sudo, su, or add "USER root" to your Dockerfile before running this script.' >&2
        return 1
    fi
}

# Resolve and export _REMOTE_USER and _REMOTE_USER_HOME.
resolve_remote_user_home() {
    _REMOTE_USER="${_REMOTE_USER:-root}"
    export _REMOTE_USER

    if [ -z "${_REMOTE_USER_HOME:-}" ]; then
        if [ "$_REMOTE_USER" = "root" ]; then
            _REMOTE_USER_HOME="/root"
        elif command -v getent >/dev/null 2>&1; then
            _REMOTE_USER_HOME=$(getent passwd "$_REMOTE_USER" | awk -F: 'NR==1 {print $6}')
        fi
        if [ -z "${_REMOTE_USER_HOME:-}" ]; then
            # shellcheck disable=SC2016 # Expand $HOME inside the target user's login shell
            _REMOTE_USER_HOME=$(su - "$_REMOTE_USER" -c 'printf "%s" "$HOME"')
        fi
    fi
    export _REMOTE_USER_HOME
}

# Idempotently append a configuration snippet to system shell startup files.
updaterc() {
    if [ -z "${1:-}" ]; then
        return 0
    fi
    if [ -f /etc/alpine-release ] || grep -Eq '^(ID|ID_LIKE)=.*alpine' /etc/os-release 2>/dev/null; then
        if [ ! -f /etc/profile ] || ! grep -Fq "$1" /etc/profile; then
            echo "Updating /etc/profile"
            printf '%s\n' "$1" >>/etc/profile
        fi
    fi
    for _nl_rc in /etc/bash.bashrc /etc/bashrc /etc/zsh/zshrc; do
        if [ -f "$_nl_rc" ] && ! grep -Fq "$1" "$_nl_rc"; then
            echo "Updating $_nl_rc"
            printf '%s\n' "$1" >>"$_nl_rc"
        fi
    done
}

# Validate a comma-separated token list (and optional '|' fallback candidates).
# Rejects empty tokens and flag-like tokens starting with '-'.
validate_csv_tokens() {
    _nl_label="${1:-}"
    _nl_raw="${2:-}"
    _nl_allow_pipe="${3:-false}"

    if [ -z "$_nl_label" ]; then
        echo "validate_csv_tokens requires <label> <value> [allow_pipe]" >&2
        return 1
    fi

    case "$_nl_raw" in
        "" | ,* | *,,* | *,)
            echo "ERROR: '${_nl_label}' contains an empty token" >&2
            return 1
            ;;
    esac

    _nl_rest="$_nl_raw"
    while [ -n "$_nl_rest" ]; do
        case "$_nl_rest" in
            *,*)
                _nl_token="${_nl_rest%%,*}"
                _nl_rest="${_nl_rest#*,}"
                ;;
            *)
                _nl_token="$_nl_rest"
                _nl_rest=""
                ;;
        esac

        case "$_nl_token" in
            "" | -*)
                echo "ERROR: '${_nl_label}' contains an invalid token: '${_nl_token}'" >&2
                return 1
                ;;
        esac

        if [ "$_nl_allow_pipe" = "true" ]; then
            case "$_nl_token" in
                '|'* | *'||'* | *'|')
                    echo "ERROR: '${_nl_label}' contains an empty fallback candidate in '${_nl_token}'" >&2
                    return 1
                    ;;
            esac
            _nl_cand_rest="$_nl_token"
            while [ -n "$_nl_cand_rest" ]; do
                case "$_nl_cand_rest" in
                    *'|'*)
                        _nl_cand="${_nl_cand_rest%%|*}"
                        _nl_cand_rest="${_nl_cand_rest#*|}"
                        ;;
                    *)
                        _nl_cand="$_nl_cand_rest"
                        _nl_cand_rest=""
                        ;;
                esac
                case "$_nl_cand" in
                    "" | -*)
                        echo "ERROR: '${_nl_label}' contains an invalid fallback candidate: '${_nl_cand}'" >&2
                        return 1
                        ;;
                esac
            done
        fi
    done
    return 0
}

_cd_install_temp_wget() {
    _cd_pm=$1
    _cd_state_dir=$2
    _cd_pkgs="wget"

    case "$_cd_pm" in
        apt-get)
            mkdir -p "$_cd_state_dir/lists"
            if [ -d /var/lib/apt/lists ]; then
                cp -p -R /var/lib/apt/lists/. "$_cd_state_dir/lists/" 2>/dev/null || true
            fi
            if ! dpkg -s ca-certificates >/dev/null 2>&1; then
                _cd_pkgs="wget ca-certificates"
            fi
            # shellcheck disable=SC2086 # Intentional word-splitting over package list
            DEBIAN_FRONTEND=noninteractive apt-get update -y \
                && DEBIAN_FRONTEND=noninteractive apt-get -y install --no-install-recommends $_cd_pkgs
            ;;
        apk)
            apk add --no-cache ca-certificates
            apk add --no-cache --virtual .nanolayer-download-deps wget
            ;;
        microdnf | dnf | yum | tdnf)
            if ! rpm -q ca-certificates >/dev/null 2>&1; then
                _cd_pkgs="wget ca-certificates"
            fi
            # shellcheck disable=SC2086 # Intentional word-splitting over package list
            "$_cd_pm" -y install $_cd_pkgs
            ;;
        zypper)
            if ! rpm -q ca-certificates >/dev/null 2>&1; then
                _cd_pkgs="wget ca-certificates"
            fi
            # shellcheck disable=SC2086 # Intentional word-splitting over package list
            zypper --non-interactive install --no-recommends $_cd_pkgs
            ;;
        pacman)
            pacman -Sy --noconfirm --needed wget ca-certificates
            ;;
        *)
            return 1
            ;;
    esac
}

_cd_cleanup_temp_wget() {
    _cd_pm=$1
    _cd_state_dir=$2

    echo "removing temporary download dependencies"
    case "$_cd_pm" in
        apt-get)
            DEBIAN_FRONTEND=noninteractive apt-get -y purge wget --auto-remove
            echo "reverting apt lists"
            rm -rf /var/lib/apt/lists
            mkdir -p /var/lib/apt/lists
            if [ -d "$_cd_state_dir/lists" ]; then
                cp -p -R "$_cd_state_dir/lists/." /var/lib/apt/lists/ 2>/dev/null || true
            fi
            ;;
        apk)
            apk del --no-network .nanolayer-download-deps 2>/dev/null || apk del .nanolayer-download-deps
            ;;
        microdnf | dnf | yum | tdnf)
            "$_cd_pm" -y remove wget >/dev/null 2>&1 || true
            "$_cd_pm" clean all >/dev/null 2>&1 || true
            ;;
        zypper)
            zypper --non-interactive remove -u wget >/dev/null 2>&1 || true
            zypper clean -a >/dev/null 2>&1 || true
            ;;
        pacman)
            pacman -Rs --noconfirm wget >/dev/null 2>&1 || true
            pacman -Scc --noconfirm >/dev/null 2>&1 || true
            ;;
    esac
}

clean_download() {
    _cd_url="${1:-}"
    _cd_output="${2:-}"

    if [ -z "$_cd_url" ] || [ -z "$_cd_output" ]; then
        echo "clean_download requires <url> and <output_location>" >&2
        return 1
    fi

    _cd_tempdir=$(mktemp -d) || return 1
    _cd_downloader=""
    _cd_pkg_mgr=""
    _cd_downloader_installed=""

    if command -v curl >/dev/null 2>&1; then
        _cd_downloader="curl"
    elif command -v wget >/dev/null 2>&1; then
        _cd_downloader="wget"
    fi

    if [ -z "$_cd_downloader" ]; then
        if ! _cd_pkg_mgr=$(detect_pkg_manager); then
            echo "distro not supported: neither curl/wget nor a supported package manager found" >&2
            rm -rf "$_cd_tempdir"
            return 1
        fi
        if ! _cd_install_temp_wget "$_cd_pkg_mgr" "$_cd_tempdir"; then
            rm -rf "$_cd_tempdir"
            return 1
        fi
        _cd_downloader="wget"
        _cd_downloader_installed="true"
    fi

    if ! mkdir -p "$(dirname "$_cd_output")"; then
        if [ -n "$_cd_downloader_installed" ]; then
            _cd_cleanup_temp_wget "$_cd_pkg_mgr" "$_cd_tempdir"
        fi
        rm -rf "$_cd_tempdir"
        return 1
    fi

    _cd_max_attempts="${CLEAN_DOWNLOAD_RETRIES:-3}"
    _cd_delay="${CLEAN_DOWNLOAD_RETRY_DELAY:-2}"
    _cd_part="$_cd_tempdir/download.part"
    _cd_status=1
    _cd_attempt=1

    while [ "$_cd_attempt" -le "$_cd_max_attempts" ]; do
        rm -f "$_cd_part"
        if [ "$_cd_downloader" = "wget" ]; then
            if wget -q "$_cd_url" -O "$_cd_part"; then
                _cd_status=0
                break
            else
                _cd_status=$?
            fi
        else
            if curl -sfL --connect-timeout 15 "$_cd_url" -o "$_cd_part"; then
                _cd_status=0
                break
            else
                _cd_status=$?
            fi
        fi
        if [ "$_cd_attempt" -lt "$_cd_max_attempts" ]; then
            sleep "$_cd_delay"
            _cd_delay=$((_cd_delay * 2))
        fi
        _cd_attempt=$((_cd_attempt + 1))
    done

    if [ "$_cd_status" -eq 0 ]; then
        if ! mv -f "$_cd_part" "$_cd_output"; then
            _cd_status=1
        fi
    else
        echo "Failed to download $_cd_url after $_cd_max_attempts attempt(s) (exit $_cd_status)" >&2
    fi

    if [ -n "$_cd_downloader_installed" ]; then
        _cd_cleanup_temp_wget "$_cd_pkg_mgr" "$_cd_tempdir"
    fi

    rm -rf "$_cd_tempdir"
    return "$_cd_status"
}

# Normalize inputs like "v0.8.0", "0.6.0rc4", "nanolayer 0.7.0", or "0.5.6" -> bare version string.
_normalize_version() {
    printf '%s\n' "${1:-}" | head -n 1 | sed \
        -e 's/^[[:space:]]*//' \
        -e 's/[[:space:]]*$//' \
        -e 's/^nanolayer[[:space:]][[:space:]]*//' \
        -e 's/^[vV]//'
}

_nanolayer_cleanup() {
    _nl_ec=$?
    if [ -n "${__NANOLAYER_CLEANUP_DIRS:-}" ]; then
        while IFS= read -r _nl_dir; do
            if [ -n "$_nl_dir" ] && [ -d "$_nl_dir" ]; then
                rm -rf "$_nl_dir"
            fi
        done <<EOF
${__NANOLAYER_CLEANUP_DIRS}
EOF
        __NANOLAYER_CLEANUP_DIRS=""
    fi
    exit "$_nl_ec"
}

_nanolayer_register_cleanup() {
    if [ -n "${NANOLAYER_DISABLE_CLEANUP:-}" ]; then
        return 0
    fi
    if [ -z "${__NANOLAYER_CLEANUP_DIRS:-}" ]; then
        __NANOLAYER_CLEANUP_DIRS="$1"
    else
        __NANOLAYER_CLEANUP_DIRS="${__NANOLAYER_CLEANUP_DIRS}
$1"
    fi
    trap '_nanolayer_cleanup' EXIT
}

ensure_nanolayer() {
    _nl_var_name="${1:-}"
    _nl_req_ver="${2:-}"
    _nl_location=""

    if [ -z "$_nl_var_name" ] || [ -z "$_nl_req_ver" ]; then
        echo "ensure_nanolayer requires <variable_name> and <required_version>" >&2
        return 1
    fi

    case "$_nl_var_name" in
        _nl_* )
            echo "Invalid variable_name (reserved prefix): $_nl_var_name" >&2
            return 1
            ;;
        [A-Za-z_]* )
            case "$_nl_var_name" in
                *[!A-Za-z0-9_]* )
                    echo "Invalid variable_name: $_nl_var_name" >&2
                    return 1
                    ;;
            esac
            ;;
        * )
            echo "Invalid variable_name: $_nl_var_name" >&2
            return 1
            ;;
    esac

    _nl_norm_required=$(_normalize_version "$_nl_req_ver")
    case "$_nl_norm_required" in
        "" | *[!A-Za-z0-9._+-]* | [!0-9]* )
            echo "Invalid required_version: $_nl_req_ver" >&2
            return 1
            ;;
    esac
    _nl_release_tag="v$_nl_norm_required"

    if [ -z "${NANOLAYER_FORCE_CLI_INSTALLATION:-}" ]; then
        if [ -z "${NANOLAYER_CLI_LOCATION:-}" ]; then
            if command -v nanolayer >/dev/null 2>&1; then
                echo "Found a pre-existing nanolayer in PATH"
                _nl_location="nanolayer"
            fi
        elif [ -f "${NANOLAYER_CLI_LOCATION}" ] && [ -x "${NANOLAYER_CLI_LOCATION}" ]; then
            _nl_location="${NANOLAYER_CLI_LOCATION}"
            echo "Found a pre-existing nanolayer given in env variable: $_nl_location"
        else
            echo "Ignoring non-executable NANOLAYER_CLI_LOCATION: ${NANOLAYER_CLI_LOCATION}" >&2
        fi

        if [ -n "$_nl_location" ]; then
            _nl_curr_ver=$("$_nl_location" --version 2>/dev/null || true)
            _nl_norm_curr=$(_normalize_version "$_nl_curr_ver")
            if [ "$_nl_norm_curr" != "$_nl_norm_required" ]; then
                echo "Skipping pre-existing nanolayer (required $_nl_release_tag, found ${_nl_curr_ver:-unknown})"
                _nl_location=""
            fi
        fi
    fi

    if [ -z "$_nl_location" ]; then
        _nl_os="${NANOLAYER_OS:-$(uname -s)}"
        _nl_arch=$(detect_arch "${NANOLAYER_ARCH:-$(uname -m)}" || true)

        if [ "$_nl_os" = "Linux" ] && { [ "$_nl_arch" = "x86_64" ] || [ "$_nl_arch" = "aarch64" ]; }; then
            if ! command -v tar >/dev/null 2>&1; then
                echo "ensure_nanolayer requires 'tar' to extract nanolayer archive" >&2
                return 1
            fi

            _nl_tmp_dir=$(mktemp -d) || return 1
            _nl_libc="${NANOLAYER_LIBC:-$(detect_libc)}"
            _nl_repo="${NANOLAYER_REPO:-mamanakis/nanolayer}"
            _nl_base_url="${NANOLAYER_RELEASE_URL_BASE:-https://github.com/${_nl_repo}/releases/download}"
            _nl_tar_file="nanolayer-${_nl_arch}-unknown-linux-${_nl_libc}.tgz"
            _nl_url="${_nl_base_url}/${_nl_release_tag}/${_nl_tar_file}"

            if ! clean_download "$_nl_url" "$_nl_tmp_dir/$_nl_tar_file"; then
                rm -rf "$_nl_tmp_dir"
                return 1
            fi

            if ! tar -xzof "$_nl_tmp_dir/$_nl_tar_file" -C "$_nl_tmp_dir"; then
                rm -rf "$_nl_tmp_dir"
                return 1
            fi

            rm -f "$_nl_tmp_dir/$_nl_tar_file"
            if [ ! -f "$_nl_tmp_dir/nanolayer" ]; then
                echo "Extracted archive did not contain 'nanolayer' binary" >&2
                rm -rf "$_nl_tmp_dir"
                return 1
            fi

            chmod a+x "$_nl_tmp_dir/nanolayer"
            _nl_location="$_nl_tmp_dir/nanolayer"
            _nanolayer_register_cleanup "$_nl_tmp_dir"
        else
            echo "No binaries compiled for OS/architecture: ${_nl_os} ${_nl_arch}" >&2
            return 1
        fi
    fi

    eval "export ${_nl_var_name}=\"\$_nl_location\""
}
