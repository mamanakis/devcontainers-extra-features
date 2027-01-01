# Maintaining `devcontainers-extra-features`

This repository builds and publishes Dev Container Features to `ghcr.io/mamanakis/devcontainers-extra-features` using a dependency-ordered (DAG) wave architecture.

## Support & Non-EOL Policy

This repository enforces a **strict non-EOL policy** for Linux distributions, language runtimes, and upstream tools. See [SUPPORT.md](./SUPPORT.md) for the full lifecycle policy and [SECURITY.md](./SECURITY.md) for vulnerability reporting and supply-chain controls.

## CI/CD Workflow Cohesion

```mermaid
flowchart TD
    subgraph PR["PR & Branch Validation (test.yml)"]
        PF["Preflight Gate<br/>dag.py validate --strict-ids<br/>dag.py check-pr-versions<br/>sync_library_scripts.py --check<br/>thin_features.py --check<br/>lint_shell.py --scope library<br/>feature_status.py readme --check<br/>dag.py mermaid --check"]
        RES["Resolve Changed Features + Wave-0 Canaries"]
        FILT["Filter Unpublished Versions<br/>dag.py filter-unpublished"]
        MAT["Binned Test & ShellCheck Matrix<br/>(src + test .sh, Non-EOL Distros Only)"]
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
        GEN["generate-gh-feature.yml<br/>Scaffold gh-release Feature"]
        PRE["build-push-prebuilt-devcontainer.yml<br/>Contributor Devcontainer Image"]
        MAINT["maintenance.yml (Weekly Cron)<br/>audit_upstreams.py + audit_eol.py<br/>audit_conventions.py + lint_shell.py<br/>dag.py check-drift & check-versions"]
        STAT["update-status.yml<br/>feature_status.py -> orphan status branch"]
    end

    MAT -->|main branch| STAT
    W1 --> STAT
    MAINT --> STAT
    MAINT -->|Action items > 0| ISS["Consolidated Maintenance Issue"]
```

### How Scripts Work Together & When to Use Them

| Script | Responsibility | Automated CI Caller | Manual / Maintainer Usage |
| :--- | :--- | :--- | :--- |
| `scripts/dag.py` | Topological waves, metadata/schema/pin validation, input typo checks (`validate-features`), PR version-bump checks, GHCR tag/regression queries, `wait-oci`, and zero-tag Mermaid DAG rendering (`mermaid`). | `test.yml`, `release.yml`, `bump-features.yml`, `maintenance.yml` | Validate edits, cascade Wave 0 pins, sync DAG diagram (`dag.py mermaid --sync`). |
| `scripts/bump.py` | Semver `patch`/`minor`/`major` bumps by feature list, glob, or regex with downstream pin cascading (`--cascade`). | `bump-features.yml` | Targeted or bulk feature version bumps before a release cycle. |
| `scripts/sync_library_scripts.py` | Syncs or checks LF-normalized `scripts/library_scripts.sh` across `src/*` and `templates/*`. | `test.yml`, `maintenance.yml`, `generate-gh-feature.yml` | Run after editing `scripts/library_scripts.sh` or scaffolding a new feature. |
| `scripts/lint_shell.py` | Runs tiered ShellCheck static analysis across `scripts/library_scripts.sh` (`warning`), `src/<feature>/*.sh` (`error`), and `test/<feature>/*.sh` (`error`), skipping unrendered `{{...}}` templates and deduplicating synced `library_scripts.sh` copies. | `test.yml`, `release.yml`, `generate-gh-feature.yml`, `maintenance.yml` | Run `python3 scripts/lint_shell.py` repo-wide or `python3 scripts/lint_shell.py <feature>` before opening a PR. |
| `scripts/thin_features.py` | Classifies features by tier, renders canonical `install.sh` from `templates/thin/*` via `"x-thin"` metadata, and enforces zero drift (`--check`). | `test.yml` | Run `thin_features.py classify` or `thin_features.py sync --feature <id> --bump patch`. |
| `scripts/feature_status.py` | Renders SVG badges + `status.json` (with GHCR backfill) and syncs alphabetical `README.md` badge tables. | `update-status.yml`, `test.yml`, `generate-gh-feature.yml` | Run `feature_status.py readme` after adding or archiving features. |
| `scripts/ci_test_helpers.py` | Matrix binning, transient `GITHUB_TOKEN` injection, BuildKit log slicing, and root-cause failure grouping. | `test.yml` | Verified via `python3 -m unittest discover -s scripts -p "test_*.py"`. |
| `scripts/audit_upstreams.py` | Audits upstream health across `gh-release`, `sdkman`, `homebrew`, `npm`, `pipx`, and `asdf`. | `maintenance.yml` | Run with `--feature <name>` or `--ecosystem <eco>` during triage. |
| `scripts/audit_eol.py` | Audits Linux distro images (`debian`, `ubuntu`, `alpine`) and runtime defaults against `endoflife.date`. | `maintenance.yml` | Run locally with `--fail-on-eol` to verify non-EOL compliance. |
| `scripts/audit_conventions.py` | Audits feature tiers, pin/`nanolayer`/`library_scripts.sh` drift, EOL test images, uncovered options, optional `--shellcheck` findings, and retirable `NL-*` workarounds (`docs/nanolayer-reference.md`). | `maintenance.yml` | Run `python3 scripts/audit_conventions.py --shellcheck [feature ...]` during `/feature analyze` or `/feature refactor`. |
| `scripts/generate_scenarios.py` | Synthesizes minimum-runtime, non-EOL `test/<feature>/scenarios.json` and `.sh` scripts via orthogonal option packing and heavy sub-component pruning. | Audited via `audit_conventions.py` | Run `python3 scripts/generate_scenarios.py <feature> --write` during `/feature create` or `/feature refactor`. |
| `scripts/archive_feature.py` | Moves retired features to `archive/{src,test}` and syncs `MAINTAINING.md`, `README.md`, and DAG Mermaid. | Maintainer / agent workflow | Run `python3 scripts/archive_feature.py <feature> --reason "<reason>"`. |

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
  You can also trigger `.github/workflows/bump-features.yml` (`Ops - Bump Versions`) from GitHub Actions (`pull-request` for pre-merge CI testing, or `push-to-main` to queue large batches for the next `release.yml` run without PR test fan-out).
- **Cascading an upstream release:** After publishing or bumping an upstream wave (e.g., `gh-release`), update downstream pins and bump downstream patch versions idempotently:
  ```bash
  python3 scripts/dag.py cascade --upstream gh-release --dry-run
  python3 scripts/dag.py cascade --upstream gh-release
  ```

## Feature Dependency Graph (DAG)

<!-- BEGIN FEATURE DAG -->
_Auto-generated from `src/*/devcontainer-feature.json` and `src/*/install.sh` (477 features across 3 wave(s)) via `python3 scripts/dag.py mermaid --sync`._

### High-Level Wave Overview

```mermaid
flowchart LR
    subgraph Wave0["Wave 0: Core Installer Features"]
        W0_apt_get_packages["apt-get-packages"]
        W0_bash_command["bash-command"]
        W0_gh_release["gh-release"]
        W0_homebrew_package["homebrew-package"]
        W0_npm_package["npm-package"]
        W0_pipx_package["pipx-package"]
        W0_STANDALONE["Standalone Wave 0 (11 features)"]
    end
    subgraph Wave1["Wave 1+: Consumer Features (Auto-Scanned)"]
        C_apt_get_packages["apt-get-packages: 36 consumers"]
        C_bash_command["bash-command: 57 consumers"]
        C_gh_release["gh-release: 167 consumers"]
        C_homebrew_package["homebrew-package: 21 consumers"]
        C_npm_package["npm-package: 85 consumers"]
        C_pipx_package["pipx-package: 59 consumers"]
        INT_asdf_package["asdf-package (Wave 1, 48 consumers)"]
        INT_bun["bun (Wave 1, 1 consumer)"]
        INT_curl_apt_get["curl-apt-get (Wave 1, 3 consumers)"]
        INT_uv["uv (Wave 1, 1 consumer)"]
    end
    W0_apt_get_packages --> C_apt_get_packages
    W0_bash_command --> C_bash_command
    W0_gh_release --> C_gh_release
    W0_homebrew_package --> C_homebrew_package
    W0_npm_package --> C_npm_package
    W0_pipx_package --> C_pipx_package
    W0_apt_get_packages --> INT_asdf_package
    W0_gh_release --> INT_bun
    W0_apt_get_packages --> INT_curl_apt_get
    W0_gh_release --> INT_uv
```

### Multi-Hop & Multi-Dependency Subgraph

```mermaid
flowchart LR
    N_asdf_package["asdf-package"] --> N_act_asdf["act-asdf"]
    N_bash_command["bash-command"] --> N_actions_runner["actions-runner"]
    N_gh_release["gh-release"] --> N_actions_runner["actions-runner"]
    N_asdf_package["asdf-package"] --> N_alp_asdf["alp-asdf"]
    N_apt_get_packages["apt-get-packages"] --> N_bigcommerce_stencil_cli["bigcommerce-stencil-cli"]
    N_npm_package["npm-package"] --> N_bigcommerce_stencil_cli["bigcommerce-stencil-cli"]
    N_asdf_package["asdf-package"] --> N_boundary_asdf["boundary-asdf"]
    N_bun["bun"] --> N_bun_package["bun-package"]
    N_apt_get_packages["apt-get-packages"] --> N_ccache_asdf["ccache-asdf"]
    N_asdf_package["asdf-package"] --> N_ccache_asdf["ccache-asdf"]
    N_apt_get_packages["apt-get-packages"] --> N_chezscheme_asdf["chezscheme-asdf"]
    N_asdf_package["asdf-package"] --> N_chezscheme_asdf["chezscheme-asdf"]
    N_asdf_package["asdf-package"] --> N_clojure_asdf["clojure-asdf"]
    N_asdf_package["asdf-package"] --> N_cmctl_asdf["cmctl-asdf"]
    N_asdf_package["asdf-package"] --> N_consul_asdf["consul-asdf"]
    N_asdf_package["asdf-package"] --> N_crystal_asdf["crystal-asdf"]
    N_asdf_package["asdf-package"] --> N_dart["dart"]
    N_asdf_package["asdf-package"] --> N_dasel_asdf["dasel-asdf"]
    N_asdf_package["asdf-package"] --> N_deno_asdf["deno-asdf"]
    N_asdf_package["asdf-package"] --> N_direnv_asdf["direnv-asdf"]
    N_asdf_package["asdf-package"] --> N_dprint_asdf["dprint-asdf"]
    N_apt_get_packages["apt-get-packages"] --> N_edge_impulse_cli["edge-impulse-cli"]
    N_npm_package["npm-package"] --> N_edge_impulse_cli["edge-impulse-cli"]
    N_apt_get_packages["apt-get-packages"] --> N_elixir_asdf["elixir-asdf"]
    N_asdf_package["asdf-package"] --> N_elixir_asdf["elixir-asdf"]
    N_asdf_package["asdf-package"] --> N_elm_asdf["elm-asdf"]
    N_apt_get_packages["apt-get-packages"] --> N_erlang_asdf["erlang-asdf"]
    N_asdf_package["asdf-package"] --> N_erlang_asdf["erlang-asdf"]
    N_asdf_package["asdf-package"] --> N_grpcurl_asdf["grpcurl-asdf"]
    N_asdf_package["asdf-package"] --> N_haxe_asdf["haxe-asdf"]
    N_curl_apt_get["curl-apt-get"] --> N_jfrog_cli["jfrog-cli"]
    N_asdf_package["asdf-package"] --> N_kubectl_asdf["kubectl-asdf"]
    N_asdf_package["asdf-package"] --> N_lean_asdf["lean-asdf"]
    N_asdf_package["asdf-package"] --> N_lefthook_asdf["lefthook-asdf"]
    N_asdf_package["asdf-package"] --> N_levant_asdf["levant-asdf"]
    N_apt_get_packages["apt-get-packages"] --> N_localstack["localstack"]
    N_bash_command["bash-command"] --> N_localstack["localstack"]
    N_pipx_package["pipx-package"] --> N_localstack["localstack"]
    N_apt_get_packages["apt-get-packages"] --> N_meson_asdf["meson-asdf"]
    N_asdf_package["asdf-package"] --> N_meson_asdf["meson-asdf"]
    N_apt_get_packages["apt-get-packages"] --> N_n8n["n8n"]
    N_npm_package["npm-package"] --> N_n8n["n8n"]
    N_asdf_package["asdf-package"] --> N_neko_asdf["neko-asdf"]
    N_curl_apt_get["curl-apt-get"] --> N_netdata["netdata"]
    N_asdf_package["asdf-package"] --> N_nim_asdf["nim-asdf"]
    N_asdf_package["asdf-package"] --> N_ninja_asdf["ninja-asdf"]
    N_asdf_package["asdf-package"] --> N_node_asdf["node-asdf"]
    N_asdf_package["asdf-package"] --> N_nomad_asdf["nomad-asdf"]
    N_asdf_package["asdf-package"] --> N_ocaml_asdf["ocaml-asdf"]
    N_asdf_package["asdf-package"] --> N_opam_asdf["opam-asdf"]
    N_asdf_package["asdf-package"] --> N_packer_asdf["packer-asdf"]
    N_asdf_package["asdf-package"] --> N_perl_asdf["perl-asdf"]
    N_apt_get_packages["apt-get-packages"] --> N_porter["porter"]
    N_bash_command["bash-command"] --> N_porter["porter"]
    N_apt_get_packages["apt-get-packages"] --> N_postgres_asdf["postgres-asdf"]
    N_asdf_package["asdf-package"] --> N_postgres_asdf["postgres-asdf"]
    N_asdf_package["asdf-package"] --> N_protoc_asdf["protoc-asdf"]
    N_apt_get_packages["apt-get-packages"] --> N_rabbitmq_asdf["rabbitmq-asdf"]
    N_asdf_package["asdf-package"] --> N_rabbitmq_asdf["rabbitmq-asdf"]
    N_apt_get_packages["apt-get-packages"] --> N_raku_asdf["raku-asdf"]
    N_asdf_package["asdf-package"] --> N_raku_asdf["raku-asdf"]
    N_apt_get_packages["apt-get-packages"] --> N_ruby_asdf["ruby-asdf"]
    N_asdf_package["asdf-package"] --> N_ruby_asdf["ruby-asdf"]
    N_apt_get_packages["apt-get-packages"] --> N_scala_asdf["scala-asdf"]
    N_asdf_package["asdf-package"] --> N_scala_asdf["scala-asdf"]
    N_asdf_package["asdf-package"] --> N_sentinel_asdf["sentinel-asdf"]
    N_asdf_package["asdf-package"] --> N_serf_asdf["serf-asdf"]
    N_asdf_package["asdf-package"] --> N_svu_asdf["svu-asdf"]
    N_curl_apt_get["curl-apt-get"] --> N_tailscale["tailscale"]
    N_asdf_package["asdf-package"] --> N_terraform_asdf["terraform-asdf"]
    N_asdf_package["asdf-package"] --> N_terraform_ls_asdf["terraform-ls-asdf"]
    N_asdf_package["asdf-package"] --> N_tfc_agent_asdf["tfc-agent-asdf"]
    N_apt_get_packages["apt-get-packages"] --> N_tfcdk_cli["tfcdk-cli"]
    N_npm_package["npm-package"] --> N_tfcdk_cli["tfcdk-cli"]
    N_asdf_package["asdf-package"] --> N_tridentctl_asdf["tridentctl-asdf"]
    N_uv["uv"] --> N_uv_tool["uv-tool"]
    N_asdf_package["asdf-package"] --> N_vault_asdf["vault-asdf"]
    N_asdf_package["asdf-package"] --> N_waypoint_asdf["waypoint-asdf"]
    N_apt_get_packages["apt-get-packages"] --> N_asdf_package["asdf-package"]
    N_gh_release["gh-release"] --> N_bun["bun"]
    N_apt_get_packages["apt-get-packages"] --> N_curl_apt_get["curl-apt-get"]
    N_gh_release["gh-release"] --> N_uv["uv"]
```

### Wave 0 Consumer Breakdown

<details>
<summary><b><code>gh-release</code> consumers</b> (167)</summary>

`act`, `actionlint`, `actions-runner`, `age`, `age-keygen`, `akamai-cli`, `alertmanager`, `apko`, `archon`, `argo-cd`, `argo-workflows`, `atlantis`, `atmos`, `aws-sso-cli`, `aztfexport`, `bartib`, `bazel-compile-commands`, `beehive`, `bin`, `bitwarden-cli`, `blackbox-exporter`, `boilerplate`, `bomber`, `btm`, `bun`, `caddy`, `cert-manager`, `chisel`, `circleci-cli`, `cloud-nuke`, `cloudflared`, `cloudflared-fips`, `cmake`, `codefresh-cli`, `codename-goose`, `composer`, `consul-exporter`, `cosign`, `croc`, `cyclonedx-cli`, `dashlane-cli`, `datadog-ci-cli`, `deno`, `digitalocean-cli`, `direnv`, `dive`, `dnote`, `driftctl`, `drone-cli`, `dua`, `duf`, `dufs`, `eget`, `envoy`, `epinio`, `etcd`, `exa`, `exercism-cli`, `eza`, `fd`, `fulcio`, `fzf`, `gh-cli`, `git-lfs`, `gitmux`, `gitomatic`, `gitsign`, `gitsign-credential-cache`, `gitty`, `gleam`, `go-task`, `gofumpt`, `golangci-lint`, `graphite-exporter`, `grype`, `helmfile`, `how2`, `hyperfine`, `immuadmin`, `immuadmin-fips`, `immuclient`, `immuclient-fips`, `immudb`, `immudb-fips`, `infisical`, `infracost`, `istioctl`, `jenkinsx-cli`, `jira-cli`, `k2tf`, `k6`, `kind`, `ko`, `kops`, `kubectx-kubens`, `kubescape`, `kubie`, `kyverno-cli`, `linkerd2-cli-edge`, `linkerd2-cli-stable`, `mage`, `memcached-exporter`, `mise`, `mkcert`, `mysqld-exporter`, `namespace-cli`, `nancy`, `navi`, `node-exporter`, `nushell`, `ocaml-opam`, `opa`, `opencode`, `opengrep`, `opentofu`, `ory-cli`, `ory-hydra`, `ory-keto`, `ory-kratos`, `ory-oathkeeper`, `outagedeck`, `pandoc`, `powershell`, `prek`, `prometheus`, `protoc`, `pushgateway`, `rclone`, `rekor-cli`, `ripgrep`, `ruff`, `sap-piper`, `shellcheck`, `shfmt`, `sops`, `spacectl`, `spicedb`, `starship`, `statsd-exporter`, `stew`, `supabase-cli`, `sv2v`, `syft`, `syncthing`, `syntaqx-serve`, `talosctl`, `tea`, `tekton-cli`, `tempo`, `temporal-cli`, `terracognita`, `terraform-docs`, `terragrunt`, `terramate`, `tflint`, `tfsec`, `tfswitch`, `trivy`, `ty`, `typst`, `upx`, `uv`, `volta`, `worktrunk`, `xmrig`, `xplr`, `youtubeuploader`

</details>

<details>
<summary><b><code>npm-package</code> consumers</b> (85)</summary>

`amplify-cli`, `angular-cli`, `assemblyscript`, `auditjs`, `autoenv`, `aws-cdk`, `bigcommerce-stencil-cli`, `bower`, `browserify`, `budibase-cli`, `cloudflare-wrangler`, `codebuddy-code`, `corepack`, `cz-cli`, `devcontainers-cli`, `eas-cli`, `edge-impulse-cli`, `ember-cli`, `expo-cli`, `express-generator`, `firebase-cli`, `fkill`, `former2-cli`, `ganache`, `graphite-cli`, `gulp-cli`, `hotel`, `http-server`, `ionic-cli`, `jest`, `jfrog-cli-npm`, `jshint`, `jsii`, `jsii-diff`, `jsii-pacmak`, `jsii-rosetta`, `json-server`, `lerna-npm`, `less`, `lighthouse-cli`, `lite-server`, `live-server`, `localtunnel-npm`, `markdownlint-cli`, `markdownlint-cli2`, `meteor-cli`, `mocha`, `n8n`, `nestjs-cli`, `netlify-cli`, `npm-packages`, `nx-npm`, `oclif`, `pnpm`, `powerbi-visuals-tools`, `prettier`, `prisma`, `projen`, `quasar-cli`, `renovate-cli`, `rollup`, `salesforce-cli`, `salesforce-sfdx`, `sanity-cli`, `serverless`, `shopify-cli`, `snyk-cli`, `squarespace-server`, `surge-cli`, `tfcdk-cli`, `tldr`, `tooljet-cli`, `trello-cli`, `truffle`, `ts-node`, `tsx`, `turborepo-npm`, `typescript`, `vercel-cli`, `vercel-ncc`, `vercel-pkg`, `vercel-release`, `vercel-serve`, `vtop`, `vue-cli`

</details>

<details>
<summary><b><code>pipx-package</code> consumers</b> (59)</summary>

`ansible`, `aws-eb-cli`, `bandit`, `bikeshed`, `black`, `brownie`, `buku`, `checkov`, `cloudinary-cli`, `cookiecutter`, `copier`, `coverage-py`, `cve-bin-tool`, `cyclonedx-python`, `datasette`, `dbt-coverage`, `flake8`, `flit`, `gcovr`, `gdbgui`, `glances`, `hatch`, `invoke`, `isort`, `jake`, `jrnl`, `keepercommander`, `lektor`, `linode-cli`, `localstack`, `mackup`, `meltano`, `mitmproxy`, `mkdocs`, `mypy`, `nox`, `pdm`, `pip-audit`, `pipenv`, `poetry`, `pre-commit`, `pyinfra`, `pylint`, `pyoxidizer`, `pyscaffold`, `qrcode`, `scancode-toolkit`, `sigstore-python`, `sqlfluff`, `sqlfmt`, `tox`, `twine`, `ufmt`, `vulture`, `xonsh`, `yamllint`, `yapf`, `youtube-dl`, `yt-dlp`

</details>

<details>
<summary><b><code>bash-command</code> consumers</b> (57)</summary>

`actions-runner`, `activemq-sdkman`, `ant-sdkman`, `asciidoctorj-sdkman`, `ballerina-sdkman`, `bpipe-sdkman`, `btrace-sdkman`, `concurnas-sdkman`, `connor-sdkman`, `cxf-sdkman`, `doctoolchain-sdkman`, `flink-sdkman`, `gaiden-sdkman`, `gradle-sdkman`, `gradleprofiler-sdkman`, `grails-sdkman`, `groovy-sdkman`, `groovyserv-sdkman`, `hadoop-sdkman`, `http4k-sdkman`, `jbake-sdkman`, `jbang-sdkman`, `jmc-sdkman`, `jmeter-sdkman`, `joern-sdkman`, `jreleaser-sdkman`, `karaf-sdkman`, `ki-sdkman`, `kobweb-sdkman`, `kotlin-sdkman`, `kscript-sdkman`, `layrry-sdkman`, `leiningen-sdkman`, `localstack`, `maven-sdkman`, `micronaut-sdkman`, `mulefd-sdkman`, `mvnd-sdkman`, `mybatis-sdkman`, `neo4jmigrations-sdkman`, `pierrot-sdkman`, `pomchecker-sdkman`, `porter`, `quarkus-sdkman`, `sbt-sdkman`, `scala-sdkman`, `scalacli-sdkman`, `schemacrawler-sdkman`, `spark-sdkman`, `springboot-sdkman`, `sshoogr-sdkman`, `taxi-sdkman`, `tomcat-sdkman`, `toolkit-sdkman`, `vertx-sdkman`, `visualvm-sdkman`, `webtau-sdkman`

</details>

<details>
<summary><b><code>apt-get-packages</code> consumers</b> (36)</summary>

`asdf-package`, `bigcommerce-stencil-cli`, `ccache-asdf`, `chezscheme-asdf`, `curl-apt-get`, `ddgr-apt-get`, `edge-impulse-cli`, `elixir-asdf`, `erlang-asdf`, `ffmpeg-apt-get`, `fish-apt-get`, `fossil-apt-get`, `localstack`, `meson-asdf`, `micro`, `mlocate-apt-get`, `mosh-apt-get`, `n8n`, `ncdu`, `neovim-apt-get`, `nmap-apt-get`, `nnn-apt-get`, `pass-apt-get`, `poppler-utils-apt-get`, `porter`, `postgres-asdf`, `rabbitmq-asdf`, `raku-asdf`, `ruby-asdf`, `scala-asdf`, `tfcdk-cli`, `tmate`, `tmux-apt-get`, `w3m-apt-get`, `wget-apt-get`, `wireguard-apt-get`

</details>

<details>
<summary><b><code>homebrew-package</code> consumers</b> (21)</summary>

`btop-homebrew`, `curl-homebrew`, `ddgr-homebrew`, `ffmpeg-homebrew`, `fossil-homebrew`, `jfrog-cli-homebrew`, `lastpass-cli-homebrew`, `mongodb-atlas-cli-homebrew`, `mongosh-homebrew`, `mosh-homebrew`, `mysql-homebrew`, `neovim-homebrew`, `nmap-homebrew`, `nnn-homebrew`, `podman-homebrew`, `redis-homebrew`, `starship-homebrew`, `tfenv-homebrew`, `tmux-homebrew`, `w3m-homebrew`, `wget-homebrew`

</details>

<!-- END FEATURE DAG -->

## Testing a Single Feature

- **Locally (requires Docker & `@devcontainers/cli`):**
  ```bash
  just test <feature-name>
  ```
- **In CI:** Push changes to a branch or open a PR. `.github/workflows/test.yml` automatically validates the DAG, runs unit tests for `scripts/`, and tests modified features. To also test direct downstream dependents, trigger `CI - Test Features` via `workflow_dispatch` with `include_dependents=true`.

## Triggering a Wave Release

Trigger `.github/workflows/release.yml` (`CI - Release Waves`) on `main` via GitHub Actions UI or `gh`:

```bash
gh workflow run release.yml -f run_tests=true -f wave=all -f dry_run=false
```

- **Idempotency & version enforcement:** Both `test.yml` and `release.yml` skip features whose local version is `<=` the highest published version on GHCR (`scripts/dag.py filter-unpublished` / `is-published`). Bump `version` to re-test and re-publish.
- **Iterative partial publishing:** By default (`publish_passing=true`), features that pass tests in a batch are published even if other features in the same batch fail, allowing iterative fixes without re-testing already-working features.
- **Registry consistency:** After publishing Wave `N`, the workflow verifies each new OCI manifest on GHCR with exponential backoff (`scripts/dag.py wait-oci`) before advancing to Wave `N+1`.
- **Partial / single-wave rebuilds:** Pass `-f wave=0` or `-f features=gh-release,act` to target a specific wave or subset.

## Running Upstream, EOL & Archival Audits

- **Multi-ecosystem upstream health scan (`gh-release`, `sdkman`, `homebrew`, `npm`, `pipx`, `asdf`):**
  ```bash
  python3 scripts/audit_upstreams.py
  python3 scripts/audit_upstreams.py --ecosystem homebrew
  python3 scripts/audit_upstreams.py --feature act
  ```
- **Non-EOL Linux distro & runtime default scan (`endoflife.date`):**
  ```bash
  python3 scripts/audit_eol.py
  python3 scripts/audit_eol.py --feature haskell --fail-on-eol
  ```
- **Retire & archive a feature (moves `src/<feat>` & `test/<feat>` to `archive/`, appends to `MAINTAINING.md`, and syncs `README.md` + DAG Mermaid):**
  ```bash
  python3 scripts/archive_feature.py <feature-name> --reason "Upstream repository archived." --dry-run
  python3 scripts/archive_feature.py <feature-name> --reason "Upstream repository archived."
  ```

The weekly `.github/workflows/maintenance.yml` workflow runs `audit_upstreams.py` and `audit_eol.py` alongside `nanolayer` / internal pin-drift checks (`scripts/dag.py check-drift --check-nanolayer`) and GHCR version-regression checks (`scripts/dag.py check-versions`), maintaining a single consolidated GitHub issue when action items are found.

## Maintaining Feature Status Badges

Per-feature **Version**, **CI Status**, and **Build Date** SVG badges in `README.md` are served from the orphan `status` branch (`badges/<feature>/{version,ci,build}.svg` and `status.json`) so automated test/release runs do not create commit noise on `main`.

- **Automatic CI updates on `main`:** `.github/workflows/release.yml`, standalone `.github/workflows/test.yml` runs, and the weekly `.github/workflows/maintenance.yml` job automatically invoke `.github/workflows/update-status.yml` to update badges, backfill GHCR metadata, and prune badge directories for archived features.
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
| **Directory name vs. metadata `id` mismatch** | `devcontainer features publish` fails with `Blob .../devcontainer-feature-<id>.tgz does not exist` when `src/<dir>` differs from `"id"` (e.g., `src/codename-goose-cli` vs. `"id": "codename-goose"`). | Stage features under `${STAGE_DIR}/${feat_id}` in `.github/workflows/release.yml` and enforce `scripts/dag.py validate --strict-ids` in CI. | Ensure new features match directory name to `"id"`, and always key OCI/staging paths off metadata `"id"`. |
| **Ambiguous or non-standard GitHub Release asset names** | `gh-release` fails to match a single asset when upstreams use compact arch names (`linuxamd64` in `akamai-cli`), Rust target triples, `.tar.bz2` archives (`codename-goose`), or multiple variants per arch (`opa_linux_amd64` vs. `opa_linux_amd64_static` in `opa`). | Pass an explicit `--option assetRegex=...` (with `uname -m` arch mapping in `install.sh`, preferring `_static` binaries when available, or a configurable `assetRegex` option). | Expand `nanolayer` / `gh-release` asset heuristics for compact arch suffixes (`linuxamd64`/`linuxarm64`), Rust target triples, `_static` vs. dynamic variant tie-breaking, and deterministic archive-format selection. |
| **GitHub API rate limiting (HTTP 403 / 429)** | Unauthenticated GitHub API requests inside feature test containers fail during parallel CI sweeps. | Transiently inject `GITHUB_TOKEN` / `GH_TOKEN` into `containerEnv` during `test.yml` runs and restore files afterward. | Add automatic backoff/retry on 429/secondary rate limits in `nanolayer` and emit an explicit warning when running unauthenticated against GitHub APIs. |
| **GHCR eventual consistency & redundant publishes** | Wave `N+1` features fail to pull a just-published Wave `N` dependency, or CI re-tests unchanged versions. | Poll GHCR with exponential backoff (`scripts/dag.py wait-oci`) between waves and skip features with local version `<=` highest published (`filter-unpublished`). | Keep `wait-oci` verification mandatory between DAG waves and consider caching tag lookups across batch jobs. |
| **Runner disk exhaustion on heavy toolchains** | Large builds (e.g., `homebrew-package`, `haskell`) run out of space on GitHub-hosted runners. | Conditionally run `jlumbroso/free-disk-space` in `test.yml` for known heavy features. | Minimize intermediate layer/cache footprint in `nanolayer` install routines and clean temporary download directories immediately after extraction. |
| **Archived, deleted, or release-less upstreams** | `gh-release` features break silently when upstream repos are archived, return 404, or stop publishing GitHub Releases. | Run `scripts/audit_upstreams.py` weekly via `.github/workflows/maintenance.yml` to surface broken upstreams in a consolidated digest. | Surface clearer upstream 404/no-release diagnostics in `gh-release` so CI failure grouping classifies them automatically. |
| **`set -u` (`nounset`) incompatibility with `library_scripts.sh`** | Feature installs using `set -eu` fail inside `ensure_nanolayer` on unset variables such as `$__nanolayer_location` or `$downloader` (e.g., `opengrep`). | Use `set -e` in feature `install.sh` scripts, matching the repository convention. | Harden `library_scripts.sh` with POSIX default expansions (`${var:-}`) so scripts work safely under both `set -e` and `set -eu`. |
| **Bare `x86` 64-bit asset misclassified as `I386`** | Upstreams that name 64-bit Linux binaries `*_x86` (e.g., `opengrep_linux_x86` / `opengrep_manylinux_x86` in `opengrep`) are rejected as `I386` by `nanolayer`'s `AssetResolver` even when `--asset-regex` uniquely selects them. | Pass `--option additionalFlags='--no-filter-assets-by-architecture --no-filter-assets-by-bitness'` alongside an architecture-anchored `--option assetRegex`. | In `nanolayer`, allow a single unambiguous `--asset-regex` match to bypass arch/bitness rejection (or treat bare `x86` as `x86_64` when no `x86_64`/`amd64` asset exists in the release). |
| **Multi-variant Linux libc & build-flavor assets (`musl` vs. `glibc`, `64bit`)** | Upstreams publish multiple Linux tarballs per architecture split by libc and build flavor, plus `64bit` naming (e.g., `ory-cli`, `ory-hydra`, `ory-kratos`, `ory-oathkeeper` shipping `-linux_sqlite_64bit.tar.gz` and `-linux_sqlite_libmusl_64bit.tar.gz`), causing ambiguous matches or musl/glibc runtime mismatches. | Detect Alpine via `[ -x "/sbin/apk" ]` in `install.sh` to pick `sqlite_libmusl` vs. `sqlite`, map `x86_64` -> `64bit` / `aarch64` -> `arm64`, and pass an anchored `--option assetRegex`. | Teach `nanolayer`'s `AssetResolver` to detect target libc (`musl` vs. `glibc`) for `libmusl`/`musl` tie-breaking, treat `64bit` as an `x86_64` alias, and apply deterministic build-flavor tie-breaking. |
| **Lexicographical semver comparison failing at patch `.10+`** | String-based version checks treat `"1.0.10"` as lower than `"1.0.9"` once features reach double-digit patch versions (e.g., `ory-*` bumping to `1.0.10`), causing false version-bump failures or skipped publishes. | Parse semver into integer tuples (`parse_semver` in `scripts/dag.py` and `dag.py check-pr-versions`) and enforce regression coverage (`1.0.10 > 1.0.9`) in `scripts/test_ci_tools.py`. | Standardize on numeric semver tuple comparison across all release-tag sorting, OCI tag lookups, and version-guard scripts. |
| **Removed `nanolayer` `apt` / `apt-get` CLI flags in `v0.7.0`** | `nanolayer install apt` and `nanolayer install apt-get` fail with a Typer CLI usage error when passed legacy `--clean-ppas`/`--no-clean-ppas` or `--preserve-apt-list`/`--no-preserve-apt-list` flags (e.g., `apt-packages`, `apt-get-packages`). | Pass only supported flags (`--ppas`, `--force-ppas-on-non-ubuntu` when `"true"`) before the positional `PACKAGES` argument in `install.sh`. | Keep backward-compatible no-op flags or clear deprecation warnings in `nanolayer` CLI when installer options are internalized. |
| **Per-feature test timeout on heavy multi-scenario toolchains** | Multi-scenario toolchain features (e.g., `haskell` installing GHC + Cabal + HLS + Stack twice) exceed the 15-minute `timeout` wrapper even when installation succeeds. | Raise per-feature `timeout` in `.github/workflows/test.yml` to `60m` and disable redundant optional components (`installHLS`/`installStack`) in secondary scenarios like `test_libraries`. | Keep secondary test scenarios scoped to the option under test while reserving full default installs for the primary scenario. |
| **Stale/abandoned Launchpad PPAs on current Ubuntu LTS** | `nanolayer` `add_ppas` fails on `apt-get update -y` with exit code `100` when a PPA lacks a `Release` file for `base:ubuntu` (e.g., `ppa:neovim-ppa/stable` on Ubuntu 24.04+). | Use an actively maintained PPA (`ppa:git-core/ppa`) in `apt-packages` / `apt-get-packages` test scenarios and drop the stale PPA from `neovim-apt-get`. | Surface `apt-get update` stderr lines directly in `nanolayer` `InvokerException` so missing PPA `Release` files are immediately visible in CI annotations. |
| **Homebrew `brew extract` targeting `homebrew/cask`** | Versioned formula extraction in `homebrew-package` fails across `*-homebrew` features (e.g., `btop-homebrew`, `curl-homebrew`, `ffmpeg-homebrew`, `mosh-homebrew`, `podman-homebrew`) with `Error: Cannot extract formula to homebrew/cask!`. | Repair `homebrew-package` versioned formula extraction to target a dedicated local tap and bypass `brew extract` when installing `latest`. | Validate the target tap before calling `brew extract` and skip extraction altogether for unversioned `latest` installs. |
| **SDKMAN missing JDK version or distro defaults** | SDKMAN-based features fail with `Version 8/11/17 not found` when their default `jdkVersion` / `jdkDistro` identifier is no longer published by SDKMAN (e.g., `ballerina-sdkman`, `concurnas-sdkman`, `flink-sdkman`, `karaf-sdkman`). | Set `jdkDistro` default to `tem` (Eclipse Temurin), update default JDK versions to active LTS releases, and unpin `ghcr.io/devcontainers/features/java` to major version `:1`. | Surface available `<version>-<distro>` candidates on `Version X not found` and support fallback LTS resolution in SDKMAN wrappers. |
| **Removed SDKMAN candidates & broken `asdf` plugins** | Features fail with `Stop! <name> is not a valid candidate.` (`cuba-sdkman`, `infrastructor-sdkman`) or broken plugin version/download scraping (`cue-asdf`, `mlton-asdf`, `peco-asdf`, `elasticsearch-asdf`). | Provide a final release via direct `gh-release` or `apt-get-packages` + tarball/zip fallback, then move the feature to `archive/src/` and `archive/test/`. | Extend `scripts/audit_upstreams.py` to check SDKMAN candidate availability and `asdf` plugin repo health alongside `gh-release` upstreams. |
| **Missing native build toolchains for `npm` (`node-gyp`) & `asdf` source builds** | Source-compiled installs fail with `npm error gyp ERR! not ok` (`bigcommerce-stencil-cli`, `n8n`, `tfcdk-cli`) or missing parser/compiler tools such as `configure: error: bison not found` (`postgres-asdf`). | Pre-install required native build dependencies via `apt-get-packages` (e.g., `build-essential`, `python3`, `bison`) in the feature's `install.sh`. | Expose an optional `buildDeps` parameter in `npm-package` and `asdf-package` installers to install and optionally prune build-time compilers/headers. |
| **Debian `trixie` (`base:debian` rollover) breaking distro checks & removed `apt` packages** | Rolling `base:debian` to `trixie` breaks upstream installers with strict codename allowlists (`localstack`: `Unsupported distribution version 'trixie'`) and features referencing removed `apt` packages (`mlocate-apt-get`, `neofetch`). | Pin test/feature images where upstream scripts lag behind `trixie`, migrate removed `apt` packages to supported replacements or direct-download fallbacks, and archive unmaintained tools. | Preserve `apt-get` stderr in `nanolayer` `InvokerException` output and warn when a base image codename is absent from an upstream installer's allowlist. |
| **`@devcontainers/cli` dependency resolution type error (`t.replace is not a function`)** | Container launch fails during `Resolving Feature dependencies` with `t.replace is not a function` (e.g., `porter`) when `dependsOn` or scenario option values have unexpected non-string types. | Audit `devcontainer-feature.json` (`dependsOn`) and `test/*/scenarios.json` option types to ensure string/schema compatibility with `@devcontainers/cli`. | Add `dependsOn` and option-value type validation to `scripts/dag.py validate` so malformed metadata fails fast before container builds. |
| **Unvalidated `workflow_dispatch` feature-name typos** | Manual release runs with misspelled feature inputs (`cue-sdkman`, `meson-asdk`, `rabitmq-asdf`, `suerbase-cli`) spawn matrix jobs that fail in ShellCheck with `src/<typo>/*.sh: openBinaryFile: does not exist`. | Validate `inputs.features` against existing `src/<feature>` directories in the workflow `plan` job and fail fast before launching test jobs. | Add a `--validate-features` check in `scripts/dag.py` that rejects unknown feature names and prints close-match suggestions. |
