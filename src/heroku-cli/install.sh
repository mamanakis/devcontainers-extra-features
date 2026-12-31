#!/usr/bin/env bash

# This is a modified version of heroku official script (https://cli-assets.heroku.com/install.sh)
# Differences:
# 1. Allows to choose any version
# 2. Assumes linux os only (dev containers oriented)
# 3. Installs curl if not available

HEROKU_CLI_VERSION="${VERSION:-"latest"}"

set -e

. ./library_scripts.sh

if [ "$(id -u)" -ne 0 ]; then
	echo -e 'Script must be run as root. Use sudo, su, or add "USER root" to your Dockerfile before running this script.'
	exit 1
fi

ARCH="$(uname -m)"
if [ "$ARCH" == "x86_64" ]; then
	ARCH=x64
elif [[ "$ARCH" == "aarch64" || "$ARCH" == "arm64" ]]; then
	ARCH=arm64
elif [[ "$ARCH" == aarch* ]]; then
	ARCH=arm
else
	echo -e "unsupported arch: $ARCH"
	exit 1
fi

ensure_nanolayer nanolayer_location "v0.7.0"

# make sure we have curl and jq
"$nanolayer_location" install apt-get "ca-certificates,curl,jq"

# make sure /usr/local/lib exists
mkdir -p /usr/local/lib

# remove existing instalations
rm -rf /usr/local/lib/heroku
rm -rf ~/.local/share/heroku/client
rm -f $(command -v heroku) || true
rm -f /usr/local/bin/heroku

# resolve heroku download url with asset JSON: https://github.com/heroku/cli/issues/2477
# works with version 8 and up
if [ "${HEROKU_CLI_VERSION}" == "latest" ]; then
	DOWNLOAD_URL=https://cli-assets.heroku.com/channels/stable/heroku-linux-$ARCH.tar.gz
else
	ASSET_PATH_URL=https://cli-assets.heroku.com/versions/heroku-linux-${ARCH}-tar-gz.json
	DOWNLOAD_URL=$(curl -sSL $ASSET_PATH_URL | jq -r ".[\"$HEROKU_CLI_VERSION\"] | select(.)")

	if [ -z "$DOWNLOAD_URL" ]; then
		echo "Invalid version and arch: $HEROKU_CLI_VERSION, $ARCH"
		exit 1
	fi
fi

# download binary, untar and ln into /usr/local/bin
curl -sSL $DOWNLOAD_URL | tar xz -C /usr/local/lib
chmod +x /usr/local/lib/heroku/bin/heroku
ln -s /usr/local/lib/heroku/bin/heroku /usr/local/bin/heroku

echo "Done!"
