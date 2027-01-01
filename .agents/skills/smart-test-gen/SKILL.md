---
name: smart-test-gen
description: Generate and compact minimum-runtime, non-EOL devcontainer feature test scenarios via orthogonal option packing.
---

# `/smart-test-gen` — Smart Minimum-Runtime Test Generation Skill

Use this skill to create or compact `test/<feature>/scenarios.json` and `test/<feature>/*.sh` suites so every declared option is exercised in the fewest possible container builds.

## Four Smart Scenario Rules

1. **Single Default Baseline:** Verify default options once via `test/<feature>/test.sh` on a non-EOL image (`mcr.microsoft.com/devcontainers/base:debian` or `base:ubuntu`). Do not duplicate default-only scenarios in `scenarios.json` when non-default scenarios exist.
2. **Orthogonal Option Packing:** Pack independent non-default options (pinned `version`, toggled boolean flags, extra packages/plugins) into one `test_options_packed` scenario instead of `N` separate containers.
3. **Conditional Branch Splitting Only:** Add separate scenarios only for mutually exclusive `enum` code paths or explicit Alpine/musl branches in `install.sh` (`apk`, `alpine-release`, `musl`, `detect_libc`) targeting `mcr.microsoft.com/devcontainers/base:alpine`.
4. **Heavy Sub-Component Pruning:** Disable slow optional sub-toolchains (e.g., `installHLS: false`, `installStack: false`) in secondary scenarios to stay well within CI timeouts.

## Workflow

1. For `gh-release` features (or before retiring `NL-*` workarounds), probe native asset resolution rootlessly per `.agents/skills/nanolayer/SKILL.md`:
   ```bash
   nanolayer install gh-release <owner>/<repo> <binary_name> --dry-run --json
   ```
2. Preview generated scenarios for a feature:
   ```bash
   python3 scripts/generate_scenarios.py <feature> --pinned-version <ver>
   ```
3. Write `test/<feature>/scenarios.json` and any missing `.sh` scripts:
   ```bash
   python3 scripts/generate_scenarios.py <feature> --pinned-version <ver> --write
   ```
4. Customize assertions inside `test/<feature>/*.sh` so each packed option or enum branch listed in the generated header comment is explicitly checked (e.g., exact version output, enabled flag artifact, or installed sub-command).
5. Verify schema, ShellCheck cleanliness, non-EOL compliance, and option coverage:
   ```bash
   python3 scripts/dag.py validate --strict-ids
   python3 scripts/audit_conventions.py <feature> --shellcheck
   python3 scripts/audit_eol.py --feature <feature> --fail-on-eol
   ```
