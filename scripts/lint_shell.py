#!/usr/bin/env python3
"""Run tiered ShellCheck static analysis across repository shell scripts."""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from typing import Any

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import dag  # noqa: E402

TEMPLATE_MARKER_RE = re.compile(r"\{\{-?.*?-?\}\}", flags=re.DOTALL)
BATCH_SIZE = 50


@dataclass(frozen=True)
class ShellTarget:
    path: pathlib.Path
    rel_path: str
    category: str  # "library" | "src" | "test"
    feature: str | None = None


@dataclass(frozen=True)
class ShellFinding:
    file: str
    feature: str | None
    category: str
    line: int
    column: int
    level: str
    code: int
    message: str


@dataclass(frozen=True)
class ShellLintReport:
    shellcheck_available: bool
    shellcheck_binary: str | None
    checked_files: int
    deduped_library_files: int
    findings: list[ShellFinding]


def find_shellcheck(explicit: str | None = None) -> str | None:
    """Locate the shellcheck executable."""
    if explicit:
        return explicit if shutil.which(explicit) or pathlib.Path(explicit).is_file() else None
    return shutil.which("shellcheck")


def is_template_script(path: pathlib.Path) -> bool:
    """Return True if path is an unrendered boilerplate/Go-template file."""
    if path.name.endswith(".tmpl"):
        return True
    if "templates" in path.parts:
        text = path.read_text(encoding="utf-8", errors="replace")
        if TEMPLATE_MARKER_RE.search(text):
            return True
    return False


def _rel_posix(path: pathlib.Path, root: pathlib.Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def collect_shell_targets(
    root: pathlib.Path = pathlib.Path("."),
    *,
    src_root: pathlib.Path | None = None,
    test_root: pathlib.Path | None = None,
    features: list[str] | None = None,
    scope: str = "all",
    changed_files: list[str] | None = None,
    dedupe_library: bool = True,
) -> tuple[list[ShellTarget], int]:
    """Collect shell scripts grouped into library, src, and test tiers."""
    if scope not in ("all", "library", "src", "test"):
        raise ValueError(f"Unsupported scope '{scope}'")

    resolved_src = src_root if src_root is not None else root / "src"
    resolved_test = test_root if test_root is not None else root / "test"

    requested: list[str] | None = None
    if features:
        requested = sorted({f.strip() for f in features if f.strip()})
        missing = [
            f
            for f in requested
            if not (resolved_src / f).is_dir() and not (resolved_test / f).is_dir()
        ]
        if missing:
            raise ValueError(f"Unknown feature(s): {', '.join(missing)}")

    canonical_lib = root / "scripts" / "library_scripts.sh"
    canonical_bytes = canonical_lib.read_bytes() if canonical_lib.is_file() else None

    targets: list[ShellTarget] = []
    library_checked = False
    deduped_count = 0

    if scope in ("all", "library") and requested is None:
        scripts_dir = root / "scripts"
        if scripts_dir.is_dir():
            for sh_path in sorted(scripts_dir.glob("*.sh")):
                if sh_path.is_file() and not is_template_script(sh_path):
                    targets.append(
                        ShellTarget(
                            path=sh_path,
                            rel_path=_rel_posix(sh_path, root),
                            category="library",
                        )
                    )
                    if sh_path.name == "library_scripts.sh":
                        library_checked = True

        tpl_dir = root / "templates"
        if tpl_dir.is_dir():
            for sh_path in sorted(tpl_dir.rglob("*.sh")):
                if sh_path.is_file() and not is_template_script(sh_path):
                    targets.append(
                        ShellTarget(
                            path=sh_path,
                            rel_path=_rel_posix(sh_path, root),
                            category="library",
                        )
                    )

    if scope in ("all", "src") and resolved_src.is_dir():
        feat_dirs = (
            [resolved_src / f for f in requested if (resolved_src / f).is_dir()]
            if requested is not None
            else [p for p in sorted(resolved_src.iterdir()) if p.is_dir()]
        )
        for feat_dir in feat_dirs:
            for sh_path in sorted(feat_dir.glob("*.sh")):
                if not sh_path.is_file() or is_template_script(sh_path):
                    continue
                if (
                    dedupe_library
                    and library_checked
                    and canonical_bytes is not None
                    and sh_path.name == "library_scripts.sh"
                    and sh_path.read_bytes() == canonical_bytes
                ):
                    deduped_count += 1
                    continue
                cat = "library" if sh_path.name == "library_scripts.sh" else "src"
                targets.append(
                    ShellTarget(
                        path=sh_path,
                        rel_path=_rel_posix(sh_path, root),
                        category=cat,
                        feature=feat_dir.name,
                    )
                )

    if scope in ("all", "test") and resolved_test.is_dir():
        feat_dirs = (
            [resolved_test / f for f in requested if (resolved_test / f).is_dir()]
            if requested is not None
            else [p for p in sorted(resolved_test.iterdir()) if p.is_dir()]
        )
        for feat_dir in feat_dirs:
            for sh_path in sorted(feat_dir.glob("*.sh")):
                if not sh_path.is_file() or is_template_script(sh_path):
                    continue
                targets.append(
                    ShellTarget(
                        path=sh_path,
                        rel_path=_rel_posix(sh_path, root),
                        category="test",
                        feature=feat_dir.name,
                    )
                )

    if changed_files is not None:
        changed_norm = {c.replace("\\", "/").lstrip("./") for c in changed_files}
        targets = [t for t in targets if t.rel_path in changed_norm]

    return targets, deduped_count


def _flags_for_category(category: str, severity_override: str | None = None) -> tuple[str, ...]:
    if category == "library":
        sev = severity_override or "warning"
        return (f"--severity={sev}",)
    if category == "src":
        sev = severity_override or "error"
        return (f"--severity={sev}", "-e", "SC2148")
    sev = severity_override or "error"
    return (f"--severity={sev}", "-e", "SC2148", "-e", "SC1091")


def lint_repository(
    root: pathlib.Path = pathlib.Path("."),
    *,
    src_root: pathlib.Path | None = None,
    test_root: pathlib.Path | None = None,
    features: list[str] | None = None,
    scope: str = "all",
    severity: str | None = None,
    changed_files: list[str] | None = None,
    dedupe_library: bool = True,
    shellcheck_bin: str | None = None,
) -> ShellLintReport:
    """Run ShellCheck across matching repository shell scripts."""
    targets, deduped_count = collect_shell_targets(
        root,
        src_root=src_root,
        test_root=test_root,
        features=features,
        scope=scope,
        changed_files=changed_files,
        dedupe_library=dedupe_library,
    )
    resolved_bin = find_shellcheck(shellcheck_bin)
    if resolved_bin is None:
        return ShellLintReport(
            shellcheck_available=False,
            shellcheck_binary=None,
            checked_files=0,
            deduped_library_files=deduped_count,
            findings=[],
        )

    grouped: dict[tuple[str, ...], list[ShellTarget]] = {}
    for target in targets:
        flags = _flags_for_category(target.category, severity)
        grouped.setdefault(flags, []).append(target)

    findings: list[ShellFinding] = []
    root_resolved = root.resolve()

    for flags, group_targets in grouped.items():
        for idx in range(0, len(group_targets), BATCH_SIZE):
            batch = group_targets[idx : idx + BATCH_SIZE]
            arg_map: dict[str, ShellTarget] = {}
            cli_paths: list[str] = []
            for t in batch:
                try:
                    cli_arg = t.path.resolve().relative_to(root_resolved).as_posix()
                except ValueError:
                    cli_arg = t.path.resolve().as_posix()
                cli_paths.append(cli_arg)
                arg_map[cli_arg] = t
                arg_map[t.path.resolve().as_posix()] = t
                arg_map[t.rel_path] = t

            proc = subprocess.run(
                [resolved_bin, "--format=json1", *flags, *cli_paths],
                cwd=str(root),
                capture_output=True,
                text=True,
                check=False,
            )

            try:
                payload = json.loads(proc.stdout) if proc.stdout.strip() else {"comments": []}
            except json.JSONDecodeError as exc:
                err_msg = proc.stderr.strip() or proc.stdout.strip() or str(exc)
                raise RuntimeError(f"shellcheck execution failed: {err_msg}") from exc

            if proc.returncode not in (0, 1) and not payload.get("comments"):
                err_msg = proc.stderr.strip() or f"exit code {proc.returncode}"
                raise RuntimeError(f"shellcheck failed: {err_msg}")

            for item in payload.get("comments", []):
                raw_file = str(item.get("file", "")).replace("\\", "/")
                matched = arg_map.get(raw_file)
                if matched is None:
                    matched = arg_map.get(raw_file.lstrip("./"))
                file_label = matched.rel_path if matched else raw_file
                findings.append(
                    ShellFinding(
                        file=file_label,
                        feature=matched.feature if matched else None,
                        category=matched.category if matched else "unknown",
                        line=int(item.get("line", 0)),
                        column=int(item.get("column", 0)),
                        level=str(item.get("level", "error")),
                        code=int(item.get("code", 0)),
                        message=str(item.get("message", "")).strip(),
                    )
                )

    findings.sort(key=lambda f: (f.file, f.line, f.column, f.code))
    return ShellLintReport(
        shellcheck_available=True,
        shellcheck_binary=resolved_bin,
        checked_files=len(targets),
        deduped_library_files=deduped_count,
        findings=findings,
    )


def format_markdown(report: ShellLintReport) -> str:
    """Render a concise Markdown summary suitable for GitHub step summaries and issues."""
    if not report.shellcheck_available:
        return "⚠️ `shellcheck` binary not found in `PATH`; static shell analysis was skipped."

    affected_features = sorted({f.feature for f in report.findings if f.feature})
    lines = [
        f"Checked **{report.checked_files}** shell script(s) "
        f"(+{report.deduped_library_files} byte-identical `library_scripts.sh` copy/copies) — "
        f"**{len(report.findings)}** finding(s) across **{len(affected_features)}** feature(s).",
    ]
    if report.findings:
        lines.extend(
            [
                "",
                "| File | Line | Level | Rule | Message |",
                "| :--- | :---: | :---: | :---: | :--- |",
            ]
        )
        for item in report.findings[:50]:
            msg = item.message.replace("|", "\\|")
            lines.append(
                f"| `{item.file}` | {item.line} | `{item.level}` | `SC{item.code}` | {msg} |"
            )
        if len(report.findings) > 50:
            lines.append(f"| … | — | — | — | *{len(report.findings) - 50} more finding(s)* |")
    return "\n".join(lines)


def _parse_feature_args(positional: list[str], csv_flag: str | None) -> list[str] | None:
    items: list[str] = []
    for raw in positional:
        items.extend(part.strip() for part in raw.split(",") if part.strip())
    if csv_flag:
        items.extend(part.strip() for part in csv_flag.split(",") if part.strip())
    return items or None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run tiered ShellCheck validation on repo shell scripts")
    parser.add_argument("features_pos", nargs="*", metavar="feature", help="Optional feature name(s)")
    parser.add_argument("--features", default=None, help="Optional comma-separated feature names")
    parser.add_argument("--root", type=pathlib.Path, default=pathlib.Path("."))
    parser.add_argument("--src", type=pathlib.Path, default=None, help="Optional override for src/ directory")
    parser.add_argument("--scope", choices=("all", "library", "src", "test"), default="all")
    parser.add_argument("--severity", choices=("error", "warning", "info", "style"), default=None)
    parser.add_argument("--changed-base", default=None, help="Only lint .sh files changed vs git base branch")
    parser.add_argument("--no-dedupe", action="store_true", help="Check all library_scripts.sh copies individually")
    parser.add_argument("--shellcheck-bin", default=None, help="Explicit path to shellcheck binary")
    parser.add_argument("--require-shellcheck", action="store_true", help="Exit 2 if shellcheck is not installed")
    parser.add_argument("--no-fail", action="store_true", help="Exit 0 even when findings are present")
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--markdown", action="store_true")
    args = parser.parse_args(argv)

    features = _parse_feature_args(args.features_pos, args.features)
    changed_files = dag.get_changed_files(args.changed_base) if args.changed_base else None

    try:
        report = lint_repository(
            args.root,
            src_root=args.src,
            features=features,
            scope=args.scope,
            severity=args.severity,
            changed_files=changed_files,
            dedupe_library=not args.no_dedupe,
            shellcheck_bin=args.shellcheck_bin,
        )
    except (ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.as_json:
        affected = sorted({f.feature for f in report.findings if f.feature})
        payload: dict[str, Any] = {
            "shellcheck_available": report.shellcheck_available,
            "checked_files": report.checked_files,
            "deduped_library_files": report.deduped_library_files,
            "finding_count": len(report.findings),
            "affected_feature_count": len(affected),
            "affected_features": affected,
            "findings": [asdict(f) for f in report.findings],
        }
        print(json.dumps(payload, indent=2))
    elif args.markdown:
        print(format_markdown(report))
    elif not report.shellcheck_available:
        print("WARNING: shellcheck binary not found in PATH.", file=sys.stderr)
    elif report.findings:
        for f in report.findings:
            print(f"{f.file}:{f.line}:{f.column}: {f.level}: {f.message} [SC{f.code}]")
    else:
        print(
            f"OK: {report.checked_files} shell script(s) passed ShellCheck "
            f"({report.deduped_library_files} synced library copy/copies deduplicated)."
        )

    if not report.shellcheck_available:
        return 2 if args.require_shellcheck else 0
    if report.findings and not args.no_fail:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
