#!/usr/bin/env python3
"""Relocate a retired feature to archive/ and sync MAINTAINING.md, README.md, and DAG Mermaid."""

from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import subprocess
import sys

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import audit_upstreams  # noqa: E402
import dag  # noqa: E402
import feature_status  # noqa: E402

ARCHIVED_HEADING = "#### Upstream Repository Archived"
REMOVED_HEADING = "#### Upstream Package-Manager Candidate / Plugin Removed or Broken (Fallback Final Build)"


def _move_dir(src: pathlib.Path, dst: pathlib.Path, root: pathlib.Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if (root / ".git").exists():
        res = subprocess.run(
            ["git", "-C", str(root), "mv", str(src.relative_to(root)), str(dst.relative_to(root))],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if res.returncode == 0:
            return
    shutil.move(str(src), str(dst))


def _append_maintaining_row(
    maintaining_path: pathlib.Path,
    feature: str,
    upstream: str,
    version: str,
    reason: str,
    category: str,
) -> bool:
    """Append an archival table row under the matching heading in MAINTAINING.md."""
    text = maintaining_path.read_text(encoding="utf-8")
    if f"| `{feature}` |" in text:
        return False

    heading = ARCHIVED_HEADING if category == "archived" else REMOVED_HEADING
    row = f"| `{feature}` | `{upstream}` | Archived | `{version}` | {reason} |"

    lines = text.splitlines()
    try:
        h_idx = next(i for i, ln in enumerate(lines) if ln.strip() == heading)
    except StopIteration as exc:
        raise ValueError(f"Could not find heading '{heading}' in {maintaining_path}") from exc

    insert_idx = h_idx + 1
    in_table = False
    while insert_idx < len(lines):
        stripped = lines[insert_idx].strip()
        if stripped.startswith("|"):
            in_table = True
            insert_idx += 1
        elif in_table:
            break
        else:
            insert_idx += 1

    lines.insert(insert_idx, row)
    maintaining_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return True


def archive_feature(
    feature: str,
    reason: str,
    *,
    root: pathlib.Path = pathlib.Path("."),
    upstream: str | None = None,
    category: str = "archived",
    dry_run: bool = False,
) -> dict[str, str]:
    """Archive a feature from src/<feature> (and test/<feature>) into archive/ and sync docs."""
    src_dir = root / "src" / feature
    if not src_dir.is_dir():
        raise FileNotFoundError(f"Feature directory not found: {src_dir}")

    meta_path = src_dir / "devcontainer-feature.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    version = str(meta.get("version") or "0.0.0")

    detected_upstream = upstream
    if not detected_upstream:
        targets = audit_upstreams.extract_upstream_targets(root / "src", feature=feature)
        detected_upstream = targets[0].identifier if targets else "n/a"

    archive_src = root / "archive" / "src" / feature
    if archive_src.exists():
        raise FileExistsError(f"Archive target already exists: {archive_src}")

    test_dir = root / "test" / feature
    archive_test = root / "archive" / "test" / feature

    if not dry_run:
        _move_dir(src_dir, archive_src, root)
        if test_dir.is_dir():
            _move_dir(test_dir, archive_test, root)

        maintaining = root / "MAINTAINING.md"
        if maintaining.is_file():
            _append_maintaining_row(maintaining, feature, detected_upstream, version, reason, category)

        nodes = dag.load_features(root / "src")
        readme = root / "README.md"
        if readme.is_file():
            feature_status.sync_readme(readme, nodes, check=False)
        if maintaining.is_file():
            dag.sync_mermaid_doc(maintaining, nodes, check=False)

    return {
        "feature": feature,
        "version": version,
        "upstream": detected_upstream,
        "category": category,
        "moved_test": str(test_dir.is_dir()),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Archive a devcontainer feature and sync repository docs")
    parser.add_argument("feature", help="Feature directory name under src/")
    parser.add_argument("--reason", required=True, help="Archival reason to record in MAINTAINING.md")
    parser.add_argument("--upstream", default=None, help="Explicit upstream repo/package identifier")
    parser.add_argument(
        "--category",
        default="archived",
        choices=("archived", "removed"),
        help="MAINTAINING.md table section (default: archived)",
    )
    parser.add_argument("--root", type=pathlib.Path, default=pathlib.Path("."))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    try:
        info = archive_feature(
            args.feature,
            args.reason,
            root=args.root,
            upstream=args.upstream,
            category=args.category,
            dry_run=args.dry_run,
        )
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    prefix = "[dry-run] " if args.dry_run else ""
    print(
        f"{prefix}Archived '{info['feature']}' (v{info['version']}, upstream: {info['upstream']}) "
        f"into archive/ and synced docs."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
