#!/usr/bin/env python3
"""Scan devcontainer features for archived, deleted, or release-less GitHub upstreams."""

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
import urllib.request
from dataclasses import asdict, dataclass

REPO_OPTION_RE = re.compile(r"""--option\s+repo=['"]?([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)['"]?""")


@dataclass(frozen=True)
class UpstreamAuditResult:
    feature: str
    repo: str
    status: str  # OK, ARCHIVED, MISSING, NO_RELEASES, ERROR
    detail: str
    latest_tag: str = ""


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


def audit_single(feature: str, repo: str, token: str | None) -> UpstreamAuditResult:
    status, data = _gh_get(f"/repos/{repo}", token)
    if status == 404:
        return UpstreamAuditResult(feature, repo, "MISSING", "Repository returned HTTP 404")
    if status != 200 or not isinstance(data, dict):
        return UpstreamAuditResult(feature, repo, "ERROR", f"GitHub API HTTP {status}")
    if data.get("archived"):
        return UpstreamAuditResult(feature, repo, "ARCHIVED", "Upstream repository is archived")

    rel_status, rel_data = _gh_get(f"/repos/{repo}/releases/latest", token)
    if rel_status == 404:
        return UpstreamAuditResult(feature, repo, "NO_RELEASES", "No latest GitHub release found")
    if rel_status != 200 or not isinstance(rel_data, dict):
        return UpstreamAuditResult(feature, repo, "ERROR", f"Releases API HTTP {rel_status}")

    tag = str(rel_data.get("tag_name", ""))
    return UpstreamAuditResult(feature, repo, "OK", "Active", latest_tag=tag)


def audit_all(
    src_root: pathlib.Path = pathlib.Path("src"),
    max_workers: int = 8,
    token: str | None = None,
) -> list[UpstreamAuditResult]:
    repos = extract_upstream_repos(src_root)
    results: list[UpstreamAuditResult] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {
            pool.submit(audit_single, feat, repo, token): feat
            for feat, repo in repos.items()
        }
        for fut in concurrent.futures.as_completed(futures):
            results.append(fut.result())
    return sorted(results, key=lambda r: (r.status == "OK", r.status, r.feature))


def format_markdown(results: list[UpstreamAuditResult]) -> str:
    problems = [r for r in results if r.status != "OK"]
    lines = [
        f"Scanned **{len(results)}** upstream GitHub repositories — **{len(problems)}** issue(s) found.",
        "",
    ]
    if problems:
        lines.extend(
            [
                "| Feature | Upstream Repo | Status | Detail |",
                "| :--- | :--- | :---: | :--- |",
            ]
        )
        for r in problems:
            lines.append(f"| `{r.feature}` | `{r.repo}` | **{r.status}** | {r.detail} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit feature upstream GitHub repositories")
    parser.add_argument("--src", type=pathlib.Path, default=pathlib.Path("src"))
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--fail-on-issues", action="store_true")
    args = parser.parse_args(argv)

    token = _resolve_token()
    results = audit_all(args.src, max_workers=args.workers, token=token)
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
