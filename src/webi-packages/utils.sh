#!/bin/sh

install_webi() {
  USERNAME="$1"
  PACKAGES="$2"

  check_command curl

  su - "${USERNAME}" <<EOF
    if ! command -v webi >/dev/null 2>&1; then
        echo "Installing webinstall.dev for user ${USERNAME}..."
        curl -sS https://webi.sh/webi | sh
        . ~/.config/envman/PATH.env
        echo "Webinstall.dev installation completed for user ${USERNAME}"
    fi

    if [ -n "$PACKAGES" ]; then
      echo "Installing specified packages: ${PACKAGES}"
      webi $(echo "$PACKAGES" | tr ',' ' ')
    fi
EOF
}

determine_user() {
  USERNAME="${1:-"auto"}"
  if [ "${USERNAME}" = "auto" ] || [ "${USERNAME}" = "automatic" ]; then
    USERNAME=""
    check_command awk >/dev/null 2>&1
    USERNAME_UID_1000="$(awk -v val=1000 -F ":" '$3==val{print $1}' /etc/passwd)"
    for CURRENT_USER in vscode node codespace "${USERNAME_UID_1000}"; do
      if [ -n "${CURRENT_USER}" ] && id -u "${CURRENT_USER}" >/dev/null 2>&1; then
        USERNAME=${CURRENT_USER}
        break
      fi
    done
    if [ "${USERNAME}" = "" ]; then
      USERNAME=root
    fi
  elif [ "${USERNAME}" = "none" ] || ! id -u "${USERNAME}" >/dev/null 2>&1; then
    USERNAME=root
  fi

  echo "${USERNAME}"
}

check_command() {
  cmd=$1

  if command -v "$cmd" >/dev/null 2>&1; then
    echo "$cmd is already installed"
    return 0
  fi

  echo "$cmd not found, attempting to install..."

  if command -v apt-get >/dev/null 2>&1; then
    echo "Installing using nanolayer (apt-get)..."
    if [ -z "${nanolayer_location:-}" ]; then
      ensure_nanolayer nanolayer_location "v0.7.0"
    fi
    if [ "$cmd" = "curl" ]; then
      "$nanolayer_location" install apt-get "ca-certificates,curl"
    else
      "$nanolayer_location" install apt-get "$cmd"
    fi
    return $?
  fi

  if command -v apk >/dev/null 2>&1; then
    echo "Installing using apk..."
    apk update
    apk add --no-cache "$cmd"
    return $?
  fi

  echo "Error: No supported package manager found (apt-get/apk)"
  return 1
}
