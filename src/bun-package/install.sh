#!/bin/sh
# shellcheck shell=sh
set -eu

. ./library_scripts.sh

PACKAGE="${PACKAGE:-}"
VERSION="${VERSION:-latest}"
NAMEHINT="${NAMEHINT:-}"
BUN_VERSION="${BUN_VERSION:-latest}"

if [ -z "${PACKAGE}" ]; then
    echo "'package' option is empty, skipping"
    exit 0
fi

require_root

case "${PACKAGE}" in
    -* | *[[:space:]]* )
        echo "(!) Invalid package value: ${PACKAGE}" >&2
        exit 1
        ;;
esac

case "${VERSION}" in
    "" | -* | *[[:space:]]* )
        echo "(!) Invalid version value: ${VERSION}" >&2
        exit 1
        ;;
esac

if [ -n "${NAMEHINT}" ]; then
    case "${NAMEHINT}" in
        -* | *[[:space:]]* )
            echo "(!) Invalid nameHint value: ${NAMEHINT}" >&2
            exit 1
            ;;
    esac
fi

case "${BUN_VERSION}" in
    "" | -* | *[!A-Za-z0-9._+-]* )
        echo "(!) Invalid BUN_VERSION value: ${BUN_VERSION}" >&2
        exit 1
        ;;
esac

if ! command -v bun >/dev/null 2>&1 || [ "${BUN_VERSION}" != "latest" ]; then
    architecture=$(detect_arch || true)
    if [ "${architecture}" != "x86_64" ] && [ "${architecture}" != "aarch64" ]; then
        echo "(!) Architecture ${architecture} unsupported" >&2
        exit 1
    fi

    ensure_nanolayer nanolayer_location "v0.8.0"
    "$nanolayer_location" install pkg 'ca-certificates,curl,unzip,tar,libstdc++6|libstdc++|gcc-libs,libgcc-s1|libgcc|libgcc_s1|gcc-libs'

    if [ "${architecture}" = "x86_64" ]; then
        bun_arch="x64"
    else
        bun_arch="${architecture}"
    fi

    libc=$(detect_libc)
    if [ "${libc}" = "musl" ]; then
        bun_asset_regex="^bun-linux-${bun_arch}-musl\\.zip\$"
    else
        bun_asset_regex="^bun-linux-${bun_arch}\\.zip\$"
    fi

    resolved_bun_ver="${BUN_VERSION}"
    if [ "${resolved_bun_ver}" != "latest" ]; then
        resolved_bun_ver="${resolved_bun_ver#bun-}"
        resolved_bun_ver="${resolved_bun_ver#v}"
        resolved_bun_ver="bun-v${resolved_bun_ver}"
    fi

    "$nanolayer_location" install gh-release oven-sh/bun bun \
        --version "${resolved_bun_ver}" \
        --release-tag-regex '^bun-v' \
        --asset-regex "${bun_asset_regex}" \
        --force
fi

if [ -x "/usr/local/bin/bun" ] && ! [ -x "/usr/local/bin/bunx" ]; then
    cat >/usr/local/bin/bunx <<'EOF'
#!/bin/sh
exec bun x "$@"
EOF
    chmod +x /usr/local/bin/bunx
fi

export BUN_INSTALL="/usr/local"

base_pkg="${PACKAGE}"
case "${base_pkg}" in
    npm:*) base_pkg="${base_pkg#npm:}" ;;
esac

skip_name="${base_pkg}"
if [ -n "${NAMEHINT}" ]; then
    skip_name="${NAMEHINT}"
fi

bun_global_list() {
    if bun pm ls -g >/dev/null 2>&1; then
        bun pm ls -g
    elif bun pm ls >/dev/null 2>&1; then
        bun pm ls
    else
        return 1
    fi
}

if bun_ls_out=$(bun_global_list 2>/dev/null); then
    if [ "${VERSION}" = "latest" ]; then
        if printf '%s\n' "${bun_ls_out}" | grep -Fq "${skip_name}"; then
            echo "${skip_name} already exists - skipping installation"
            exit 0
        fi
    else
        if printf '%s\n' "${bun_ls_out}" | grep -Fq "${skip_name}@${VERSION}"; then
            echo "${skip_name}@${VERSION} already exists - skipping installation"
            exit 0
        fi
    fi
fi

pkg="${base_pkg}"
if [ "${VERSION}" != "latest" ] && [ -n "${VERSION}" ]; then
    pkg="${base_pkg}@${VERSION}"
fi

max_attempts=4
attempt=1
while true; do
    exit_code=0
    bun add --global "${pkg}" || exit_code=$?
    if [ "${exit_code}" -eq 0 ]; then
        break
    fi
    if [ "${attempt}" -ge "${max_attempts}" ]; then
        echo "bun add failed after ${attempt} attempts (exit code ${exit_code})" >&2
        exit "${exit_code}"
    fi
    sleep_seconds=$((attempt * attempt))
    echo "bun add failed (exit code ${exit_code}). Retrying in ${sleep_seconds}s... (${attempt}/${max_attempts})"
    sleep "${sleep_seconds}"
    attempt=$((attempt + 1))
done

echo "Done!"
