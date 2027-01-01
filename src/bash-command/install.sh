#!/bin/sh
# shellcheck shell=sh
set -eu

COMMAND="${COMMAND:-}"

if [ -z "${COMMAND}" ]; then
    echo "'command' variable is empty, skipping"
    exit 0
fi

if ! command -v bash >/dev/null 2>&1; then
    echo "(!) 'bash' is required by bash-command" >&2
    exit 1
fi

bash -c "${COMMAND}"

# Clean up apt lists if a Debian/Ubuntu command populated them
if [ -d /var/lib/apt/lists ]; then
    rm -rf /var/lib/apt/lists/*
fi

echo "Done!"
