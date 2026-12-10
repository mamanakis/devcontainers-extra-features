#!/bin/sh

set -e

. ./library_scripts.sh

echo "Starting Bun installation"

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/devcontainers-extra-nanolayer
# `ensure_nanolayer` is a bash function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
echo "Ensuring nanolayer is available"
# Initialize variable to suppress shellcheck warning (assigned by ensure_nanolayer function)
nanolayer_location=""
ensure_nanolayer nanolayer_location "v0.6.0rc4"

# Canonicalize VERSION for Bun's tag scheme when pinning
canonicalize_version() {
    version="$1"

    if [ "$version" = "latest" ] || [ -z "$version" ]; then
        printf '%s\n' "latest"
        return 0
    fi

    # Trim leading/trailing whitespace
    version="$(printf '%s' "$version" | awk '{$1=$1; print}')"

    case "$version" in
        bun-v[0-9]*.[0-9]*.[0-9]*)
            printf '%s\n' "$version"
            return 0
            ;;
        bun-*)
            version="${version#bun-}"
            ;;
    esac

    case "$version" in
        v[0-9]*.[0-9]*.[0-9]*)
            printf '%s\n' "bun-$version"
            return 0
            ;;
        [0-9]*.[0-9]*.[0-9]*)
            printf '%s\n' "bun-v$version"
            return 0
            ;;
        *)
            printf '%s\n' "WARNING: Invalid version format: '$version'. Using 'latest' instead." >&2
            printf '%s\n' "latest"
            ;;
    esac
}

# shellcheck disable=SC2153
# VERSION is provided by the devcontainer features framework
version_for_release="$(canonicalize_version "$VERSION")"
echo "Using Bun version: $version_for_release"

# Figure out arch to disambiguate Bun's Linux assets
detect_arch() {
    arch="$(uname -m)"

    case "$arch" in
        x86_64|amd64)
            printf '%s\n' "x64"
            ;;
        aarch64|arm64)
            printf '%s\n' "aarch64"
            ;;
        *)
            printf '%s\n' "WARNING: Architecture '$arch' is not supported by Bun" >&2
            printf '%s\n' "WARNING: Bun only supports x64 and aarch64 architectures" >&2
            printf '%s\n' "WARNING: Available assets can be found at: https://github.com/oven-sh/bun/releases" >&2
            printf '%s\n' "$arch"
            ;;
    esac
}

echo "Detecting system architecture"
if ! arch_segment="$(detect_arch)"; then
    printf '%s\n' "ERROR: Failed to detect architecture" >&2
    exit 1
fi

# Detect musl vs glibc (robust detection across multiple distros)
detect_libc() {
    if [ -x "/sbin/apk" ]; then
        printf '%s\n' "-musl"
        return 0
    fi

    if command -v ldd >/dev/null 2>&1; then
        if ldd --version 2>&1 | grep -qi musl; then
            printf '%s\n' "-musl"
            return 0
        fi
    fi

    if [ -f "/lib/ld-musl-x86_64.so.1" ] || [ -f "/lib/ld-musl-aarch64.so.1" ]; then
        printf '%s\n' "-musl"
        return 0
    fi

    if grep -qi musl /proc/mounts 2>/dev/null; then
        printf '%s\n' "-musl"
        return 0
    fi

    printf '%s\n' ""
}

echo "Detecting libc implementation"
if ! libc_suffix="$(detect_libc)"; then
    printf '%s\n' "ERROR: Failed to detect libc implementation" >&2
    exit 1
fi

# Bun tags are of the form 'bun-vX.Y.Z'; constrain tag discovery accordingly
release_tag_regex="^bun-v"

# Build newline-separated candidate asset regex patterns in preference order.
# For x64, baseline builds come first for broad CPU compatibility, then standard builds.
# For aarch64, Bun publishes standard builds rather than baseline builds.
build_asset_patterns() {
    arch="$1"
    libc="$2"

    case "$arch" in
        x64)
            if [ "$libc" = "-musl" ]; then
                printf '%s\n' '^bun-linux-x64-musl-baseline\.zip$' '^bun-linux-x64-musl\.zip$'
            else
                printf '%s\n' '^bun-linux-x64-baseline\.zip$' '^bun-linux-x64\.zip$'
            fi
            return 0
            ;;
        aarch64)
            if [ "$libc" = "-musl" ]; then
                printf '%s\n' '^bun-linux-aarch64-musl\.zip$'
            else
                printf '%s\n' '^bun-linux-aarch64\.zip$'
            fi
            return 0
            ;;
        *)
            printf '%s\n' "ERROR: Unsupported architecture '$arch'" >&2
            printf '%s\n' "ERROR: Bun only supports x64 and aarch64 architectures" >&2
            printf '%s\n' "ERROR: Available assets can be found at: https://github.com/oven-sh/bun/releases" >&2
            return 1
            ;;
    esac
}

if ! asset_patterns="$(build_asset_patterns "$arch_segment" "$libc_suffix")"; then
    printf '%s\n' "ERROR: Failed to build asset patterns for arch=$arch_segment, libc_suffix=$libc_suffix" >&2
    exit 1
fi

if [ -z "$asset_patterns" ]; then
    printf '%s\n' "ERROR: No asset patterns generated for arch=$arch_segment, libc_suffix=$libc_suffix" >&2
    exit 1
fi

# Try each asset pattern until one succeeds
install_bun() {
    tried_patterns=""

    while IFS= read -r asset_regex; do
        [ -z "$asset_regex" ] && continue
        tried_patterns="${tried_patterns}${tried_patterns:+, }${asset_regex}"

        if "$nanolayer_location" \
            install \
            devcontainer-feature \
            "ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1" \
            --option repo='oven-sh/bun' \
            --option binaryNames='bun' \
            --option version="$version_for_release" \
            --option assetRegex="$asset_regex" \
            --option releaseTagRegex="$release_tag_regex" 2>&1; then
            return 0
        fi
    done <<EOF
$asset_patterns
EOF

    printf '%s\n' "ERROR: Failed to install Bun. No asset patterns matched." >&2
    printf '%s\n' "ERROR: Troubleshooting information:" >&2
    printf '%s\n' "ERROR: - Architecture: $arch_segment" >&2
    printf '%s\n' "ERROR: - Libc suffix: ${libc_suffix:-(none/glibc)}" >&2
    printf '%s\n' "ERROR: - Version: $version_for_release" >&2
    printf '%s\n' "ERROR: - Asset patterns tried: $tried_patterns" >&2
    printf '%s\n' "ERROR: Check https://github.com/oven-sh/bun/releases for available assets" >&2
    return 1
}

if ! install_bun; then
    printf '%s\n' "ERROR: install_bun function failed" >&2
    exit 1
fi

echo "Bun installation process completed"

# Provide a convenient bunx shim
if [ -x "/usr/local/bin/bun" ] && ! [ -x "/usr/local/bin/bunx" ]; then
    cat >/usr/local/bin/bunx <<'EOF'
#!/bin/sh
exec bun x "$@"
EOF
    chmod +x /usr/local/bin/bunx
fi

echo "Bun installation completed successfully"
