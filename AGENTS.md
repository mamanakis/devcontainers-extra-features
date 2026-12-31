# Repository Agent Guide (`devcontainers-extra-features`)

This repository builds and publishes Dev Container Features to `ghcr.io/mamanakis/devcontainers-extra-features` using a dependency-ordered (DAG) wave architecture.

## Core Invariants

1. **Mandatory Semver Bump:** Any modification under `src/<feature>/` **must** increment `"version"` in `src/<feature>/devcontainer-feature.json` (numeric semver, e.g., `1.0.9 -> 1.0.10`). Use `scripts/bump.py` for targeted or cascaded bumps.
2. **Strict Non-EOL Policy (`SUPPORT.md`):** Never add or keep EOL Linux distributions (`debian:buster`, `ubuntu:focal`, etc.), EOL language runtime defaults, or archived/deleted upstreams. All tests must target active non-EOL base images (`mcr.microsoft.com/devcontainers/base:debian`, `base:ubuntu`, `base:alpine`).
3. **Thin-Redirect Default (`scripts/thin_features.py`):** Prefer declarative `"x-thin"` metadata + `templates/thin/<kind>/install.sh.tmpl` for single-binary `gh-release`, `apt-get`, `homebrew`, `npm`, `pipx`, `asdf`, and `sdkman` wrappers. Use hybrid or standalone scripts only when justified by `MAINTAINING.md`.
4. **Exact Wave 0 OCI Pins & Synced Helpers:** Pin sibling Wave 0 feature references in `install.sh` to exact semver tags (e.g., `gh-release:1.0.29`), pin `nanolayer` to `v0.7.0` (see `docs/nanolayer-reference.md`), and keep all `library_scripts.sh` copies byte-identical to `scripts/library_scripts.sh` with LF line endings.
5. **OCI ID Stability & Naming:** Never rename existing published feature IDs. For new features, use bare `<tool>` for the primary installer and `<tool>-<manager>` (`-apt-get`, `-homebrew`, `-npm`, `-pipx`, `-asdf`, `-sdkman`) for package-manager variants; directory name must match `"id"`.

## Required Pre-Completion Verification

Run these checks before finishing any PR or feature change:

```bash
python3 scripts/dag.py validate --strict-ids
python3 scripts/sync_library_scripts.py --check
python3 scripts/thin_features.py --check
python3 scripts/feature_status.py readme --check
python3 scripts/dag.py mermaid --check
python3 -m unittest discover -s scripts -p "test_*.py" -v
```

For shell script edits, also lint with `shellcheck --severity=error -e SC2148 src/<feature>/*.sh` (and `shellcheck --severity=warning scripts/library_scripts.sh` if the canonical helper changed).

## Skill Routing Table

| Skill | Path | When to Use |
| :--- | :--- | :--- |
| `/feature` | `.agents/skills/feature/SKILL.md` | Single-feature lifecycle: `create`, `analyze`, `update`, `refactor`, or `archive` one feature at a time. |
| `/repo-ops` | `.agents/skills/repo-ops/SKILL.md` | Wave releases (`release.yml`), bulk version bumps (`bump.py`), Wave 0 pin cascades (`dag.py cascade`), doc/badge sync, and weekly `maintenance.yml` triage. |
| `/distro-deps-quality` | `.agents/skills/distro-deps-quality/SKILL.md` | Repo-wide `audit_eol.py` and `audit_upstreams.py` sweeps, `nanolayer` upgrades, and `docs/nanolayer-reference.md` workaround retirement. |
| `/smart-test-gen` | `.agents/skills/smart-test-gen/SKILL.md` | Auditing and generating minimum-runtime, non-EOL `test/<feature>/` suites via `scripts/generate_scenarios.py`. |

## Key Reference Documents

- `MAINTAINING.md` — Workflow topology, script cohesion matrix, auto-generated DAG Mermaid, and systematic resilience log.
- `SUPPORT.md` — Non-EOL distribution, runtime, and archival lifecycle policy.
- `SECURITY.md` — Private vulnerability reporting and supply-chain controls.
- `docs/nanolayer-reference.md` — Pinned `nanolayer` CLI flags, `library_scripts.sh` API, and `NL-*` Workaround Retirement Ledger.
