#!/usr/bin/env bash

set -e

source dev-container-features-test-lib
{{- $binaryNames := splitList "," .BinaryNames}}
{{- $versionCommands := splitList "," .BinaryVersionCommands}}
{{- $nonLatestVersions := splitList "," .BinaryNonLatestVersions}}
{{- $numVersionCmds := len $versionCommands}}
{{- $numNonLatest := len $nonLatestVersions}}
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
{{- $rawNonLatest := index $nonLatestVersions 0}}
{{- if gt $numNonLatest 1}}
{{- if lt $index $numNonLatest}}
{{- $rawNonLatest = index $nonLatestVersions $index}}
{{- end}}
{{- end}}
{{- $nonLatestVersion := trim $rawNonLatest}}

check "{{$binary}} version is equal to {{$nonLatestVersion}}" sh -c "{{$binary}} {{$versionCmd}} 2>&1 | grep -F '{{$nonLatestVersion}}'"
{{- end}}

reportResults
