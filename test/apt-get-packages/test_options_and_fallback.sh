#!/usr/bin/env bash

set -e

source dev-container-features-test-lib

check "htop --version" htop --version
check "tree --version" tree --version

reportResults
