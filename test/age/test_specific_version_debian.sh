#!/usr/bin/env bash

set -e

source dev-container-features-test-lib

check "age --version" bash -c "age --version | grep -q '1.4.0'"

reportResults
