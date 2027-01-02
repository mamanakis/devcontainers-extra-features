#!/usr/bin/env bash

set -e

source dev-container-features-test-lib

check "alp --version" bash -c "alp --version | grep -q '1.0.22'"

reportResults
