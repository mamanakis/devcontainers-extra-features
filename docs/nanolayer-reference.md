# `nanolayer` & `library_scripts.sh` Reference

This document is the canonical reference for `nanolayer` usage, `scripts/library_scripts.sh` helpers, and the **Workaround Retirement Ledger** used by `scripts/audit_conventions.py` and `/feature refactor`.

## Current Pinned Version

- **Repository `nanolayer` version:** `v0.7.0`
- **Upstream repository:** `mamanakis/nanolayer`
- **Canonical bootstrapper:** `scripts/library_scripts.sh` (synced via `python3 scripts/sync_library_scripts.py`)

## Supported `nanolayer` CLI Subcommands & Flags (`v0.7.0`)

| Subcommand | Common Flags | Notes |
| :--- | :--- | :--- |
| `install devcontainer-feature <oci-ref>` | `--option key=value` | Primary entry point for all Wave 1+ thin redirect features. Always pin exact Wave 0 versions (e.g., `gh-release:1.0.29`). |
| `install gh-release <owner/repo> <binaries>` | `--version`, `--asset-regex`, `--additional-flags`, `--lib-location` | Used inside Wave 0 `src/gh-release`. |
| `install apt-get <packages>` / `install apt <packages>` | `--ppas`, `--force-ppas-on-non-ubuntu` | Flags must appear **before** positional `PACKAGES`. |
| `install npm <package>` | `--version` | Used inside Wave 0 `src/npm-package`. |
| `install pipx <package>` | `--version`, `--injections` | Used inside Wave 0 `src/pipx-package`. |

### Removed / Deprecated Pre-`v0.7.0` Flags

Do **not** pass these legacy flags (removed in `v0.7.0`, causing Typer CLI usage errors):

- `--clean-ppas` / `--no-clean-ppas`
- `--preserve-apt-list` / `--no-preserve-apt-list`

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

## Workaround Retirement Ledger

`scripts/audit_conventions.py` scans `src/*/install.sh` for the workaround IDs below. When a workaround's `Fixed In` version is `<=` the repository's current `nanolayer` version (`v0.7.0`), `audit_conventions.py` flags it as **Ready to Retire** for `/feature refactor`.

| Workaround ID | Detected Pattern in `install.sh` | Why Introduced | Upstream `nanolayer` Resolution | Fixed In | `/feature refactor` Cleanup Action |
| :--- | :--- | :--- | :--- | :---: | :--- |
| `NL-ARCH-X86` | `--no-filter-assets-by-architecture` / `--no-filter-assets-by-bitness` | Bare `*_x86` 64-bit Linux binaries rejected as `I386` (`opengrep`). | Unambiguous `--asset-regex` bypass or bare-`x86` 64-bit fallback in `AssetResolver`. | `unreleased` | Remove `additionalFlags` override. |
| `NL-LIBC-MUSL` | `/sbin/apk` + `libmusl` / `64bit` custom `assetRegex` | `musl` vs `glibc` tie-breaking & `64bit` alias (`ory-*`). | Target libc auto-detection + `64bit` -> `x86_64` alias in `AssetResolver`. | `unreleased` | Convert custom arch/libc shell block to standard thin `gh-release`. |
| `NL-COMPACT-ARCH` | `uname -m` mapping for `linuxamd64`, Rust triples, `_static` | Multi-variant release assets (`akamai-cli`, `opa`, `codename-goose`). | Compact arch aliases & `_static` tie-breaker in `AssetResolver`. | `unreleased` | Strip `uname -m` block and redundant `assetRegex`. |
| `NL-NOUNSET` | Legacy `library_scripts.sh` unset vars under `set -eu` | Older `library_scripts.sh` copies referenced unset vars under `nounset`. | Full `${var:-}` POSIX hygiene in canonical `scripts/library_scripts.sh`. | `v0.7.0` | Sync `library_scripts.sh` via `sync_library_scripts.py`; `set -eu` is now safe. |
| `NL-BUILD-DEPS` | Manual `apt-get-packages` (`build-essential`, `python3`, `bison`) alongside `npm-package`/`asdf-package` | `node-gyp` & source `asdf` plugin builds (`n8n`, `postgres-asdf`). | Declarative `buildDeps` option in Wave 0 `npm-package:1.1.1` / `asdf-package:1.1.0`. | `v0.7.0` | Replace manual `apt-get-packages` block with declarative `buildDeps`. |
