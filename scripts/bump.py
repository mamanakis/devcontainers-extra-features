#!/usr/bin/env python3
import pathlib
import re
import sys

TARGET_ROOTS = [pathlib.Path("src")]
#TARGET_ROOTS = [pathlib.Path("src"), pathlib.Path("archive/src")]
VERSION_PATTERN = re.compile(r'("version"\s*:\s*")(\d+)\.(\d+)\.(\d+)(")')


def bump_match(match: re.Match[str]) -> str:
    prefix, major, minor, patch, suffix = match.groups()
    new_patch = int(patch) + 1
    return f"{prefix}{major}.{minor}.{new_patch}{suffix}"


def main() -> int:
    dry_run = "--dry-run" in sys.argv
    updated_files = 0

    for root in TARGET_ROOTS:
        if not root.exists():
            continue

        for path in sorted(root.rglob("devcontainer-feature.json")):
            if not path.is_file():
                continue

            original = path.read_text(encoding="utf-8")
            updated, count = VERSION_PATTERN.subn(bump_match, original, count=1)

            if count > 0 and updated != original:
                updated_files += 1
                print(f"{path}: incremented patch version")
                if not dry_run:
                    path.write_text(updated, encoding="utf-8")

    if updated_files == 0:
        print("No devcontainer-feature.json files with X.Y.Z versions were updated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
