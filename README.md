# Feature Status Branch

> **Do not delete this branch.** This is an orphan branch that must remain in the repository.

## Why this branch exists

This branch stores generated status artifacts for all devcontainer features in `main`:

- **`badges/<feature>/{version,ci,build}.svg`** — Live SVG status badges embedded in the `main` branch `README.md`. Deleting this branch will immediately break all feature badge images in `README.md`.
- **`status.json`** — Persistent state tracking each feature's published version, CI test status, and GHCR build date across incremental workflow runs. Deleting this branch will lose accumulated CI status history.

## Maintenance

This branch is automatically maintained by [`.github/workflows/update-status.yml`](../../blob/main/.github/workflows/update-status.yml) using `scripts/feature_status.py` during releases, scheduled tests, and CI runs. Do not edit files on this branch manually—changes will be overwritten on the next run.
