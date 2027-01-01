#!/bin/sh
# shellcheck shell=sh
set -eu

. ./library_scripts.sh

PLUGIN="${PLUGIN:-}"
VERSION="${VERSION:-latest}"
PLUGINREPO="${PLUGINREPO:-}"
LATESTVERSIONPATTERN="${LATESTVERSIONPATTERN:-}"
BUILDDEPS="${BUILDDEPS:-}"

if [ -z "${PLUGIN}" ]; then
    echo "'plugin' variable is empty, skipping"
    exit 0
fi

require_root

case "${PLUGIN}" in
    -* | *[!A-Za-z0-9._+-]* )
        echo "(!) Invalid plugin value: ${PLUGIN}" >&2
        exit 1
        ;;
esac

case "${VERSION}" in
    "" | -* | *[!A-Za-z0-9._+:/-]* )
        echo "(!) Invalid version value: ${VERSION}" >&2
        exit 1
        ;;
esac

if [ -n "${PLUGINREPO}" ]; then
    case "${PLUGINREPO}" in
        -* | *[!A-Za-z0-9._+:@/~-]* )
            echo "(!) Invalid pluginRepo value: ${PLUGINREPO}" >&2
            exit 1
            ;;
    esac
fi

if [ -n "${LATESTVERSIONPATTERN}" ]; then
    case "${LATESTVERSIONPATTERN}" in
        -* )
            echo "(!) Invalid latestVersionPattern value: ${LATESTVERSIONPATTERN}" >&2
            exit 1
            ;;
    esac
fi

normalize_pkg_spec() {
    _spec=$1
    case "${_spec}" in
        *[!A-Za-z0-9._+,|-]* )
            echo "(!) Invalid buildDeps value: ${_spec}" >&2
            exit 1
            ;;
    esac
    validate_csv_tokens "buildDeps" "${_spec}" "true"
    _rest="${_spec}"
    _out=""
    while [ -n "${_rest}" ]; do
        case "${_rest}" in
            *,*)
                _group="${_rest%%,*}"
                _rest="${_rest#*,}"
                ;;
            *)
                _group="${_rest}"
                _rest=""
                ;;
        esac
        if [ "${_group}" = "build-essential" ]; then
            _group="build-essential|build-base"
        fi
        if [ -z "${_out}" ]; then
            _out="${_group}"
        else
            _out="${_out},${_group}"
        fi
    done
    printf '%s\n' "${_out}"
}

pkgs="curl,git,ca-certificates,bash,tar,gzip,unzip"
if [ -n "${BUILDDEPS}" ]; then
    normalized_build_deps=$(normalize_pkg_spec "${BUILDDEPS}")
    pkgs="${pkgs},${normalized_build_deps}"
fi

ensure_nanolayer nanolayer_location "v0.8.0"
"$nanolayer_location" install pkg "${pkgs}"

if [ -z "${_REMOTE_USER:-}" ] || [ "${_REMOTE_USER}" = "auto" ] || [ "${_REMOTE_USER}" = "automatic" ]; then
    _REMOTE_USER=""
    _REMOTE_USER_HOME=""
    uid_1000_user=$(awk -v val=1000 -F ":" '$3==val{print $1}' /etc/passwd)
    for current_user in vscode node codespace "${uid_1000_user}"; do
        if [ -n "${current_user}" ] && id -u "${current_user}" >/dev/null 2>&1; then
            _REMOTE_USER="${current_user}"
            break
        fi
    done
    if [ -z "${_REMOTE_USER}" ]; then
        _REMOTE_USER="root"
    fi
elif [ "${_REMOTE_USER}" = "none" ] || ! id -u "${_REMOTE_USER}" >/dev/null 2>&1; then
    _REMOTE_USER="root"
    _REMOTE_USER_HOME=""
fi

resolve_remote_user_home

case "${_REMOTE_USER_HOME}" in
    /* )
        case "${_REMOTE_USER_HOME}" in
            *[!A-Za-z0-9._/-]* )
                echo "(!) Invalid _REMOTE_USER_HOME path: ${_REMOTE_USER_HOME}" >&2
                exit 1
                ;;
        esac
        ;;
    * )
        echo "(!) _REMOTE_USER_HOME must be an absolute path: ${_REMOTE_USER_HOME}" >&2
        exit 1
        ;;
esac

work_dir=$(mktemp -d)
github_token="${GITHUB_API_TOKEN:-${GITHUB_TOKEN:-${GH_TOKEN:-}}}"
printf '%s' "${PLUGIN}" >"${work_dir}/plugin"
printf '%s' "${VERSION}" >"${work_dir}/version"
printf '%s' "${PLUGINREPO}" >"${work_dir}/repo"
printf '%s' "${LATESTVERSIONPATTERN}" >"${work_dir}/pattern"
printf '%s' "${_REMOTE_USER_HOME}" >"${work_dir}/home"
printf '%s' "${github_token}" >"${work_dir}/github_token"

cat <<'EOF' >"${work_dir}/run.sh"
#!/usr/bin/env bash
set -euo pipefail

work_dir=$1
plugin=$(cat "${work_dir}/plugin")
version=$(cat "${work_dir}/version")
repo=$(cat "${work_dir}/repo")
pattern=$(cat "${work_dir}/pattern")
user_home=$(cat "${work_dir}/home")
github_token=$(cat "${work_dir}/github_token")
if [ -n "${github_token}" ]; then
    export GITHUB_API_TOKEN="${github_token}"
    export GITHUB_TOKEN="${github_token}"
    export GH_TOKEN="${github_token}"
fi

if ! command -v asdf >/dev/null 2>&1; then
    if [ -s "${user_home}/.asdf/asdf.sh" ]; then
        # shellcheck disable=SC1091
        . "${user_home}/.asdf/asdf.sh"
    else
        git clone --depth=1 \
            -c core.eol=lf \
            -c core.autocrlf=false \
            -c fsck.zeroPaddedFilemode=ignore \
            -c fetch.fsck.zeroPaddedFilemode=ignore \
            -c receive.fsck.zeroPaddedFilemode=ignore \
            "https://github.com/asdf-vm/asdf.git" --branch v0.15.0 "${user_home}/.asdf" 2>&1
        # shellcheck disable=SC1091
        . "${user_home}/.asdf/asdf.sh"
    fi
fi

if asdf plugin list 2>/dev/null | grep -Fxq "${plugin}"; then
    echo "${plugin} already exists - skipping adding it"
elif [ -n "${repo}" ]; then
    asdf plugin add "${plugin}" "${repo}"
else
    asdf plugin add "${plugin}"
fi

if [ "${version}" = "latest" ]; then
    if [ -n "${pattern}" ]; then
        resolved_version=$(asdf latest "${plugin}" "${pattern}")
    else
        resolved_version=$(asdf latest "${plugin}")
    fi
else
    resolved_version="${version}"
fi

if [ -z "${resolved_version}" ]; then
    echo "(!) Failed to resolve version for plugin '${plugin}'" >&2
    exit 1
fi

asdf install "${plugin}" "${resolved_version}"
asdf_help=$(asdf help 2>&1 || true)
if grep -Eq '^[[:space:]]*(asdf[[:space:]]+)?global[[:space:]]' <<ASDF_HELP_EOF
${asdf_help}
ASDF_HELP_EOF
then
    asdf global "${plugin}" "${resolved_version}"
else
    asdf set --home "${plugin}" "${resolved_version}"
fi

downloads_dir="${ASDF_DATA_DIR:-${user_home}/.asdf}/downloads"
if [ -d "${downloads_dir}" ]; then
    rm -rf "${downloads_dir:?}/"*
fi
EOF

chmod -R a+rX "${work_dir}"
chmod 0600 "${work_dir}/github_token"
chown "${_REMOTE_USER}" "${work_dir}/github_token"
if ! su - "${_REMOTE_USER}" -c "bash '${work_dir}/run.sh' '${work_dir}'"; then
    rm -rf "${work_dir}"
    exit 1
fi
rm -rf "${work_dir}"

if [ -s "${_REMOTE_USER_HOME}/.asdf/asdf.sh" ]; then
    rc_snippet="if [ -n \"\${BASH_VERSION:-}\" ] || [ -n \"\${ZSH_VERSION:-}\" ]; then [ -s \"${_REMOTE_USER_HOME}/.asdf/asdf.sh\" ] && . \"${_REMOTE_USER_HOME}/.asdf/asdf.sh\"; elif [ -d \"${_REMOTE_USER_HOME}/.asdf/shims\" ]; then export PATH=\"${_REMOTE_USER_HOME}/.asdf/shims:${_REMOTE_USER_HOME}/.asdf/bin:\${PATH}\"; fi"
    updaterc "${rc_snippet}"
    if [ -d /etc/profile.d ]; then
        printf '%s\n' "${rc_snippet}" >/etc/profile.d/asdf.sh
        chmod 0644 /etc/profile.d/asdf.sh
    fi
fi

echo "Done!"
