#!/usr/bin/env bash


ZIG_VERSION="${VERSION:-"latest"}"

set -e

. ./library_scripts.sh

if [ "$(id -u)" -ne 0 ]; then
	echo -e 'Script must be run as root. Use sudo, su, or add "USER root" to your Dockerfile before running this script.'
	exit 1
fi

ARCH="$(uname -m)"

ensure_nanolayer nanolayer_location "v0.7.0"

# make sure we have curl and jq
"$nanolayer_location" install apt-get "ca-certificates,curl,xz-utils,jq"

# remove existing instalations
rm -rf /usr/local/lib/zig

# make sure /usr/local/lib/zig exists
mkdir -p /usr/local/lib/zig

INDEX_URL="https://ziglang.org/download/index.json"

if [[ "$ZIG_VERSION" == "latest" || "$ZIG_VERSION" == "current" || "$ZIG_VERSION" == "lts" ]]
then
	# for latest we download the latest *release* version
	DOWNLOAD_URL=$(curl -sSL $INDEX_URL | jq -r 'to_entries[1].value."'"$ARCH"'-linux".tarball')
else
	DOWNLOAD_URL=$(curl -sSL $INDEX_URL | jq -r '."'"$ZIG_VERSION"'"."'"$ARCH"'-linux".tarball')
fi

# download binary, untar and ln into /usr/local/bin
curl -sSL $DOWNLOAD_URL | tar xJ -C /usr/local/lib/zig --strip-components 1
chmod +x /usr/local/lib/zig/zig
ln -s /usr/local/lib/zig/zig /usr/local/bin/zig

echo "Done!"
