# Security Policy

## Supported Versions

| Scope | Supported | Notes |
| :--- | :---: | :--- |
| `src/*` (latest published semver) | ✅ | Actively maintained and tested against non-EOL distros per [SUPPORT.md](./SUPPORT.md). |
| `src/*` (older published semver tags) | ❌ | Users should upgrade to the latest minor/patch release. |
| `archive/*` | ❌ | Frozen historical features; excluded from CI and releases. |

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities.

Instead, report vulnerabilities privately via **GitHub Private Vulnerability Reporting**:

1. Navigate to **Security -> Advisories -> Report a vulnerability** on this repository (or use `https://github.com/mamanakis/devcontainers-extra-features/security/advisories/new`).
2. Include the affected feature ID(s), reproduction steps or `devcontainer.json` snippet, and any suggested remediation.

We aim to acknowledge reports within **5 business days** and coordinate fixes via a patched semver release.

## Supply-Chain Security Practices

- **Exact Wave 0 OCI Pins:** Downstream features in `src/` pin sibling Wave 0 features (`gh-release`, `apt-get-packages`, `npm-package`, `pipx-package`, `homebrew-package`, `asdf-package`, etc.) and `nanolayer` to explicit versions, audited by `scripts/dag.py validate` and `scripts/dag.py check-drift`.
- **Canonical Shell Helper Sync:** `scripts/library_scripts.sh` is verified across every `src/*` and `templates/*` copy by `scripts/sync_library_scripts.py --check` and linted with `shellcheck`.
- **Least-Privilege CI Workflows:** GitHub Actions workflows default to `contents: read`, scope write permissions strictly to release/status jobs, and keep Actions dependencies updated via `.github/dependabot.yml`.
- **Non-EOL Enforcement:** Weekly `scripts/audit_eol.py` and `scripts/audit_upstreams.py` scans surface EOL distros, EOL runtimes, and abandoned upstreams in `.github/workflows/maintenance.yml`.
