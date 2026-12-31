# Support & Non-EOL Policy

`devcontainers-extra-features` follows a **strict non-EOL support policy** so maintenance stays focused on secure, actively supported distributions, runtimes, and upstream tools.

## Supported Linux Distributions

Only Linux distribution releases within their **active upstream standard or security support window** are supported and tested in CI:

| Distribution | Supported Releases | Out of Scope |
| :--- | :--- | :--- |
| **Debian** | `stable` and `oldstable` within official Debian Security Support (e.g., `bookworm`, `trixie`) | Archived/EOL releases (`buster`, `bullseye` past official security support) and paid ELTS |
| **Ubuntu** | Active LTS releases within their standard 5-year support window (e.g., `22.04` Jammy, `24.04` Noble) | Interim releases past EOL and paid Ubuntu Pro / ESM extended windows |
| **Alpine Linux** | Active upstream Alpine release branches within official security support | EOL Alpine branches |

Paid Extended LTS / ESM distributions are out of scope. Base images in `test/*/scenarios.json`, `test/*/*.sh`, `src/*/`, and `.github/workflows/*.yml` are migrated off any distribution before it reaches EOL.

## Supported Packages & Runtimes

- **Active Upstreams Only:** Features in `src/` must target actively maintained upstream tools, formulae, packages, and language runtimes.
- **Non-EOL Runtime Defaults:** Default option values for language runtimes (`jdkVersion`, `pythonVersion`, `nodeVersion`, `goVersion`, `dotnetVersion`, `rubyVersion`, `postgresVersion`) must point to active, non-EOL releases (or `latest`/`lts`).
- **Latest Semver Only:** Only the latest published semver version of each feature under `src/` receives bug fixes and updates.

## Automated CI Testing Guarantee

All scenarios in `test/` and `.github/workflows/*.yml` run exclusively against **non-EOL Linux distributions** and **non-EOL runtime defaults**. Compliance is audited automatically via:

- `python3 scripts/audit_eol.py` (weekly via `.github/workflows/maintenance.yml`, querying `endoflife.date` for EOL and `< 90`-day approaching-EOL warnings).
- `python3 scripts/audit_upstreams.py` (weekly multi-ecosystem health checks across GitHub Releases, SDKMAN, Homebrew, npm, PyPI, and `asdf`).

## Archival & Deletion Lifecycle

When an upstream repository, package, or package-manager candidate/plugin becomes archived, deprecated, removed, or unmaintained:

1. **Archived or Broken-Candidate Upstreams:** Receive at most **one final producible release** (using a direct-download or `apt` fallback installer where feasible) before moving out of `src/` and `test/` into `archive/src/` and `archive/test/` via `scripts/archive_feature.py`.
2. **Deleted (`HTTP 404`) or Unproducible Upstreams:** Removed from the repository and recorded under **Deleted Features** in `MAINTAINING.md`.
3. **No Ongoing Support for `archive/`:** Features under `archive/` are frozen for historical reference, excluded from CI testing and releases, and receive no updates or security fixes.

## Getting Help & Reporting Issues

- **Feature Bug:** Open a [Bug Report](.github/ISSUE_TEMPLATE/bug-report.yml).
- **EOL Distro or Broken Upstream:** Open an [EOL / Broken Upstream Report](.github/ISSUE_TEMPLATE/eol-or-broken-upstream.yml).
- **New Feature Request:** Open a [Feature Request](.github/ISSUE_TEMPLATE/suggest-feature.yml).
- **Security Vulnerability:** Follow [SECURITY.md](./SECURITY.md) for private reporting.
