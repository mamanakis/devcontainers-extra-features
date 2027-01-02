#!/bin/sh

set -eu

. ./library_scripts.sh

# nanolayer is a cli utility which keeps container layers as small as possible
# source code: https://github.com/mamanakis/nanolayer
# `ensure_nanolayer` is a POSIX function that will find any existing nanolayer installations,
# and if missing - will download a temporary copy that automatically get deleted at the end
# of the script
ensure_nanolayer nanolayer_location "v0.8.0"

VERSION="${VERSION:-latest}"
if [ "$VERSION" = "latest" ] && command -v curl >/dev/null 2>&1; then
    gh_token="${GITHUB_TOKEN:-${GH_TOKEN:-}}"
    if [ -n "$gh_token" ]; then
        releases_json=$(curl -fsSL -H "Accept: application/vnd.github+json" -H "Authorization: Bearer ${gh_token}" "https://api.github.com/repos/supabase/cli/releases?per_page=30" || true)
    else
        releases_json=$(curl -fsSL -H "Accept: application/vnd.github+json" "https://api.github.com/repos/supabase/cli/releases?per_page=30" || true)
    fi
    resolved_tag=$(printf '%s\n' "$releases_json" | grep -Eo '"tag_name"[[:space:]]*:[[:space:]]*"v[0-9]+\.[0-9]+\.[0-9]+"' | head -n 1 | sed -E 's/.*"([^"]+)"$/\1/' || true)
    if [ -n "$resolved_tag" ]; then
        VERSION="$resolved_tag"
    fi
fi

case "$(uname -m)" in
    x86_64|amd64)
        arch="amd64"
        ;;
    aarch64|arm64)
        arch="arm64"
        ;;
    *)
        echo "Unsupported architecture: $(uname -m)" >&2
        exit 1
        ;;
esac

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-features/gh-release:1.0.31" \
    --option repo='supabase/cli' \
    --option binaryNames='supabase' \
    --option version="$VERSION" \
    --option assetRegex="^supabase_linux_${arch}\.tar\.gz$"

echo 'Done!'
