---
name: nanolayer
description: Authoring decision framework, gh-release troubleshooting rules, security/hygiene guardrails, and NL-* workaround retirement workflow for nanolayer v0.8.0.
---

# `/nanolayer` — Authoring, Troubleshooting & Guardrails Skill

Use this skill whenever authoring, debugging, or refactoring `install.sh` scripts or `Dockerfile` layers that invoke `nanolayer` (`v0.8.0`). Pair with the CLI flag & API reference in `docs/nanolayer-reference.md`.

## Decision & Authoring Framework

| Goal in `install.sh` / `Dockerfile` | Recommended Command | Key Constraint |
| :--- | :--- | :--- |
| Compose a Wave 1+ feature from Wave 0 building blocks (`gh-release`, `npm-package`, `pipx-package`, `asdf-package`, `homebrew-package`) | `"$nanolayer_location" install devcontainer-feature <oci-ref> --option key="value"` | Always pin exact Wave 0 feature versions; never float `:latest` or major tags. Ensure `bash` is installed on minimal Alpine images first. |
| Install OS packages across distros (including renamed candidates or temporary build tools) | `"$nanolayer_location" install pkg 'ca-certificates,gpg\|gnupg2' --ephemeral gcc,make` | Package lists **must** be comma-separated (`pkg1,pkg2`), never space-separated. Prefer `install pkg` + `\|` fallbacks over manual distro `if/elif` branching. |
| Install Debian/Ubuntu packages requiring an Ubuntu PPA | `"$nanolayer_location" install apt-get pkg1,pkg2 --ppas ppa:owner/name` | Comma-separate multiple packages and PPAs; added PPAs and temporary PPA helpers are purged automatically. |
| Install or dry-run prebuilt GitHub Release binaries | `"$nanolayer_location" install gh-release owner/repo bin1,bin2 --version "$VERSION"` | Comma-separated `bin1,bin2` must reside inside the **same** archive; invoke `gh-release` once per binary if upstream ships separate per-binary archives. |

### Common CLI Pitfalls to Avoid

- **No built-in `npm` / `pipx` subcommands:** `nanolayer install npm` and `nanolayer install pipx` do **not** exist. Delegate to pinned Wave 0 features (`npm-package`, `pipx-package`, `asdf-package`, `homebrew-package`) via `nanolayer install devcontainer-feature`.
- **Wave 0 options vs. CLI flags:** `additionalFlags` (`--option additionalFlags=...`) is an option on `src/gh-release`, not a flag on `nanolayer install gh-release` (pass concrete flags like `--asset-regex` or `--release-tag-regex` directly).

## `gh-release` Troubleshooting Rules

| Scenario | Resolution Rule |
| :--- | :--- |
| **Probing asset resolution safely** | Run `nanolayer install gh-release <owner>/<repo> <binary_name> --dry-run --json` rootlessly before writing or retiring `--asset-regex` / `additionalFlags` overrides. |
| **Monorepo / multi-product tags** | Pass `--release-tag-regex` (e.g., `--release-tag-regex '^cli-'`) so `latest` scopes to that product's tags before prerelease filtering. |
| **Variant ties (`baseline`, `profile`, `fips`)** | `nanolayer` automatically prefers `static` builds and breaks archive-format-only ties (`.tar.gz`/`.tgz` > `.zip` > `.tar.xz`/`.txz` > `.tar.bz2`/`.tbz2` > `.tar.zst`/`.tzst`), but refuses to guess between distinct build variants (`bun-linux-x64.zip` vs `bun-linux-x64-baseline.zip`). Disambiguate with `--asset-regex`. |
| **Minimal Alpine (`musl`) containers** | Install `ca-certificates` (`nanolayer install apk ca-certificates`) before HTTPS downloads, and install `bash` (`nanolayer install apk bash`) before invoking `nanolayer install devcontainer-feature`. |

## Mandatory Security & Hygiene Guardrails

| Guardrail | Requirement |
| :--- | :--- |
| **1. Bootstrap via `ensure_nanolayer` (or verified `.tgz`)** | Source `. ./library_scripts.sh` and call `ensure_nanolayer nanolayer_location "v0.8.0"` (or verify against `SHA256SUMS` in standalone Dockerfiles and remove `/tmp/nanolayer` in the same `RUN` layer). Never run `pip install nanolayer`. |
| **2. Flag-injection & empty-token protection** | `nanolayer` rejects empty package/PPA tokens and any package, `\|` candidate, or PPA token starting with `-`. Validate user-supplied feature options before passing them as package specs. |
| **3. Secret hygiene** | Never inline `GITHUB_TOKEN` or `GH_TOKEN` into echoed or logged shell command strings; keep them exported in the environment (or mounted under `/run/secrets/`) so `nanolayer` reads them directly. |
| **4. Single-layer execution & LF endings** | Keep temporary dependency installation, binary extraction, and cleanup inside the same `RUN` / `install.sh` invocation, maintain `set -eu` safety, and save all `.sh` files with LF (`\n`) line endings. |

## Retiring `NL-*` Workarounds (`v0.8.0`)

1. Run `python3 scripts/audit_conventions.py` to list features with `ready_to_retire` `NL-*` workarounds (`NL-ARCH-X86`, `NL-LIBC-MUSL`, `NL-COMPACT-ARCH`, `NL-BUILD-DEPS`).
2. For `gh-release` asset workarounds, verify native resolution rootlessly with `nanolayer install gh-release <owner>/<repo> <binary_name> --dry-run --json` before removing custom `assetRegex` or `additionalFlags`.
3. For `NL-BUILD-DEPS`, replace manual install/purge or distro `if/elif` blocks with `nanolayer install pkg ... --ephemeral ...` or Wave 0 `buildDeps`.
4. Bump the feature's semver in `src/<feature>/devcontainer-feature.json` and run the standard pre-completion verification checks from `AGENTS.md`.
