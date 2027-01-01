# `nanolayer` & `library_scripts.sh` Reference

This document is the canonical reference for `nanolayer` CLI usage, `scripts/library_scripts.sh` helpers, and the **Workaround Retirement Ledger** used by `scripts/audit_conventions.py` and `/feature refactor`. For agent authoring decisions, `gh-release` troubleshooting, and security guardrails, see `.agents/skills/nanolayer/SKILL.md`.

## Current Pinned Version & Distribution

- **Repository `nanolayer` version:** `v0.8.0`
- **Upstream repository:** `mamanakis/nanolayer`
- **Distribution channel:** 4 standalone Linux PyInstaller binaries (`nanolayer-{x86_64,aarch64}-unknown-linux-{gnu,musl}.tgz`) + `SHA256SUMS` + SLSA build provenance attestations on GitHub Releases **only** (never distributed via PyPI/`pip`/`pipx`).
- **Root CLI flags:** `nanolayer --version`, `nanolayer --release-version`
- **Canonical bootstrapper:** `scripts/library_scripts.sh` (synced via `python3 scripts/sync_library_scripts.py`)

## Supported `nanolayer` CLI Subcommands & Flags (`v0.8.0`)

`nanolayer` freezes **10 `install` subcommands**. Every install command runs as `root` (except `gh-release --dry-run [--json]`, which runs rootlessly), snapshots/restores package manager caches, and purges temporary `--ephemeral` build helpers within a single `RUN` layer.

**Syntax rule:** `<packages>` and `<binaries>` take a **single comma-separated argument** (no unquoted spaces, e.g., `curl,ca-certificates`). All 8 distro package subcommands support **`|` fallback candidates** (e.g., `'ca-certificates,gpg|gnupg2,netcat-openbsd|netcat'`), installing the first available candidate per distro.

| Subcommand | Supported Flags | Target & Layer Hygiene Behavior |
| :--- | :--- | :--- |
| `install devcontainer-feature <oci-ref>` | `--option key=value` (repeatable), `--env key=value` (repeatable), `--remote-user`, `--invoke-entrypoint`, `--verbose` | Pulls multi-arch OCI feature layers (**requires `bash`**), skips attestation layers, verifies `sha256:` digests, tolerates `"x-thin"` / `"deprecatedIds"` / `"legacyIds"` / `"dependsOn"` / `x-*` metadata, runs `install.sh`, and exports `containerEnv` via `/etc/profile.d/nanolayer-<id>.sh`. |
| `install gh-release <owner/repo> <binaries>` | `--version` (`latest`), `--prerelease` / `--no-prerelease`, `--release-tag-regex`, `--asset-regex`, `--bin-location`, `--lib-location`, `--lib-name`, `--force`, `--dry-run`, `--json`, `--no-filter-assets-by-{architecture,platform,misc,bitness}` | Resolves release tag & ABI-compatible asset, verifies GitHub `sha256:` asset digest when present, extracts `.tar.{gz,bz2,xz,zst}`, `.zip`, `.gz`, `.bz2`, `.xz`, `.zst`, or raw binaries into `/usr/local/bin` (and multi-file libs into `/usr/local/lib/<lib_name>`). `--dry-run [--json]` probes resolution without root or downloads. |
| `install pkg <packages>` | `--ephemeral pkg1,pkg2`, `--clean-cache` / `--no-clean-cache` | Cross-distro meta-installer. Probes `/etc/os-release` (with `PATH` fallback for unknown derivatives) and dispatches to `apt-get`, `apk`, `dnf`, `pacman`, or `zypper`. |
| `install apt-get <packages>` | `--ephemeral`, `--ppas ppa:org/ppa`, `--force-ppas-on-non-ubuntu`, `--clean-ppas` / `--no-clean-ppas`, `--clean-cache` / `--no-clean-cache`, `--preserve-apt-list` / `--no-preserve-apt-list` | Debian/Ubuntu/Mint/Kali installer (`--no-install-recommends`). Snapshots/restores `/var/lib/apt/lists`, purges temporary PPA & `--ephemeral` helpers, removes added PPAs, and cleans cache. |
| `install apt <packages>` | Same flags as `install apt-get` | Debian/Ubuntu `apt` single-layer installer (`--no-install-recommends`) with full list/PPA/ephemeral snapshot & restore. |
| `install aptitude <packages>` | Same flags as `install apt-get` | Debian/Ubuntu `aptitude` single-layer installer with full list/PPA/ephemeral snapshot & restore. |
| `install apk <packages>` | `--ephemeral pkg1,pkg2`, `--preserve-apk-cache` / `--no-preserve-apk-cache` | Alpine (`musl`) and Wolfi / Chainguard (`glibc`) installer (`apk add --no-cache`) with `/var/cache/apk` snapshot/restore. |
| `install dnf <packages>` | `--ephemeral pkg1,pkg2`, `--clean-cache` / `--no-clean-cache` | RHEL, Fedora, Alma, Rocky, CentOS, Oracle, Amazon, Azure Linux/Mariner, Photon. Auto-selects `dnf`, `dnf5`, `microdnf`, `tdnf`, or `yum`, disables weak deps, sets `--setopt=retries=<N>`, purges `--ephemeral` helpers, and runs `clean all`. |
| `install pacman <packages>` | `--ephemeral pkg1,pkg2`, `--clean-cache` / `--no-clean-cache`, `--preserve-sync-db` / `--no-preserve-sync-db` | Arch Linux, Manjaro, EndeavourOS, CachyOS. Snapshots/restores `/var/lib/pacman/sync`, runs `pacman -Sy --noconfirm --needed`, purges `--ephemeral` helpers, and cleans package cache. |
| `install zypper <packages>` | `--ephemeral pkg1,pkg2`, `--clean-cache` / `--no-clean-cache` | openSUSE Leap/Tumbleweed, SLES, SUSE BCI (`zypper --non-interactive install --no-recommends` + `clean --all`). |

### Environment Variables & Network Resilience

| Variable | Default | Effect |
| :--- | :--- | :--- |
| `GITHUB_TOKEN` / `GH_TOKEN` | unset (also reads `/run/secrets/{GITHUB_TOKEN,GH_TOKEN,github_token}`) | Authenticates GitHub API & GHCR token requests; automatically falls back unauthenticated on `HTTP 401`. |
| `NANOLAYER_HTTP_TIMEOUT` | `30` | Socket timeout (seconds) for GitHub API, asset downloads, and OCI registry requests. |
| `NANOLAYER_HTTP_RETRIES` | `3` | Retry count for HTTP `429`/`5xx` (and `403` with `Retry-After`) and transient socket errors. |
| `NANOLAYER_NETWORK_RETRIES` | `2` (APT/DNF: `3`) | Transient mirror/DNS retry count for package managers, APT `Acquire::Retries`, and DNF/microdnf `--setopt=retries=<N>`. |
| `NANOLAYER_VERBOSE` | `""` | Set to `"1"` to run `devcontainer-feature` `install.sh` with `bash -x`. |
| `NANOLAYER_PROPAGATE_CLI_LOCATION` | `"1"` | Exports `NANOLAYER_CLI_LOCATION` so nested Dev Container Features reuse the existing binary instead of re-downloading. |
| `NANOLAYER_FORCE_CLI_INSTALLATION` | `""` | Forwarded to child features to force fresh CLI binary downloads when non-empty. |
| `NANOLAYER_REPO` | `mamanakis/nanolayer` | Overrides the GitHub `owner/repo` queried by `nanolayer --release-version`. |

### `v0.8.0` CLI Scope & Common Flag Pitfalls

| Category | Guidance |
| :--- | :--- |
| **Language ecosystems (`npm`, `pipx`, `asdf`, `homebrew`)** | `nanolayer install npm` and `nanolayer install pipx` **do not exist** in `nanolayer`. Delegate to pinned Wave 0 Dev Container Features (`npm-package`, `pipx-package`, `asdf-package`, `homebrew-package`) via `nanolayer install devcontainer-feature`. |
| **Wave 0 feature options vs. CLI flags** | `additionalFlags` (`--option additionalFlags=...`) is an option on the downstream Wave 0 `src/gh-release` feature wrapper, **not** a flag on `nanolayer install gh-release` (pass concrete flags like `--asset-regex` or `--release-tag-regex` directly). Note that `--lib-location` and `--lib-name` **are** valid `nanolayer install gh-release` CLI flags. |
| **Preserved drop-in hygiene flags** | `--clean-ppas` / `--no-clean-ppas`, `--clean-cache` / `--no-clean-cache`, `--preserve-apt-list` / `--no-preserve-apt-list`, `--preserve-apk-cache` / `--no-preserve-apk-cache`, `--preserve-sync-db` / `--no-preserve-sync-db`, and `--filter-assets-by-bitness` / `--no-filter-assets-by-bitness` remain supported in `v0.8.0` for backwards compatibility. |

## `scripts/library_scripts.sh` Helper API

All feature scripts sourcing `. ./library_scripts.sh` receive POSIX `sh`-compatible helpers:

| Function | Signature | Purpose |
| :--- | :--- | :--- |
| `ensure_nanolayer` | `ensure_nanolayer <var_name> <version>` | Reuses matching `nanolayer` in `PATH`/`NANOLAYER_CLI_LOCATION` or downloads & extracts `v<version>` into a temp dir with automatic `EXIT` trap cleanup. |
| `clean_download` | `clean_download <url> <output_path>` | Downloads via `curl`/`wget` with exponential backoff (`CLEAN_DOWNLOAD_RETRIES`, `CLEAN_DOWNLOAD_RETRY_DELAY`), installing and purging temporary `wget` if absent. |
| `detect_arch` | `detect_arch [raw_arch]` | Normalizes architecture to `x86_64`, `aarch64`, `armv7l`, or `i386`. |
| `detect_libc` | `detect_libc` | Detects Linux C library (`musl` or `gnu`). |
| `detect_pkg_manager` | `detect_pkg_manager` | Detects `apt-get`, `apk`, `microdnf`, `dnf`, `yum`, `tdnf`, `zypper`, or `pacman`. |
| `require_root` | `require_root` | Exits non-zero with guidance if `id -u` is not `0`. |
| `resolve_remote_user_home` | `resolve_remote_user_home` | Resolves and exports `_REMOTE_USER` and `_REMOTE_USER_HOME`. |
| `updaterc` | `updaterc <snippet>` | Idempotently appends shell init lines to `/etc/profile` (Alpine), `/etc/bash.bashrc`, `/etc/bashrc`, and `/etc/zsh/zshrc`. |
| `validate_csv_tokens` | `validate_csv_tokens <label> <value> [allow_pipe]` | Validates comma-separated token lists (and optional `\|` fallback candidates when `allow_pipe=true`), rejecting empty or `-`-prefixed flag-injection tokens. |

## Workaround Retirement Ledger (`fixed_in_nanolayer`)

`scripts/audit_conventions.py` scans `src/*/install.sh` for the workaround IDs below. When a workaround's `Fixed In` (`fixed_in_nanolayer`) version is `<=` the repository's current `nanolayer` version (`v0.8.0`), `audit_conventions.py` flags it as **Ready to Retire** for `/feature refactor`.

Before retiring a custom `--asset-regex` or `additionalFlags` workaround, probe native resolution rootlessly without downloading archives via `nanolayer install gh-release <owner>/<repo> <binary_name> --dry-run --json`.

| Workaround ID | Detected Pattern in `install.sh` | Why Introduced | Upstream `nanolayer` Resolution | Fixed In | `/feature refactor` Cleanup Action |
| :--- | :--- | :--- | :--- | :---: | :--- |
| `NL-ARCH-X86` | `--no-filter-assets-by-architecture` / `--no-filter-assets-by-bitness` | Bare `*_x86` 64-bit Linux binaries rejected as `I386` (`opengrep`). | Conditional bare `x86` -> `x86_64` fallback in `AssetResolver` when no explicit 64-bit x86 sibling asset exists. | `v0.8.0` | Verify with `gh-release --dry-run --json`, then remove `additionalFlags` / custom regex override. |
| `NL-LIBC-MUSL` | `/sbin/apk` + `libmusl` / `64bit` custom `assetRegex` | `musl` vs `glibc` tie-breaking & `64bit` alias (`ory-*`). | Target `/etc/alpine-release` + `/lib/ld-musl-*.so*` loader detection (accurate inside frozen binaries across Alpine, Void musl, Chimera), GNU/glibc rejection on musl, and `64bit` -> `x86_64` mapping. | `v0.8.0` | Convert custom arch/libc shell block to standard `gh-release`. |
| `NL-COMPACT-ARCH` | `uname -m` mapping for `linuxamd64`, Rust triples, `_static` | Multi-variant release assets (`akamai-cli`, `opa`, `codename-goose`). | `COMPOUND_PLATFORM_ARCH_REGEX` `<os><arch>` normalization (`linuxamd64`, `linuxarm64`) and `static` build preference on stem-identical candidates. | `v0.8.0` | Strip `uname -m` block and redundant `assetRegex`. |
| `NL-NOUNSET` | Legacy `library_scripts.sh` unset vars under `set -eu` | Older `library_scripts.sh` copies referenced unset vars under `nounset`. | Full `${var:-}` POSIX hygiene in canonical `scripts/library_scripts.sh`. | `v0.7.0` | Sync `library_scripts.sh` via `sync_library_scripts.py`; `set -eu` is safe. |
| `NL-BUILD-DEPS` | Manual `apt-get` install/purge compiler wrappers, distro package-rename `if` blocks, or ad-hoc `apt-get-packages` alongside `npm-package`/`asdf-package` | Temporary `node-gyp`/source build helpers (`n8n`, `postgres-asdf`) and cross-distro package renames. | Native `install pkg` auto-dispatch, `pkgA\|pkgB` candidate probing, and `--ephemeral pkg1,pkg2` single-layer purge in `nanolayer` `v0.8.0` (paired with declarative `buildDeps` in Wave 0 `npm-package` / `asdf-package`). | `v0.8.0` | Replace manual install/purge & distro `if/elif` blocks with `install pkg ... --ephemeral ...` or Wave 0 `buildDeps`. |
