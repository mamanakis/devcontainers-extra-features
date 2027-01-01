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
    "ghcr.io/mamanakis/devcontainers-extra-features/bash-command:1.0.5" \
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
    --option candidate='vertx' --option version="$VERSION"

sdkman_dir="${SDKMAN_DIR:-/usr/local/sdkman}"
for vertx_bin in "${sdkman_dir}"/candidates/vertx/*/bin/vertx; do
    if [ -f "$vertx_bin" ]; then
        sed -i -E 's/-XX:([+-]UseBiasedLocking|BiasedLockingStartupDelay=[0-9]+)//g' "$vertx_bin"
    fi
done

echo 'Done!'
