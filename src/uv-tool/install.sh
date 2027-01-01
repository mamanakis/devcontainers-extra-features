#!/bin/sh
# shellcheck shell=sh
set -eu

. ./library_scripts.sh

UV_VERSION="${UV_VERSION:-latest}"
PACKAGE="${PACKAGE:-}"
FROM="${FROM:-}"
WITH="${WITH:-}"
WITH_EXECUTABLES_FROM="${WITH_EXECUTABLES_FROM:-}"
PYTHON="${PYTHON:-}"
USERNAME="${USERNAME:-${_REMOTE_USER:-automatic}}"

if [ -z "${PACKAGE}" ]; then
    echo "Error: PACKAGE option is required" >&2
    exit 1
fi

require_root

validate_non_flag() {
    _opt_name=$1
    _opt_val=$2
    if [ -z "${_opt_val}" ]; then
        return 0
    fi
    case "${_opt_val}" in
        -* | *[[:space:]]* )
            echo "(!) Invalid ${_opt_name} value: ${_opt_val}" >&2
            exit 1
            ;;
    esac
}

case "${UV_VERSION}" in
    "" | -* | *[!A-Za-z0-9._+-]* )
        echo "(!) Invalid uv_version value: ${UV_VERSION}" >&2
        exit 1
        ;;
esac

validate_non_flag "package" "${PACKAGE}"
validate_non_flag "from" "${FROM}"
validate_non_flag "with-executables-from" "${WITH_EXECUTABLES_FROM}"
validate_non_flag "python" "${PYTHON}"

ensure_nanolayer nanolayer_location "v0.8.0"

if ! command -v uv >/dev/null 2>&1 || [ "${UV_VERSION}" != "latest" ]; then
    architecture=$(detect_arch || true)
    if [ "${architecture}" != "x86_64" ] && [ "${architecture}" != "aarch64" ]; then
        echo "(!) Architecture ${architecture} unsupported" >&2
        exit 1
    fi

    "$nanolayer_location" install pkg 'ca-certificates,tar'

    libc=$(detect_libc)
    resolved_uv_ver="${UV_VERSION}"
    if [ "${resolved_uv_ver}" != "latest" ]; then
        resolved_uv_ver="${resolved_uv_ver#v}"
    fi

    "$nanolayer_location" install gh-release astral-sh/uv uv,uvx \
        --version "${resolved_uv_ver}" \
        --asset-regex "^uv-${architecture}-unknown-linux-${libc}\\.tar\\.gz$" \
        --force
fi

if [ "${USERNAME}" = "auto" ] || [ "${USERNAME}" = "automatic" ]; then
    USERNAME=""
    uid_1000_user=$(awk -v val=1000 -F ":" '$3==val{print $1}' /etc/passwd)
    for current_user in vscode node codespace "${uid_1000_user}"; do
        if [ -n "${current_user}" ] && id -u "${current_user}" >/dev/null 2>&1; then
            USERNAME="${current_user}"
            break
        fi
    done
    if [ -z "${USERNAME}" ]; then
        USERNAME="root"
    fi
elif [ "${USERNAME}" = "none" ] || ! id -u "${USERNAME}" >/dev/null 2>&1; then
    USERNAME="root"
fi

_REMOTE_USER="${USERNAME}"
_REMOTE_USER_HOME=""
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
printf '%s' "${PACKAGE}" >"${work_dir}/package"
printf '%s' "${FROM}" >"${work_dir}/from"
printf '%s' "${WITH}" >"${work_dir}/with"
printf '%s' "${WITH_EXECUTABLES_FROM}" >"${work_dir}/with_exec"
printf '%s' "${PYTHON}" >"${work_dir}/python"
printf '%s' "${_REMOTE_USER_HOME}" >"${work_dir}/home"

cat <<'EOF' >"${work_dir}/run.sh"
#!/bin/sh
set -eu

work_dir=$1
pkg=$(cat "${work_dir}/package")
from_pkg=$(cat "${work_dir}/from")
with_pkgs=$(cat "${work_dir}/with")
with_exec=$(cat "${work_dir}/with_exec")
py_ver=$(cat "${work_dir}/python")
user_home=$(cat "${work_dir}/home")

export PATH="${user_home}/.local/bin:/usr/local/bin:${PATH}"

set -- "${pkg}"
if [ -n "${from_pkg}" ]; then
    set -- "$@" --from "${from_pkg}"
fi
if [ -n "${with_exec}" ]; then
    set -- "$@" --with-executables-from "${with_exec}"
fi
if [ -n "${py_ver}" ]; then
    set -- "$@" --python "${py_ver}"
fi
if [ -n "${with_pkgs}" ]; then
    set -f
    # shellcheck disable=SC2086 # Safe: pathname globbing disabled via set -f
    for w_item in ${with_pkgs}; do
        case "${w_item}" in
            -* )
                echo "(!) Invalid package token in 'with': ${w_item}" >&2
                exit 1
                ;;
        esac
        set -- "$@" --with "${w_item}"
    done
    set +f
fi

uv tool install "$@"
EOF

chmod -R a+rX "${work_dir}"
if [ "${USERNAME}" != "root" ]; then
    echo "Installing ${PACKAGE} for user ${USERNAME}..."
    if ! su - "${USERNAME}" -c "sh '${work_dir}/run.sh' '${work_dir}'"; then
        rm -rf "${work_dir}"
        exit 1
    fi
else
    echo "Installing ${PACKAGE} for root..."
    if ! sh "${work_dir}/run.sh" "${work_dir}"; then
        rm -rf "${work_dir}"
        exit 1
    fi
fi
rm -rf "${work_dir}"

rc_snippet="case \":\${PATH}:\" in *\":${_REMOTE_USER_HOME}/.local/bin:\"* ) ;; * ) [ -d \"${_REMOTE_USER_HOME}/.local/bin\" ] && export PATH=\"${_REMOTE_USER_HOME}/.local/bin:\${PATH}\" ;; esac"
updaterc "${rc_snippet}"
if [ -d /etc/profile.d ]; then
    printf '%s\n' "${rc_snippet}" >/etc/profile.d/uv-tool.sh
    chmod 0644 /etc/profile.d/uv-tool.sh
fi

echo "Done!"
