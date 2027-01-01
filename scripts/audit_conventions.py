#!/usr/bin/env python3
"""Audit devcontainer features for convention compliance and retirable nanolayer workarounds."""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from dataclasses import asdict, dataclass
from typing import Any

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import audit_eol  # noqa: E402
import dag  # noqa: E402
import lint_shell  # noqa: E402
import sync_library_scripts  # noqa: E402

DEFAULT_NANOLAYER_VERSION = "v0.8.0"
UPSTREAM_TO_FAMILY: dict[str, str] = {
    "gh-release": "gh-release",
    "apt-get-packages": "apt-get",
    "homebrew-package": "homebrew",
    "npm-package": "npm",
    "pipx-package": "pipx",
    "asdf-package": "asdf",
    "sdkman": "sdkman",
    "bun-package": "bun",
    "uv-tool": "uv",
}
WAVE0_CORE_FEATURES: frozenset[str] = dag.WAVE0_BASE_FEATURES | frozenset({"bash-command"})

COMMENT_LINE_RE = re.compile(r"^\s*#.*$", re.MULTILINE)
ROOT_CHECK_BLOCK_RE = re.compile(
    r'if\s+\[\s*"\$\(id -u\)"\s*-ne\s*0\s*\];\s*then[\s\S]*?\bfi\b',
    re.MULTILINE,
)
BESPOKE_LOGIC_RE = re.compile(
    r"(?:^|[;\s|&])(?:curl|wget|tar|unzip|apt-get(?!-packages)|apk|dnf|yum|case|if|for|while|clean_download|updaterc)\b",
    re.MULTILINE,
)

KNOWN_EOL_RELEASES: dict[str, frozenset[str]] = {
    "debian": frozenset({"8", "9", "10", "11"}),
    "ubuntu": frozenset({"14.04", "16.04", "18.04", "20.04", "23.04", "23.10", "24.10"}),
    "alpine": frozenset({"3.14", "3.15", "3.16", "3.17", "3.18", "3.19"}),
}

JSONC_RE = re.compile(r'("(?:\\.|[^"\\])*")|//[^\r\n]*|/\*[\s\S]*?\*/')


@dataclass(frozen=True)
class WorkaroundRule:
    workaround_id: str
    description: str
    fixed_in: str  # "unreleased" or "vX.Y.Z"
    cleanup_action: str


WORKAROUND_RULES: tuple[WorkaroundRule, ...] = (
    WorkaroundRule(
        "NL-ARCH-X86",
        "Overrides nanolayer architecture/bitness asset filters",
        "v0.8.0",
        "Verify with gh-release --dry-run --json, then remove --no-filter-assets-by-architecture / --no-filter-assets-by-bitness override",
    ),
    WorkaroundRule(
        "NL-LIBC-MUSL",
        "Manual Alpine/musl libc or 64bit assetRegex branching",
        "v0.8.0",
        "Convert custom arch/libc shell block to standard gh-release",
    ),
    WorkaroundRule(
        "NL-COMPACT-ARCH",
        "Manual uname -m compact arch / _static assetRegex mapping",
        "v0.8.0",
        "Strip uname -m block and redundant assetRegex",
    ),
    WorkaroundRule(
        "NL-BUILD-DEPS",
        "Manual apt-get-packages native build toolchain alongside npm/asdf",
        "v0.8.0",
        "Replace manual install/purge & distro blocks with install pkg --ephemeral or Wave 0 buildDeps",
    ),
)


def _strip_standard_boilerplate(install_sh_text: str) -> str:
    cleaned = COMMENT_LINE_RE.sub("", install_sh_text)
    cleaned = ROOT_CHECK_BLOCK_RE.sub("", cleaned)
    return cleaned


def has_bespoke_shell_logic(install_sh_text: str) -> bool:
    """Return True if install.sh contains bespoke OS or package-manager shell logic."""
    return bool(BESPOKE_LOGIC_RE.search(_strip_standard_boilerplate(install_sh_text)))


def classify_feature(
    feat_name: str,
    node: dag.FeatureNode,
    install_sh_text: str,
) -> dict[str, str]:
    """Classify a feature into wave0-core, wrapper, hybrid, or standalone."""
    if feat_name in WAVE0_CORE_FEATURES:
        return {
            "feature": feat_name,
            "tier": "wave0-core",
            "family": UPSTREAM_TO_FAMILY.get(feat_name, feat_name),
        }

    uses_nanolayer = "ensure_nanolayer" in install_sh_text or "nanolayer" in install_sh_text
    stripped_sh = _strip_standard_boilerplate(install_sh_text)
    if len(node.deps) == 1 and node.deps[0] in UPSTREAM_TO_FAMILY and uses_nanolayer:
        if not has_bespoke_shell_logic(install_sh_text):
            return {
                "feature": feat_name,
                "tier": "wrapper",
                "family": UPSTREAM_TO_FAMILY[node.deps[0]],
            }

    if (
        feat_name.endswith("-sdkman")
        and node.deps == ("bash-command",)
        and uses_nanolayer
        and "sdk install" in stripped_sh
        and not has_bespoke_shell_logic(install_sh_text)
    ):
        return {
            "feature": feat_name,
            "tier": "wrapper",
            "family": "sdkman",
        }

    if uses_nanolayer or node.deps:
        return {
            "feature": feat_name,
            "tier": "hybrid",
            "family": ",".join(node.deps) if node.deps else "nanolayer",
        }

    return {"feature": feat_name, "tier": "standalone", "family": "none"}


def _ver_tuple(raw: str) -> tuple[int, int, int] | None:
    cleaned = raw.strip().lstrip("vV")
    if not dag.SEMVER_RE.match(cleaned):
        return None
    return dag.parse_semver(cleaned)


def is_ready_to_retire(fixed_in: str, current_nanolayer: str) -> bool:
    """Return True if fixed_in is a semver <= current_nanolayer."""
    fixed_t = _ver_tuple(fixed_in)
    curr_t = _ver_tuple(current_nanolayer)
    if fixed_t is None or curr_t is None:
        return False
    return fixed_t <= curr_t


def detect_workarounds(install_sh_text: str, current_nanolayer: str) -> list[dict[str, Any]]:
    """Detect NL-* workarounds present in an install.sh script."""
    found_ids: list[str] = []

    if (
        "--no-filter-assets-by-architecture" in install_sh_text
        or "--no-filter-assets-by-bitness" in install_sh_text
    ):
        found_ids.append("NL-ARCH-X86")

    if (
        ("/sbin/apk" in install_sh_text or "alpine" in install_sh_text.lower())
        and ("libmusl" in install_sh_text or "64bit" in install_sh_text)
        and "assetRegex" in install_sh_text
    ):
        found_ids.append("NL-LIBC-MUSL")

    if (
        "uname -m" in install_sh_text
        and "assetRegex" in install_sh_text
        and (
            "linuxamd64" in install_sh_text
            or "_static" in install_sh_text
            or "x86_64-unknown-linux" in install_sh_text
        )
    ):
        found_ids.append("NL-COMPACT-ARCH")

    if (
        "apt-get-packages" in install_sh_text
        and ("npm-package" in install_sh_text or "asdf-package" in install_sh_text)
        and (
            "build-essential" in install_sh_text
            or "bison" in install_sh_text
            or ("make" in install_sh_text and "g++" in install_sh_text)
        )
    ):
        found_ids.append("NL-BUILD-DEPS")

    rule_map = {r.workaround_id: r for r in WORKAROUND_RULES}
    results: list[dict[str, Any]] = []
    for wid in found_ids:
        rule = rule_map[wid]
        results.append(
            {
                "id": wid,
                "fixed_in": rule.fixed_in,
                "ready_to_retire": is_ready_to_retire(rule.fixed_in, current_nanolayer),
                "cleanup_action": rule.cleanup_action,
            }
        )
    return results


def _inspect_tests(
    root: pathlib.Path,
    feat_name: str,
    declared_options: list[str],
) -> tuple[int, list[str], list[str]]:
    """Return (scenario_count, eol_images, uncovered_options) for test/<feat_name>."""
    test_dir = root / "test" / feat_name
    if not test_dir.is_dir():
        return 0, [], list(declared_options)

    scenario_count = 0
    combined_text_parts: list[str] = []
    eol_images: set[str] = set()

    scen_path = test_dir / "scenarios.json"
    if scen_path.is_file():
        raw = scen_path.read_text(encoding="utf-8", errors="replace")
        combined_text_parts.append(raw)
        stripped = JSONC_RE.sub(lambda m: m.group(1) or "", raw)
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, dict):
                scenario_count = len(parsed)
        except json.JSONDecodeError:
            pass

    for sh_file in sorted(test_dir.glob("*.sh")):
        combined_text_parts.append(sh_file.read_text(encoding="utf-8", errors="replace"))

    combined = "\n".join(combined_text_parts)
    for product, pattern in audit_eol.DISTRO_TAG_PATTERNS:
        for match in pattern.finditer(combined):
            norm = audit_eol._normalize_release_id(product, match.group(1))
            if norm in KNOWN_EOL_RELEASES.get(product, frozenset()):
                eol_images.add(f"{product}:{norm}")

    uncovered: list[str] = []
    for opt in declared_options:
        if f'"{opt}"' not in combined and opt.upper() not in combined:
            uncovered.append(opt)

    return scenario_count, sorted(eol_images), uncovered


@dataclass(frozen=True)
class FeatureAuditReport:
    feature: str
    tier: str
    family: str
    version: str
    issues: list[str]
    warnings: list[str]
    workarounds: list[dict[str, Any]]
    scenario_count: int
    eol_images: list[str]
    uncovered_options: list[str]


def audit_features(
    root: pathlib.Path = pathlib.Path("."),
    *,
    src_root: pathlib.Path | None = None,
    features: list[str] | None = None,
    namespace: str = dag.DEFAULT_NAMESPACE,
    nanolayer_version: str = DEFAULT_NANOLAYER_VERSION,
    check_shellcheck: bool = False,
    shellcheck_bin: str | None = None,
) -> list[FeatureAuditReport]:
    """Audit selected (or all) features against repository conventions."""
    resolved_src = src_root if src_root is not None else root / "src"
    nodes = dag.load_features(resolved_src, namespace)

    if features:
        missing = [f for f in features if f not in nodes]
        if missing:
            raise ValueError(f"Unknown feature(s): {', '.join(missing)}")
        target_names = sorted(set(features))
    else:
        target_names = sorted(nodes)

    lib_src = root / "scripts" / "library_scripts.sh"
    canonical_lib: bytes | None = None
    if lib_src.is_file():
        canonical_lib = lib_src.read_bytes().replace(b"\r\n", b"\n")

    shell_findings_by_feat: dict[str, list[lint_shell.ShellFinding]] = {}
    if check_shellcheck and target_names:
        sc_report = lint_shell.lint_repository(
            root,
            src_root=resolved_src,
            features=target_names,
            scope="all",
            shellcheck_bin=shellcheck_bin,
        )
        for finding in sc_report.findings:
            if finding.feature:
                shell_findings_by_feat.setdefault(finding.feature, []).append(finding)

    reports: list[FeatureAuditReport] = []
    for name in target_names:
        node = nodes[name]
        meta_path = node.path / "devcontainer-feature.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        install_sh = node.path / "install.sh"
        sh_text = install_sh.read_text(encoding="utf-8", errors="replace") if install_sh.is_file() else ""

        cls = classify_feature(name, node, sh_text)
        issues: list[str] = []
        warnings: list[str] = []

        if node.feature_id != name:
            issues.append(f"id '{node.feature_id}' does not match directory '{name}'")
        if not dag.SEMVER_RE.match(node.version):
            issues.append(f"invalid semver '{node.version}'")

        for pin in node.pins:
            if pin.dependency in nodes and pin.pinned_version != nodes[pin.dependency].version:
                warnings.append(
                    f"pin drift: {pin.dependency}:{pin.pinned_version} != {nodes[pin.dependency].version}"
                )

        if node.nanolayer_version and node.nanolayer_version != nanolayer_version:
            warnings.append(
                f"nanolayer drift: {node.nanolayer_version} != {nanolayer_version}"
            )

        if canonical_lib is not None and sync_library_scripts.SOURCES_LIBRARY_RE.search(sh_text):
            lib_copy = node.path / "library_scripts.sh"
            if not lib_copy.is_file() or lib_copy.read_bytes() != canonical_lib:
                issues.append("library_scripts.sh out of sync with scripts/library_scripts.sh")

        workarounds = detect_workarounds(sh_text, nanolayer_version)
        for wa in workarounds:
            if wa["ready_to_retire"]:
                warnings.append(f"workaround {wa['id']} ready to retire ({wa['cleanup_action']})")

        options_dict = meta.get("options") if isinstance(meta.get("options"), dict) else {}
        declared_opts = sorted(str(k) for k in options_dict.keys())
        scenario_count, eol_images, uncovered_opts = _inspect_tests(root, name, declared_opts)
        if eol_images:
            issues.append(f"EOL test base image(s): {', '.join(eol_images)}")

        feat_sc = shell_findings_by_feat.get(name, [])
        if feat_sc:
            codes = ", ".join(sorted({f"SC{f.code}" for f in feat_sc}))
            issues.append(f"ShellCheck error(s): {len(feat_sc)} finding(s) ({codes})")

        reports.append(
            FeatureAuditReport(
                feature=name,
                tier=cls["tier"],
                family=cls["family"],
                version=node.version,
                issues=issues,
                warnings=warnings,
                workarounds=workarounds,
                scenario_count=scenario_count,
                eol_images=eol_images,
                uncovered_options=uncovered_opts,
            )
        )

    return reports


def format_markdown(reports: list[FeatureAuditReport]) -> str:
    issue_count = sum(1 for r in reports if r.issues)
    wa_count = sum(len(r.workarounds) for r in reports)
    retirable_count = sum(1 for r in reports for w in r.workarounds if w["ready_to_retire"])
    lines = [
        f"Audited **{len(reports)}** feature(s) — **{issue_count}** with issue(s), "
        f"**{wa_count}** active `NL-*` workaround(s) (**{retirable_count}** ready to retire).",
        "",
    ]
    notable = [r for r in reports if r.issues or r.warnings or r.workarounds]
    if notable:
        lines.extend(
            [
                "| Feature | Tier | Issues | Warnings / Workarounds | Scenarios |",
                "| :--- | :---: | :--- | :--- | :---: |",
            ]
        )
        for r in notable[:50]:
            wa_tags = [
                f"`{w['id']}`{' (retire)' if w['ready_to_retire'] else ''}" for w in r.workarounds
            ]
            warn_col = "; ".join(r.warnings + wa_tags) or "—"
            iss_col = "; ".join(r.issues) or "—"
            lines.append(
                f"| `{r.feature}` | `{r.tier}` | {iss_col} | {warn_col} | {r.scenario_count} |"
            )
        if len(notable) > 50:
            lines.append(f"| … | — | — | *{len(notable) - 50} more feature(s)* | — |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit devcontainer feature conventions and NL-* workarounds")
    parser.add_argument("features", nargs="*", help="Optional feature name(s) to audit (default: all)")
    parser.add_argument("--root", type=pathlib.Path, default=pathlib.Path("."))
    parser.add_argument("--src", type=pathlib.Path, default=None)
    parser.add_argument("--namespace", default=dag.DEFAULT_NAMESPACE)
    parser.add_argument("--nanolayer-version", default=DEFAULT_NANOLAYER_VERSION)
    parser.add_argument("--shellcheck", action="store_true", help="Include ShellCheck static analysis per feature")
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--fail-on-issues", action="store_true")
    args = parser.parse_args(argv)

    try:
        reports = audit_features(
            args.root,
            src_root=args.src,
            features=args.features or None,
            namespace=args.namespace,
            nanolayer_version=args.nanolayer_version,
            check_shellcheck=args.shellcheck,
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.as_json:
        payload = {
            "total": len(reports),
            "issue_count": sum(1 for r in reports if r.issues),
            "workaround_count": sum(len(r.workarounds) for r in reports),
            "retirable_workaround_count": sum(
                1 for r in reports for w in r.workarounds if w["ready_to_retire"]
            ),
            "reports": [asdict(r) for r in reports],
        }
        print(json.dumps(payload, indent=2))
    else:
        print(format_markdown(reports))

    if args.fail_on_issues and any(r.issues for r in reports):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
