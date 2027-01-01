---
name: distro-deps-quality
description: Repo-wide non-EOL distro/runtime compliance sweeps, multi-ecosystem upstream audits, nanolayer upgrades, and workaround retirement.
---

# `/distro-deps-quality` — Distro, Dependencies & `nanolayer` Quality Skill

Use this skill to enforce `SUPPORT.md` (non-EOL distros, runtimes, and upstreams) and manage repository-wide `nanolayer` upgrades.

## 1. Non-EOL Distro & Runtime Audit

Run the `endoflife.date` scanner across all features, tests, and workflows:

```bash
python3 scripts/audit_eol.py --fail-on-eol
python3 scripts/audit_eol.py --warn-days 90
```

- Replace any `EOL` or `< 90`-day `WARNING` base images with active non-EOL tags (`mcr.microsoft.com/devcontainers/base:debian`, `base:ubuntu`, `base:alpine`).
- Update EOL language runtime defaults (`jdkVersion`, `pythonVersion`, `nodeVersion`, `goVersion`, `dotnetVersion`, `rubyVersion`, `postgresVersion`) to active LTS/latest versions and bump affected feature patch versions.

## 2. Multi-Ecosystem Upstream Health Sweep

Audit all supported ecosystems (`gh-release`, `sdkman`, `homebrew`, `npm`, `pipx`, `asdf`):

```bash
python3 scripts/audit_upstreams.py
python3 scripts/audit_upstreams.py --ecosystem sdkman
```

- `ARCHIVED` / `DISABLED` / removed candidates -> evaluate final fallback build and archive via `/feature archive <name>`.
- `MISSING` (HTTP 404, unproducible) -> remove and record under **Deleted Features** in `MAINTAINING.md`.

## 3. Upgrading `nanolayer` & Retiring `NL-*` Workarounds

Follow `.agents/skills/nanolayer/SKILL.md` for `nanolayer` guardrails and `gh-release` troubleshooting:

1. Update `DEFAULT_NANOLAYER_VERSION` and `WORKAROUND_RULES` in `scripts/audit_conventions.py`, and keep `docs/nanolayer-reference.md` and `.agents/skills/nanolayer/SKILL.md` in sync (current version, CLI flags, and `Fixed In` column for any resolved `NL-*` workarounds).
2. Verify `scripts/library_scripts.sh` with `python3 scripts/lint_shell.py --scope library --require-shellcheck` and `python3 -m unittest discover -s scripts -p "test_*.py" -v`, then run `python3 scripts/sync_library_scripts.py`.
3. Surface newly retirable workarounds across features:
   ```bash
   python3 scripts/audit_conventions.py
   ```
4. Refactor each flagged feature individually via `/feature refactor <name>` (verifying `gh-release` asset resolution rootlessly via `nanolayer install gh-release <owner>/<repo> <binary_name> --dry-run --json` before removing custom regex or filter overrides).
