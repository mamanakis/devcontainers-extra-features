# Modernization, Low-Maintenance & Agentic Automation Plan                                                                                
                                                                                                                                          
## 1. Executive Summary & Architectural Goals                                                                                             
                                                                                                                                          
This roadmap moves `devcontainers-extra-features` to a **low-maintenance, high-automation operating model** built around six core         
principles:                                                                                                                               
                                                                                                                                          
1. **Cohesive Workflows, Scripts & Docs:** Every GitHub Actions workflow, `scripts/*.py` CLI tool, and section of `MAINTAINING.md` tells  
one unified story backed by Mermaid diagrams and automated CI drift checks.                                                               
2. **Strict Non-EOL Policy (`SUPPORT.md`):** EOL Linux distributions, EOL language runtimes, and archived/abandoned upstream packages are 
never maintained. All CI tests run exclusively against active, non-EOL distros and packages.                                              
3. **Centralized Wave 0 Smarts + Thin Redirect Features:** Complex installer logic lives once in Wave 0 base features (`gh-release`,      
`apt-get-packages`, `homebrew-package`, `npm-package`, `pipx-package`, `asdf-package`, `sdkman-package`, `bun-package`) and               
`scripts/library_scripts.sh`. Wrapper features (`*-homebrew`, `*-apt-get`, `*-npm`, etc.) become thin declarative redirects maintained via
shared templates.                                                                                                                         
4. **Zero-Tag Self-Updating Visuals:** Both README status badges and the repository DAG Mermaid diagram update automatically by scanning  
`src/` (`feature_status.py` and `dag.py mermaid`) with zero extra tags in feature files.                                                  
5. **Smart Minimum-Runtime Test Suites:** Feature flags and options are verified through orthogonal flag packing into minimal container   
builds rather than 1-option-per-container Cartesian matrices.                                                                             
6. **Agent-Ready Repository & `/feature` Skill Suite:** `AGENTS.md`, `.agents/skills/*/SKILL.md`, and `docs/nanolayer-reference.md` allow 
an agent to create, analyze, update, refactor, or archive one feature at a time—including retiring obsolete regex/flag workarounds after  
upstream `nanolayer` upgrades.                                                                                                            
                                                                                                                                          
---                                                                                                                                       
                                                                                                                                          
## 2. Target CI/CD & Script Cohesion Architecture                                                                                         
                                                                                                                                          
### 2.1 End-to-End Workflow Topology                                                                                                      
                                                                                                                                          
```mermaid                                                                                                                                
flowchart TD                                                                                                                              
    subgraph PR["PR & Branch Validation (test.yml)"]                                                                                      
        PF["Preflight Gate<br/>dag.py validate<br/>dag.py check-pr-versions<br/>sync_library_scripts.py --check<br/>thin_features.py      
--check<br/>feature_status.py readme --check<br/>dag.py mermaid --check"]                                                                 
        RES["Resolve Changed Features + Wave-0 Canaries<br/>(replaces skipped test-global)"]                                              
        FILT["Filter Unpublished Versions<br/>dag.py filter-unpublished"]                                                                 
        MAT["Binned Test & ShellCheck Matrix<br/>(Non-EOL Distros Only)"]                                                                 
        PF --> RES --> FILT --> MAT                                                                                                       
    end                                                                                                                                   
                                                                                                                                          
    subgraph REL["DAG Wave Release (release.yml)"]                                                                                        
        PLAN["Validate Feature Inputs & Compute Waves<br/>dag.py validate-features + waves"]                                              
        W0["Publish Wave 0 Base Installers"]                                                                                              
        WOCI["Verify GHCR Manifest Visibility<br/>dag.py wait-oci"]                                                                       
        W1["Publish Wave 1..N Features<br/>(publish_passing=true)"]                                                                       
        PLAN --> W0 --> WOCI --> W1                                                                                                       
    end                                                                                                                                   
                                                                                                                                          
    subgraph OPS["Scheduled & Dispatch Operations"]                                                                                       
        BUMP["bump-features.yml<br/>bump.py + dag.py cascade"]                                                                            
        GEN["generate-gh-feature.yml<br/>Scaffold Thin gh-release Feature"]                                                               
        PRE["build-push-prebuilt-devcontainer.yml<br/>Contributor Devcontainer Image"]                                                    
        MAINT["maintenance.yml (Weekly Cron)<br/>audit_upstreams.py + audit_eol.py<br/>dag.py check-drift &                               
check-versions<br/>audit_conventions.py"]                                                                                                 
        STAT["update-status.yml<br/>feature_status.py -> orphan status branch"]                                                           
    end                                                                                                                                   
                                                                                                                                          
    MAT -->|main branch| STAT                                                                                                             
    W1 --> STAT                                                                                                                           
    MAINT --> STAT                                                                                                                        
    MAINT -->|Action items > 0| ISS["Single Consolidated Maintenance Issue"]                                                              
```                                                                                                                                       
                                                                                                                                          
### 2.2 How Scripts Work Together & When to Use Them                                                                                      
                                                                                                                                          
| Script | Responsibility | Automated CI Caller | Manual / Agent Trigger |                                                                
|---|---|---|---|                                                                                                                         
| `scripts/dag.py` | Topological waves, metadata/pin validation, PR version-bump enforcement, GHCR tag/regression queries, `wait-oci`, and
zero-tag Mermaid DAG rendering (`mermaid`). | `test.yml`, `release.yml`, `bump-features.yml`, `maintenance.yml` | Validating edits,       
cascading Wave 0 pins, syncing DAG diagram (`dag.py mermaid --sync`). |                                                                   
| `scripts/bump.py` | Semver `patch`/`minor`/`major` bumps by feature list, glob, or regex with downstream pin cascading (`--cascade`). | 
`bump-features.yml` | Targeted or bulk feature version bumps (`/feature update`, `/repo-ops`). |                                          
| `scripts/sync_library_scripts.py` | Syncs or verifies LF-normalized `scripts/library_scripts.sh` across `src/*` and `templates/*`. |    
`test.yml`, `maintenance.yml` (`--check`) | After editing `scripts/library_scripts.sh` or scaffolding features. |                         
| `scripts/feature_status.py` | Generates SVG badges + `status.json` (with GHCR backfill) and syncs alphabetical README badge tables. |   
`update-status.yml`, `test.yml` (`readme --check`) | After adding or archiving features (`feature_status.py readme`). |                   
| `scripts/ci_test_helpers.py` *(new)* | Houses extracted `test.yml` logic: matrix binning, transient `GITHUB_TOKEN` injection, BuildKit  
log slicing, and error grouping. | `test.yml` | Unit-tested via `scripts/test_ci_tools.py`. |                                             
| `scripts/audit_upstreams.py` | Checks upstream health across GitHub Releases, SDKMAN candidates, Homebrew formulae, npm/PyPI packages,  
and `asdf` plugins. | `maintenance.yml` | `/feature analyze <name>` and weekly upstream triage. |                                         
| `scripts/audit_eol.py` *(new)* | Audits Linux distro base images (`debian`, `ubuntu`, `alpine`) and default runtime versions against    
`endoflife.date`. | `maintenance.yml`, `test.yml` preflight | Verifying non-EOL compliance (`/distro-deps-quality`). |                    
| `scripts/thin_features.py` *(new)* | Generates and drift-checks thin redirect features (`*-homebrew`, `*-apt-get`, `*-npm`, `*-pipx`,   
`*-asdf`, `*-sdkman`, standard `gh-release`). | `test.yml` (`--check`) | Zero-touch creation or template sync for thin wrapper features. |
| `scripts/audit_conventions.py` *(new)* | Evaluates single or all features against design rules and `docs/nanolayer-reference.md`        
retirable workarounds. | `maintenance.yml` | `/feature analyze <name>` and `/feature refactor <name>`. |                                  
| `scripts/generate_scenarios.py` *(new)* | Produces minimum-runtime `scenarios.json` and test scripts via orthogonal flag packing on     
non-EOL images. | Audited via `audit_conventions.py` | `/feature create <name>` and `/feature refactor <name>`. |                         
| `scripts/archive_feature.py` *(new)* | Relocates retired features to `archive/{src,test}` and updates `MAINTAINING.md`, `README.md`, and
the DAG Mermaid graph. | Maintainer / agent workflow | `/feature archive <name>`. |                                                       
                                                                                                                                          
---                                                                                                                                       
                                                                                                                                          
## Phase 1: Workflow Bug Fixes, Cohesion & Naming Standardization                                                                         
                                                                                                                                          
### Milestone 1.1 — Fix Active CI Bugs & Replace `test-global`                                                                            
- [x] **Fix commit-flag regex bug in `.github/workflows/test.yaml`:** Change `grep -qi "[test-all]"` and `grep -qi "[test-changed]"` to   
fixed-string `grep -Fqi "[test-all]"` and `grep -Fqi "[test-changed]"` so bracket character classes stop matching ordinary commit messages
and triggering full-repo GHCR scans.                                                                                                      
- [x] **Remove dead `test-global` job:** Delete `check-global`, the perpetually skipped `test-global` job, and `GLOBAL_RESULT` summary    
branches from `test.yaml` (no `test/_global/scenarios.json` exists in this repo).                                                         
- [x] **Add Wave-0 & Shared-Library Canary Smoke Expansion:** Update `test.yaml` so changes to a Wave 0 base installer (`gh-release`,     
`apt-get-packages`, `homebrew-package`, `npm-package`, `pipx-package`, `asdf-package`, `sdkman-package`, `bun-package`) or                
`scripts/library_scripts.sh` automatically schedule 1–2 fast Wave 1 dependent features as integration canaries.                           
- [x] **Wire PR Version-Bump Check into CI:** Merge `.github/scripts/version-checker.py` into `scripts/dag.py check-pr-versions --base    
"${GITHUB_BASE_REF:-main}"`, run it in `test.yaml` `find-features` on `pull_request` (preventing unbumped `src/<feat>/` edits from        
silently skipping via `filter-unpublished`), migrate its unit tests in `scripts/test_ci_tools.py`, and remove                             
`.github/scripts/version-checker.py`.                                                                                                     
- [x] **Fix `maintenance.yml` & `bump-features.yaml` reporting gaps:**                                                                    
  - Add `steps.drift.outputs.pin_drift != '0'` to the issue-creation `if:` condition in `maintenance.yml`.                                
  - Include `cascaded_count` in commit and PR titles in `bump-features.yaml` (`chore(bump): bump X feature(s) (+Y cascaded) ...`).        
- [x] **Harden `.github/actions/list-changed-features-action`:** Ensure `all_features` filters to directories containing                  
`devcontainer-feature.json` (excluding `_global`), remove GNU-specific `find -printf` assumptions, and ensure trailing newline hygiene.   
                                                                                                                                          
### Milestone 1.2 — Standardize YAML Filenames, Display Names & CI Security                                                               
- [x] **Standardize all workflow & action extensions to `.yml`:**                                                                         
  - `.github/workflows/test.yaml` -> `.github/workflows/test.yml`                                                                         
  - `.github/workflows/release.yaml` -> `.github/workflows/release.yml`                                                                   
  - `.github/workflows/bump-features.yaml` -> `.github/workflows/bump-features.yml`                                                       
  - `.github/workflows/build-push-prebuilt-devcontainer.yaml` -> `.github/workflows/build-push-prebuilt-devcontainer.yml`                 
  - `.github/actions/list-changed-features-action/action.yaml` -> `.github/actions/list-changed-features-action/action.yml`               
  - `.github/ISSUE_TEMPLATE/suggest-feature.yaml` -> `.github/ISSUE_TEMPLATE/suggest-feature.yml`                                         
  - Update all `uses:` paths, `MAINTAINING.md` commands, and `scripts/test_ci_tools.py` path references atomically.                       
- [x] **Standardize workflow `name:` headers:**                                                                                           
  - `CI - Test Features` (`test.yml`)                                                                                                     
  - `CI - Release Waves` (`release.yml`)                                                                                                  
  - `Ops - Bump Versions` (`bump-features.yml`)                                                                                           
  - `Ops - Weekly Maintenance` (`maintenance.yml`)                                                                                        
  - `Ops - Update Status Badges` (`update-status.yml`)                                                                                    
  - `Ops - Generate GH Feature` (`generate-gh-feature.yml`)                                                                               
  - `Ops - Build Prebuilt Devcontainer` (`build-push-prebuilt-devcontainer.yml`)                                                          
- [x] **Lock down permissions, concurrency & action pins:**                                                                               
  - Add top-level `permissions: contents: read` and `concurrency: { group: feature-wave-release, cancel-in-progress: false }` to          
`release.yml`; remove unused `pull-requests: write` from `deploy` and downgrade `run-tests` caller permissions to `contents: read` +      
`packages: read`.                                                                                                                         
  - Add `concurrency: { group: prebuilt-devcontainer-${{ github.ref }}, cancel-in-progress: true }` to                                    
`build-push-prebuilt-devcontainer.yml`.                                                                                                   
  - Extract inline Python heredocs from `test.yml` into `scripts/ci_test_helpers.py` with unit tests in `scripts/test_ci_tools.py`.       
  - Create `.github/actions/setup-devcontainer-cli/action.yml` to install a pinned `@devcontainers/cli` version with npm caching, pin     
third-party GitHub Actions to commit SHAs, and add `.github/dependabot.yml` for `github-actions`.                                         
                                                                                                                                          
### Milestone 1.3 — Feature Naming Policy & OCI ID Stability                                                                              
- [x] **Do not break published OCI feature IDs:** Keep existing published feature names stable so downstream `devcontainer.json`          
references, GHCR semver history, and `status` branch URLs never break.                                                                    
- [x] **Fix directory vs. metadata `id` mismatches safely:** Align `src/codename-goose-cli` (`"id": "codename-goose"`) using              
`"deprecatedIds": ["codename-goose-cli"]` (or canonical directory alignment) and add `--strict-ids` validation in `scripts/dag.py         
validate`.                                                                                                                                
- [x] **Enforce naming scheme on all new features:**                                                                                      
  - Bare `<tool>` name for the primary canonical installer (`gh-release` or official upstream binary).                                    
  - Explicit `-<manager>` suffix (`-apt-get`, `-homebrew`, `-npm`, `-pipx`, `-asdf`, `-sdkman`) for alternative package-manager variants. 
                                                                                                                                          
---                                                                                                                                       
                                                                                                                                          
## Phase 2: Automation Scripts, Non-EOL Scanner & Zero-Tag DAG Mermaid                                                                    
                                                                                                                                          
### Milestone 2.1 — Input Validation & Schema Guards in `scripts/dag.py`                                                                  
- [x] Add `python3 scripts/dag.py validate-features --features <csv>` with `difflib.get_close_matches` suggestions so misspelled          
`workflow_dispatch` inputs in `test.yml` and `release.yml` fail immediately in preflight.                                                 
- [x] Extend `scripts/dag.py validate` to type-check `dependsOn`, `installsAfter`, `options` defaults, and `test/*/scenarios.json` option 
values so malformed JSON never triggers `@devcontainers/cli` runtime crashes (`t.replace is not a function`).                             
                                                                                                                                          
### Milestone 2.2 — Auto-Generated Zero-Tag DAG Mermaid Diagram (`scripts/dag.py mermaid`)                                                
- [x] Implement `python3 scripts/dag.py mermaid [--sync] [--check] [--doc MAINTAINING.md]` by scanning existing                           
`devcontainer-feature.json` (`dependsOn`, `installsAfter`) and `install.sh` OCI pins—requiring **zero extra tags** in feature files.      
- [x] Synchronize content between `<!-- BEGIN FEATURE DAG -->` and `<!-- END FEATURE DAG -->` markers:                                    
  - **High-Level Wave Overview Diagram:** Renders all Wave 0 root features, Wave 1+ intermediate nodes, and aggregated consumer counts    
(keeping total Mermaid edges compact so GitHub renders instantly).                                                                        
  - **Multi-Hop & Multi-Dependency Subgraph:** Explicitly renders every feature with 2+ internal dependencies or Wave 2+ depth, paired    
with collapsible `<details>` lists of consumers per Wave 0 root.                                                                          
- [x] Enforce `python3 scripts/dag.py mermaid --check` and `python3 scripts/feature_status.py readme --check` in `test.yml` preflight.    
                                                                                                                                          
```mermaid                                                                                                                                
flowchart LR                                                                                                                              
    subgraph Wave0["Wave 0: Core Installer Features"]                                                                                     
        GHR["gh-release"]                                                                                                                 
        APT["apt-get-packages"]                                                                                                           
        BREW["homebrew-package"]                                                                                                          
        NPM["npm-package"]                                                                                                                
        PIPX["pipx-package"]                                                                                                              
        ASDF["asdf-package"]                                                                                                              
        SDK["sdkman-package"]                                                                                                             
        BUN["bun / bun-package"]                                                                                                          
    end                                                                                                                                   
                                                                                                                                          
    subgraph Wave1["Wave 1+: Consumer Features (Auto-Scanned)"]                                                                           
        GHR_F["gh-release CLI features"]                                                                                                  
        APT_F["*-apt-get & hybrid prereqs"]                                                                                               
        BREW_F["*-homebrew features"]                                                                                                     
        NPM_F["*-npm & Node CLI features"]                                                                                                
        PIPX_F["Python CLI features"]                                                                                                     
        ASDF_F["*-asdf features"]                                                                                                         
        SDK_F["*-sdkman features"]                                                                                                        
        BUN_F["Bun package features"]                                                                                                     
    end                                                                                                                                   
                                                                                                                                          
    GHR --> GHR_F                                                                                                                         
    APT --> APT_F                                                                                                                         
    BREW --> BREW_F                                                                                                                       
    NPM --> NPM_F                                                                                                                         
    PIPX --> PIPX_F                                                                                                                       
    ASDF --> ASDF_F                                                                                                                       
    SDK --> SDK_F                                                                                                                         
    BUN --> BUN_F                                                                                                                         
```                                                                                                                                       
                                                                                                                                          
### Milestone 2.3 — Non-EOL Scanner (`audit_eol.py`), Multi-Ecosystem Upstream Auditor & Archiver                                         
- [x] Create `scripts/audit_eol.py` (stdlib only, querying `https://endoflife.date/api/v1/products/<product>`):                           
  - Scans `test/*/scenarios.json`, `test/*/*.sh`, `src/*/devcontainer-feature.json`, `src/*/install.sh`, and `.github/workflows/*.yml` for
Linux distros (`debian`, `ubuntu`, `alpine`) and default language/runtime versions (`java`, `python`, `nodejs`, `go`, `dotnet`, `ruby`,   
`postgresql`).                                                                                                                            
  - Fails (`--fail-on-eol`) on any EOL distro/runtime and warns on releases within 90 days of EOL.                                        
- [x] Extend `scripts/audit_upstreams.py` beyond `gh-release` to audit:                                                                   
  - **SDKMAN (`*-sdkman`):** Candidate availability against `https://api.sdkman.io/2/candidates/all`.                                     
  - **Homebrew (`*-homebrew`):** Formula existence, `deprecated`, and `disabled` flags via                                                
`https://formulae.brew.sh/api/formula/<name>.json`.                                                                                       
  - **npm (`npm-package` consumers):** Package existence and `deprecated` metadata via `https://registry.npmjs.org/<pkg>/latest`.         
  - **PyPI (`pipx-package` consumers):** Package existence and yanked/inactive releases via `https://pypi.org/pypi/<pkg>/json`.           
  - **asdf (`*-asdf`):** Plugin repository HTTP/archive status.                                                                           
- [x] Create `scripts/archive_feature.py <feature> --reason "<reason>"` to move `src/<feature>` and `test/<feature>` into `archive/`,     
append the row to `MAINTAINING.md`, and run `feature_status.py readme` + `dag.py mermaid --sync`.                                         
- [x] Add unit tests in `scripts/test_ci_tools.py` for all new scripts and subcommands.                                                   
                                                                                                                                          
---                                                                                                                                       
                                                                                                                                          
## Phase 3: Documentation Cohesion, `SUPPORT.md`, `SECURITY.md` & Repo Grooming                                                           
                                                                                                                                          
### Milestone 3.1 — Create `SUPPORT.md` (Non-EOL Distro & Package Policy)                                                                 
- [x] Create `SUPPORT.md` at the repository root (and summarize + link it in `MAINTAINING.md` and `README.md`):                           
  - **Supported Linux Distributions:** Strictly non-EOL releases within active upstream standard/security support (Ubuntu LTS in standard 
5-year window such as `22.04`/`24.04`, Debian `stable`/`oldstable` within official security support such as `bookworm`/`trixie`, and      
active Alpine branches). Paid Extended LTS/ESM is out of scope.                                                                           
  - **Supported Packages & Runtimes:** Strictly actively maintained, non-EOL upstream tools and runtime defaults.                         
  - **CI Testing Guarantee:** All scenarios in `test/` and CI workflows run exclusively against non-EOL distros and non-EOL package       
versions, audited automatically by `scripts/audit_eol.py`.                                                                                
  - **Archival & Deletion Lifecycle:** Archived or broken-candidate upstreams receive at most one final producible fallback build before  
moving to `archive/`; deleted (`404`)/unproducible upstreams are removed.                                                                 
                                                                                                                                          
### Milestone 3.2 — Align `MAINTAINING.md` With Workflows & Scripts                                                                       
- [x] Refactor `MAINTAINING.md` so it mirrors the exact workflow and script architecture:                                                 
  - Add the **CI/CD Workflow Cohesion Mermaid Diagram** (including `build-push-prebuilt-devcontainer.yml` and `generate-gh-feature.yml`). 
  - Add the **"How Scripts Work Together & When to Use Them"** decision matrix and common command recipes.                                
  - Insert the auto-updated `<!-- BEGIN FEATURE DAG --> ... <!-- END FEATURE DAG -->` section generated by `scripts/dag.py mermaid        
--sync`.                                                                                                                                  
  - Add a **Support & Non-EOL Policy** section linking to `SUPPORT.md`.                                                                   
                                                                                                                                          
### Milestone 3.3 — GitHub Repo Grooming (`SECURITY.md`, Issue & PR Templates)                                                            
- [x] Create `SECURITY.md` defining supported versions (`src/*` latest semver only; `archive/*` unsupported), GitHub Private Vulnerability
Reporting instructions, and supply-chain security practices (pinned Wave 0 OCI tags, pinned `nanolayer`, least-privilege `GITHUB_TOKEN`). 
- [x] Replace `.github/ISSUE_TEMPLATE/suggest-feature.yaml` with `.github/ISSUE_TEMPLATE/suggest-feature.yml` (fixing the `"What did you  
had in mind?"` typo and adding structured fields for upstream repo URL, non-EOL confirmation, preferred installer method, and CLI version 
check command), plus `bug-report.yml`, `eol-or-broken-upstream.yml`, and `config.yml`.                                                    
- [x] Create `.github/PULL_REQUEST_TEMPLATE.md` enforcing semver bump, non-EOL distro tests, and `dag.py validate` checks.                
                                                                                                                                          
---                                                                                                                                       
                                                                                                                                          
## Phase 4: Thin-Layer Redirect / Macro Feature Architecture                                                                              
                                                                                                                                          
### Milestone 4.1 — Consolidate All Installer Logic Into Wave 0                                                                           
- [ ] Review all Wave 0 features (`gh-release`, `apt-get-packages`, `homebrew-package`, `npm-package`, `pipx-package`, `asdf-package`,    
`sdkman-package`, `bun-package`) so retries, architecture/libc mapping, formula extraction, PPA cleanup, optional build-toolchain         
installation (`buildDeps`), and cache pruning reside solely in Wave 0.                                                                    
- [ ] Ensure thin Wave 1 wrapper features contain zero bespoke OS or package-manager shell logic.                                         
                                                                                                                                          
### Milestone 4.2 — Build Declarative Thin-Feature Engine (`scripts/thin_features.py`)                                                    
- [x] Store minimal declarative redirect metadata in `devcontainer-feature.json` via an `"x-thin"` key (ignored by `@devcontainers/cli`,  
adding zero extra files), e.g.:                                                                                                           
  - `{"kind": "homebrew", "package": "btop"}`                                                                                             
  - `{"kind": "apt-get", "packages": ["w3m"]}`                                                                                            
  - `{"kind": "gh-release", "repo": "nektos/act", "binaryNames": "act"}`                                                                  
- [x] Create canonical family templates under `templates/thin/{gh-release,apt-get,homebrew,npm,pipx,asdf,sdkman}/install.sh.tmpl` that    
source `library_scripts.sh`, call `ensure_nanolayer`, and invoke the exact-pinned Wave 0 feature with passthrough options (`version`,     
etc.).                                                                                                                                    
- [x] Implement `python3 scripts/thin_features.py`:                                                                                       
  - `classify`: Scans `src/*` and buckets features into `wave0-core`, `thin-managed`, `thin-candidate`, `hybrid`, or `standalone`.        
  - `sync [--feature <id>] [--bump patch]`: Renders `install.sh` from the family template, syncs `library_scripts.sh`, updates            
`installsAfter` + exact Wave 0 pin, and bumps patch version when modified.                                                                
  - `--check`: CI gate in `test.yml` verifying zero drift across all `thin-managed` features.                                             
- [ ] Migrate `*-homebrew`, `*-apt-get`, `*-npm`, `*-pipx`, `*-sdkman`, `*-asdf`, and pure single-binary `gh-release` features to         
`thin_features.py` in controlled batches.                                                                                                 
                                                                                                                                          
---                                                                                                                                       
                                                                                                                                          
## Phase 5: `docs/nanolayer-reference.md` & Upstream Workaround Retirement                                                                
                                                                                                                                          
### Milestone 5.1 — Create `docs/nanolayer-reference.md`                                                                                  
- [x] Author `docs/nanolayer-reference.md` containing:                                                                                    
  - Current repo `nanolayer` version (`v0.7.0`), supported CLI subcommands/flags (`gh-release`, `apt`, `apt-get`, `npm`, `pipx`,          
`devcontainer-feature`), and deprecated/removed pre-v0.7.0 flags (`--clean-ppas`, `--preserve-apt-list`).                                 
  - `scripts/library_scripts.sh` helper reference (`ensure_nanolayer`, `clean_download`, `detect_arch`, `detect_libc`,                    
`detect_pkg_manager`, `resolve_remote_user_home`, `updaterc`).                                                                            
  - **Structured Workaround Retirement Ledger** mapping every repo-side workaround to upstream `nanolayer` fixes:                         
                                                                                                                                          
| Workaround ID | Detected Pattern in `install.sh` | Why Introduced | Upstream `nanolayer` Resolution | `/feature refactor` Cleanup Action
|                                                                                                                                         
|---|---|---|---|---|                                                                                                                     
| `NL-ARCH-X86` | `--no-filter-assets-by-architecture` / `--no-filter-assets-by-bitness` | Bare `*_x86` 64-bit Linux binaries rejected as 
`I386` (`opengrep`) | Unambiguous `--asset-regex` bypass or bare-`x86` 64-bit fallback | Remove `additionalFlags` override |              
| `NL-LIBC-MUSL` | `/sbin/apk` + `libmusl` / `64bit` custom `assetRegex` | `musl` vs `glibc` tie-breaking & `64bit` alias (`ory-*`) |     
Target libc auto-detection + `64bit` -> `x86_64` alias in `AssetResolver` | Convert custom arch/libc shell block to standard thin         
`gh-release` |                                                                                                                            
| `NL-COMPACT-ARCH` | `case "$(uname -m)"` for `linuxamd64`, Rust triples, `_static` | Multi-variant release assets (`akamai-cli`, `opa`, 
`codename-goose`) | Compact arch aliases & `_static` tie-breaker in `AssetResolver` | Strip `uname -m` block and redundant `assetRegex` | 
| `NL-NOUNSET` | Forced `set -e` instead of `set -eu` | Legacy `library_scripts.sh` unset vars under `nounset` | Full `${var:-}` POSIX    
hygiene synced across all copies | Permit `set -eu` safely once all copies pass `sync_library_scripts.py --check` |                       
| `NL-BUILD-DEPS` | Manual `apt-get-packages` (`build-essential`, `python3`, `bison`) | `node-gyp` & source `asdf` plugin builds (`n8n`,  
`postgres-asdf`) | Ephemeral `--build-deps` option in Wave 0 `npm-package` / `asdf-package` | Replace manual `apt-get-packages` block with
declarative `buildDeps` |                                                                                                                 
                                                                                                                                          
### Milestone 5.2 — Build `scripts/audit_conventions.py`                                                                                  
- [x] Implement `python3 scripts/audit_conventions.py [feature ...] [--json]` to audit any single feature or the full repo for:           
  - Directory/ID match, semver validity, Wave 0 exact pin freshness, `nanolayer` version alignment, and `library_scripts.sh` sync.        
  - Feature tier (`wave0-core`, `thin-managed`, `thin-candidate`, `hybrid`, `standalone`).                                                
  - Active `NL-*` workarounds in `install.sh` and automatic **Ready to Retire** alerts once `fixed_in_nanolayer <= current_nanolayer`.    
  - Scenario count, EOL base image usage, and uncovered feature options.                                                                  
                                                                                                                                          
---                                                                                                                                       
                                                                                                                                          
## Phase 6: Smart Minimum-Runtime Test Generation                                                                                         
                                                                                                                                          
### Milestone 6.1 — Build `scripts/generate_scenarios.py`                                                                                 
- [x] Enforce four smart scenario rules to maximize option coverage while minimizing container build minutes:                             
  1. **Single Default Baseline:** Test default options once via `test/<feature>/test.sh` on a non-EOL                                     
`mcr.microsoft.com/devcontainers/base:debian` or `base:ubuntu` image without duplicating defaults in `scenarios.json`.                    
  2. **Orthogonal Option Packing:** Pack independent non-default options (pinned `version` + boolean flags + extra package/plugin list)   
into **one combined `test_options_packed` scenario** instead of `N` separate container builds.                                            
  3. **Conditional Branch Splitting Only:** Add extra scenarios only for mutually exclusive enum code paths (e.g., compiler choice) or    
explicit Alpine/musl branching (`mcr.microsoft.com/devcontainers/base:alpine`).                                                           
  4. **Heavy Sub-Component Pruning:** Automatically disable heavy optional sub-toolchains (e.g., `installHLS: false`, `installStack:      
false`) in secondary flag scenarios to avoid 30–60m timeouts.                                                                             
- [x] Implement `python3 scripts/generate_scenarios.py <feature> [--write] [--check]` to synthesize or compact                            
`test/<feature>/scenarios.json` and `test/<feature>/*.sh` scripts from `devcontainer-feature.json`.                                       
                                                                                                                                          
---                                                                                                                                       
                                                                                                                                          
## Phase 7: `AGENTS.md` & `.agents/skills/` Suite                                                                                         
                                                                                                                                          
### Milestone 7.1 — Root `AGENTS.md`                                                                                                      
- [x] Create `AGENTS.md` at the repository root documenting:                                                                              
  - Core invariants (mandatory semver bump on `src/<feature>/` edits, non-EOL distros/packages per `SUPPORT.md`, thin-redirect default,   
exact Wave 0 pins, LF line endings).                                                                                                      
  - Required pre-completion verification commands (`dag.py validate`, `sync_library_scripts.py --check`, `thin_features.py --check`,      
`feature_status.py readme --check`, `dag.py mermaid --check`, `python -m unittest discover -s scripts -p "test_*.py"`).                   
  - Skill routing table for `.agents/skills/*/SKILL.md`.                                                                                  
                                                                                                                                          
### Milestone 7.2 — Single-Feature Skill (`.agents/skills/feature/SKILL.md`)                                                              
- [x] Create `.agents/skills/feature/SKILL.md` to operate cleanly on **one feature at a time**:                                           
  - **`/feature create <name>`**: Verifies non-EOL active upstream -> selects Tier 1 thin redirect (`thin_features.py`) unless            
hybrid/standalone is justified by `MAINTAINING.md` -> scaffolds `src/<name>` with `<tool>` vs `<tool>-<manager>` naming -> generates      
minimum-runtime tests (`generate_scenarios.py <name> --write`) -> syncs `README.md` + DAG Mermaid -> runs `dag.py validate`.              
  - **`/feature analyze <name>`**: Runs `audit_conventions.py <name>`, `audit_eol.py --feature <name>`, and `audit_upstreams.py --feature 
<name>` + cross-checks `docs/nanolayer-reference.md`, returning a read-only scorecard (tier, pin drift, EOL status, retirable `NL-*`      
workarounds, scenario build count, recommended next action).                                                                              
  - **`/feature update <name>`**: Updates Wave 0 pins + `nanolayer` pin, syncs `library_scripts.sh` / thin template, migrates any EOL     
distro or runtime defaults, bumps `version` (`bump.py --features <name> --level patch --cascade`), and validates DAG.                     
  - **`/feature refactor <name>`**: Converts eligible custom `install.sh` scripts into declarative thin redirects (`thin_features.py`),   
removes `NL-*` regexes/flags marked fixed in `docs/nanolayer-reference.md`, compacts `scenarios.json` via `generate_scenarios.py`, bumps  
patch `version`, syncs DAG Mermaid if deps changed, and runs unit/ShellCheck validation.                                                  
  - **`/feature archive <name>`**: Checks whether a final fallback release is required per `SUPPORT.md`, then executes                    
`scripts/archive_feature.py <name> --reason "<reason>"` to move files to `archive/`, update `MAINTAINING.md` + `README.md` + DAG Mermaid, 
and validate the repo.                                                                                                                    
                                                                                                                                          
### Milestone 7.3 — Repository Operations, Quality & Testing Skills                                                                       
- [x] Create `.agents/skills/repo-ops/SKILL.md` for wave releases (`release.yml`), bulk bumps (`bump.py`), Wave 0 cascades (`dag.py       
cascade`), doc/badge syncing, and weekly `maintenance.yml` issue triage.                                                                  
- [x] Create `.agents/skills/distro-deps-quality/SKILL.md` for repo-wide `audit_eol.py` & `audit_upstreams.py` sweeps, upgrading          
`nanolayer` in `scripts/library_scripts.sh`, and updating `docs/nanolayer-reference.md` workaround statuses.                              
- [x] Create `.agents/skills/smart-test-gen/SKILL.md` for auditing and generating minimum-runtime, non-EOL `test/<feature>/` suites.      
                                                                                                                                          
---                                                                                                                                       
                                                                                                                                          
## 3. Milestone Execution Summary & Acceptance Gates                                                                                      
                                                                                                                                          
| Phase | Deliverables | Automated Acceptance Gate |                                                                                      
|---|---|---|                                                                                                                             
| **Phase 1** | Standardized `.github/workflows/*.yml`, `ci_test_helpers.py`, `dag.py check-pr-versions`, `test-global` retired |         
`[test-all]` bug fixed, PR version-bump check active, `test_ci_tools.py` passing |                                                        
| **Phase 2** | `dag.py mermaid`, `dag.py validate-features`, `audit_eol.py`, multi-ecosystem `audit_upstreams.py`, `archive_feature.py` |
`dag.py mermaid --check` & 100% `scripts/test_ci_tools.py` unit tests green |                                                             
| **Phase 3** | `SUPPORT.md`, `SECURITY.md`, cohesive `MAINTAINING.md` with Mermaid diagrams, `.yml` issue/PR templates |                 
`feature_status.py readme --check` & `dag.py mermaid --check` green |                                                                     
| **Phase 4** | `scripts/thin_features.py`, `templates/thin/*`, migrated thin wrapper families | `thin_features.py --check` green in CI;  
zero custom boilerplate in thin wrappers |                                                                                                
| **Phase 5** | `docs/nanolayer-reference.md`, `scripts/audit_conventions.py` | All `NL-*` workarounds indexed and automatically scanned  
across `src/*` |                                                                                                                          
| **Phase 6** | `scripts/generate_scenarios.py`, compacted multi-scenario tests | Reduced container builds per feature with 100% option   
coverage on non-EOL images |                                                                                                              
| **Phase 7** | `AGENTS.md`, `.agents/skills/{feature,repo-ops,distro-deps-quality,smart-test-gen}/SKILL.md` | Dry-run verification of    
`/feature create\|analyze\|update\|refactor\|archive` |
