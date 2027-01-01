---
name: feature
description: Single-feature lifecycle skill for creating, analyzing, updating, refactoring, or archiving one devcontainer feature at a time.
---

# `/feature` — Single-Feature Lifecycle Skill

Operate strictly on **one feature at a time** (`src/<name>` and `test/<name>`). Always enforce `AGENTS.md`, `SUPPORT.md`, `docs/nanolayer-reference.md`, and `.agents/skills/nanolayer/SKILL.md`.

## Commands

### 1. `/feature create <name>`

1. **Verify Upstream Health & Non-EOL Status:** Confirm the upstream repo/package is active (not archived, deprecated, or HTTP 404) and uses non-EOL runtimes/distros.
2. **Choose Naming & Architecture Tier:**
   - Use bare `<tool>` for the primary canonical installer; use `<tool>-<manager>` for package-manager variants. Ensure directory name equals `"id"`.
   - Default to a **Wave 1 `wrapper`** calling an exact-pinned Wave 0 installer (`gh-release`, `apt-get-packages`, `homebrew-package`, `npm-package`, `pipx-package`, `asdf-package`, `sdkman`) via `ensure_nanolayer`. Use `hybrid` or `standalone` only when justified by `MAINTAINING.md`.
3. **Scaffold:**
   - Create `src/<name>/devcontainer-feature.json` at `"version": "1.0.0"` with `installsAfter` pointing to the upstream Wave 0 feature.
   - Author `src/<name>/install.sh` following `.agents/skills/nanolayer/SKILL.md` (sourcing `./library_scripts.sh` when using `nanolayer`, probing `gh-release` asset resolution rootlessly via `nanolayer install gh-release <owner>/<repo> <binary_name> --dry-run --json`, and preferring `install pkg` + `|` fallbacks / `--ephemeral` over bespoke distro branching), then run `python3 scripts/sync_library_scripts.py`.
4. **Generate Minimum-Runtime Tests:** Follow `/smart-test-gen` (`.agents/skills/smart-test-gen/SKILL.md`) by running `python3 scripts/generate_scenarios.py <name> --write` (passing `--pinned-version <ver>` when a concrete non-latest version should be tested), then refine assertions in `test/<name>/*.sh`.
5. **Sync Docs & Validate:**
   ```bash
   python3 scripts/feature_status.py readme
   python3 scripts/dag.py mermaid --sync
   python3 scripts/dag.py validate --strict-ids
   python3 scripts/sync_library_scripts.py --check
   ```

### 2. `/feature analyze <name>` (Read-Only Scorecard)

Run all three auditors without modifying files:

```bash
python3 scripts/audit_conventions.py <name> --shellcheck --json
python3 scripts/audit_eol.py --feature <name> --json
python3 scripts/audit_upstreams.py --feature <name> --json
```

Cross-check any detected `NL-*` IDs against `docs/nanolayer-reference.md` and `.agents/skills/nanolayer/SKILL.md`, and report a concise scorecard:
- Architecture tier (`wave0-core`, `wrapper`, `hybrid`, `standalone`)
- Pin & `nanolayer` drift + `library_scripts.sh` sync status
- Upstream health & EOL distro/runtime findings
- Active vs. **Ready to Retire** `NL-*` workarounds
- Test scenario count & uncovered options
- Recommended next action (`update`, `refactor`, `archive`, or no-op)

### 3. `/feature update <name>`

1. Update stale Wave 0 OCI pins and `nanolayer` pin (`v0.8.0`) in `src/<name>/install.sh`.
2. Run `python3 scripts/sync_library_scripts.py`.
3. Migrate any EOL base images or runtime defaults flagged by `audit_eol.py --feature <name>`.
4. Bump version: `python3 scripts/bump.py --features <name> --level patch --cascade`.
5. Run required pre-completion verification commands from `AGENTS.md`.

### 4. `/feature refactor <name>`

1. Run `python3 scripts/audit_conventions.py <name> --shellcheck` and consult `docs/nanolayer-reference.md` and `.agents/skills/nanolayer/SKILL.md`.
2. **Simplify Wrapper Scripts:** Remove bespoke OS/package-manager shell logic in favor of `nanolayer install pkg ... --ephemeral ...` or Wave 0 installer options (such as `buildDeps`, `nodeVersion`, `force`).
3. **Retire Fixed Workarounds:** For `NL-*` workarounds whose `Fixed In` version in `docs/nanolayer-reference.md` is `<=` the current `nanolayer` version, probe native `gh-release` resolution rootlessly with `nanolayer install gh-release <owner>/<repo> <binary_name> --dry-run --json`, then remove redundant `assetRegex`, `uname -m`, or `--no-filter-assets-*` overrides.
4. **Compact Tests:** Follow `/smart-test-gen` and run `python3 scripts/generate_scenarios.py <name> --write` to pack orthogonal flags into minimal non-EOL container builds.
5. Bump patch version (`python3 scripts/bump.py --features <name> --level patch`), sync DAG Mermaid if dependencies changed (`python3 scripts/dag.py mermaid --sync`), and verify with `dag.py validate --strict-ids`, `sync_library_scripts.py --check`, and `lint_shell.py`.

### 5. `/feature archive <name>`

1. Check `SUPPORT.md`: if the upstream repo is archived or a package-manager candidate was removed, confirm whether a final fallback release has already been published (or needs one last release first).
2. Dry-run and execute the archiver:
   ```bash
   python3 scripts/archive_feature.py <name> --reason "<concise reason>" --dry-run
   python3 scripts/archive_feature.py <name> --reason "<concise reason>"
   ```
   Use `--category removed` if the package-manager candidate/plugin was removed or broken.
3. Verify zero drift with `dag.py validate --strict-ids`, `feature_status.py readme --check`, and `dag.py mermaid --check`.
