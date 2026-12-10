#!/usr/bin/env bash

set -e

source dev-container-features-test-lib

check "opencode version is equal to 2.4.6" sh -c "opencode --version | grep '2.4.6'"

reportResults
