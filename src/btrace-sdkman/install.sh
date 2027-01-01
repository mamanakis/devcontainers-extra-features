#!/bin/sh


set -e

. ./library_scripts.sh

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/nanolayer
# `ensure_nanolayer` is a bash function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
ensure_nanolayer nanolayer_location "v0.8.0"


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


$nanolayer_location \
    install \
    devcontainer-feature \
    "ghcr.io/ebaskoro/devcontainer-features/sdkman:1.0.0" \
    --option candidate='btrace' --option version="$VERSION"

# Fallback for SDKMAN btrace releases whose archive unpacks flat (breaking SDKMAN's mv into candidates/btrace/<ver>)
SDKMAN_DIR="${SDKMAN_DIR:-/usr/local/sdkman}"
btrace_dir="${SDKMAN_DIR}/candidates/btrace"
if [ ! -x "${btrace_dir}/current/bin/btrace" ]; then
    resolved_ver=""
    if [ -L "${btrace_dir}/current" ]; then
        resolved_ver=$(basename "$(readlink "${btrace_dir}/current")")
    elif [ -n "${VERSION:-}" ] && [ "$VERSION" != "latest" ]; then
        resolved_ver="$VERSION"
    fi
    if [ -n "$resolved_ver" ]; then
        tmp_dir=$(mktemp -d)
        tar_url="https://github.com/btraceio/btrace/releases/download/v${resolved_ver}/btrace-v${resolved_ver}-bin.tar.gz"
        if curl -fsSL "$tar_url" -o "${tmp_dir}/btrace.tar.gz"; then
            mkdir -p "${tmp_dir}/extract"
            tar -xzf "${tmp_dir}/btrace.tar.gz" -C "${tmp_dir}/extract"
            btrace_bin=$(find "${tmp_dir}/extract" -type f -path '*/bin/btrace' | head -n 1)
            if [ -n "$btrace_bin" ]; then
                btrace_root=$(dirname "$(dirname "$btrace_bin")")
                rm -rf "${btrace_dir}/${resolved_ver}"
                mkdir -p "${btrace_dir}/${resolved_ver}"
                cp -a "${btrace_root}/." "${btrace_dir}/${resolved_ver}/"
                chmod -R a+rX "${btrace_dir}/${resolved_ver}"
                chmod +x "${btrace_dir}/${resolved_ver}/bin/"*
                ln -sfn "${resolved_ver}" "${btrace_dir}/current"
            fi
        fi
        rm -rf "$tmp_dir"
    fi
fi

echo 'Done!'
