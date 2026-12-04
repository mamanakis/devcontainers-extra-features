#!/bin/bash

set -e

source dev-container-features-test-lib

ansible --version
check "ansible-core version is equal to 2.22.1" bash -c 'ansible --version | grep "core 2.22.1"'
check "ansible version is equal to 15.1.x" bash -c '/usr/local/py-utils/venvs/ansible-core/bin/python -c "import importlib.metadata; print(importlib.metadata.version(\"ansible\"))" | grep "^15\.1\."'

reportResults