#!/usr/bin/env bash

set -e

source dev-container-features-test-lib

check "age-keygen --version" bash -c "age-keygen --version | grep -q '1.4.0'"

reportResults
