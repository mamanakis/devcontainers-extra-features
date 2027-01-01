#!/bin/sh
set -eu

. ./library_scripts.sh

ensure_nanolayer nanolayer_location "v0.8.0"

# Work around upstream asdf-chezscheme bugs in lib/utils.bash:
# 1. sort_versions sorts major version lexicographically (-k 1,1), ranking 9.x above 10.x.
# 2. GITHUB_API_TOKEN triggers a malformed quoted curl Authorization header.
unset GITHUB_API_TOKEN GITHUB_TOKEN GH_TOKEN

"$nanolayer_location" \
    install \
    devcontainer-feature \
    "ghcr.io/mamanakis/devcontainers-features/asdf-package:1.1.5" \
    --option plugin='chezscheme' \
    --option version="${VERSION:-latest}" \
    --option latestVersionPattern='1[0-9]' \
    --option buildDeps='build-essential,uuid-dev,libncurses-dev|libncurses5-dev,libx11-dev'

echo 'Done!'
