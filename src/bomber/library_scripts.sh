#!/bin/sh

clean_download() {
    url=$1
    output_location=$2

    if [ -z "$url" ] || [ -z "$output_location" ]; then
        echo "clean_download requires <url> and <output_location>" >&2
        return 1
    fi

    tempdir=$(mktemp -d) || return 1
    downloader=""
    downloader_installed=""

    _cleanup_tempdir() {
        rm -rf "$tempdir"
    }

    _apt_get_install() {
        mkdir -p "$1/lists"
        if [ -d /var/lib/apt/lists ]; then
            cp -p -R /var/lib/apt/lists/. "$1/lists/"
        fi
        apt-get update -y
        apt-get -y install --no-install-recommends wget ca-certificates
    }

    _apt_get_cleanup() {
        echo "removing temporary download dependencies"
        apt-get -y purge wget --auto-remove

        echo "reverting apt lists"
        rm -rf /var/lib/apt/lists
        mkdir -p /var/lib/apt/lists
        if [ -d "$1/lists" ]; then
            cp -p -R "$1/lists/." /var/lib/apt/lists/
        fi
    }

    _apk_install() {
        apk add --no-cache wget ca-certificates
    }

    _apk_cleanup() {
        echo "removing temporary download dependencies"
        apk del wget
    }

    if command -v curl >/dev/null 2>&1; then
        downloader="curl"
    elif command -v wget >/dev/null 2>&1; then
        downloader="wget"
    fi

    if [ -z "$downloader" ]; then
        if [ -x "/usr/bin/apt-get" ]; then
            _apt_get_install "$tempdir" || { _cleanup_tempdir; return 1; }
        elif [ -x "/sbin/apk" ]; then
            _apk_install || { _cleanup_tempdir; return 1; }
        else
            echo "distro not supported" >&2
            _cleanup_tempdir
            return 1
        fi
        downloader="wget"
        downloader_installed="true"
    fi

    mkdir -p "$(dirname "$output_location")" || {
        _cleanup_tempdir
        return 1
    }

    if [ "$downloader" = "wget" ]; then
        wget -q "$url" -O "$output_location"
    else
        curl -sfL "$url" -o "$output_location"
    fi
    dl_status=$?

    if [ -n "$downloader_installed" ]; then
        if [ -x "/usr/bin/apt-get" ]; then
            _apt_get_cleanup "$tempdir"
        elif [ -x "/sbin/apk" ]; then
            _apk_cleanup
        fi
    fi

    _cleanup_tempdir
    return "$dl_status"
}

# Normalize inputs like "v0.6.0rc4", "0.6.0rc4", "v0.5.6", or "0.5.6" -> bare version string
_normalize_version() {
    printf '%s\n' "$1" | sed -e 's/^[[:space:]]*//' \
        -e 's/[[:space:]]*$//' \
        -e 's/^[vV]//'
}

ensure_nanolayer() {
    variable_name=$1
    required_version=$2
    __nanolayer_location=""

    if [ -z "$variable_name" ] || [ -z "$required_version" ]; then
        echo "ensure_nanolayer requires <variable_name> and <required_version>" >&2
        return 1
    fi

    norm_required=$(_normalize_version "$required_version")
    if [ -z "$norm_required" ]; then
        echo "Invalid required_version: $required_version" >&2
        return 1
    fi
    release_tag="v$norm_required"

    if [ -z "${NANOLAYER_FORCE_CLI_INSTALLATION:-}" ]; then
        if [ -z "${NANOLAYER_CLI_LOCATION:-}" ]; then
            if command -v nanolayer >/dev/null 2>&1; then
                echo "Found a pre-existing nanolayer in PATH"
                __nanolayer_location="nanolayer"
            fi
        elif [ -f "${NANOLAYER_CLI_LOCATION}" ] && [ -x "${NANOLAYER_CLI_LOCATION}" ]; then
            __nanolayer_location="${NANOLAYER_CLI_LOCATION}"
            echo "Found a pre-existing nanolayer given in env variable: $__nanolayer_location"
        fi

        if [ -n "$__nanolayer_location" ]; then
            current_version=$("$__nanolayer_location" --version 2>/dev/null || true)
            norm_current=$(_normalize_version "$current_version")
            if [ "$norm_current" != "$norm_required" ]; then
                echo "Skipping pre-existing nanolayer (required $release_tag, found ${current_version:-unknown})"
                __nanolayer_location=""
            fi
        fi
    fi

    if [ -z "$__nanolayer_location" ]; then
        arch_info=$(uname -sm)
        if [ "$arch_info" = "Linux x86_64" ] || [ "$arch_info" = "Linux aarch64" ]; then
            tmp_dir=$(mktemp -d) || return 1

            if [ -x "/sbin/apk" ]; then
                clib_type="musl"
            else
                clib_type="gnu"
            fi

            tar_filename="nanolayer-$(uname -m)-unknown-linux-$clib_type.tgz"
            download_url="https://github.com/mamanakis/devcontainers-extra-nanolayer/releases/download/$release_tag/$tar_filename"

            if ! clean_download "$download_url" "$tmp_dir/$tar_filename"; then
                rm -rf "$tmp_dir"
                return 1
            fi

            if ! tar -xzf "$tmp_dir/$tar_filename" -C "$tmp_dir"; then
                rm -rf "$tmp_dir"
                return 1
            fi

            rm -f "$tmp_dir/$tar_filename"
            chmod a+x "$tmp_dir/nanolayer"
            __nanolayer_location="$tmp_dir/nanolayer"
        else
            echo "No binaries compiled for architecture: $(uname -m)" >&2
            return 1
        fi
    fi

    eval "export ${variable_name}=\"\$__nanolayer_location\""
}
