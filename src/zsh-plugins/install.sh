#!/usr/bin/env bash

set -x

. ./library_scripts.sh

PLUGINS=${PLUGINS:-""}
OMZSH_PLUGINS=${OMZPLUGINS:-""}
USERNAME=${USERNAME:-$_REMOTE_USER}

if [ "$USERNAME" = "root" ]; then
  USER_LOCATION="/root"
else
  USER_LOCATION="/home/$USERNAME"
fi

apt_packages="git,ca-certificates"

# ensure zsh is installed
if ! type zsh >/dev/null 2>&1; then
    apt_packages="${apt_packages},zsh"
fi

# ensure wget is available if oh-my-zsh needs to be installed
if ! [ -d "$USER_LOCATION/.oh-my-zsh" ]; then
    apt_packages="${apt_packages},wget"
fi

ensure_nanolayer nanolayer_location "v0.8.0"
"$nanolayer_location" install apt-get "$apt_packages"

# ensure oh-my-zsh installed
if ! [ -d "$USER_LOCATION/.oh-my-zsh" ]; then
  sh -c "$(wget https://raw.githubusercontent.com/ohmyzsh/ohmyzsh/master/tools/install.sh -O -)"
fi

ZSH_CONFIG="$USER_LOCATION/.zshrc"
OMZSH_PLUGINS_LOCATION="$USER_LOCATION/.oh-my-zsh/custom/plugins"

# Install custom oh-my-zsh plugins from OMZSH_PLUGINS
currdir=$(pwd)
mkdir -p "$OMZSH_PLUGINS_LOCATION"
cd "$OMZSH_PLUGINS_LOCATION" || exit

IFS=' ' read -ra plugins <<< "${OMZSH_PLUGINS}"

for plugin in "${plugins[@]}"
do
  git clone --depth 1 $plugin
done

cd "$currdir" || exit

# create configuration file if not exists
if ! [ -f "$ZSH_CONFIG" ]; then
  mkdir -p "$(dirname "$ZSH_CONFIG")" && touch "$ZSH_CONFIG"
fi

# Activate zsh plugins from PLUGINS
sed -i -e "s/plugins=.*/plugins=(git ${PLUGINS})/g" "$ZSH_CONFIG"
