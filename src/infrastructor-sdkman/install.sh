#!/bin/sh


set -e

. ./library_scripts.sh

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/nanolayer
# `ensure_nanolayer` is a bash function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
ensure_nanolayer nanolayer_location "v0.7.0"


$nanolayer_location \
    install \
    devcontainer-feature \
    "ghcr.io/ebaskoro/devcontainer-features/sdkman:1.0.0" \
    --option candidate='none' --option version='none'


$nanolayer_location \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/bash-command:1.0.4" \
    --option command='echo sdkman_auto_answer=true > ${SDKMAN_DIR}/etc/config'


$nanolayer_location \
    install \
    devcontainer-feature \
    "ghcr.io/devcontainers/features/java:1" \
    --option jdkDistro="$JDKDISTRO" --option version="$JDKVERSION"


VERSION=${VERSION:-"latest"}

if command -v apt-get >/dev/null 2>&1; then
    $nanolayer_location \
        install \
        devcontainer-feature \
        "ghcr.io/mamanakis/devcontainers-extra-features/apt-get-packages:1.0.10" \
        --option packages='curl,ca-certificates,unzip'
fi

if [ "$VERSION" = "latest" ]; then
    release_api="https://api.github.com/repos/infrastructor/infrastructor/releases/latest"
else
    release_api="https://api.github.com/repos/infrastructor/infrastructor/releases/tags/${VERSION}"
fi

gh_token="${GITHUB_TOKEN:-${GH_TOKEN:-}}"
if [ -n "$gh_token" ]; then
    release_json=$(curl -fsSL -H "Accept: application/vnd.github+json" -H "Authorization: Bearer ${gh_token}" "$release_api")
else
    release_json=$(curl -fsSL -H "Accept: application/vnd.github+json" "$release_api")
fi

download_url=$(printf '%s\n' "$release_json" | grep -Eo 'https://github\.com/infrastructor/infrastructor/releases/download/[^"]*\.zip' | head -n 1)
if [ -z "$download_url" ]; then
    echo "Could not find Infrastructor release asset" >&2
    exit 1
fi

tmp_zip=$(mktemp /tmp/infrastructor.XXXXXX.zip)
tmp_dir=$(mktemp -d /tmp/infrastructor.XXXXXX)
curl -fsSL "$download_url" -o "$tmp_zip"
unzip -q "$tmp_zip" -d "$tmp_dir"
rm -f "$tmp_zip"

rm -rf /usr/local/infrastructor
mkdir -p /usr/local/infrastructor
if [ -d "$tmp_dir/bin" ]; then
    cp -a "$tmp_dir"/. /usr/local/infrastructor/
else
    nested_dir=$(find "$tmp_dir" -mindepth 1 -maxdepth 1 -type d | head -n 1)
    if [ -n "$nested_dir" ]; then
        cp -a "$nested_dir"/. /usr/local/infrastructor/
    else
        cp -a "$tmp_dir"/. /usr/local/infrastructor/
    fi
fi
rm -rf "$tmp_dir"
chmod -R a+rX /usr/local/infrastructor

if [ -d /usr/local/infrastructor/bin ]; then
    for bin_file in /usr/local/infrastructor/bin/*; do
        case "$bin_file" in
            *.bat|*.cmd|*.exe) continue ;;
        esac
        if [ -f "$bin_file" ]; then
            chmod +x "$bin_file"
            ln -sf "$bin_file" "/usr/local/bin/$(basename "$bin_file")"
        fi
    done
elif [ -f /usr/local/infrastructor/infrastructor ]; then
    chmod +x /usr/local/infrastructor/infrastructor
    ln -sf /usr/local/infrastructor/infrastructor /usr/local/bin/infrastructor
fi


echo 'Done!'
