#!/usr/bin/env bash

set -e

source dev-container-features-test-lib

{{- $binaryNames := splitList "," .BinaryNames}}
{{- $versionCommands := splitList "," .BinaryVersionCommands}}
{{- $numVersionCmds := len $versionCommands}}
{{- range $index, $rawBinary := $binaryNames}}
{{- $binary := trim $rawBinary}}
{{- $versionCmd := "--version"}}
{{- if gt $numVersionCmds 1}}
{{- if lt $index $numVersionCmds}}
{{- $rawCmd := index $versionCommands $index}}
{{- $versionCmd = trim $rawCmd}}
{{- end}}
{{- else if eq $numVersionCmds 1}}
{{- $rawCmd := index $versionCommands 0}}
{{- $versionCmd = trim $rawCmd}}
{{- end}}
{{- if eq $versionCmd ""}}
{{- $versionCmd = "--version"}}
{{- end}}

check "{{$binary}} is installed" {{$binary}} {{$versionCmd}}
{{- end}}

reportResults
