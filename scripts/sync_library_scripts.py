#!/usr/bin/env python3
"""Sync or verify all library_scripts.sh copies against scripts/library_scripts.sh."""

from __future__ import annotations

import argparse
import pathlib
import re
import sys

DEFAULT_SOURCE = pathlib.Path("scripts") / "library_scripts.sh"
TARGET_GLOBS = (
    "templates/*/library_scripts.sh",
    "src/*/library_scripts.sh",
)
INSTALL_GLOBS = (
    "templates/*/install.sh",
    "src/*/install.sh",
)
SOURCES_LIBRARY_RE = re.compile(
    r"(?:^|[;\s])(?:\.|source)\s+[^\n#]*library_scripts\.sh(?:\s|$)",
    re.MULTILINE,
)


def find_targets(root: pathlib.Path, source: pathlib.Path) -> list[pathlib.Path]:
    resolved_source = source.resolve()
    seen: set[pathlib.Path] = set()
    targets: list[pathlib.Path] = []

    for pattern in TARGET_GLOBS:
        for path in sorted(root.glob(pattern)):
            resolved = path.resolve()
            if path.is_file() and resolved != resolved_source and resolved not in seen:
                seen.add(resolved)
                targets.append(path)

    for pattern in INSTALL_GLOBS:
        for install_sh in sorted(root.glob(pattern)):
            if not install_sh.is_file():
                continue
            text = install_sh.read_text(encoding="utf-8", errors="replace")
            if not SOURCES_LIBRARY_RE.search(text):
                continue
            candidate = install_sh.parent / "library_scripts.sh"
            resolved = candidate.resolve()
            if resolved != resolved_source and resolved not in seen:
                seen.add(resolved)
                targets.append(candidate)

    return targets


def sync_library_scripts(
    root: pathlib.Path = pathlib.Path("."),
    source: pathlib.Path | None = None,
    check: bool = False,
) -> tuple[list[pathlib.Path], int]:
    src_path = source if source is not None else root / DEFAULT_SOURCE
    raw_source = src_path.read_bytes()
    canonical_bytes = raw_source.replace(b"\r\n", b"\n")
    if not check and raw_source != canonical_bytes:
        src_path.write_bytes(canonical_bytes)

    targets = find_targets(root, src_path)

    drifted: list[pathlib.Path] = []
    for target in targets:
        if not target.is_file() or target.read_bytes() != canonical_bytes:
            drifted.append(target)
            if not check:
                target.write_bytes(canonical_bytes)
                try:
                    target.chmod(0o755)
                except OSError:
                    pass

    return drifted, len(targets)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sync or check all library_scripts.sh copies against the canonical template."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit non-zero if any target differs from scripts/library_scripts.sh without modifying files.",
    )
    parser.add_argument(
        "--root",
        type=pathlib.Path,
        default=pathlib.Path("."),
        help="Repository root directory (default: current directory).",
    )
    parser.add_argument(
        "--source",
        type=pathlib.Path,
        default=None,
        help="Path to canonical library_scripts.sh (default: <root>/scripts/library_scripts.sh).",
    )
    args = parser.parse_args(argv)

    src_path = args.source if args.source is not None else args.root / DEFAULT_SOURCE
    if not src_path.is_file():
        print(f"Error: canonical template not found: {src_path}", file=sys.stderr)
        return 2

    drifted, total = sync_library_scripts(root=args.root, source=src_path, check=args.check)

    if args.check:
        if drifted:
            print(f"Drift detected in {len(drifted)}/{total} library_scripts.sh files:", file=sys.stderr)
            for path in drifted[:20]:
                print(f"  - {path}", file=sys.stderr)
            if len(drifted) > 20:
                print(f"  ... and {len(drifted) - 20} more", file=sys.stderr)
            return 1
        print(f"OK: all {total} library_scripts.sh files match {src_path}.")
        return 0

    print(f"Updated {len(drifted)}/{total} library_scripts.sh files from {src_path}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
