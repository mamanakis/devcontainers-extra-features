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
