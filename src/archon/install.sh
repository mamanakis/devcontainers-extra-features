#!/bin/sh

set -e

. ./library_scripts.sh

VARIANT="${VARIANT:-base}"

case "$VARIANT" in
    base)
        ASSET_REGEX='^archon-linux-'
        ;;
    chat-slack|forge-github|provider-claude|provider-codex|provider-pi|server)
        ASSET_REGEX="^archon-${VARIANT}-linux-"
        ;;
    *)
        echo "Unsupported Archon variant: '$VARIANT'." >&2
        exit 1
        ;;
esac

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/devcontainers-extra-nanolayer
# `ensure_nanolayer` is a bash function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
ensure_nanolayer nanolayer_location "v0.6.0rc4"

# Example nanolayer installation via devcontainer-feature
$nanolayer_location \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-extra-features/gh-release:1" \
    --option repo='coleam00/Archon' \
    --option binaryNames='archon' \
    --option assetRegex="$ASSET_REGEX" \
    --option version="$VERSION"

echo 'Done!'
