#!/usr/bin/env python3
"""Scan devcontainer features for archived, deleted, deprecated, or missing upstreams across ecosystems."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import pathlib
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass

REPO_OPTION_RE = re.compile(r"""--option\s+repo=['"]?([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)['"]?""")
PACKAGE_OPTION_RE = re.compile(r"""--option\s+package=['"]?([^'"\s$]+)['"]?""")
CANDIDATE_OPTION_RE = re.compile(r"""--option\s+candidate=['"]?([A-Za-z0-9_.-]+)['"]?""")
PLUGIN_OPTION_RE = re.compile(r"""--option\s+plugin=['"]?([A-Za-z0-9_.-]+)['"]?""")
PLUGIN_REPO_RE = re.compile(r"""--option\s+pluginRepo=['"]?([^'"\s$]+)['"]?""")
GITHUB_URL_RE = re.compile(r"github\.com[:/]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$")


@dataclass(frozen=True)
class UpstreamTarget:
    feature: str
    ecosystem: str  # gh-release, sdkman, homebrew, npm, pipx, asdf
    identifier: str
    extra: str = ""


@dataclass(frozen=True)
class UpstreamAuditResult:
    feature: str
    repo: str
    status: str  # OK, ARCHIVED, MISSING, NO_RELEASES, DEPRECATED, DISABLED, YANKED, ERROR
    detail: str
    latest_tag: str = ""
    ecosystem: str = "gh-release"


def extract_upstream_repos(src_root: pathlib.Path = pathlib.Path("src")) -> dict[str, str]:
    """Map feature directory name -> GitHub owner/repo for features installing via gh-release."""
    repos: dict[str, str] = {}
    for feat_dir in sorted(p for p in src_root.iterdir() if p.is_dir()):
        install_sh = feat_dir / "install.sh"
        if not install_sh.is_file():
            continue
        text = install_sh.read_text(encoding="utf-8", errors="replace")
        match = REPO_OPTION_RE.search(text)
        if match:
            repos[feat_dir.name] = match.group(1)
    return repos


def extract_upstream_targets(
    src_root: pathlib.Path = pathlib.Path("src"),
    *,
    feature: str | None = None,
    ecosystem: str = "all",
) -> list[UpstreamTarget]:
    """Discover upstream package/repository targets across all supported ecosystems."""
    targets: list[UpstreamTarget] = []
    if feature:
        dirs = [src_root / feature] if (src_root / feature).is_dir() else []
    else:
        dirs = sorted(p for p in src_root.iterdir() if p.is_dir())

    for feat_dir in dirs:
        install_sh = feat_dir / "install.sh"
        if not install_sh.is_file():
            continue
        text = install_sh.read_text(encoding="utf-8", errors="replace")
        name = feat_dir.name

        gh_match = REPO_OPTION_RE.search(text)
        if gh_match and ecosystem in ("all", "gh-release"):
            targets.append(UpstreamTarget(name, "gh-release", gh_match.group(1)))
            continue

        if ("sdkman-package" in text or "/sdkman:" in text) and ecosystem in ("all", "sdkman"):
            candidates = [
                m.group(1)
                for m in CANDIDATE_OPTION_RE.finditer(text)
                if m.group(1).lower() != "none"
            ]
            if candidates:
                targets.append(UpstreamTarget(name, "sdkman", candidates[-1]))
                continue

        if "homebrew-package" in text and ecosystem in ("all", "homebrew"):
            pkg = PACKAGE_OPTION_RE.search(text)
            if pkg:
                targets.append(UpstreamTarget(name, "homebrew", pkg.group(1)))
                continue

        if "npm-package" in text and ecosystem in ("all", "npm"):
            pkg = PACKAGE_OPTION_RE.search(text)
            if pkg:
                targets.append(UpstreamTarget(name, "npm", pkg.group(1)))
                continue

        if "pipx-package" in text and ecosystem in ("all", "pipx"):
            pkg = PACKAGE_OPTION_RE.search(text)
            if pkg:
                targets.append(UpstreamTarget(name, "pipx", pkg.group(1)))
                continue

        if "asdf-package" in text and ecosystem in ("all", "asdf"):
            plug = PLUGIN_OPTION_RE.search(text)
            if plug:
                repo_m = PLUGIN_REPO_RE.search(text)
                targets.append(
                    UpstreamTarget(name, "asdf", plug.group(1), extra=repo_m.group(1) if repo_m else "")
                )
                continue

    return targets


def _resolve_token() -> str | None:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token
    try:
        out = subprocess.check_output(["gh", "auth", "token"], text=True, stderr=subprocess.DEVNULL).strip()
        return out or None
    except Exception:
        return None


def _gh_get(path: str, token: str | None) -> tuple[int, dict | None]:
    req = urllib.request.Request(
        f"https://api.github.com{path}",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "devcontainers-audit-upstreams"},
    )
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except Exception:
        return 0, None


def _http_get_json(url: str) -> tuple[int, dict | None]:
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "devcontainers-audit-upstreams"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except Exception:
        return 0, None


def _http_get_text(url: str) -> tuple[int, str]:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "devcontainers-audit-upstreams"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except Exception:
        return 0, ""


def fetch_sdkman_candidates() -> set[str] | None:
    status, text = _http_get_text("https://api.sdkman.io/2/candidates/all")
    if status != 200 or not text.strip():
        return None
    return {item.strip() for item in text.split(",") if item.strip()}


def _normalize_npm_package(identifier: str) -> str:
    """Strip any trailing @version or @dist-tag specifier while preserving @scope/name."""
    if identifier.startswith("@"):
        slash_idx = identifier.find("/")
        if slash_idx != -1:
            at_idx = identifier.find("@", slash_idx + 1)
            if at_idx != -1:
                return identifier[:at_idx]
        return identifier
    return identifier.split("@", 1)[0]


def _resolve_homebrew_alias(formula: str) -> str | None:
    """Resolve a Homebrew Core formula alias or rename to its canonical formula name."""
    encoded = urllib.parse.quote(formula, safe="")
    status, text = _http_get_text(
        f"https://raw.githubusercontent.com/Homebrew/homebrew-core/HEAD/Aliases/{encoded}"
    )
    if status == 200 and text.strip():
        target = text.strip().splitlines()[0].strip()
        if target.endswith(".rb"):
            canonical = target.rsplit("/", 1)[-1].removesuffix(".rb")
            if canonical and canonical != formula:
                return canonical

    ren_status, renames = _http_get_json(
        "https://raw.githubusercontent.com/Homebrew/homebrew-core/HEAD/formula_renames.json"
    )
    if ren_status == 200 and isinstance(renames, dict):
        canonical = renames.get(formula)
        if isinstance(canonical, str) and canonical and canonical != formula:
            return canonical

    return None


def audit_single(feature: str, repo: str, token: str | None) -> UpstreamAuditResult:
    status, data = _gh_get(f"/repos/{repo}", token)
    if status == 404:
        return UpstreamAuditResult(feature, repo, "MISSING", "Repository returned HTTP 404", ecosystem="gh-release")
    if status != 200 or not isinstance(data, dict):
        return UpstreamAuditResult(feature, repo, "ERROR", f"GitHub API HTTP {status}", ecosystem="gh-release")
    if data.get("archived"):
        return UpstreamAuditResult(feature, repo, "ARCHIVED", "Upstream repository is archived", ecosystem="gh-release")

    rel_status, rel_data = _gh_get(f"/repos/{repo}/releases/latest", token)
    if rel_status == 404:
        return UpstreamAuditResult(feature, repo, "NO_RELEASES", "No latest GitHub release found", ecosystem="gh-release")
    if rel_status != 200 or not isinstance(rel_data, dict):
        return UpstreamAuditResult(feature, repo, "ERROR", f"Releases API HTTP {rel_status}", ecosystem="gh-release")

    tag = str(rel_data.get("tag_name", ""))
    return UpstreamAuditResult(feature, repo, "OK", "Active", latest_tag=tag, ecosystem="gh-release")


def audit_target(
    target: UpstreamTarget,
    token: str | None,
    *,
    sdkman_candidates: set[str] | None = None,
) -> UpstreamAuditResult:
    if target.ecosystem == "gh-release":
        return audit_single(target.feature, target.identifier, token)

    if target.ecosystem == "sdkman":
        candidates = sdkman_candidates if sdkman_candidates is not None else fetch_sdkman_candidates()
        if candidates is None:
            return UpstreamAuditResult(
                target.feature, target.identifier, "ERROR", "Failed to query SDKMAN candidate index", ecosystem="sdkman"
            )
        if target.identifier in candidates:
            return UpstreamAuditResult(target.feature, target.identifier, "OK", "Active candidate", ecosystem="sdkman")
        return UpstreamAuditResult(
            target.feature, target.identifier, "MISSING", "Candidate not found in SDKMAN index", ecosystem="sdkman"
        )

    if target.ecosystem == "homebrew":
        formula = target.identifier.split("/")[-1]
        resolved_alias: str | None = None
        status, data = _http_get_json(f"https://formulae.brew.sh/api/formula/{urllib.parse.quote(formula, safe='')}.json")
        if status == 404:
            resolved_alias = _resolve_homebrew_alias(formula)
            if resolved_alias:
                status, data = _http_get_json(
                    f"https://formulae.brew.sh/api/formula/{urllib.parse.quote(resolved_alias, safe='')}.json"
                )
        if status == 404:
            return UpstreamAuditResult(
                target.feature, target.identifier, "MISSING", "Homebrew formula returned HTTP 404", ecosystem="homebrew"
            )
        if status != 200 or not isinstance(data, dict):
            return UpstreamAuditResult(
                target.feature, target.identifier, "ERROR", f"Homebrew API HTTP {status}", ecosystem="homebrew"
            )
        stable = str((data.get("versions") or {}).get("stable") or "")
        if data.get("disabled"):
            return UpstreamAuditResult(
                target.feature, target.identifier, "DISABLED", "Homebrew formula is disabled", latest_tag=stable, ecosystem="homebrew"
            )
        if data.get("deprecated"):
            return UpstreamAuditResult(
                target.feature, target.identifier, "DEPRECATED", "Homebrew formula is deprecated", latest_tag=stable, ecosystem="homebrew"
            )
        detail = f"Active (alias of {resolved_alias})" if resolved_alias else "Active"
        return UpstreamAuditResult(
            target.feature, target.identifier, "OK", detail, latest_tag=stable, ecosystem="homebrew"
        )

    if target.ecosystem == "npm":
        pkg_name = _normalize_npm_package(target.identifier)
        encoded = urllib.parse.quote(pkg_name, safe="@")
        status, data = _http_get_json(f"https://registry.npmjs.org/{encoded}/latest")
        if status == 404:
            return UpstreamAuditResult(
                target.feature, target.identifier, "MISSING", "npm package returned HTTP 404", ecosystem="npm"
            )
        if status != 200 or not isinstance(data, dict):
            return UpstreamAuditResult(
                target.feature, target.identifier, "ERROR", f"npm registry HTTP {status}", ecosystem="npm"
            )
        ver = str(data.get("version") or "")
        dep_msg = data.get("deprecated")
        if dep_msg:
            return UpstreamAuditResult(
                target.feature,
                target.identifier,
                "DEPRECATED",
                f"npm package deprecated: {str(dep_msg)[:80]}",
                latest_tag=ver,
                ecosystem="npm",
            )
        return UpstreamAuditResult(target.feature, target.identifier, "OK", "Active", latest_tag=ver, ecosystem="npm")

    if target.ecosystem == "pipx":
        pkg_name = target.identifier.split("[", 1)[0]
        status, data = _http_get_json(f"https://pypi.org/pypi/{urllib.parse.quote(pkg_name, safe='')}/json")
        if status == 404:
            return UpstreamAuditResult(
                target.feature, target.identifier, "MISSING", "PyPI package returned HTTP 404", ecosystem="pipx"
            )
        if status != 200 or not isinstance(data, dict):
            return UpstreamAuditResult(
                target.feature, target.identifier, "ERROR", f"PyPI API HTTP {status}", ecosystem="pipx"
            )
        ver = str((data.get("info") or {}).get("version") or "")
        urls = data.get("urls") or []
        if urls and all(isinstance(u, dict) and u.get("yanked") for u in urls):
            return UpstreamAuditResult(
                target.feature, target.identifier, "YANKED", "Latest PyPI release is yanked", latest_tag=ver, ecosystem="pipx"
            )
        return UpstreamAuditResult(target.feature, target.identifier, "OK", "Active", latest_tag=ver, ecosystem="pipx")

    if target.ecosystem == "asdf":
        repo_url = target.extra
        if not repo_url:
            reg_status, reg_text = _http_get_text(
                f"https://raw.githubusercontent.com/asdf-vm/asdf-plugins/master/plugins/{urllib.parse.quote(target.identifier, safe='')}"
            )
            if reg_status == 404:
                return UpstreamAuditResult(
                    target.feature, target.identifier, "MISSING", "Plugin not found in asdf-plugins registry", ecosystem="asdf"
                )
            if reg_status != 200:
                return UpstreamAuditResult(
                    target.feature, target.identifier, "ERROR", f"asdf-plugins lookup HTTP {reg_status}", ecosystem="asdf"
                )
            for line in reg_text.splitlines():
                if "=" in line:
                    _, val = line.split("=", 1)
                    repo_url = val.strip()
                    break

        gh_m = GITHUB_URL_RE.search(repo_url)
        if gh_m:
            slug = gh_m.group(1)
            status, data = _gh_get(f"/repos/{slug}", token)
            if status == 404:
                return UpstreamAuditResult(
                    target.feature, slug, "MISSING", "asdf plugin repository returned HTTP 404", ecosystem="asdf"
                )
            if status != 200 or not isinstance(data, dict):
                return UpstreamAuditResult(
                    target.feature, slug, "ERROR", f"GitHub API HTTP {status}", ecosystem="asdf"
                )
            if data.get("archived"):
                return UpstreamAuditResult(
                    target.feature, slug, "ARCHIVED", "asdf plugin repository is archived", ecosystem="asdf"
                )
            return UpstreamAuditResult(target.feature, slug, "OK", "Active plugin repo", ecosystem="asdf")

        return UpstreamAuditResult(
            target.feature, repo_url or target.identifier, "OK", "Plugin URL present", ecosystem="asdf"
        )

    return UpstreamAuditResult(
        target.feature, target.identifier, "ERROR", f"Unsupported ecosystem: {target.ecosystem}", ecosystem=target.ecosystem
    )


def audit_all(
    src_root: pathlib.Path = pathlib.Path("src"),
    max_workers: int = 8,
    token: str | None = None,
    *,
    feature: str | None = None,
    ecosystem: str = "all",
) -> list[UpstreamAuditResult]:
    targets = extract_upstream_targets(src_root, feature=feature, ecosystem=ecosystem)
    if not targets:
        return []
    sdkman_candidates = fetch_sdkman_candidates() if any(t.ecosystem == "sdkman" for t in targets) else None
    results: list[UpstreamAuditResult] = []
    workers = max(1, min(max_workers, len(targets)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(audit_target, target, token, sdkman_candidates=sdkman_candidates): target
            for target in targets
        }
        for fut in concurrent.futures.as_completed(futures):
            results.append(fut.result())
    return sorted(results, key=lambda r: (r.status == "OK", r.ecosystem, r.status, r.feature))


def format_markdown(results: list[UpstreamAuditResult]) -> str:
    problems = [r for r in results if r.status != "OK"]
    lines = [
        f"Scanned **{len(results)}** upstream targets — **{len(problems)}** issue(s) found.",
        "",
    ]
    if problems:
        lines.extend(
            [
                "| Feature | Ecosystem | Upstream | Status | Detail |",
                "| :--- | :---: | :--- | :---: | :--- |",
            ]
        )
        for r in problems:
            lines.append(f"| `{r.feature}` | `{r.ecosystem}` | `{r.repo}` | **{r.status}** | {r.detail} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit feature upstreams across ecosystems")
    parser.add_argument("--src", type=pathlib.Path, default=pathlib.Path("src"))
    parser.add_argument("--feature", default=None, help="Audit a single feature")
    parser.add_argument(
        "--ecosystem",
        default="all",
        choices=("all", "gh-release", "sdkman", "homebrew", "npm", "pipx", "asdf"),
        help="Limit audit to a specific ecosystem (default: all)",
    )
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--fail-on-issues", action="store_true")
    args = parser.parse_args(argv)

    token = _resolve_token()
    results = audit_all(
        args.src,
        max_workers=args.workers,
        token=token,
        feature=args.feature,
        ecosystem=args.ecosystem,
    )
    problems = [r for r in results if r.status != "OK"]

    if args.as_json:
        print(json.dumps([asdict(r) for r in results], indent=2))
    else:
        print(format_markdown(results))

    if args.fail_on_issues and problems:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
