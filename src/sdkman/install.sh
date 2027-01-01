#!/usr/bin/env bash
set -e

. ./library_scripts.sh

CANDIDATE="${CANDIDATE:-""}"
VERSION="${VERSION:-"latest"}"
JDKVERSION="${JDKVERSION:-"none"}"
JDKDISTRO="${JDKDISTRO:-"tem"}"

export SDKMAN_DIR="${SDKMAN_DIR:-"/usr/local/sdkman"}"
USERNAME="${USERNAME:-"${_REMOTE_USER:-"automatic"}"}"
UPDATE_RC="${UPDATE_RC:-"true"}"

require_root

architecture=$(detect_arch || true)
if [ "${architecture}" != "x86_64" ] && [ "${architecture}" != "aarch64" ]; then
    echo "(!) Architecture ${architecture} unsupported" >&2
    exit 1
fi

if [ "${USERNAME}" = "auto" ] || [ "${USERNAME}" = "automatic" ]; then
    USERNAME=""
    POSSIBLE_USERS=("vscode" "node" "codespace" "$(awk -v val=1000 -F ":" '$3==val{print $1}' /etc/passwd)")
    for CURRENT_USER in "${POSSIBLE_USERS[@]}"; do
        if [ -n "${CURRENT_USER}" ] && id -u "${CURRENT_USER}" >/dev/null 2>&1; then
            USERNAME="${CURRENT_USER}"
            break
        fi
    done
    if [ -z "${USERNAME}" ]; then
        USERNAME="root"
    fi
elif [ "${USERNAME}" = "none" ] || ! id -u "${USERNAME}" >/dev/null 2>&1; then
    USERNAME="root"
fi

pkg_mgr=$(detect_pkg_manager || true)
case "${pkg_mgr}" in
    apt-get)
        ensure_nanolayer nanolayer_location "v0.8.0"
        "$nanolayer_location" install apt-get "curl,ca-certificates,zip,unzip,sed"
        ;;
    apk)
        apk add --no-cache curl ca-certificates zip unzip sed bash shadow
        ;;
    *)
        echo "(!) Unsupported package manager: ${pkg_mgr:-none}" >&2
        exit 1
        ;;
esac

if [ ! -d "${SDKMAN_DIR}" ]; then
    if ! grep -q "^sdkman:" /etc/group; then
        groupadd -r sdkman
    fi

    usermod -a -G sdkman "${USERNAME}"
    umask 0002

    curl -fsSL "https://get.sdkman.io?rcupdate=false" | bash
    chown -R "${USERNAME}:sdkman" "${SDKMAN_DIR}"
    find "${SDKMAN_DIR}" -type d -exec chmod g+s {} +

    if [ "${UPDATE_RC}" = "true" ]; then
        updaterc "export SDKMAN_DIR=\"${SDKMAN_DIR}\""
        updaterc "[ -s \"${SDKMAN_DIR}/bin/sdkman-init.sh\" ] && . \"${SDKMAN_DIR}/bin/sdkman-init.sh\""
    fi
fi

sdk_install() {
    local candidate=$1
    local requested_version=$2

    if [ -z "${candidate}" ] || [ "${requested_version}" = "none" ]; then
        return 0
    fi

    if [ "${requested_version}" = "latest" ] || [ "${requested_version}" = "lts" ] || [ "${requested_version}" = "default" ]; then
        requested_version=""
    fi

    su - "${USERNAME}" -c "umask 0002 && export SDKMAN_DIR='${SDKMAN_DIR}' && . '${SDKMAN_DIR}/bin/sdkman-init.sh' && sdk install '${candidate}' ${requested_version} && sdk flush archives && sdk flush temp"
}

if [ "${JDKVERSION}" != "none" ] && [ -n "${JDKVERSION}" ] && [ "${CANDIDATE}" != "java" ]; then
    if [ "${JDKVERSION}" = "latest" ] || [ "${JDKVERSION}" = "lts" ] || [ "${JDKVERSION}" = "default" ]; then
        sdk_install "java" "latest"
    elif [[ "${JDKVERSION}" == *-* ]]; then
        sdk_install "java" "${JDKVERSION}"
    else
        sdk_install "java" "${JDKVERSION}-${JDKDISTRO}"
    fi
fi

sdk_install "${CANDIDATE}" "${VERSION}"

echo "Done!"
