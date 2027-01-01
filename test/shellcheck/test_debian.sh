#!/usr/bin/env bash

set -e

source dev-container-features-test-lib

check "shellcheck is installed" shellcheck --version
check "shellcheck passes on valid script" sh -c 'printf "#!/bin/sh\necho \"hello\"\n" | shellcheck -'
check "shellcheck detects SC2086 on unquoted variable" sh -c 'out=$(printf "%s\n" "#!/bin/sh" "echo \$1" | shellcheck - 2>&1 || true); printf "%s\n" "$out" | grep -q "SC2086"'

reportResults
