#!/usr/bin/env bash

set -e

source dev-container-features-test-lib

check "apko version" bash -c "apko version | grep -q '1.6.0'"

reportResults
