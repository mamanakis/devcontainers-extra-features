#!/bin/sh

set -e

. ./library_scripts.sh

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/devcontainers-extra-nanolayer
# `ensure_nanolayer` is a bash function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
ensure_nanolayer nanolayer_location "v0.6.0rc4"

# Example nanolayer installation via devcontainer-feature
"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1" \
    --option repo='ocaml/opam' \
    --option binaryNames='opam' \
    --option version="$VERSION" \
    --option releaseTagRegex='^(?!.*(alpha|beta|rc)).*$'

# Initialise opam
compiler_flag=""
if [ -n "$VERSION" ] && [ "$VERSION" != "latest" ]; then
    compiler_flag="--compiler=$VERSION"
fi

if [ -n "$compiler_flag" ]; then
    su "$_REMOTE_USER" -c "opam init --disable-sandboxing --shell-setup -y '$compiler_flag'"
else
    su "$_REMOTE_USER" -c "opam init --disable-sandboxing --shell-setup -y"
fi

# Collect packages using newline-separated list (POSIX safe)
pkg_list=""
if [ "$INSTALLPLATFORMTOOLS" = "true" ]; then
    pkg_list="ocaml-lsp-server
odoc
ocamlformat
utop"
fi

if [ -n "${ADDITIONALPACKAGES:-}" ]; then
    for pkg in $ADDITIONALPACKAGES; do
        pkg_list="${pkg_list}${pkg_list:+
}${pkg}"
    done
fi

if [ -n "$pkg_list" ]; then
    install_args=""
    while IFS= read -r pkg; do
        [ -n "$pkg" ] && install_args="$install_args '$pkg'"
    done <<EOF
$pkg_list
EOF
    su "$_REMOTE_USER" -c "opam install${install_args} -y"
fi

echo 'Done!'
