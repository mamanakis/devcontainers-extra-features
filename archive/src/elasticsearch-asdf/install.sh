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
        arch="x86_64"
        ;;
    aarch64|arm64)
        arch="aarch64"
        ;;
    *)
        echo "Unsupported architecture: $(uname -m)" >&2
        exit 1
        ;;
esac

if [ "$VERSION" = "latest" ]; then
    gh_token="${GITHUB_TOKEN:-${GH_TOKEN:-}}"
    if [ -n "$gh_token" ]; then
        release_json=$(curl -fsSL -H "Accept: application/vnd.github+json" -H "Authorization: Bearer ${gh_token}" "https://api.github.com/repos/elastic/elasticsearch/releases/latest")
    else
        release_json=$(curl -fsSL -H "Accept: application/vnd.github+json" "https://api.github.com/repos/elastic/elasticsearch/releases/latest")
    fi
    VERSION=$(printf '%s\n' "$release_json" | grep -Eo '"tag_name"[[:space:]]*:[[:space:]]*"v?[0-9]+\.[0-9]+\.[0-9]+"' | head -n 1 | sed -E 's/.*"v?([^"]+)"$/\1/')
    if [ -z "$VERSION" ]; then
        echo "Could not resolve latest Elasticsearch release version" >&2
        exit 1
    fi
else
    VERSION="${VERSION#v}"
fi

download_url="https://artifacts.elastic.co/downloads/elasticsearch/elasticsearch-${VERSION}-linux-${arch}.tar.gz"
tmp_tar=$(mktemp /tmp/elasticsearch.XXXXXX.tar.gz)
curl -fsSL "$download_url" -o "$tmp_tar"
rm -rf /usr/local/elasticsearch
mkdir -p /usr/local/elasticsearch
tar -zxf "$tmp_tar" -C /usr/local/elasticsearch --strip-components=1
rm -f "$tmp_tar"
chmod -R a+rX /usr/local/elasticsearch
cat << 'EOF' > /usr/local/bin/elasticsearch
#!/bin/sh
exec /usr/local/elasticsearch/bin/elasticsearch "$@"
EOF
chmod +x /usr/local/bin/elasticsearch



echo 'Done!'
