#!/usr/bin/env python3
"""Reusable CI test helper utilities extracted from .github/workflows/test.yml."""

from __future__ import annotations

import argparse
import glob
import json
import os
import pathlib
import re
import sys
from collections import defaultdict
from itertools import cycle
from typing import Any

MAX_BIN_NUM = 256

JSONC_RE = re.compile(r'("(?:\\.|[^"\\])*")|//[^\r\n]*|/\*[\s\S]*?\*/')
ANSI_ESCAPE_RE = re.compile(r"\x1b(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
ERR_PATTERN_RE = re.compile(
    r"(\btraceback\b|\berror\b|err!|\bexception\b|\bfatal\b|\bfailed\b|"
    r"http[/\s]+(?:401|403|429)|status\s+(?:401|403|429)|timed out|command failed)",
    re.IGNORECASE,
)
NOISE_PATTERN_RE = re.compile(r"sha256:[0-9a-f]{16,}")
BUILDKIT_HEADER_RE = re.compile(r"^\s*(?:\[[^\]]+\]\s*)?>\s+\[")
BUILDKIT_DIVIDER_RE = re.compile(r"^\s*(?:\[[^\]]+\]\s*)?-{6,}\s*$")
BUILDKIT_STEP_ERR_RE = re.compile(r"#\d+\s+ERROR:")
GENERIC_TRAILER_RE = re.compile(
    r"(ERROR:\s+failed to build|Command failed:\s+docker buildx|Failed to launch container|Exit code \d+)",
    re.IGNORECASE,
)
GROUP_ERR_RE = re.compile(
    r"(No such file or directory|http[/\s]+(?:401|403|429)|status\s+(?:401|403|429)|"
    r"timed out|Unable to locate package|E: |ERROR:|FATAL|Exception|command not found|SC\d{4})",
    re.IGNORECASE,
)
GROUP_PREFIX_RE = re.compile(r"^(?:\[[^\]]+\]\s*)?(?:#\d+\s+[\d.]+\s+)?")
TMP_PATH_RE = re.compile(r"/tmp/[A-Za-z0-9_.-]+")


def cycle_baskets(items: list[Any], max_baskets: int = MAX_BIN_NUM) -> list[list[Any]]:
    """Distribute items evenly across at most max_baskets bins."""
    if not items:
        return []
    if max_baskets <= 0:
        raise ValueError("max_baskets must be greater than 0")
    baskets: list[list[Any]] = [[] for _ in range(min(max_baskets, len(items)))]
    for item, basket in zip(items, cycle(baskets)):
        basket.append(item)
    return baskets


def bin_features(items: list[str], max_baskets: int = MAX_BIN_NUM) -> list[str]:
    """Return comma-separated matrix bin strings for a feature list."""
    return [",".join(str(v) for v in values) for values in cycle_baskets(items, max_baskets)]


def inject_token_env(mode: str, paths: list[pathlib.Path], token: str | None) -> int:
    """Transiently inject GITHUB_TOKEN and GH_TOKEN into feature or scenario containerEnv."""
    if not token:
        return 0
    modified = 0
    for path in paths:
        if not path.is_file():
            continue
        raw_text = JSONC_RE.sub(lambda m: m.group(1) or "", path.read_text(encoding="utf-8"))
        data = json.loads(raw_text)
        if not isinstance(data, dict):
            continue
        if mode == "feature":
            c_env = data.setdefault("containerEnv", {})
            c_env.setdefault("GITHUB_TOKEN", token)
            c_env.setdefault("GH_TOKEN", token)
        elif mode == "scenarios":
            for cfg in data.values():
                if isinstance(cfg, dict):
                    c_env = cfg.setdefault("containerEnv", {})
                    c_env.setdefault("GITHUB_TOKEN", token)
                    c_env.setdefault("GH_TOKEN", token)
        else:
            raise ValueError(f"Unsupported inject mode: {mode}")
        path.write_text(json.dumps(data, indent=4) + "\n", encoding="utf-8")
        modified += 1
    return modified


def _read_clean_lines(path: pathlib.Path) -> list[str]:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return []
    return [ln for ln in ANSI_ESCAPE_RE.sub("", raw).splitlines() if ln.strip() and not NOISE_PATTERN_RE.search(ln)]


def slice_from_first_error(path: pathlib.Path) -> str:
    clean_lines = _read_clean_lines(path)
    if not clean_lines:
        return ""
    start_idx = 0
    for idx, line in enumerate(clean_lines):
        if ERR_PATTERN_RE.search(line):
            start_idx = max(0, idx - 5)
            break
    else:
        start_idx = max(0, len(clean_lines) - 60)
    return "\n".join(clean_lines[start_idx : start_idx + 200]).strip()


def tail_error_excerpt(path: pathlib.Path) -> str:
    clean_lines = _read_clean_lines(path)
    if not clean_lines:
        return ""
    for idx in range(len(clean_lines) - 1, -1, -1):
        if BUILDKIT_HEADER_RE.search(clean_lines[idx]):
            end_idx = len(clean_lines)
            for j in range(idx + 1, len(clean_lines)):
                if BUILDKIT_DIVIDER_RE.search(clean_lines[j]):
                    end_idx = j
                    break
            block = clean_lines[idx + 1 : end_idx] if end_idx > idx + 1 else clean_lines[idx:end_idx]
            tb_idx = next(
                (k for k in range(len(block) - 1, -1, -1) if "Traceback (most recent call last):" in block[k]),
                None,
            )
            if tb_idx is not None:
                pre_tb = block[max(0, tb_idx - 16) : tb_idx]
                inv_line = [ln for ln in block[tb_idx:] if "Exception:" in ln or "Error:" in ln][-2:]
                return "\n".join(pre_tb + inv_line).strip()
            full_tb_idx = next(
                (k for k in range(idx - 1, -1, -1) if "Traceback (most recent call last):" in clean_lines[k]),
                None,
            )
            if full_tb_idx is not None:
                pre_tb = clean_lines[max(0, full_tb_idx - 16) : full_tb_idx]
                inv_line = [ln for ln in clean_lines[full_tb_idx:idx] if "Exception:" in ln or "Error:" in ln][-2:]
                return "\n".join(pre_tb + inv_line).strip()
            tail = block[-14:]
            apt_errs = [ln for ln in block[:-14] if re.search(r"(?:^|\s)(?:E:|Err:)", ln)][-4:]
            return "\n".join(apt_errs + tail).strip()
    for idx in range(len(clean_lines) - 1, -1, -1):
        if BUILDKIT_STEP_ERR_RE.search(clean_lines[idx]):
            return "\n".join(clean_lines[max(0, idx - 12) : idx + 1]).strip()
    for idx in range(len(clean_lines) - 1, -1, -1):
        if ERR_PATTERN_RE.search(clean_lines[idx]) and not GENERIC_TRAILER_RE.search(clean_lines[idx]):
            start_idx = max(0, idx - 6)
            return "\n".join(clean_lines[start_idx : idx + 8]).strip()
    return "\n".join(clean_lines[-12:]).strip()


def extract_error(
    feature: str,
    test_ok: bool,
    lint_ok: bool,
    test_log: pathlib.Path,
    lint_log: pathlib.Path,
    out_file: pathlib.Path,
) -> str:
    """Write expandable Markdown failure details and return an annotation-escaped excerpt."""
    sections: list[str] = []
    if not test_ok:
        snippet = slice_from_first_error(test_log)
        if snippet:
            sections.append(f"#### Devcontainer Test Error\n```text\n{snippet}\n```")
    if not lint_ok:
        snippet = slice_from_first_error(lint_log)
        if snippet:
            sections.append(f"#### ShellCheck Error\n```text\n{snippet}\n```")

    out_file.parent.mkdir(parents=True, exist_ok=True)
    with out_file.open("w", encoding="utf-8") as fh:
        fh.write(f"<details>\n<summary>❌ <b>{feature}</b> — Click to expand error log</summary>\n\n")
        fh.write("\n\n".join(sections))
        fh.write("\n\n</details>\n\n")

    excerpt_lines: list[str] = []
    for label, ok_flag, log_path in (("Test", test_ok, test_log), ("Lint", lint_ok, lint_log)):
        if not ok_flag:
            snippet = tail_error_excerpt(log_path)
            if snippet:
                excerpt_lines.append(f"[{label}] " + snippet)
    excerpt = "\n".join(excerpt_lines).strip()
    if len(excerpt) > 1800:
        excerpt = "..." + excerpt[-1797:]
    return excerpt.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def collect_results(results_dir: pathlib.Path) -> tuple[list[str], list[str]]:
    """Collect sorted passed and failed feature names from row_*.md files."""
    passed: list[str] = []
    failed: list[str] = []
    for raw_path in sorted(glob.glob(str(results_dir / "row_*.md"))):
        name = os.path.basename(raw_path).removeprefix("row_").removesuffix(".md")
        text = pathlib.Path(raw_path).read_text(encoding="utf-8", errors="replace")
        if "**PASS**" in text:
            passed.append(name)
        elif "**FAIL**" in text:
            failed.append(name)
    return passed, failed


def format_skipped_table(items: list[dict[str, str]]) -> str:
    """Format skipped already-published features as a Markdown table."""
    if not items:
        return ""
    lines = [
        "",
        "### Skipped (Version Already Published on GHCR)",
        "Bump `version` in `devcontainer-feature.json` above the published version to trigger testing and publishing.",
        "",
        "| Feature | Local Version | Highest Published |",
        "| :--- | :---: | :---: |",
    ]
    for item in items:
        lines.append(f"| `{item['feature']}` | `{item['version']}` | `{item['published']}` |")
    return "\n".join(lines) + "\n"


def group_failures(fail_files: list[pathlib.Path]) -> str:
    """Group feature failure detail files by normalized error signature."""
    groups: dict[str, list[str]] = defaultdict(list)
    for path in sorted(fail_files):
        feature = path.name.removeprefix("fail_").removesuffix(".details")
        text = path.read_text(encoding="utf-8", errors="replace")
        reason = "Unclassified error (see details below)"
        for line in text.splitlines():
            if GROUP_ERR_RE.search(line):
                clean = GROUP_PREFIX_RE.sub("", line).strip()
                clean = TMP_PATH_RE.sub("/tmp/<tmp>", clean)
                clean = clean.replace("|", "\\|").replace("`", "'")
                if len(clean) > 120:
                    clean = clean[:117] + "..."
                reason = clean
                break
        groups[reason].append(f"`{feature}`")

    lines = [
        "",
        "### Failure Summary (Grouped by Root Cause)",
        "| Count | Error Signature | Affected Features |",
        "| :---: | :--- | :--- |",
    ]
    for reason, features in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        lines.append(f"| {len(features)} | `{reason}` | {', '.join(features)} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CI test workflow helper utilities")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_bin = sub.add_parser("bin", help="Bin a JSON feature array into matrix comma-separated strings")
    p_bin.add_argument("--max-bins", type=int, default=MAX_BIN_NUM)

    p_inj = sub.add_parser("inject-token", help="Inject GITHUB_TOKEN/GH_TOKEN into containerEnv")
    p_inj.add_argument("mode", choices=("feature", "scenarios"))
    p_inj.add_argument("paths", nargs="+", type=pathlib.Path)

    p_ext = sub.add_parser("extract-error", help="Extract failure log details and annotation excerpt")
    p_ext.add_argument("feature")
    p_ext.add_argument("test_ok")
    p_ext.add_argument("lint_ok")
    p_ext.add_argument("test_log", type=pathlib.Path)
    p_ext.add_argument("lint_log", type=pathlib.Path)
    p_ext.add_argument("out_file", type=pathlib.Path)

    p_col = sub.add_parser("collect-results", help="Emit passed_features and failed_features outputs")
    p_col.add_argument("results_dir", type=pathlib.Path)

    p_skip = sub.add_parser("format-skipped", help="Render skipped published features Markdown table")
    p_skip.add_argument("skipped_json")

    p_grp = sub.add_parser("group-failures", help="Group fail_*.details files by root cause")
    p_grp.add_argument("fail_files", nargs="+", type=pathlib.Path)

    args = parser.parse_args(argv)

    if args.cmd == "bin":
        raw = sys.stdin.read().strip()
        try:
            items = json.loads(raw) if raw else []
        except json.JSONDecodeError as exc:
            sys.stderr.write(f"ERROR: Failed to parse FEATURES_TO_TEST as JSON: {exc}\n")
            sys.stderr.write(f"Raw input (repr): {raw!r}\n")
            return 1
        sys.stdout.write(json.dumps(bin_features(items, args.max_bins)))
        return 0

    if args.cmd == "inject-token":
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        inject_token_env(args.mode, args.paths, token)
        return 0

    if args.cmd == "extract-error":
        excerpt = extract_error(
            args.feature,
            args.test_ok.lower() == "true",
            args.lint_ok.lower() == "true",
            args.test_log,
            args.lint_log,
            args.out_file,
        )
        print(excerpt)
        return 0

    if args.cmd == "collect-results":
        passed, failed = collect_results(args.results_dir)
        print(f"passed_features={json.dumps(passed)}")
        print(f"failed_features={json.dumps(failed)}")
        return 0

    if args.cmd == "format-skipped":
        items = json.loads(args.skipped_json)
        table = format_skipped_table(items)
        if table:
            sys.stdout.write(table)
        return 0

    if args.cmd == "group-failures":
        sys.stdout.write(group_failures(args.fail_files))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
