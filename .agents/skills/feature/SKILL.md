---
name: feature
description: Single-feature lifecycle skill for creating, analyzing, updating, refactoring, or archiving one devcontainer feature at a time.
---

# `/feature` — Single-Feature Lifecycle Skill

Operate strictly on **one feature at a time** (`src/<name>` and `test/<name>`). Always enforce `AGENTS.md`, `SUPPORT.md`, and `docs/nanolayer-reference.md`.

## Commands

### 1. `/feature create <name>`

1. **Verify Upstream Health & Non-EOL Status:** Confirm the upstream repo/package is active (not archived, deprecated, or HTTP 404) and uses non-EOL runtimes/distros.
2. **Choose Naming & Architecture Tier:**
   - Use bare `<tool>` for the primary canonical installer; use `<tool>-<manager>` for package-manager variants. Ensure directory name equals `"id"`.
   - Default to **Tier 1 (`thin-managed`)** with `"x-thin"` metadata in `src/<name>/devcontainer-feature.json` (supported kinds: `gh-release`, `apt-get`, `homebrew`, `npm`, `pipx`, `asdf`, `sdkman`). Use hybrid or standalone only when justified by `MAINTAINING.md`.
3. **Scaffold & Render:**
   - Create `src/<name>/devcontainer-feature.json` at `"version": "1.0.0"`.
   - For thin features, run `python3 scripts/thin_features.py sync --feature <name>` to generate `install.sh`, sync `library_scripts.sh`, and populate `installsAfter`.
   - Otherwise run `python3 scripts/sync_library_scripts.py` if `install.sh` sources `library_scripts.sh`.
4. **Generate Minimum-Runtime Tests:** Run `python3 scripts/generate_scenarios.py <name> --write` (passing `--pinned-version <ver>` when a concrete non-latest version should be tested), then refine assertions in `test/<name>/*.sh`.
5. **Sync Docs & Validate:**
   ```bash
   python3 scripts/feature_status.py readme
   python3 scripts/dag.py mermaid --sync
   python3 scripts/dag.py validate --strict-ids
   python3 scripts/sync_library_scripts.py --check
   python3 scripts/thin_features.py --check
   ```

### 2. `/feature analyze <name>` (Read-Only Scorecard)

Run all three auditors without modifying files:

```bash
python3 scripts/audit_conventions.py <name> --json
python3 scripts/audit_eol.py --feature <name> --json
python3 scripts/audit_upstreams.py --feature <name> --json
```

Cross-check any detected `NL-*` IDs against `docs/nanolayer-reference.md` and report a concise scorecard:
- Architecture tier (`wave0-core`, `thin-managed`, `thin-candidate`, `hybrid`, `standalone`)
- Pin & `nanolayer` drift + `library_scripts.sh` sync status
- Upstream health & EOL distro/runtime findings
- Active vs. **Ready to Retire** `NL-*` workarounds
- Test scenario count & uncovered options
- Recommended next action (`update`, `refactor`, `archive`, or no-op)

### 3. `/feature update <name>`

1. Update stale Wave 0 OCI pins and `nanolayer` pin (`v0.7.0`) in `src/<name>/install.sh` (or run `python3 scripts/thin_features.py sync --feature <name>` for thin-managed features).
2. Run `python3 scripts/sync_library_scripts.py`.
3. Migrate any EOL base images or runtime defaults flagged by `audit_eol.py --feature <name>`.
4. Bump version: `python3 scripts/bump.py --features <name> --level patch --cascade`.
5. Run required pre-completion verification commands from `AGENTS.md`.

### 4. `/feature refactor <name>`

1. Run `python3 scripts/audit_conventions.py <name>` and consult `docs/nanolayer-reference.md`.
2. **Convert `thin-candidate` -> `thin-managed`:** Add `"x-thin"` to `src/<name>/devcontainer-feature.json` and run `python3 scripts/thin_features.py sync --feature <name>`.
3. **Retire Fixed Workarounds:** Remove `NL-*` regexes, `uname -m` blocks, or `--no-filter-assets-*` flags whose `Fixed In` version in `docs/nanolayer-reference.md` is `<=` the current `nanolayer` version.
4. **Compact Tests:** Run `python3 scripts/generate_scenarios.py <name> --write` to pack orthogonal flags into minimal non-EOL container builds.
5. Bump patch version (`python3 scripts/bump.py --features <name> --level patch`), sync DAG Mermaid if dependencies changed (`python3 scripts/dag.py mermaid --sync`), and verify with `dag.py validate --strict-ids`, `thin_features.py --check`, and `shellcheck`.

### 5. `/feature archive <name>`

1. Check `SUPPORT.md`: if the upstream repo is archived or a package-manager candidate was removed, confirm whether a final fallback release has already been published (or needs one last release first).
2. Dry-run and execute the archiver:
   ```bash
   python3 scripts/archive_feature.py <name> --reason "<concise reason>" --dry-run
   python3 scripts/archive_feature.py <name> --reason "<concise reason>"
   ```
   Use `--category removed` if the package-manager candidate/plugin was removed or broken.
3. Verify zero drift with `dag.py validate --strict-ids`, `feature_status.py readme --check`, and `dag.py mermaid --check`.
