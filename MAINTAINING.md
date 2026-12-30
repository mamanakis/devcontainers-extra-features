# Maintaining `devcontainers-extra-features`

This repository builds and publishes Dev Container Features to `ghcr.io/mamanakis/devcontainers-extra-features` using a dependency-ordered (DAG) wave architecture.

## DAG Wave Architecture & Version-Bump Cascade

Features can depend on sibling features in this repository (for example, `gh-release` is a Wave 0 root feature used by downstream Wave 1 features).

- **Validate the DAG and inspect waves:**
  ```bash
  python3 scripts/dag.py validate
  python3 scripts/dag.py waves
  ```
- **Mandatory version bump:** Any modification to `src/<feature>/` must increment `"version"` in `src/<feature>/devcontainer-feature.json`.
- **Cascading an upstream release:** After publishing an upstream wave (e.g., `gh-release`), update downstream pins and bump downstream patch versions idempotently:
  ```bash
  python3 scripts/dag.py cascade --upstream gh-release --dry-run
  python3 scripts/dag.py cascade --upstream gh-release
  ```

## Testing a Single Feature

- **Locally (requires Docker & `@devcontainers/cli`):**
  ```bash
  just test <feature-name>
  ```
- **In CI:** Push changes to a branch or open a PR. `.github/workflows/test.yaml` automatically validates the DAG, runs unit tests for `scripts/`, and tests modified features. To also test direct downstream dependents, trigger `Features - Test` via `workflow_dispatch` with `include_dependents=true`.

## Triggering a Wave Release

Trigger `.github/workflows/release.yaml` (`Features - Release`) on `main` via GitHub Actions UI or `gh`:

```bash
gh workflow run release.yaml -f run_tests=true -f wave=all -f dry_run=false
```

- **Idempotency & version enforcement:** Both `test.yaml` and `release.yaml` skip features whose local version is `<=` the highest published version on GHCR (`scripts/dag.py filter-unpublished` / `is-published`). Bump `version` to re-test and re-publish.
- **Iterative partial publishing:** By default (`publish_passing=true`), features that pass tests in a batch are published even if other features in the same batch fail, allowing iterative fixes without re-testing already-working features.
- **Registry consistency:** After publishing Wave `N`, the workflow verifies each new OCI manifest on GHCR with exponential backoff (`scripts/dag.py wait-oci`) before advancing to Wave `N+1`.
- **Partial / single-wave rebuilds:** Pass `-f wave=0` or `-f features=gh-release,act` to target a specific wave or subset.

## Running the Dead-Upstream Scanner

Scan all `gh-release`-based features for archived, deleted (404), or release-less GitHub repositories:

```bash
python3 scripts/audit_upstreams.py
```

The weekly `.github/workflows/maintenance.yml` workflow also runs this scanner along with `nanolayer` and internal pin-drift checks (`scripts/dag.py check-drift --check-nanolayer`), maintaining a single consolidated GitHub issue when action items are found.
