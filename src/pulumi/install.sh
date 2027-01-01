#!/usr/bin/env bash


PULUMI_VERSION="${VERSION:-"latest"}"
BASH_COMPLETION="${BASHCOMPLETION:-"true"}"

set -e

. ./library_scripts.sh

if [ "$(id -u)" -ne 0 ]; then
	echo -e 'Script must be run as root. Use sudo, su, or add "USER root" to your Dockerfile before running this script.'
	exit 1
fi

ensure_nanolayer nanolayer_location "v0.8.0"

# making sure curl is there, you never know
"$nanolayer_location" install apt-get "ca-certificates,curl"

# We run as the non-root user so to fix https://github.com/mamanakis/devcontainers-extra-features/issues/80
# Note that we substitute SOME variables before evaluation, and some are
# substituted inside the $_REMOTE_USER shell. Particularily $HOME which needs to
# be from the $_REMOTE_USER, and $VERSION which needs to come from this script.
sudo -iu "$_REMOTE_USER" <<EOF
    set -eo pipefail

    # making sure shell configs are there, as pulumi installation script rely on
    # their existance in order to add its binary to the user's PATH
    if [ ! -f "\${HOME}/.bashrc" ] || [ ! -s "\${HOME}/.bashrc" ] ; then
        cp  /etc/skel/.bashrc "\${HOME}/.bashrc"
    fi
    if  [ ! -f "\${HOME}/.profile" ] || [ ! -s "\${HOME}/.profile" ] ; then
        cp  /etc/skel/.profile "\${HOME}/.profile"
    fi

    # using "... | $SHELL" instead of the documented "... | sh" in order to support .bashrc/.zshrc as
    # pulumi installation script will rely on $SHELL variable (and has no support for SHELL=sh yet)
    if [ "${VERSION}" == "latest" ]; then
        curl -fsSL https://get.pulumi.com | $SHELL
    else
        curl -fsSL https://get.pulumi.com | $SHELL -s -- --version $VERSION
    fi

    # if pulumi script failed to insert to path, fallback to soft linking it in /usr/local/bin
    exec $SHELL
    if ! [ -x "\$(command -v pulumi)" ]; then
        # We need sudo here since we are running under \$_REMOTE_USER
        sudo ln -s \$HOME/.pulumi/bin/pulumi /usr/local/bin/pulumi
    fi

    # finally we are adding bash completion. zsh support will be added soon
    if [[ "${BASH_COMPLETION}" = "true" ]] ; then
        # We need sudo here since we are running under \$_REMOTE_USER
        pulumi gen-completion bash | sudo tee /etc/bash_completion.d/pulumi > /dev/null
    fi
EOF

echo "Done!"
