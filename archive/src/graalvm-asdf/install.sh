#!/bin/sh


set -e

. ./library_scripts.sh

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/nanolayer
# `ensure_nanolayer` is a bash function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
ensure_nanolayer nanolayer_location "v0.7.0"


VERSION=${VERSION:-"latest"}

if command -v apt-get >/dev/null 2>&1; then
    $nanolayer_location \
        install \
        devcontainer-feature \
        "ghcr.io/mamanakis/devcontainers-extra-features/apt-get-packages:1.0.10" \
        --option packages='curl,ca-certificates'
fi

case "$(uname -m)" in
    x86_64|amd64)
        asset_suffix="_linux-x64_bin\.tar\.gz"
        ;;
    aarch64|arm64)
        asset_suffix="_linux-aarch64_bin\.tar\.gz"
        ;;
    *)
        echo "Unsupported architecture: $(uname -m)" >&2
        exit 1
        ;;
esac

if [ "$VERSION" = "latest" ]; then
    release_api="https://api.github.com/repos/graalvm/graalvm-ce-builds/releases/latest"
else
    release_api="https://api.github.com/repos/graalvm/graalvm-ce-builds/releases/tags/${VERSION}"
fi

gh_token="${GITHUB_TOKEN:-${GH_TOKEN:-}}"
if [ -n "$gh_token" ]; then
    release_json=$(curl -fsSL -H "Accept: application/vnd.github+json" -H "Authorization: Bearer ${gh_token}" "$release_api")
else
    release_json=$(curl -fsSL -H "Accept: application/vnd.github+json" "$release_api")
fi

download_url=$(printf '%s\n' "$release_json" | grep -Eo "https://github\.com/graalvm/graalvm-ce-builds/releases/download/[^\"]*${asset_suffix}" | head -n 1)
if [ -z "$download_url" ]; then
    echo "Could not find GraalVM CE release asset matching ${asset_suffix}" >&2
    exit 1
fi

tmp_tar=$(mktemp /tmp/graalvm.XXXXXX.tar.gz)
curl -fsSL "$download_url" -o "$tmp_tar"
rm -rf /usr/local/graalvm
mkdir -p /usr/local/graalvm
tar -zxf "$tmp_tar" -C /usr/local/graalvm --strip-components=1
rm -f "$tmp_tar"
chmod -R a+rX /usr/local/graalvm

for bin_file in /usr/local/graalvm/bin/*; do
    if [ -f "$bin_file" ] && [ -x "$bin_file" ]; then
        ln -sf "$bin_file" "/usr/local/bin/$(basename "$bin_file")"
    fi
done



echo 'Done!'
