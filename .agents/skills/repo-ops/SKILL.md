---
name: repo-ops
description: Repository-level operations for DAG wave releases, bulk version bumps, Wave 0 pin cascades, doc/badge syncing, and weekly maintenance triage.
---

# `/repo-ops` — Repository Operations Skill

Use this skill for cross-feature maintenance, releases, and CI operations. Always enforce `AGENTS.md` and `SUPPORT.md`.

## Common Operations

### 1. Bulk / Pattern Version Bumps & Pin Cascades

- Preview and apply targeted or bulk bumps:
  ```bash
  python3 scripts/bump.py --glob "*-sdkman" --level patch --cascade --dry-run
  python3 scripts/bump.py --glob "*-sdkman" --level patch --cascade
  ```
- Cascade an updated Wave 0 base feature pin to direct dependents, or align all internal pins across waves in one topological pass:
  ```bash
  python3 scripts/dag.py cascade --upstream gh-release --dry-run
  python3 scripts/dag.py cascade --upstream gh-release
  python3 scripts/dag.py cascade --all --dry-run
  ```
- Or dispatch `.github/workflows/bump-features.yml` (`Ops - Bump Versions`) with `delivery_mode=pull-request` or `push-to-main`.

### 2. DAG Wave Releases

- Validate DAG, lint shared shell helpers, and preview unpublished release waves/batches before releasing:
  ```bash
  python3 scripts/dag.py validate --strict-ids
  python3 scripts/lint_shell.py --scope library --require-shellcheck
  python3 scripts/dag.py plan-release --wave all
  python3 scripts/dag.py batches --size 5 --unpublished
  ```
- Trigger `.github/workflows/release.yml` (`CI - Release Waves`) on `main` (optionally scoping with `-f wave=0` or `-f features=act,opa`; `publish_passing=true` is enabled by default):
  ```bash
  gh workflow run release.yml -f run_tests=true -f wave=all -f dry_run=false
  ```

### 3. Sync Docs, Helpers & Status Badges

```bash
python3 scripts/sync_library_scripts.py
python3 scripts/feature_status.py readme
python3 scripts/dag.py mermaid --sync
python3 -m unittest discover -s scripts -p "test_*.py" -v
```

To backfill or refresh the orphan `status` branch badges from GHCR:

```bash
gh workflow run update-status.yml -f backfill_ghcr=true -f infer_ci_from_published=true
```

### 4. Weekly Maintenance Digest Triage (`maintenance.yml`)

1. Inspect the open `Maintenance Digest: Upstream Health & Pin Drift` issue or run locally:
   - `python3 scripts/dag.py check-drift --check-nanolayer`
   - `python3 scripts/dag.py check-versions`
   - `python3 scripts/audit_upstreams.py`
   - `python3 scripts/audit_eol.py`
   - `python3 scripts/audit_conventions.py --shellcheck`
   - `python3 scripts/lint_shell.py --scope library`
2. Route findings by scope:
   - Repo-wide EOL sweeps, upstream audits, and `nanolayer` upgrades -> `/distro-deps-quality` (`.agents/skills/distro-deps-quality/SKILL.md`).
   - Single-feature pin updates, `NL-*` workaround retirements (probing `gh-release --dry-run --json` per `.agents/skills/nanolayer/SKILL.md`), or retirements -> `/feature update`, `/feature refactor`, or `/feature archive`.
