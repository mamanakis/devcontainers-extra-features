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

$nanolayer_location \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/apt-get-packages:1.0.10" \
    --option packages='curl,ca-certificates'

case "$(uname -m)" in
    x86_64|amd64)
        asset_suffix="amd64-linux\.ubuntu-22\.04_static\.tgz"
        ;;
    aarch64|arm64)
        asset_suffix="arm64-linux\.ubuntu-22\.04-arm_static\.tgz"
        ;;
    *)
        echo "Unsupported architecture: $(uname -m)" >&2
        exit 1
        ;;
esac

if [ "$VERSION" = "latest" ]; then
    release_api="https://api.github.com/repos/MLton/mlton/releases/latest"
else
    case "$VERSION" in
        on-*-release) release_tag="$VERSION" ;;
        *) release_tag="on-${VERSION}-release" ;;
    esac
    release_api="https://api.github.com/repos/MLton/mlton/releases/tags/${release_tag}"
fi

gh_token="${GITHUB_TOKEN:-${GH_TOKEN:-}}"
if [ -n "$gh_token" ]; then
    release_json=$(curl -fsSL -H "Accept: application/vnd.github+json" -H "Authorization: Bearer ${gh_token}" "$release_api")
else
    release_json=$(curl -fsSL -H "Accept: application/vnd.github+json" "$release_api")
fi

download_url=$(printf '%s\n' "$release_json" | grep -Eo "https://github\.com/MLton/mlton/releases/download/[^\"]*${asset_suffix}" | head -n 1)
if [ -z "$download_url" ]; then
    echo "Could not find MLton release asset matching ${asset_suffix}" >&2
    exit 1
fi

tmp_tar=$(mktemp /tmp/mlton.XXXXXX.tgz)
curl -fsSL "$download_url" -o "$tmp_tar"
tar -zxf "$tmp_tar" -C /usr/local --strip-components=1
rm -f "$tmp_tar"



echo 'Done!'
