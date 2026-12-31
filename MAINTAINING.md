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
- **Targeted or bulk version bumps (CLI & CI):** Bump specific feature lists, shell globs (e.g., `*-sdkman`), or regexes by `patch` (`fix`), `minor`, or `major` so they rebuild and publish on the next release cycle:
  ```bash
  python3 scripts/bump.py --glob "*-sdkman" --level minor --dry-run
  python3 scripts/bump.py --features "act,opa" --level patch
  python3 scripts/bump.py --regex "^(jbang|kscript)-sdkman$" --level major
  ```
  You can also trigger `.github/workflows/bump-features.yaml` (`Features - Bump Versions`) from GitHub Actions (`pull-request` for pre-merge CI testing, or `push-to-main` to queue large batches for the next `release.yaml` run without PR test fan-out).
- **Cascading an upstream release:** After publishing or bumping an upstream wave (e.g., `gh-release`), update downstream pins and bump downstream patch versions idempotently:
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

The weekly `.github/workflows/maintenance.yml` workflow also runs this scanner along with `nanolayer` / internal pin-drift checks (`scripts/dag.py check-drift --check-nanolayer`) and GHCR version-regression checks (`scripts/dag.py check-versions`), maintaining a single consolidated GitHub issue when action items are found.

## Maintaining Feature Status Badges

Per-feature **Version**, **CI Status**, and **Build Date** SVG badges in `README.md` are served from the orphan `status` branch (`badges/<feature>/{version,ci,build}.svg` and `status.json`) so automated test/release runs do not create commit noise on `main`.

- **Automatic CI updates on `main`:** `.github/workflows/release.yaml`, standalone `.github/workflows/test.yaml` runs, and the weekly `.github/workflows/maintenance.yml` job automatically invoke `.github/workflows/update-status.yml` to update badges, backfill GHCR metadata, and prune badge directories for archived features.
- **Re-sync `README.md` after adding or archiving features locally:**
  ```bash
  python3 scripts/feature_status.py readme
  python3 scripts/feature_status.py readme --check
  ```
- **Backfill or refresh the `status` branch on GitHub:** Trigger `.github/workflows/update-status.yml` (`Features - Update Status Badges`), which initializes the `status` branch if absent and backfills published versions and OCI layer timestamps from GHCR:
  ```bash
  gh workflow run update-status.yml -f backfill_ghcr=true -f infer_ci_from_published=true
  ```

---

## Feature Authoring: `nanolayer` vs. Upstream Installers

When authoring a new feature, **default to `nanolayer`** (`gh-release`, `apt-get-packages`, `npm-package`, `pipx-package`, etc.) unless the upstream distribution model makes an official install script or direct CDN download clearly superior.

### Decision Framework

| If the tool... | Recommended Approach | Why |
| :--- | :--- | :--- |
| Publishes standard single-binary archives on **GitHub Releases** (e.g., `tfswitch`, `act`) | **Use `nanolayer` (`gh-release`)** | Gives consistent `version` pinning, arch detection, automatic `GITHUB_TOKEN` rate-limit handling, and coverage by `scripts/audit_upstreams.py`. |
| Is available via a maintained **package manager** (`apt`, `npm`, `pipx`, `homebrew`, etc.) with no extra runtime penalty | **Use `nanolayer` package helper** | Keeps container layers minimal, reuses tested cleanup logic, and integrates cleanly into DAG wave pinning. |
| Requires a **coordinated multi-tool toolchain**, **signed distro repo + daemon setup**, or **multi-binary plugin bundle** (e.g., `d`, `haskell`, `netdata`, `tailscale`, `pulumi`, `zsh-plugins`) | **Hybrid (`nanolayer` for prerequisites + official upstream script)** | Official scripts handle ABI-matched toolchains, distro/init detection, GPG repo setup, or bundled plugins that `gh-release` or stale distro packages cannot match. |
| Publishes binaries exclusively on a **vendor CDN / JSON manifest** outside GitHub Releases (e.g., `zig`, `heroku-cli`, `jfrog-cli`, `vscode-cli`, `vscode-server`) | **Hybrid or Direct Download (`clean_download`)** | Avoids unmaintained third-party mirrors while still ensuring `curl`/`ca-certificates`/`jq` cleanly. |
| Ships a **native standalone installer** that eliminates a heavy runtime dependency (e.g., `claude-code` avoiding Node.js) or is a **non-installer hook / unsupported package manager** (`bash-command`, `bun-package`) | **No `nanolayer` (standalone script)** | Avoids unnecessary dependencies or wrapper overhead when `nanolayer` adds no value. |

### Trade-offs Comparison

| Dimension | `nanolayer` (`gh-release` / package helpers) | Hybrid / Official Upstream Script | Direct CDN Download (`clean_download`) |
| :--- | :--- | :--- | :--- |
| **Layer size & cleanup** | Smallest; temporary `nanolayer` binary auto-deletes on exit and caches are pruned. | Varies; upstream scripts may leave caches or require manual cleanup. | Small when using `clean_download` and removing temp archives immediately. |
| **Version pinning** | Standardized `version` option (`latest` or semver) across features. | Depends on upstream script flags/env vars; some scripts only install latest. | Explicit via URL/JSON manifest parsing, but requires custom shell logic. |
| **CI resilience & auditing** | Automatically tracked by `scripts/audit_upstreams.py`, `scripts/dag.py`, and CI `GITHUB_TOKEN` injection. | Not covered by `audit_upstreams.py`; vulnerable to upstream script URL or flag changes. | Not covered by `audit_upstreams.py`; must maintain custom arch/libc mapping. |
| **OS / runtime integration** | Best for standalone binaries and standard packages; limited for daemons or multi-tool toolchains. | Best for distro repo configuration, daemons, shell scaffolding, and bundled runtimes/plugins. | Good for glibc vs. musl/Alpine tarball selection when upstream provides an API/index. |

### Authoring Guardrails for Non-`nanolayer` & Hybrid Features

- **Use `set -e` (not `set -eu`)** whenever sourcing `library_scripts.sh` (see Appendix A).
- **Use `nanolayer` for prerequisites** (`curl`, `ca-certificates`, `jq`, `git`, `unzip`) in hybrid installers instead of raw `apt-get install` so apt lists are cleaned automatically.
- **Respect `$_REMOTE_USER`** when an upstream script writes user-scoped directories or rc files (e.g., `claude-code`, `zsh-plugins`).
- **Prefer `gh-release` over thin GitHub wrapper scripts:** If an upstream `install.sh` simply downloads a single binary from GitHub Releases (as `tfswitch` originally did), use `gh-release` directly instead of piping `curl | sh`.

### Reference Precedents in This Repository

#### 1. Features Not Using `nanolayer` At All

| Feature | Current Install Method & Why | Can Use `nanolayer`? | Official Script Benefits vs. Package Manager / `gh-release` |
| :--- | :--- | :--- | :--- |
| `bash-command` | Executes an arbitrary user-supplied shell string (`bash -c "${COMMAND}"`). Not a package or binary installer. | **No** | N/A — generic command-execution hook, not a software installer. |
| `bun-package` | Runs `bun add -g` with `BUN_INSTALL="/usr/local"`. Acts as the repository's reusable Bun package installer helper; `nanolayer` has no built-in `bun` installer. | **No** *(partial: could ensure `bun` via `devcontainer-feature`)* | N/A — lightweight wrapper around `bun pm` / `bun add -g` directly. |
| `claude-code` | Runs a vendored copy of Anthropic's official native installer (`bootstrap.sh`) as `$_REMOTE_USER`, downloading from `downloads.claude.ai/claude-code-releases` and copying to `/usr/local/bin/claude`. | **Partial** *(could use `npm-package` for `@anthropic-ai/claude-code`; no GitHub Release binary exists for `gh-release`)* | **Significant:** Installs a standalone native binary with **no Node.js runtime dependency**, uses Anthropic's official release channels (`stable`/`latest`/semver) and checksum verification, sets up proper user-owned `~/.claude/` & `~/.local/share/claude/` directories, and aligns with Anthropic's deprecation of the npm package. |
| `vscode-cli` | Downloads the VS Code CLI tarball directly from Microsoft's update CDN (`code.visualstudio.com/sha/download`) via `clean_download` in `library_scripts.sh`, detecting glibc vs. musl/Alpine and CPU arch. | **No** *(not published on GitHub Releases; only `curl`/`ca-certificates` could use `nanolayer` `apt`)* | N/A — Microsoft distributes official CLI tarballs exclusively through its own update API/CDN rather than GitHub Releases or standard distro `apt` repos. |
| `vscode-server` | Downloads the VS Code Server (`vscode-server-${ARCH}-web`) tarball directly from Microsoft's update CDN via `clean_download`, extracts to `/usr/local/lib`, and symlinks `/usr/local/bin/code-server`. | **No** *(not published on GitHub Releases)* | N/A — Microsoft distributes VS Code Server exclusively through its update CDN; keeping direct download guarantees exact official builds for glibc and Alpine/musl. |

#### 2. Hybrid Features (`nanolayer` for Prerequisites + Official Script / Custom CDN Download)

| Feature | Current Install Method & Why | Can Use `nanolayer`? | Official Script Benefits vs. Package Manager / `gh-release` |
| :--- | :--- | :--- | :--- |
| `d` | Downloads and runs the official D language installer (`https://dlang.org/install.sh`). | **No** *(multi-compiler toolchain not shipped as a single `gh-release` binary)* | **High:** Supports selecting `dmd`, `ldc`, or `gdc` compilers + `dub`, verifies GPG signatures, generates environment activation scripts, and stays far newer than Debian/Ubuntu `apt` packages. |
| `haskell` | Pipes the official `ghcup` installer (`https://get-ghcup.haskell.org \| sh`). | **No** *(coordinated multi-tool toolchain)* | **High:** Coordinates ABI-compatible versions of GHC, Cabal, HLS (Haskell Language Server), and Stack; distro `apt` packages lag significantly and `gh-release` cannot manage the inter-dependent toolchain. |
| `heroku-cli` | Queries Heroku's JSON asset manifest via `curl` + `jq` and extracts the standalone tarball to `/usr/local/lib`. | **No** *(published on Heroku's CDN, not GitHub Releases)* | **Moderate:** Bundles its own Node.js runtime, avoiding conflicts with container Node/npm versions that occur with `npm-package`. |
| `jfrog-cli` | Pipes the official JFrog CLI installer (`https://install-cli.jfrog.io \| sh`). | **No** *(hosted on `releases.jfrog.io`, not GitHub Releases)* | **Moderate:** Pulls directly from JFrog's official CDN with built-in OS/architecture detection and `jf` binary setup. |
| `netdata` | Downloads and runs the official Netdata kickstart script (`https://get.netdata.cloud/kickstart.sh`). | **No** *(complex agent, plugins, and repo setup)* | **High:** Auto-detects Linux distro/init system, configures official signed Netdata repositories or static builds, and sets up required plugins/permissions—far more reliable than stale distro `apt` packages. |
| `pulumi` | Pipes the official Pulumi installer (`https://get.pulumi.com \| $SHELL`). | **Yes** *(via `gh-release` on `pulumi/pulumi`, with extra extraction handling)* | **Moderate:** Official script installs the complete multi-binary bundle (`pulumi` plus all language runtime plugins such as `pulumi-language-python`, `pulumi-language-nodejs`, `pulumi-language-go`) and handles version/PATH resolution automatically. |
| `tailscale` | Pipes the official Tailscale installer (`https://tailscale.com/install.sh \| sh`). | **Partial** *(requires adding Tailscale's distro-specific GPG key and apt/apk/dnf repo first)* | **High:** Automatically detects distro/codename (including Debian/Ubuntu/Alpine/RHEL), installs the signed official Tailscale package repository, and installs both `tailscale` CLI and `tailscaled` daemon with OS integration. |
| `zig` | Fetches `ziglang.org/download/index.json` via `curl` + `jq` and extracts the `.tar.xz` archive to `/usr/local/lib/zig`. | **No** *(Zig does not publish release binaries on GitHub Releases)* | **Moderate:** Pulls directly from Zig's authoritative JSON release index with exact arch mapping and avoids outdated distro packages. |
| `zsh-plugins` | Runs the official Oh My Zsh installer (`install.sh`) via `wget` and clones requested plugins via `git`. | **No** *(shell framework + git plugins, not a binary release)* | **High:** Official Oh My Zsh script scaffolds `~/.oh-my-zsh`, `.zshrc`, themes, and plugin loading hooks—none of which are packaged as a `gh-release` binary. |

---

## Archived & Deleted Features

Features whose upstream repositories are archived—or whose original package-manager candidate/plugin (e.g., SDKMAN, asdf, apt) has been removed or broken upstream—receive one final build and release (using `apt` and/or direct-download fallback installers where still producible) before being archived. Features whose upstream repositories are completely deleted (HTTP 404) and unproducible are removed from the repository.

> **Archive Location:** All archived features below have been moved out of `src/` and `test/` into `archive/src/` and `archive/test/` after their final release.

### Deleted Features

| Feature | Upstream Repo | Reason |
| :--- | :--- | :--- |
| `codenotary-cas` | `codenotary/cas` | Upstream GitHub repository deleted or inaccessible (HTTP 404). |

### Archived Features

#### Upstream Repository Archived

| Feature | Upstream Repo | Status | Final Published Version | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `azure-apiops` | `Azure/apiops` | Archived | `1.0.5` | Upstream GitHub repository is archived. |
| `kubeclarity-cli` | `openclarity/kubeclarity` | Archived | `1.0.11` | Upstream GitHub repository is archived. |
| `neofetch` | `dylanaraps/neofetch` | Archived | `1.0.10` | Upstream GitHub repository is archived and removed from newer Debian/Ubuntu `apt` repos; final build falls back to `apt-get-packages` (`curl`, `ca-certificates`) + raw GitHub script download (`7.1.0`). |
| `promlens` | `prometheus/promlens` | Archived | `1.0.6` | Upstream GitHub repository is archived. |
| `terraformer` | `GoogleCloudPlatform/terraformer` | Archived | `1.0.9` | Upstream GitHub repository is archived. |

#### Upstream Package-Manager Candidate / Plugin Removed or Broken (Fallback Final Build)

| Feature | Upstream Repo | Status | Final Published Version | Final Build Method & Reason |
| :--- | :--- | :--- | :--- | :--- |
| `cuba-sdkman` | `cuba-platform/cuba-cli` | Archived | `2.0.19` | Removed from SDKMAN candidate index; final build provided via `apt-get-packages` (`curl`, `ca-certificates`, `unzip`) + GitHub Releases `.zip` fallback. |
| `infrastructor-sdkman` | `infrastructor/infrastructor` | Archived | `2.0.19` | Removed from SDKMAN candidate index; final build provided via `apt-get-packages` (`curl`, `ca-certificates`, `unzip`) + GitHub Releases `.zip` fallback. |
| `cue-asdf` | `cue-lang/cue` | Archived | `2.0.19` | Upstream `asdf-cue` plugin broken; final build provided via `gh-release` fallback. |
| `peco-asdf` | `peco/peco` | Archived | `2.0.19` | Upstream `asdf-peco` plugin broken; final build provided via `gh-release` fallback. |
| `graalvm-asdf` | `graalvm/graalvm-ce-builds` | Archived | `2.0.20` | Upstream `asdf` GraalVM install broken; final build provided via `apt-get-packages` (`curl`, `ca-certificates`) + GitHub Releases tarball fallback. |
| `mlton-asdf` | `MLton/mlton` | Archived | `2.0.18` | Upstream `asdf-mlton` plugin broken; final build provided via `apt-get-packages` (`curl`, `ca-certificates`) + GitHub Releases tarball fallback. |
| `elasticsearch-asdf` | `elastic/elasticsearch` | Archived | `2.0.20` | Upstream `asdf-elasticsearch` plugin broken; final build provided via `apt-get-packages` (`curl`, `ca-certificates`) + Elastic artifacts tarball fallback. |

---

## Appendix A: Systematic Issues & Resilience Log

Record recurring failure patterns encountered during batch rollouts here so we can harden both this repository's CI/scripts and upstream `nanolayer` / `gh-release`.

| Error Class | Symptom & Example | Repo-Side Solution | Upstream / `nanolayer` Resilience Idea |
| :--- | :--- | :--- | :--- |
| **Directory name vs. metadata `id` mismatch** | `devcontainer features publish` fails with `Blob .../devcontainer-feature-<id>.tgz does not exist` when `src/<dir>` differs from `"id"` (e.g., `src/codename-goose-cli` vs. `"id": "codename-goose"`). | Stage features under `${STAGE_DIR}/${feat_id}` in `.github/workflows/release.yaml`; keep `scripts/dag.py validate` warning on mismatches. | Ensure new features match directory name to `"id"`, and always key OCI/staging paths off metadata `"id"`. |
| **Ambiguous or non-standard GitHub Release asset names** | `gh-release` fails to match a single asset when upstreams use compact arch names (`linuxamd64` in `akamai-cli`), Rust target triples, `.tar.bz2` archives (`codename-goose-cli`), or multiple variants per arch (`opa_linux_amd64` vs. `opa_linux_amd64_static` in `opa`). | Pass an explicit `--option assetRegex=...` (with `uname -m` arch mapping in `install.sh`, preferring `_static` binaries when available, or a configurable `assetRegex` option). | Expand `nanolayer` / `gh-release` asset heuristics for compact arch suffixes (`linuxamd64`/`linuxarm64`), Rust target triples, `_static` vs. dynamic variant tie-breaking, and deterministic archive-format selection. |
| **GitHub API rate limiting (HTTP 403 / 429)** | Unauthenticated GitHub API requests inside feature test containers fail during parallel CI sweeps. | Transiently inject `GITHUB_TOKEN` / `GH_TOKEN` into `containerEnv` during `test.yaml` runs and restore files afterward. | Add automatic backoff/retry on 429/secondary rate limits in `nanolayer` and emit an explicit warning when running unauthenticated against GitHub APIs. |
| **GHCR eventual consistency & redundant publishes** | Wave `N+1` features fail to pull a just-published Wave `N` dependency, or CI re-tests unchanged versions. | Poll GHCR with exponential backoff (`scripts/dag.py wait-oci`) between waves and skip features with local version `<=` highest published (`filter-unpublished`). | Keep `wait-oci` verification mandatory between DAG waves and consider caching tag lookups across batch jobs. |
| **Runner disk exhaustion on heavy toolchains** | Large builds (e.g., `homebrew-package`, `haskell`) run out of space on GitHub-hosted runners. | Conditionally run `jlumbroso/free-disk-space` in `test.yaml` for known heavy features. | Minimize intermediate layer/cache footprint in `nanolayer` install routines and clean temporary download directories immediately after extraction. |
| **Archived, deleted, or release-less upstreams** | `gh-release` features break silently when upstream repos are archived, return 404, or stop publishing GitHub Releases. | Run `scripts/audit_upstreams.py` weekly via `.github/workflows/maintenance.yml` to surface broken upstreams in a consolidated digest. | Surface clearer upstream 404/no-release diagnostics in `gh-release` so CI failure grouping classifies them automatically. |
| **`set -u` (`nounset`) incompatibility with `library_scripts.sh`** | Feature installs using `set -eu` fail inside `ensure_nanolayer` on unset variables such as `$__nanolayer_location` or `$downloader` (e.g., `opengrep`). | Use `set -e` in feature `install.sh` scripts, matching the repository convention. | Harden `library_scripts.sh` with POSIX default expansions (`${var:-}`) so scripts work safely under both `set -e` and `set -eu`. |
| **Bare `x86` 64-bit asset misclassified as `I386`** | Upstreams that name 64-bit Linux binaries `*_x86` (e.g., `opengrep_linux_x86` / `opengrep_manylinux_x86` in `opengrep`) are rejected as `I386` by `nanolayer`'s `AssetResolver` even when `--asset-regex` uniquely selects them. | Pass `--option additionalFlags='--no-filter-assets-by-architecture --no-filter-assets-by-bitness'` alongside an architecture-anchored `--option assetRegex`. | In `nanolayer`, allow a single unambiguous `--asset-regex` match to bypass arch/bitness rejection (or treat bare `x86` as `x86_64` when no `x86_64`/`amd64` asset exists in the release). |
| **Multi-variant Linux libc & build-flavor assets (`musl` vs. `glibc`, `64bit`)** | Upstreams publish multiple Linux tarballs per architecture split by libc and build flavor, plus `64bit` naming (e.g., `ory-cli`, `ory-hydra`, `ory-kratos`, `ory-oathkeeper` shipping `-linux_sqlite_64bit.tar.gz` and `-linux_sqlite_libmusl_64bit.tar.gz`), causing ambiguous matches or musl/glibc runtime mismatches. | Detect Alpine via `[ -x "/sbin/apk" ]` in `install.sh` to pick `sqlite_libmusl` vs. `sqlite`, map `x86_64` -> `64bit` / `aarch64` -> `arm64`, and pass an anchored `--option assetRegex`. | Teach `nanolayer`'s `AssetResolver` to detect target libc (`musl` vs. `glibc`) for `libmusl`/`musl` tie-breaking, treat `64bit` as an `x86_64` alias, and apply deterministic build-flavor tie-breaking. |
| **Lexicographical semver comparison failing at patch `.10+`** | String-based version checks treat `"1.0.10"` as lower than `"1.0.9"` once features reach double-digit patch versions (e.g., `ory-*` bumping to `1.0.10`), causing false version-bump failures or skipped publishes. | Parse semver into integer tuples (`parse_version` in `.github/scripts/version-checker.py`, `parse_semver` in `scripts/dag.py`) and enforce regression coverage (`1.0.10 > 1.0.9`) in `scripts/test_ci_tools.py`. | Standardize on numeric semver tuple comparison across all release-tag sorting, OCI tag lookups, and version-guard scripts. |
| **Removed `nanolayer` `apt` / `apt-get` CLI flags in `v0.7.0`** | `nanolayer install apt` and `nanolayer install apt-get` fail with a Typer CLI usage error when passed legacy `--clean-ppas`/`--no-clean-ppas` or `--preserve-apt-list`/`--no-preserve-apt-list` flags (e.g., `apt-packages`, `apt-get-packages`). | Pass only supported flags (`--ppas`, `--force-ppas-on-non-ubuntu` when `"true"`) before the positional `PACKAGES` argument in `install.sh`. | Keep backward-compatible no-op flags or clear deprecation warnings in `nanolayer` CLI when installer options are internalized. |
| **Per-feature test timeout on heavy multi-scenario toolchains** | Multi-scenario toolchain features (e.g., `haskell` installing GHC + Cabal + HLS + Stack twice) exceed the 15-minute `timeout` wrapper even when installation succeeds. | Raise per-feature `timeout` in `.github/workflows/test.yaml` to `30m` and disable redundant optional components (`installHLS`/`installStack`) in secondary scenarios like `test_libraries`. | Keep secondary test scenarios scoped to the option under test while reserving full default installs for the primary scenario. |
| **Stale/abandoned Launchpad PPAs on current Ubuntu LTS** | `nanolayer` `add_ppas` fails on `apt-get update -y` with exit code `100` when a PPA lacks a `Release` file for `base:ubuntu` (e.g., `ppa:neovim-ppa/stable` on Ubuntu 24.04+). | Use an actively maintained PPA (`ppa:git-core/ppa`) in `apt-packages` / `apt-get-packages` test scenarios and drop the stale PPA from `neovim-apt-get`. | Surface `apt-get update` stderr lines directly in `nanolayer` `InvokerException` so missing PPA `Release` files are immediately visible in CI annotations. |
| **Homebrew `brew extract` targeting `homebrew/cask`** | Versioned formula extraction in `homebrew-package` fails across `*-homebrew` features (e.g., `btop-homebrew`, `curl-homebrew`, `ffmpeg-homebrew`, `mosh-homebrew`, `podman-homebrew`) with `Error: Cannot extract formula to homebrew/cask!`. | Repair `homebrew-package` versioned formula extraction to target a dedicated local tap and bypass `brew extract` when installing `latest`. | Validate the target tap before calling `brew extract` and skip extraction altogether for unversioned `latest` installs. |
| **SDKMAN missing JDK version or distro defaults** | SDKMAN-based features fail with `Version 8/11/17 not found` when their default `jdkVersion` / `jdkDistro` identifier is no longer published by SDKMAN (e.g., `ballerina-sdkman`, `concurnas-sdkman`, `flink-sdkman`, `karaf-sdkman`). | Set `jdkDistro` default to `tem` (Eclipse Temurin), update default JDK versions to active LTS releases, and unpin `ghcr.io/devcontainers/features/java` to major version `:1`. | Surface available `<version>-<distro>` candidates on `Version X not found` and support fallback LTS resolution in SDKMAN wrappers. |
| **Removed SDKMAN candidates & broken `asdf` plugins** | Features fail with `Stop! <name> is not a valid candidate.` (`cuba-sdkman`, `infrastructor-sdkman`) or broken plugin version/download scraping (`cue-asdf`, `mlton-asdf`, `peco-asdf`, `elasticsearch-asdf`). | Provide a final release via direct `gh-release` or `apt-get-packages` + tarball/zip fallback, then move the feature to `archive/src/` and `archive/test/`. | Extend `scripts/audit_upstreams.py` to check SDKMAN candidate availability and `asdf` plugin repo health alongside `gh-release` upstreams. |
| **Missing native build toolchains for `npm` (`node-gyp`) & `asdf` source builds** | Source-compiled installs fail with `npm error gyp ERR! not ok` (`bigcommerce-stencil-cli`, `n8n`, `tfcdk-cli`) or missing parser/compiler tools such as `configure: error: bison not found` (`postgres-asdf`). | Pre-install required native build dependencies via `apt-get-packages` (e.g., `build-essential`, `python3`, `bison`) in the feature's `install.sh`. | Expose an optional `buildDeps` parameter in `npm-package` and `asdf-package` installers to install and optionally prune build-time compilers/headers. |
| **Debian `trixie` (`base:debian` rollover) breaking distro checks & removed `apt` packages** | Rolling `base:debian` to `trixie` breaks upstream installers with strict codename allowlists (`localstack`: `Unsupported distribution version 'trixie'`) and features referencing removed `apt` packages (`mlocate-apt-get`, `neofetch`). | Pin test/feature images where upstream scripts lag behind `trixie`, migrate removed `apt` packages to supported replacements or direct-download fallbacks, and archive unmaintained tools. | Preserve `apt-get` stderr in `nanolayer` `InvokerException` output and warn when a base image codename is absent from an upstream installer's allowlist. |
| **`@devcontainers/cli` dependency resolution type error (`t.replace is not a function`)** | Container launch fails during `Resolving Feature dependencies` with `t.replace is not a function` (e.g., `porter`) when `dependsOn` or scenario option values have unexpected non-string types. | Audit `devcontainer-feature.json` (`dependsOn`) and `test/*/scenarios.json` option types to ensure string/schema compatibility with `@devcontainers/cli`. | Add `dependsOn` and option-value type validation to `scripts/dag.py validate` so malformed metadata fails fast before container builds. |
| **Unvalidated `workflow_dispatch` feature-name typos** | Manual release runs with misspelled feature inputs (`cue-sdkman`, `meson-asdk`, `rabitmq-asdf`, `suerbase-cli`) spawn matrix jobs that fail in ShellCheck with `src/<typo>/*.sh: openBinaryFile: does not exist`. | Validate `inputs.features` against existing `src/<feature>` directories in the workflow `plan` job and fail fast before launching test jobs. | Add a `--validate-features` check in `scripts/dag.py` that rejects unknown feature names and prints close-match suggestions. |
