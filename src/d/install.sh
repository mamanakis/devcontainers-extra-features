#!/usr/bin/env bash

COMPILER_TYPE="${COMPILER:-"dmd"}"
COMPILER_VERSION="${VERSION:-"latest"}"

case ${COMPILER_TYPE} in
dmd) ;;
ldc) ;;
gdc) ;;
*)
	echo "(!) Compiler ${COMPILER_TYPE} unsupported, choose from: 'dmd', 'ldc', 'gdc'"
	exit 1
	;;
esac

# VERBOSITY=0
set -e

. ./library_scripts.sh

if [ "$(id -u)" -ne 0 ]; then
	echo -e 'Script must be run as root. Use sudo, su, or add "USER root" to your Dockerfile before running this script.'
	exit 1
fi

ensure_nanolayer nanolayer_location "v0.8.0"

# making sure curl is there, you never know
"$nanolayer_location" install apt-get "ca-certificates,curl,xz-utils"

curl -fsS https://dlang.org/install.sh >install_d.sh

# source in order to get access to the $COMPILER to be used lated to activate
source install_d.sh install -p /usr/local/lib/dlang $COMPILER_TYPE
rm install_d.sh

chmod +rx -R /usr/local/lib/dlang

echo "source /usr/local/lib/dlang/$COMPILER/activate" >>/etc/bash.bashrc

echo "Done!"
