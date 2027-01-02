#!/bin/sh

set -eu

. ./library_scripts.sh

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/nanolayer
# `ensure_nanolayer` is a POSIX function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
resolve_remote_user_home
ensure_nanolayer nanolayer_location "v0.8.0"

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/devcontainers/features/dotnet:1.1.3" \
    --option dotnetVersion="${DOTNETVERSION:-latest}" \
    --option runtimeOnly='true'

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-features/gh-release:1.0.31" \
    --option repo='actions/runner' \
    --option binaryNames='run.sh' \
    --option binLocation="${_REMOTE_USER_HOME}/.local/bin" \
    --option version="${VERSION:-latest}" \
    --option libLocation="${_REMOTE_USER_HOME}" \
    --option libName='actions-runner' \
    --option assetRegex='^(?!.*(noruntime))(?!.*(trimmedpackages))(?!.*(noexternals))'

rm -f "${_REMOTE_USER_HOME}/.local/bin/run.sh"
chown -hR "${_REMOTE_USER}:${_REMOTE_USER}" "${_REMOTE_USER_HOME}/actions-runner"

echo "GitHub Actions Runner now installed at ${_REMOTE_USER_HOME}/actions-runner"
