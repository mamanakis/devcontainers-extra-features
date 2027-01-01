#!/bin/sh
# shellcheck shell=sh
set -eu

. ./library_scripts.sh

CANDIDATE="${CANDIDATE:-}"
VERSION="${VERSION:-latest}"
JDKVERSION="${JDKVERSION:-none}"
JDKDISTRO="${JDKDISTRO:-tem}"

export SDKMAN_DIR="${SDKMAN_DIR:-/usr/local/sdkman}"
USERNAME="${USERNAME:-${_REMOTE_USER:-automatic}}"
UPDATE_RC="${UPDATE_RC:-true}"

require_root

validate_option_token() {
    _opt_name=$1
    _opt_val=$2
    if [ -z "${_opt_val}" ]; then
        return 0
    fi
    case "${_opt_val}" in
        -* | *[!A-Za-z0-9._+-]* )
            echo "(!) Invalid ${_opt_name} value: ${_opt_val}" >&2
            exit 1
            ;;
    esac
}

validate_option_token "candidate" "${CANDIDATE}"
validate_option_token "version" "${VERSION}"
validate_option_token "jdkVersion" "${JDKVERSION}"
validate_option_token "jdkDistro" "${JDKDISTRO}"

case "${SDKMAN_DIR}" in
    /* )
        case "${SDKMAN_DIR}" in
            *[!A-Za-z0-9._/-]* )
                echo "(!) Invalid SDKMAN_DIR path: ${SDKMAN_DIR}" >&2
                exit 1
                ;;
        esac
        ;;
    * )
        echo "(!) SDKMAN_DIR must be an absolute path: ${SDKMAN_DIR}" >&2
        exit 1
        ;;
esac

architecture=$(detect_arch || true)
if [ "${architecture}" != "x86_64" ] && [ "${architecture}" != "aarch64" ]; then
    echo "(!) Architecture ${architecture} unsupported" >&2
    exit 1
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

ensure_nanolayer nanolayer_location "v0.8.0"
"$nanolayer_location" install pkg 'curl,ca-certificates,zip,unzip,sed,tar,gzip,findutils,bash,shadow|shadow-utils|passwd'

if ! grep -q "^sdkman:" /etc/group; then
    groupadd -r sdkman
fi
usermod -a -G sdkman "${USERNAME}"

if [ ! -d "${SDKMAN_DIR}" ]; then
    sdkman_installer=$(mktemp)
    if ! clean_download "https://get.sdkman.io?rcupdate=false" "${sdkman_installer}"; then
        rm -f "${sdkman_installer}"
        exit 1
    fi
    umask 0002
    if ! bash "${sdkman_installer}"; then
        rm -f "${sdkman_installer}"
        exit 1
    fi
    rm -f "${sdkman_installer}"

    if [ -f "${SDKMAN_DIR}/etc/config" ]; then
        sed -i -e 's/sdkman_auto_answer=false/sdkman_auto_answer=true/g' "${SDKMAN_DIR}/etc/config"
    fi

    chown -R "${USERNAME}:sdkman" "${SDKMAN_DIR}"
    chmod -R g+r+w "${SDKMAN_DIR}"
    find "${SDKMAN_DIR}" -type d -exec chmod g+s {} +

    if [ "${UPDATE_RC}" = "true" ]; then
        updaterc "export SDKMAN_DIR=\"${SDKMAN_DIR}\""
        updaterc "[ -s \"${SDKMAN_DIR}/bin/sdkman-init.sh\" ] && . \"${SDKMAN_DIR}/bin/sdkman-init.sh\""
    fi
fi

sdk_install() {
    _candidate=$1
    _requested_version=$2

    if [ -z "${_candidate}" ] || [ "${_candidate}" = "none" ] || [ "${_requested_version}" = "none" ]; then
        return 0
    fi

    case "${_requested_version}" in
        latest | lts | default )
            _requested_version=""
            ;;
    esac

    su - "${USERNAME}" -c "bash -c 'umask 0002 && export SDKMAN_DIR=\"\$1\" && . \"\$SDKMAN_DIR/bin/sdkman-init.sh\" && if [ -n \"\$3\" ]; then sdk install \"\$2\" \"\$3\"; else sdk install \"\$2\"; fi && sdk flush archives && sdk flush temp' _ '${SDKMAN_DIR}' '${_candidate}' '${_requested_version}'"
}

if [ "${JDKVERSION}" != "none" ] && [ -n "${JDKVERSION}" ] && [ "${CANDIDATE}" != "java" ]; then
    case "${JDKVERSION}" in
        latest | lts | default )
            sdk_install "java" "latest"
            ;;
        *-* )
            sdk_install "java" "${JDKVERSION}"
            ;;
        * )
            sdk_install "java" "${JDKVERSION}-${JDKDISTRO}"
            ;;
    esac
fi

sdk_install "${CANDIDATE}" "${VERSION}"

echo "Done!"
