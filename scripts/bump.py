#!/usr/bin/env python3
"""Bump Dev Container Feature semver versions by list, glob, or regex."""

from __future__ import annotations

import argparse
import collections
import fnmatch
import json
import pathlib
import re
import sys
from typing import Any

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import dag  # noqa: E402

TARGET_ROOTS = [pathlib.Path("src")]
VERSION_PATTERN = re.compile(r'("version"\s*:\s*")(\d+)\.(\d+)\.(\d+)(")')
LEVEL_ALIASES: dict[str, str] = {
    "patch": "patch",
    "fix": "patch",
    "minor": "minor",
    "major": "major",
}


def bump_semver_tuple(major: int, minor: int, patch: int, level: str = "patch") -> tuple[int, int, int]:
    """Increment a (major, minor, patch) tuple according to level."""
    canonical = LEVEL_ALIASES.get(level.lower().strip())
    if canonical == "major":
        return (major + 1, 0, 0)
    if canonical == "minor":
        return (major, minor + 1, 0)
    if canonical == "patch":
        return (major, minor, patch + 1)
    raise ValueError(f"Unsupported bump level: {level!r}")


def bump_match(match: re.Match[str], level: str = "patch") -> str:
    prefix, major, minor, patch, suffix = match.groups()
    new_maj, new_min, new_pat = bump_semver_tuple(int(major), int(minor), int(patch), level)
    return f"{prefix}{new_maj}.{new_min}.{new_pat}{suffix}"


def _split_csv(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


def _cascade_dependents_in_root(
    root: pathlib.Path,
    initial_bumps: dict[str, str],
    *,
    dry_run: bool = False,
    namespace: str = dag.DEFAULT_NAMESPACE,
) -> list[dict[str, str]]:
    """Update downstream internal pins and patch-bump dependents not already bumped."""
    if not initial_bumps or not root.is_dir():
        return []

    nodes = dag.load_features(root, namespace)
    effective_versions = {name: node.version for name, node in nodes.items()}
    effective_versions.update(initial_bumps)
    already_bumped = set(initial_bumps.keys())
    in_memory_sh: dict[pathlib.Path, str] = {}
    queue = collections.deque(sorted(k for k in initial_bumps if k in nodes))
    cascaded: list[dict[str, str]] = []

    while queue:
        upstream = queue.popleft()
        target_ver = effective_versions[upstream]
        pin_re = re.compile(
            rf"({re.escape(namespace)}/{re.escape(upstream)}:)[A-Za-z0-9_.-]+"
        )

        for dep_name, node in sorted(nodes.items()):
            if upstream not in node.deps:
                continue
            install_sh = node.path / "install.sh"
            if not install_sh.is_file():
                continue

            current_sh = in_memory_sh.get(install_sh)
            if current_sh is None:
                current_sh = install_sh.read_text(encoding="utf-8")
            new_sh = pin_re.sub(rf"\g<1>{target_ver}", current_sh)
            if new_sh == current_sh:
                continue

            in_memory_sh[install_sh] = new_sh
            if not dry_run:
                install_sh.write_text(new_sh.replace("\r\n", "\n"), encoding="utf-8", newline="\n")

            old_ver = effective_versions[dep_name]
            new_ver = old_ver
            if dep_name not in already_bumped:
                meta_path = node.path / "devcontainer-feature.json"
                original_meta = meta_path.read_text(encoding="utf-8")
                new_meta, count = VERSION_PATTERN.subn(
                    lambda m: bump_match(m, "patch"), original_meta, count=1
                )
                if count == 0:
                    raise ValueError(f"Could not bump version in {meta_path}")
                new_ver = str(json.loads(new_meta)["version"])
                effective_versions[dep_name] = new_ver
                already_bumped.add(dep_name)
                queue.append(dep_name)
                if not dry_run:
                    meta_path.write_text(new_meta.replace("\r\n", "\n"), encoding="utf-8", newline="\n")

            cascaded.append(
                {
                    "feature": dep_name,
                    "upstream": upstream,
                    "pinned_to": target_ver,
                    "old_version": old_ver,
                    "new_version": new_ver,
                }
            )

    return cascaded


def bump_features(
    roots: list[pathlib.Path],
    *,
    level: str = "patch",
    features: list[str] | None = None,
    globs: list[str] | None = None,
    regex: str | None = None,
    cascade: bool = False,
    dry_run: bool = False,
    namespace: str = dag.DEFAULT_NAMESPACE,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Bump matching features across roots and optionally cascade internal pins."""
    canonical_level = LEVEL_ALIASES.get(level.lower().strip())
    if not canonical_level:
        raise ValueError(f"Unsupported bump level: {level!r}")

    requested_features = set(features or [])
    glob_patterns = list(globs or [])
    regex_pat = re.compile(regex) if regex else None
    has_filter = bool(requested_features or glob_patterns or regex_pat)

    discovered: list[tuple[pathlib.Path, pathlib.Path, str, str, str]] = []
    known_names: set[str] = set()

    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("devcontainer-feature.json")):
            if not path.is_file():
                continue
            raw_text = path.read_text(encoding="utf-8")
            try:
                meta = json.loads(raw_text)
            except json.JSONDecodeError:
                meta = {}
            feat_dir = path.parent.name
            feat_id = str(meta.get("id") or feat_dir)
            known_names.add(feat_dir)
            known_names.add(feat_id)
            discovered.append((root, path, feat_dir, feat_id, raw_text))

    if requested_features:
        missing = sorted(requested_features - known_names)
        if missing:
            raise ValueError(f"Unknown feature(s): {', '.join(missing)}")

    bumped: list[dict[str, str]] = []
    bumped_by_root: dict[pathlib.Path, dict[str, str]] = collections.defaultdict(dict)

    for root, path, feat_dir, feat_id, original in discovered:
        if has_filter:
            matched = (
                feat_dir in requested_features
                or feat_id in requested_features
                or any(
                    fnmatch.fnmatchcase(feat_dir, pat) or fnmatch.fnmatchcase(feat_id, pat)
                    for pat in glob_patterns
                )
                or bool(regex_pat and (regex_pat.search(feat_dir) or regex_pat.search(feat_id)))
            )
            if not matched:
                continue

        ver_match = VERSION_PATTERN.search(original)
        if not ver_match:
            continue
        old_ver = f"{ver_match.group(2)}.{ver_match.group(3)}.{ver_match.group(4)}"
        updated, count = VERSION_PATTERN.subn(
            lambda m: bump_match(m, canonical_level), original, count=1
        )
        if count > 0 and updated != original:
            new_match = VERSION_PATTERN.search(updated)
            assert new_match is not None
            new_ver = f"{new_match.group(2)}.{new_match.group(3)}.{new_match.group(4)}"
            if not dry_run:
                path.write_text(updated.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
            bumped.append(
                {
                    "feature": feat_dir,
                    "id": feat_id,
                    "path": str(path),
                    "old_version": old_ver,
                    "new_version": new_ver,
                }
            )
            bumped_by_root[root][feat_dir] = new_ver

    cascaded: list[dict[str, str]] = []
    if cascade:
        for root, root_bumps in bumped_by_root.items():
            cascaded.extend(
                _cascade_dependents_in_root(
                    root, root_bumps, dry_run=dry_run, namespace=namespace
                )
            )

    return bumped, cascaded


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Increment Dev Container Feature versions by list, glob, or regex."
    )
    parser.add_argument(
        "--src",
        type=pathlib.Path,
        default=None,
        help="Optional feature root directory override (defaults to TARGET_ROOTS)",
    )
    parser.add_argument(
        "-l",
        "--level",
        choices=("patch", "fix", "minor", "major"),
        default="patch",
        help="Semver component to increment ('fix' is an alias for 'patch')",
    )
    parser.add_argument(
        "--features",
        default="",
        help="Comma-separated feature names to bump (e.g. 'act,opa')",
    )
    parser.add_argument(
        "--glob",
        default="",
        dest="glob_pattern",
        help="Comma-separated glob pattern(s) to match feature names (e.g. '*-sdkman')",
    )
    parser.add_argument(
        "--regex",
        default="",
        help="Python regular expression to match feature names (e.g. '^(jbang|kscript)-sdkman$')",
    )
    parser.add_argument(
        "--cascade",
        action="store_true",
        help="Update downstream internal pins and patch-bump direct dependents",
    )
    parser.add_argument(
        "--require-filter",
        action="store_true",
        help="Require at least one of --features, --glob, or --regex",
    )
    parser.add_argument(
        "--fail-on-empty",
        action="store_true",
        help="Exit with code 1 if no features matched",
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without writing files")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON summary")
    parser.add_argument("--namespace", default=dag.DEFAULT_NAMESPACE)

    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    canonical_level = LEVEL_ALIASES[args.level]
    features_list = _split_csv(args.features)
    globs_list = _split_csv(args.glob_pattern)
    regex_str = args.regex.strip() or None

    if args.require_filter and not (features_list or globs_list or regex_str):
        print(
            "ERROR: At least one filter (--features, --glob, or --regex) is required.",
            file=sys.stderr,
        )
        return 2

    if regex_str:
        try:
            re.compile(regex_str)
        except re.error as exc:
            hint = " (did you mean --glob?)" if regex_str.startswith("*") else ""
            print(f"ERROR: Invalid regular expression {regex_str!r}: {exc}{hint}", file=sys.stderr)
            return 2

    roots = [args.src] if args.src is not None else list(TARGET_ROOTS)

    try:
        bumped, cascaded = bump_features(
            roots,
            level=canonical_level,
            features=features_list,
            globs=globs_list,
            regex=regex_str,
            cascade=args.cascade,
            dry_run=args.dry_run,
            namespace=args.namespace,
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.as_json:
        payload: dict[str, Any] = {
            "level": canonical_level,
            "dry_run": args.dry_run,
            "bumped_count": len(bumped),
            "cascaded_count": len(cascaded),
            "bumped": bumped,
            "cascaded": cascaded,
        }
        print(json.dumps(payload, indent=2))
    else:
        for item in bumped:
            print(
                f"{item['path']}: incremented {canonical_level} version "
                f"({item['old_version']} -> {item['new_version']})"
            )
        for item in cascaded:
            print(
                f"{item['feature']}: cascaded {item['upstream']}:{item['pinned_to']} "
                f"({item['old_version']} -> {item['new_version']})"
            )
        if not bumped:
            print("No devcontainer-feature.json files with X.Y.Z versions were updated.")

    if args.fail_on_empty and not bumped:
        print("ERROR: Filter matched 0 features with X.Y.Z versions.", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
