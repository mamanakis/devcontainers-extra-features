#!/usr/bin/env python3
"""Generate minimum-runtime, non-EOL devcontainer feature test scenarios via orthogonal option packing."""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from typing import Any

DEFAULT_BASE_IMAGE = "mcr.microsoft.com/devcontainers/base:debian"
ALPINE_BASE_IMAGE = "mcr.microsoft.com/devcontainers/base:alpine"

HEAVY_SUBCOMPONENT_RE = re.compile(
    r"^install.*(?:hls|stack|docs|extras|language[-_]?server)",
    re.IGNORECASE,
)
ALPINE_BRANCH_RE = re.compile(
    r"(?:/sbin/apk|\bapk\b|libmusl|\bmusl\b|detect_libc|alpine-release)",
    re.IGNORECASE,
)
JSONC_RE = re.compile(r'("(?:\\.|[^"\\])*")|//[^\r\n]*|/\*[\s\S]*?\*/')


def _non_default_string_value(
    opt_name: str,
    opt_spec: dict[str, Any],
    pinned_version: str | None = None,
) -> str | None:
    default_val = str(opt_spec.get("default") or "")
    if opt_name.lower() == "version" and pinned_version:
        return pinned_version

    candidates = opt_spec.get("enum") or opt_spec.get("proposals") or []
    for cand in candidates:
        cand_s = str(cand).strip()
        if cand_s and cand_s != default_val and cand_s.lower() not in ("latest", "none"):
            return cand_s
    return None


def build_smart_scenarios(
    feat_name: str,
    meta: dict[str, Any],
    install_sh_text: str = "",
    *,
    base_image: str = DEFAULT_BASE_IMAGE,
    pinned_version: str | None = None,
) -> dict[str, Any]:
    """Synthesize minimum-runtime scenarios using orthogonal flag packing and branch splitting."""
    options = meta.get("options") if isinstance(meta.get("options"), dict) else {}
    packed_opts: dict[str, Any] = {}
    heavy_prune_opts: dict[str, bool] = {}
    enum_extra_branches: list[tuple[str, str]] = []

    for opt_name, raw_spec in sorted(options.items()):
        if not isinstance(raw_spec, dict):
            continue
        opt_type = str(raw_spec.get("type") or "string")
        default_val = raw_spec.get("default")

        if opt_type == "boolean":
            if HEAVY_SUBCOMPONENT_RE.match(opt_name) and default_val is True:
                heavy_prune_opts[opt_name] = False
                continue
            packed_opts[opt_name] = not bool(default_val)
            continue

        # String option
        enum_vals = raw_spec.get("enum")
        if isinstance(enum_vals, list) and len(enum_vals) >= 2:
            non_defaults = [
                str(v) for v in enum_vals if str(v) != str(default_val or "") and str(v).lower() != "none"
            ]
            if non_defaults:
                packed_opts[opt_name] = non_defaults[0]
                for extra_v in non_defaults[1:]:
                    enum_extra_branches.append((opt_name, extra_v))
            continue

        non_def = _non_default_string_value(opt_name, raw_spec, pinned_version=pinned_version)
        if non_def is not None:
            packed_opts[opt_name] = non_def

    scenarios: dict[str, Any] = {}

    if packed_opts:
        combined = dict(heavy_prune_opts)
        combined.update(packed_opts)
        scenarios["test_options_packed"] = {
            "image": base_image,
            "features": {feat_name: combined},
        }

    for opt_name, branch_val in enum_extra_branches:
        safe_val = re.sub(r"[^a-z0-9]+", "_", branch_val.lower()).strip("_") or "alt"
        scen_opts = dict(heavy_prune_opts)
        scen_opts[opt_name] = branch_val
        scenarios[f"test_{opt_name.lower()}_{safe_val}"] = {
            "image": base_image,
            "features": {feat_name: scen_opts},
        }

    if ALPINE_BRANCH_RE.search(install_sh_text):
        alpine_opts = dict(heavy_prune_opts)
        scenarios["test_alpine"] = {
            "image": ALPINE_BASE_IMAGE,
            "features": {feat_name: alpine_opts},
        }

    if not scenarios:
        scenarios["test_defaults_debian"] = {
            "image": base_image,
            "features": {feat_name: {}},
        }

    return scenarios


def render_test_script(
    feat_name: str,
    binary_name: str | None = None,
    scenario_opts: dict[str, Any] | None = None,
) -> str:
    """Render a minimal POSIX-friendly devcontainer test script."""
    cmd_name = binary_name or feat_name
    opt_comment = ""
    if scenario_opts:
        formatted = ", ".join(
            f"{k}={json.dumps(v)}" for k, v in sorted(scenario_opts.items())
        )
        opt_comment = f"# Options exercised: {formatted}\n\n"
    return (
        "#!/bin/bash\n"
        "set -e\n\n"
        "source dev-container-features-test-lib\n\n"
        f"{opt_comment}"
        f'check "{cmd_name} is installed" command -v {cmd_name}\n\n'
        "reportResults\n"
    )


def generate_for_feature(
    feat_name: str,
    *,
    root: pathlib.Path = pathlib.Path("."),
    base_image: str = DEFAULT_BASE_IMAGE,
    pinned_version: str | None = None,
    write: bool = False,
) -> tuple[dict[str, Any], list[pathlib.Path]]:
    """Generate smart scenarios for feat_name and optionally write files to test/<feat_name>/."""
    src_dir = root / "src" / feat_name
    meta_path = src_dir / "devcontainer-feature.json"
    if not meta_path.is_file():
        raise FileNotFoundError(f"Feature metadata not found: {meta_path}")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    install_sh = src_dir / "install.sh"
    sh_text = install_sh.read_text(encoding="utf-8", errors="replace") if install_sh.is_file() else ""

    scenarios = build_smart_scenarios(
        feat_name,
        meta,
        sh_text,
        base_image=base_image,
        pinned_version=pinned_version,
    )

    written: list[pathlib.Path] = []
    if write:
        test_dir = root / "test" / feat_name
        test_dir.mkdir(parents=True, exist_ok=True)
        scen_path = test_dir / "scenarios.json"
        scen_payload = (json.dumps(scenarios, indent=4) + "\n").encode("utf-8")
        if not scen_path.is_file() or scen_path.read_bytes() != scen_payload:
            scen_path.write_bytes(scen_payload)
            written.append(scen_path)

        binary_hint = None
        bin_match = re.search(r"""--option\s+binaryNames=['"]?([^'"\s]+)['"]?""", sh_text)
        if not bin_match:
            bin_match = re.search(
                r"""install\s+gh-release\s+\S+\s+['"]?([^'"\s]+)['"]?""",
                sh_text,
            )
        if bin_match:
            binary_hint = bin_match.group(1).split(",")[0].strip()

        baseline = test_dir / "test.sh"
        if not baseline.is_file():
            baseline.write_bytes(render_test_script(feat_name, binary_hint).encode("utf-8"))
            try:
                baseline.chmod(0o755)
            except OSError:
                pass
            written.append(baseline)

        for scen_name in sorted(scenarios):
            sh_path = test_dir / f"{scen_name}.sh"
            if not sh_path.is_file():
                feat_opts = (scenarios[scen_name].get("features") or {}).get(feat_name)
                scen_opts = feat_opts if isinstance(feat_opts, dict) and feat_opts else None
                sh_path.write_bytes(
                    render_test_script(feat_name, binary_hint, scenario_opts=scen_opts).encode(
                        "utf-8"
                    )
                )
                try:
                    sh_path.chmod(0o755)
                except OSError:
                    pass
                written.append(sh_path)

    return scenarios, written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate minimum-runtime feature test scenarios")
    parser.add_argument("feature", help="Feature directory name under src/")
    parser.add_argument("--root", type=pathlib.Path, default=pathlib.Path("."))
    parser.add_argument("--base-image", default=DEFAULT_BASE_IMAGE)
    parser.add_argument("--pinned-version", default=None, help="Specific non-latest version to pack")
    parser.add_argument("--write", action="store_true", help="Write scenarios.json and missing .sh scripts")
    parser.add_argument("--check", action="store_true", help="Exit 1 if existing scenarios.json differs")
    args = parser.parse_args(argv)

    try:
        scenarios, written = generate_for_feature(
            args.feature,
            root=args.root,
            base_image=args.base_image,
            pinned_version=args.pinned_version,
            write=args.write and not args.check,
        )
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.check:
        scen_path = args.root / "test" / args.feature / "scenarios.json"
        if not scen_path.is_file():
            print(f"ERROR: Missing {scen_path}", file=sys.stderr)
            return 1
        raw = JSONC_RE.sub(lambda m: m.group(1) or "", scen_path.read_text(encoding="utf-8"))
        existing = json.loads(raw)
        if existing != scenarios:
            print(f"DRIFT: {scen_path} differs from generated smart scenarios.", file=sys.stderr)
            return 1
        print(f"OK: {scen_path} matches generated smart scenarios ({len(scenarios)} scenario(s)).")
        return 0

    if args.write:
        print(f"Generated {len(scenarios)} scenario(s) for '{args.feature}' ({len(written)} file(s) written).")
    else:
        print(json.dumps(scenarios, indent=4))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
