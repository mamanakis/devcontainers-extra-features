---
name: repo-ops
description: Repository-level operations for DAG wave releases, bulk version bumps, Wave 0 pin cascades, doc/badge syncing, and weekly maintenance triage.
---

# `/repo-ops` — Repository Operations Skill

Use this skill for cross-feature maintenance, releases, and CI operations.

## Common Operations

### 1. Bulk / Pattern Version Bumps & Wave 0 Cascades

- Preview and apply targeted or bulk bumps:
  ```bash
  python3 scripts/bump.py --glob "*-sdkman" --level patch --cascade --dry-run
  python3 scripts/bump.py --glob "*-sdkman" --level patch --cascade
  ```
- Cascade an updated Wave 0 base feature pin to all direct dependents idempotently:
  ```bash
  python3 scripts/dag.py cascade --upstream gh-release --dry-run
  python3 scripts/dag.py cascade --upstream gh-release
  ```
- Or dispatch `.github/workflows/bump-features.yml` (`Ops - Bump Versions`) with `delivery_mode=pull-request` or `push-to-main`.

### 2. DAG Wave Releases

- Validate DAG and inspect waves/batches before releasing:
  ```bash
  python3 scripts/dag.py validate --strict-ids
  python3 scripts/dag.py batches --size 5 --unpublished
  ```
- Trigger `.github/workflows/release.yml` (`CI - Release Waves`) on `main`:
  ```bash
  gh workflow run release.yml -f run_tests=true -f wave=all -f dry_run=false
  ```

### 3. Sync Docs, Thin Templates, Helpers & Status Badges

```bash
python3 scripts/sync_library_scripts.py
python3 scripts/thin_features.py sync --bump patch
python3 scripts/feature_status.py readme
python3 scripts/dag.py mermaid --sync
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
   - `python3 scripts/audit_conventions.py`
2. Route single-feature fixes to `/feature update`, `/feature refactor`, or `/feature archive`.
