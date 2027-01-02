#!/usr/bin/env bash

set -e

source dev-container-features-test-lib

check "atmos version" bash -c "atmos version | grep -q '1.236.0'"

reportResults
