#!/usr/bin/env bash

set -e

source dev-container-features-test-lib

check "rclone --version" bash -c "rclone --version | grep -q '1.76.1'"

reportResults
