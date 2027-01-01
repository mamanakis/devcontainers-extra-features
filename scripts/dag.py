#!/usr/bin/env python3
"""DAG wave orchestration, pin validation, version cascading, and OCI checks."""

from __future__ import annotations

import argparse
import base64
import concurrent.futures
import difflib
import http.client
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any, Callable

DEFAULT_NAMESPACE = "ghcr.io/mamanakis/devcontainers-features"
WAVE0_BASE_FEATURES = frozenset(
    {
        "gh-release",
        "apt-get-packages",
        "homebrew-package",
        "npm-package",
        "pipx-package",
        "asdf-package",
        "sdkman",
        "bun-package",
        "uv-tool",
    }
)
SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
VERSION_FIELD_RE = re.compile(r'("version"\s*:\s*")(\d+)\.(\d+)\.(\d+)(")')
NANOLAYER_VER_RE = re.compile(r'ensure_nanolayer\s+\S+\s+"?(v\d+\.\d+\.\d+)"?')
NANOLAYER_REPLACE_RE = re.compile(r'(ensure_nanolayer\s+\S+\s+"?)v\d+\.\d+\.\d+("?)')
JSONC_RE = re.compile(r'("(?:\\.|[^"\\])*")|//[^\r\n]*|/\*[\s\S]*?\*/')
DAG_BEGIN_MARKER = "<!-- BEGIN FEATURE DAG -->"
DAG_END_MARKER = "<!-- END FEATURE DAG -->"
_TRANSIENT_HTTP_CODES = frozenset({429, 500, 502, 503, 504})
_TRANSIENT_NET_ERRORS = (
    urllib.error.URLError,
    TimeoutError,
    OSError,
    http.client.HTTPException,
)


@dataclass(frozen=True)
class PinRef:
    dependency: str
    pinned_version: str
    source_file: str


@dataclass(frozen=True)
class FeatureNode:
    feature_id: str
    version: str
    path: pathlib.Path
    deps: tuple[str, ...]
    pins: tuple[PinRef, ...]
    nanolayer_version: str | None


def _internal_ref_pattern(namespace: str) -> re.Pattern[str]:
    escaped = re.escape(namespace)
    return re.compile(rf"{escaped}/([A-Za-z0-9_-]+)(?::([A-Za-z0-9_.-]+))?")


def load_features(
    src_root: pathlib.Path = pathlib.Path("src"),
    namespace: str = DEFAULT_NAMESPACE,
) -> dict[str, FeatureNode]:
    """Load all features under src_root and extract internal dependencies."""
    if not src_root.is_dir():
        raise FileNotFoundError(f"Source directory not found: {src_root}")

    ref_re = _internal_ref_pattern(namespace)
    feature_dirs = sorted(p for p in src_root.iterdir() if p.is_dir())
    known_ids = {p.name for p in feature_dirs}
    nodes: dict[str, FeatureNode] = {}

    for feat_dir in feature_dirs:
        meta_path = feat_dir / "devcontainer-feature.json"
        if not meta_path.is_file():
            raise ValueError(f"Missing devcontainer-feature.json in {feat_dir}")

        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        feat_id = str(meta.get("id", ""))
        version = str(meta.get("version", ""))

        deps: set[str] = set()
        pins: list[PinRef] = []
        nanolayer_ver: str | None = None

        for key in ("dependsOn", "installsAfter"):
            raw = meta.get(key)
            entries = raw.keys() if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
            for item in entries:
                if not isinstance(item, str):
                    continue
                for dep_id, ver in ref_re.findall(item):
                    if dep_id == feat_dir.name:
                        continue
                    deps.add(dep_id)
                    if ver:
                        pins.append(PinRef(dep_id, ver, str(meta_path)))

        install_sh = feat_dir / "install.sh"
        if install_sh.is_file():
            sh_text = install_sh.read_text(encoding="utf-8", errors="replace")
            nl_match = NANOLAYER_VER_RE.search(sh_text)
            if nl_match:
                nanolayer_ver = nl_match.group(1)
            for dep_id, ver in ref_re.findall(sh_text):
                if dep_id == feat_dir.name:
                    continue
                deps.add(dep_id)
                if ver:
                    pins.append(PinRef(dep_id, ver, str(install_sh)))

        # Keep unknown internal refs in deps so validate() can catch broken references
        _ = known_ids
        nodes[feat_dir.name] = FeatureNode(
            feature_id=feat_id,
            version=version,
            path=feat_dir,
            deps=tuple(sorted(deps)),
            pins=tuple(pins),
            nanolayer_version=nanolayer_ver,
        )

    return nodes


def compute_waves(nodes: dict[str, FeatureNode]) -> list[list[str]]:
    """Topologically sort features into deterministic dependency waves (Kahn's algorithm)."""
    in_degree: dict[str, int] = {name: 0 for name in nodes}
    dependents: dict[str, list[str]] = defaultdict(list)

    for name, node in nodes.items():
        for dep in node.deps:
            if dep not in nodes:
                raise ValueError(f"Feature '{name}' depends on unknown internal feature '{dep}'")
            in_degree[name] += 1
            dependents[dep].append(name)

    ready = sorted(name for name, deg in in_degree.items() if deg == 0)
    waves: list[list[str]] = []
    visited = 0

    while ready:
        waves.append(ready)
        visited += len(ready)
        next_ready: list[str] = []
        for current in ready:
            for child in dependents[current]:
                in_degree[child] -= 1
                if in_degree[child] == 0:
                    next_ready.append(child)
        ready = sorted(next_ready)

    if visited != len(nodes):
        cyclic = sorted(name for name, deg in in_degree.items() if deg > 0)
        raise ValueError(f"Cycle detected in feature dependency graph: {', '.join(cyclic)}")

    return waves


def expand_dependents(
    nodes: dict[str, FeatureNode],
    seeds: list[str],
    transitive: bool = False,
) -> list[str]:
    """Return seed features plus their direct (or transitive) downstream dependents."""
    rev: dict[str, list[str]] = defaultdict(list)
    for name, node in nodes.items():
        for dep in node.deps:
            rev[dep].append(name)

    selected = {s for s in seeds if s in nodes}
    queue = deque(sorted(selected))
    while queue:
        curr = queue.popleft()
        for child in sorted(rev.get(curr, [])):
            if child not in selected:
                selected.add(child)
                if transitive:
                    queue.append(child)
    return sorted(selected)


def select_canary_dependents(
    nodes: dict[str, FeatureNode],
    changed_features: list[str],
    *,
    max_per_upstream: int = 2,
    library_changed: bool = False,
) -> list[str]:
    """Select deterministic Wave 1 integration canaries for changed Wave 0 bases or library_scripts.sh."""
    if max_per_upstream <= 0:
        return []

    changed_set = {f for f in changed_features if f in nodes}
    rev: dict[str, list[str]] = defaultdict(list)
    for name, node in nodes.items():
        for dep in node.deps:
            rev[dep].append(name)

    def _pick_for_upstream(upstream: str, limit: int, exclude: set[str]) -> list[str]:
        candidates = [c for c in sorted(rev.get(upstream, [])) if c not in exclude]
        # Prefer single-dependency Wave 1 features for fast smoke tests
        single_dep = [c for c in candidates if len(nodes[c].deps) == 1]
        multi_dep = [c for c in candidates if len(nodes[c].deps) > 1]
        return (single_dep + multi_dep)[:limit]

    canaries: list[str] = []
    seen = set(changed_set)

    for feat in sorted(changed_set):
        if feat in WAVE0_BASE_FEATURES or (len(nodes[feat].deps) == 0 and rev.get(feat)):
            picked = _pick_for_upstream(feat, max_per_upstream, seen)
            canaries.extend(picked)
            seen.update(picked)

    if library_changed:
        lib_candidates: list[str] = []
        for name, node in sorted(nodes.items()):
            if name in seen:
                continue
            install_sh = node.path / "install.sh"
            if install_sh.is_file():
                text = install_sh.read_text(encoding="utf-8", errors="replace")
                if "library_scripts.sh" in text:
                    lib_candidates.append(name)
        wave1_lib = [c for c in lib_candidates if len(nodes[c].deps) == 1]
        other_lib = [c for c in lib_candidates if len(nodes[c].deps) != 1]
        for picked in (wave1_lib + other_lib)[:max_per_upstream]:
            canaries.append(picked)
            seen.add(picked)

    return sorted(canaries)


def get_changed_files(base_branch: str) -> list[str]:
    """Return files changed between origin/<base_branch> and HEAD."""
    for diff_range in (f"origin/{base_branch}...HEAD", f"origin/{base_branch}"):
        result = subprocess.run(
            ["git", "diff", "--name-only", diff_range],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if result.returncode == 0:
            return result.stdout.decode("utf-8").splitlines()
    raise RuntimeError(result.stderr.decode("utf-8").strip())


def get_version_from_branch(directory: str, branch: str) -> str | None:
    """Read 'version' from <directory>/devcontainer-feature.json in HEAD or origin/<branch>."""
    branch_ref = "HEAD" if branch == "HEAD" else f"origin/{branch}"
    result = subprocess.run(
        ["git", "show", f"{branch_ref}:{directory}/devcontainer-feature.json"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if result.returncode != 0:
        error_msg = result.stderr.decode("utf-8")
        if "fatal: path" in error_msg and (
            "exists on disk, but not in" in error_msg or "does not exist in" in error_msg
        ):
            return None
        raise RuntimeError(error_msg.strip())

    data = json.loads(result.stdout.decode("utf-8"))
    version = data.get("version")
    return str(version) if version is not None else None


def is_version_bump_required(directory: str, base_branch: str) -> bool:
    """Return True if a modified feature directory under src/ lacks a semver bump vs base_branch."""
    current_version = get_version_from_branch(directory, "HEAD")
    base_version = get_version_from_branch(directory, base_branch)

    if current_version is None:
        print(f"ℹ️ {directory} was removed, skipping version bump check")
        return False

    if base_version is None:
        print(f"ℹ️ {directory} is a new feature, skipping version bump check")
        return False

    if parse_semver(current_version) > parse_semver(base_version):
        print(
            f"✅ Version bump detected for {directory}. "
            f"Current version: {current_version}, Base version: {base_version}"
        )
        return False

    print(
        f"❗ Version bump required for {directory}. "
        f"Current version: {current_version}, Base version: {base_version}"
    )
    return True


def check_pr_version_bumps(base_branch: str) -> bool:
    """Check all changed src/<feature>/ directories against base_branch. Returns True if all pass."""
    changed_files = get_changed_files(base_branch)
    changed_dirs = sorted(
        {
            f"src/{parts[1]}"
            for f in changed_files
            if (parts := f.split("/")) and len(parts) >= 3 and parts[0] == "src"
        }
    )

    if not changed_dirs:
        print(f"ℹ️ No changed feature directories under src/ compared to origin/{base_branch}.")
        return True

    bump_required = False
    for directory in changed_dirs:
        if is_version_bump_required(directory, base_branch):
            bump_required = True
    return not bump_required


def chunk_features(features: list[str], batch_size: int) -> list[list[str]]:
    """Split a feature list into deterministic fixed-size batches."""
    if batch_size <= 0:
        raise ValueError("batch_size must be greater than 0")
    return [features[i : i + batch_size] for i in range(0, len(features), batch_size)]


def validate_feature_names(
    nodes: dict[str, FeatureNode],
    requested: list[str],
) -> list[str]:
    """Return error messages (with close-match suggestions) for any unknown feature names."""
    known = sorted(nodes.keys())
    errors: list[str] = []
    for name in requested:
        if name in nodes:
            continue
        matches = difflib.get_close_matches(name, known, n=3, cutoff=0.6)
        if matches:
            suggestions = ", ".join(matches)
            errors.append(f"Unknown feature '{name}'. Did you mean: {suggestions}?")
        else:
            errors.append(f"Unknown feature '{name}'.")
    return errors


def _validate_feature_schema(
    dir_name: str,
    node: FeatureNode,
    errors: list[str],
    test_root: pathlib.Path | None = None,
) -> None:
    """Type-check devcontainer-feature.json and optional test/<feature>/scenarios.json."""
    meta_path = node.path / "devcontainer-feature.json"
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"{dir_name}: invalid devcontainer-feature.json ({exc})")
        return

    if not isinstance(meta, dict):
        errors.append(f"{dir_name}: devcontainer-feature.json root must be a JSON object")
        return

    depends_on = meta.get("dependsOn")
    if depends_on is not None:
        if not isinstance(depends_on, dict):
            errors.append(f"{dir_name}: 'dependsOn' must be an object mapping feature IDs to option objects")
        else:
            for dep_key, dep_val in depends_on.items():
                if not isinstance(dep_key, str) or not isinstance(dep_val, dict):
                    errors.append(
                        f"{dir_name}: 'dependsOn[{dep_key!r}]' must be an object (found {type(dep_val).__name__})"
                    )
                else:
                    for opt_k, opt_v in dep_val.items():
                        if not isinstance(opt_v, (str, bool, int, float)):
                            errors.append(
                                f"{dir_name}: 'dependsOn[{dep_key!r}].{opt_k}' must be a primitive value "
                                f"(found {type(opt_v).__name__})"
                            )

    installs_after = meta.get("installsAfter")
    if installs_after is not None:
        if not isinstance(installs_after, list) or not all(isinstance(x, str) for x in installs_after):
            errors.append(f"{dir_name}: 'installsAfter' must be an array of strings")

    options = meta.get("options")
    if options is not None:
        if not isinstance(options, dict):
            errors.append(f"{dir_name}: 'options' must be an object")
        else:
            for opt_name, opt_spec in options.items():
                if not isinstance(opt_spec, dict):
                    errors.append(f"{dir_name}: option '{opt_name}' must be an object")
                    continue
                opt_type = opt_spec.get("type")
                if opt_type is not None and opt_type not in ("string", "boolean"):
                    errors.append(
                        f"{dir_name}: option '{opt_name}' has invalid type {opt_type!r} (expected 'string' or 'boolean')"
                    )
                if "default" in opt_spec:
                    default_val = opt_spec["default"]
                    if opt_type == "boolean" and not isinstance(default_val, bool):
                        errors.append(
                            f"{dir_name}: boolean option '{opt_name}' default must be a boolean "
                            f"(found {type(default_val).__name__})"
                        )
                    elif opt_type == "string" and not isinstance(default_val, str):
                        errors.append(
                            f"{dir_name}: string option '{opt_name}' default must be a string "
                            f"(found {type(default_val).__name__})"
                        )

    if test_root is not None:
        scen_path = test_root / dir_name / "scenarios.json"
        if scen_path.is_file():
            raw = JSONC_RE.sub(lambda m: m.group(1) or "", scen_path.read_text(encoding="utf-8"))
            try:
                scen_data = json.loads(raw)
            except json.JSONDecodeError as exc:
                errors.append(f"{dir_name}: invalid test/{dir_name}/scenarios.json ({exc})")
                return
            if not isinstance(scen_data, dict):
                errors.append(f"{dir_name}: scenarios.json root must be an object")
                return
            for scen_name, scen_cfg in scen_data.items():
                if not isinstance(scen_cfg, dict):
                    errors.append(f"{dir_name}: scenario '{scen_name}' must be an object")
                    continue
                feats = scen_cfg.get("features")
                if feats is not None:
                    if not isinstance(feats, dict):
                        errors.append(f"{dir_name}: scenario '{scen_name}' 'features' must be an object")
                        continue
                    for f_ref, f_opts in feats.items():
                        if isinstance(f_opts, dict):
                            for opt_k, opt_v in f_opts.items():
                                if not isinstance(opt_v, (str, bool, int, float)):
                                    errors.append(
                                        f"{dir_name}: scenario '{scen_name}' feature '{f_ref}' option "
                                        f"'{opt_k}' must be a primitive value (found {type(opt_v).__name__})"
                                    )
                        elif not isinstance(f_opts, (str, bool)):
                            errors.append(
                                f"{dir_name}: scenario '{scen_name}' feature '{f_ref}' config must be "
                                f"an object, string, or boolean (found {type(f_opts).__name__})"
                            )


def _mermaid_id(prefix: str, name: str) -> str:
    return f"{prefix}_{re.sub(r'[^A-Za-z0-9_]', '_', name)}"


def render_mermaid_section(nodes: dict[str, FeatureNode]) -> str:
    """Render an auto-generated, zero-tag Mermaid DAG overview and consumer index."""
    waves = compute_waves(nodes)
    wave_index: dict[str, int] = {}
    for idx, wave in enumerate(waves):
        for feat in wave:
            wave_index[feat] = idx

    rev: dict[str, list[str]] = defaultdict(list)
    for name, node in nodes.items():
        for dep in node.deps:
            rev[dep].append(name)
    for dep in rev:
        rev[dep].sort()

    wave0_roots = [f for f in waves[0] if rev.get(f)] if waves else []
    wave0_standalone = [f for f in waves[0] if not rev.get(f)] if waves else []
    intermediate_nodes = [
        f for idx, wave in enumerate(waves) if idx >= 1 for f in wave if rev.get(f)
    ]

    lines: list[str] = [
        DAG_BEGIN_MARKER,
        f"_Auto-generated from `src/*/devcontainer-feature.json` and `src/*/install.sh` "
        f"({len(nodes)} features across {len(waves)} wave(s)) via `python3 scripts/dag.py mermaid --sync`._",
        "",
        "### High-Level Wave Overview",
        "",
        "```mermaid",
        "flowchart LR",
        '    subgraph Wave0["Wave 0: Core Installer Features"]',
    ]

    for root in wave0_roots:
        nid = _mermaid_id("W0", root)
        lines.append(f'        {nid}["{root}"]')
    if wave0_standalone:
        lines.append(f'        W0_STANDALONE["Standalone Wave 0 ({len(wave0_standalone)} features)"]')
    lines.append("    end")

    if wave0_roots or intermediate_nodes:
        lines.append('    subgraph Wave1["Wave 1+: Consumer Features (Auto-Scanned)"]')
        for root in wave0_roots:
            cid = _mermaid_id("C", root)
            count = len(rev[root])
            suffix = "consumer" if count == 1 else "consumers"
            lines.append(f'        {cid}["{root}: {count} {suffix}"]')
        for inter in intermediate_nodes:
            iid = _mermaid_id("INT", inter)
            count = len(rev[inter])
            suffix = "consumer" if count == 1 else "consumers"
            lines.append(f'        {iid}["{inter} (Wave {wave_index[inter]}, {count} {suffix})"]')
        lines.append("    end")

        for root in wave0_roots:
            lines.append(f"    {_mermaid_id('W0', root)} --> {_mermaid_id('C', root)}")
        for inter in intermediate_nodes:
            iid = _mermaid_id("INT", inter)
            for dep in nodes[inter].deps:
                if dep in wave0_roots:
                    lines.append(f"    {_mermaid_id('W0', dep)} --> {iid}")
                elif dep in intermediate_nodes:
                    lines.append(f"    {_mermaid_id('INT', dep)} --> {iid}")

    lines.extend(["```", ""])

    complex_feats = sorted(
        name for name, node in nodes.items() if len(node.deps) >= 2 or wave_index.get(name, 0) >= 2
    )
    if complex_feats:
        lines.extend(
            [
                "### Multi-Hop & Multi-Dependency Subgraph",
                "",
                "```mermaid",
                "flowchart LR",
            ]
        )
        emitted_edges: set[tuple[str, str]] = set()
        queue = deque(complex_feats)
        visited: set[str] = set(complex_feats)
        while queue:
            curr = queue.popleft()
            for dep in nodes[curr].deps:
                edge = (dep, curr)
                if edge not in emitted_edges:
                    emitted_edges.add(edge)
                    lines.append(
                        f'    {_mermaid_id("N", dep)}["{dep}"] --> {_mermaid_id("N", curr)}["{curr}"]'
                    )
                if wave_index.get(dep, 0) >= 1 and dep not in visited:
                    visited.add(dep)
                    queue.append(dep)
        lines.extend(["```", ""])

    if wave0_roots:
        lines.append("### Wave 0 Consumer Breakdown")
        lines.append("")
        for root in sorted(wave0_roots, key=lambda r: (-len(rev[r]), r)):
            consumers = rev[root]
            lines.extend(
                [
                    "<details>",
                    f"<summary><b><code>{root}</code> consumers</b> ({len(consumers)})</summary>",
                    "",
                    ", ".join(f"`{c}`" for c in consumers),
                    "",
                    "</details>",
                    "",
                ]
            )

    lines.append(DAG_END_MARKER)
    return "\n".join(lines)


def sync_mermaid_doc(
    doc_path: pathlib.Path,
    nodes: dict[str, FeatureNode],
    check: bool = False,
) -> bool:
    """Sync the auto-generated DAG Mermaid section in doc_path. Returns True if already in sync."""
    original = doc_path.read_text(encoding="utf-8")
    section = render_mermaid_section(nodes)

    if DAG_BEGIN_MARKER in original and DAG_END_MARKER in original:
        pattern = re.compile(
            rf"{re.escape(DAG_BEGIN_MARKER)}.*?{re.escape(DAG_END_MARKER)}",
            re.DOTALL,
        )
        updated = pattern.sub(lambda _: section, original, count=1)
    else:
        sep = "" if original.endswith("\n") else "\n"
        updated = f"{original}{sep}\n## Feature Dependency Graph (DAG)\n\n{section}\n"

    in_sync = updated == original
    if not check and not in_sync:
        doc_path.write_text(updated, encoding="utf-8", newline="\n")
    return in_sync


def validate_graph(
    nodes: dict[str, FeatureNode],
    strict_pins: bool = False,
    strict_ids: bool = False,
    test_root: pathlib.Path | None = None,
) -> tuple[list[str], list[str]]:
    """Validate metadata, schema types, semver, DAG acyclicity, and internal pin alignment."""
    errors: list[str] = []
    warnings: list[str] = []

    for dir_name, node in sorted(nodes.items()):
        if not node.feature_id:
            errors.append(f"{dir_name}: missing 'id' in devcontainer-feature.json")
        elif node.feature_id != dir_name:
            msg = f"{dir_name}: id '{node.feature_id}' does not match directory name"
            if strict_ids:
                errors.append(msg)
            else:
                warnings.append(msg)
        if not SEMVER_RE.match(node.version):
            errors.append(f"{dir_name}: invalid semver version '{node.version}'")
        _validate_feature_schema(dir_name, node, errors, test_root=test_root)
        for dep in node.deps:
            if dep not in nodes:
                errors.append(f"{dir_name}: references unknown internal feature '{dep}'")
        for pin in node.pins:
            if pin.dependency not in nodes:
                continue
            upstream_ver = nodes[pin.dependency].version
            upstream_major = upstream_ver.split(".")[0]
            if pin.pinned_version == upstream_ver:
                continue
            if pin.pinned_version == upstream_major and not strict_pins:
                warnings.append(
                    f"{dir_name}: major-only pin {pin.dependency}:{pin.pinned_version} "
                    f"(upstream is {upstream_ver})"
                )
            else:
                msg = (
                    f"{dir_name}: pin {pin.dependency}:{pin.pinned_version} "
                    f"drifted from upstream {upstream_ver} ({pin.source_file})"
                )
                if strict_pins:
                    errors.append(msg)
                else:
                    warnings.append(msg)

    if not errors:
        try:
            compute_waves(nodes)
        except ValueError as exc:
            errors.append(str(exc))

    return errors, warnings


def cascade_upstream_pin(
    src_root: pathlib.Path,
    upstream_feature: str,
    namespace: str = DEFAULT_NAMESPACE,
    dry_run: bool = False,
) -> list[tuple[str, str, str]]:
    """Pin all direct dependents of upstream_feature to its exact version and bump their patch version."""
    nodes = load_features(src_root, namespace)
    if upstream_feature not in nodes:
        raise ValueError(f"Unknown upstream feature: {upstream_feature}")

    target_ver = nodes[upstream_feature].version
    pin_re = re.compile(
        rf"({re.escape(namespace)}/{re.escape(upstream_feature)}:)[A-Za-z0-9_.-]+"
    )
    updated: list[tuple[str, str, str]] = []

    for name, node in sorted(nodes.items()):
        if upstream_feature not in node.deps:
            continue
        install_sh = node.path / "install.sh"
        if not install_sh.is_file():
            continue
        original_sh = install_sh.read_text(encoding="utf-8")
        new_sh = pin_re.sub(rf"\g<1>{target_ver}", original_sh)
        if new_sh == original_sh:
            continue  # Already pinned to exact version (idempotent)

        meta_path = node.path / "devcontainer-feature.json"
        original_meta = meta_path.read_text(encoding="utf-8")

        def _bump(m: re.Match[str]) -> str:
            prefix, maj, minor, patch, suffix = m.groups()
            return f"{prefix}{maj}.{minor}.{int(patch) + 1}{suffix}"

        new_meta, count = VERSION_FIELD_RE.subn(_bump, original_meta, count=1)
        if count == 0:
            raise ValueError(f"Could not bump version in {meta_path}")

        old_ver = node.version
        new_ver = json.loads(new_meta)["version"]
        updated.append((name, old_ver, new_ver))

        if not dry_run:
            install_sh.write_text(new_sh.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
            meta_path.write_text(new_meta.replace("\r\n", "\n"), encoding="utf-8", newline="\n")

    return updated


def cascade_all_pins(
    src_root: pathlib.Path,
    namespace: str = DEFAULT_NAMESPACE,
    dry_run: bool = False,
) -> list[tuple[str, str, str]]:
    """Topologically align all internal feature pins across waves and bump modified features once."""
    nodes = load_features(src_root, namespace)
    waves = compute_waves(nodes)
    effective_versions: dict[str, str] = {name: node.version for name, node in nodes.items()}
    updated: list[tuple[str, str, str]] = []

    def _bump(m: re.Match[str]) -> str:
        prefix, maj, minor, patch, suffix = m.groups()
        return f"{prefix}{maj}.{minor}.{int(patch) + 1}{suffix}"

    for wave in waves[1:]:
        for name in wave:
            node = nodes[name]
            if not node.deps:
                continue

            install_sh = node.path / "install.sh"
            original_sh = install_sh.read_text(encoding="utf-8") if install_sh.is_file() else ""
            new_sh = original_sh

            meta_path = node.path / "devcontainer-feature.json"
            original_meta = meta_path.read_text(encoding="utf-8")
            new_meta = original_meta

            for dep in node.deps:
                if dep not in effective_versions:
                    continue
                target_ver = effective_versions[dep]
                pin_re = re.compile(
                    rf"({re.escape(namespace)}/{re.escape(dep)}:)[A-Za-z0-9_.-]+"
                )
                if new_sh:
                    new_sh = pin_re.sub(rf"\g<1>{target_ver}", new_sh)
                new_meta = pin_re.sub(rf"\g<1>{target_ver}", new_meta)

            if new_sh == original_sh and new_meta == original_meta:
                continue

            bumped_meta, count = VERSION_FIELD_RE.subn(_bump, new_meta, count=1)
            if count == 0:
                raise ValueError(f"Could not bump version in {meta_path}")

            old_ver = effective_versions[name]
            new_ver = str(json.loads(bumped_meta)["version"])
            effective_versions[name] = new_ver
            updated.append((name, old_ver, new_ver))

            if not dry_run:
                if install_sh.is_file() and new_sh != original_sh:
                    install_sh.write_text(
                        new_sh.replace("\r\n", "\n"), encoding="utf-8", newline="\n"
                    )
                meta_path.write_text(
                    bumped_meta.replace("\r\n", "\n"), encoding="utf-8", newline="\n"
                )

    return sorted(updated, key=lambda item: item[0])


def bump_nanolayer_version(
    src_root: pathlib.Path,
    target_version: str,
    *,
    wave: int | None = None,
    cascade: bool = False,
    templates_root: pathlib.Path | None = None,
    namespace: str = DEFAULT_NAMESPACE,
    dry_run: bool = False,
) -> list[tuple[str, str, str]]:
    """Repin ensure_nanolayer to target_version, optionally cascading internal pins in one patch bump."""
    norm_ver = target_version.strip()
    if SEMVER_RE.match(norm_ver):
        norm_ver = f"v{norm_ver}"
    if not re.fullmatch(r"v\d+\.\d+\.\d+", norm_ver):
        raise ValueError(f"Invalid nanolayer version {target_version!r}: expected 'vX.Y.Z'")

    nodes = load_features(src_root, namespace)
    waves = compute_waves(nodes)
    if wave is not None:
        if not (0 <= wave < len(waves)):
            raise ValueError(f"Wave {wave} out of range (0..{len(waves) - 1})")
        selected_waves = [waves[wave]]
    else:
        selected_waves = waves

    effective_versions: dict[str, str] = {name: node.version for name, node in nodes.items()}
    updated: list[tuple[str, str, str]] = []

    def _bump(m: re.Match[str]) -> str:
        prefix, maj, minor, patch, suffix = m.groups()
        return f"{prefix}{maj}.{minor}.{int(patch) + 1}{suffix}"

    for wave_feats in selected_waves:
        for name in wave_feats:
            node = nodes[name]
            install_sh = node.path / "install.sh"
            original_sh = install_sh.read_text(encoding="utf-8") if install_sh.is_file() else ""
            new_sh = NANOLAYER_REPLACE_RE.sub(rf"\g<1>{norm_ver}\g<2>", original_sh) if original_sh else ""

            meta_path = node.path / "devcontainer-feature.json"
            original_meta = meta_path.read_text(encoding="utf-8")
            new_meta = original_meta

            if cascade and node.deps:
                for dep in node.deps:
                    if dep not in effective_versions:
                        continue
                    dep_ver = effective_versions[dep]
                    pin_re = re.compile(
                        rf"({re.escape(namespace)}/{re.escape(dep)}:)[A-Za-z0-9_.-]+"
                    )
                    if new_sh:
                        new_sh = pin_re.sub(rf"\g<1>{dep_ver}", new_sh)
                    new_meta = pin_re.sub(rf"\g<1>{dep_ver}", new_meta)

            if new_sh == original_sh and new_meta == original_meta:
                continue

            bumped_meta, count = VERSION_FIELD_RE.subn(_bump, new_meta, count=1)
            if count == 0:
                raise ValueError(f"Could not bump version in {meta_path}")

            old_ver = effective_versions[name]
            new_ver = str(json.loads(bumped_meta)["version"])
            effective_versions[name] = new_ver
            updated.append((name, old_ver, new_ver))

            if not dry_run:
                if install_sh.is_file() and new_sh != original_sh:
                    install_sh.write_text(
                        new_sh.replace("\r\n", "\n"), encoding="utf-8", newline="\n"
                    )
                meta_path.write_text(
                    bumped_meta.replace("\r\n", "\n"), encoding="utf-8", newline="\n"
                )

    if templates_root is not None and templates_root.is_dir() and not dry_run:
        for tpl_sh in sorted(templates_root.rglob("install.sh")):
            if not tpl_sh.is_file():
                continue
            orig_tpl = tpl_sh.read_text(encoding="utf-8")
            new_tpl = NANOLAYER_REPLACE_RE.sub(rf"\g<1>{norm_ver}\g<2>", orig_tpl)
            if new_tpl != orig_tpl:
                tpl_sh.write_text(new_tpl.replace("\r\n", "\n"), encoding="utf-8", newline="\n")

    return sorted(updated, key=lambda item: item[0])


def _gh_api_json(path: str, token: str | None) -> tuple[int, Any]:
    req = urllib.request.Request(
        f"https://api.github.com{path}",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "devcontainers-dag"},
    )
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except _TRANSIENT_NET_ERRORS:
        return 0, None


def check_pr_tests_passed(
    repo: str,
    head_sha: str,
    head_tree: str,
    nodes: dict[str, FeatureNode],
    planned_features: list[str],
    *,
    token: str | None = None,
    api_get: Callable[[str, str | None], tuple[int, Any]] | None = None,
) -> tuple[bool, str]:
    """Return (True, reason) iff a merged PR passed CI - Test Features for the identical git tree."""
    if not planned_features:
        return (True, "No unpublished features planned.")

    planned_set = set(planned_features)
    cross_deps = [
        f"{feat}->{dep}"
        for feat in planned_features
        if feat in nodes
        for dep in nodes[feat].deps
        if dep in planned_set
    ]
    if cross_deps:
        return (
            False,
            f"Batch contains intra-batch dependencies ({', '.join(cross_deps[:5])}); per-wave tests required.",
        )

    getter = api_get or _gh_api_json
    status, prs = getter(f"/repos/{repo}/commits/{head_sha}/pulls", token)
    if status != 200 or not isinstance(prs, list):
        return (False, f"Could not query associated PRs for {head_sha[:7]} (HTTP {status}).")

    merged_prs = [pr for pr in prs if isinstance(pr, dict) and pr.get("merged_at")]
    if not merged_prs:
        return (False, f"No merged PR associated with commit {head_sha[:7]}.")

    last_reason = f"No passing 'CI - Test Features' run found for merged PR on {head_sha[:7]}."
    for pr in merged_prs:
        pr_num = pr.get("number")
        pr_head_sha = str((pr.get("head") or {}).get("sha") or "")
        if not pr_head_sha:
            continue

        c_status, commit_data = getter(f"/repos/{repo}/git/commits/{pr_head_sha}", token)
        if c_status != 200 or not isinstance(commit_data, dict):
            last_reason = f"Could not inspect PR #{pr_num} head commit {pr_head_sha[:7]} (HTTP {c_status})."
            continue

        pr_tree = str((commit_data.get("tree") or {}).get("sha") or "")
        if pr_tree != head_tree:
            last_reason = (
                f"PR #{pr_num} head tree ({pr_tree[:7]}) differs from main HEAD tree ({head_tree[:7]})."
            )
            continue

        r_status, runs_data = getter(
            f"/repos/{repo}/actions/runs?head_sha={pr_head_sha}&event=pull_request&status=completed&per_page=20",
            token,
        )
        if r_status != 200 or not isinstance(runs_data, dict):
            last_reason = f"Could not query workflow runs for PR #{pr_num} (HTTP {r_status})."
            continue

        matching_runs = [
            run
            for run in (runs_data.get("workflow_runs") or [])
            if isinstance(run, dict)
            and run.get("conclusion") == "success"
            and (
                run.get("name") == "CI - Test Features"
                or str(run.get("path") or "").endswith("/test.yml")
            )
        ]
        if not matching_runs:
            last_reason = f"PR #{pr_num} has no successful 'CI - Test Features' run on {pr_head_sha[:7]}."
            continue

        for run in matching_runs:
            run_id = run.get("id")
            j_status, jobs_data = getter(f"/repos/{repo}/actions/runs/{run_id}/jobs?per_page=100", token)
            if j_status != 200 or not isinstance(jobs_data, dict):
                last_reason = f"Could not inspect jobs for workflow run {run_id} (HTTP {j_status})."
                continue

            jobs = [j for j in (jobs_data.get("jobs") or []) if isinstance(j, dict)]
            summary_ok = any(
                j.get("name") == "summary" and j.get("conclusion") == "success" for j in jobs
            )
            test_ran_ok = any(
                (j.get("name") == "test" or str(j.get("name") or "").startswith("test ("))
                and j.get("conclusion") == "success"
                for j in jobs
            )
            if summary_ok and test_ran_ok:
                return (
                    True,
                    f"Merged PR #{pr_num} passed 'CI - Test Features' (run {run_id}) for identical tree {head_tree[:7]}.",
                )
            last_reason = f"PR #{pr_num} run {run_id} did not execute feature tests (summary_ok={summary_ok}, test_ran_ok={test_ran_ok})."

    return (False, last_reason)


def _ghcr_request(
    req: urllib.request.Request,
    *,
    timeout: float = 20.0,
    max_attempts: int = 4,
    base_delay: float = 1.0,
) -> tuple[int, Any, bytes]:
    """Execute a GHCR HTTP request with retry and exponential backoff on transient failures."""
    delay = base_delay
    for attempt in range(max_attempts):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code in _TRANSIENT_HTTP_CODES and attempt < max_attempts - 1:
                time.sleep(delay)
                delay = min(delay * 2.0, 16.0)
                continue
            raise
        except _TRANSIENT_NET_ERRORS:
            if attempt < max_attempts - 1:
                time.sleep(delay)
                delay = min(delay * 2.0, 16.0)
                continue
            raise

    raise RuntimeError(f"Exhausted retries for {req.full_url}")


def _ghcr_bearer_token(repo_path: str) -> str:
    """Obtain a GHCR registry pull token (using GITHUB_TOKEN if set, else anonymous)."""
    url = f"https://ghcr.io/token?service=ghcr.io&scope=repository:{urllib.parse.quote(repo_path, safe='/')}:pull"
    gh_token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    use_auth = bool(gh_token)
    delay = 1.0
    max_attempts = 4

    for attempt in range(max_attempts):
        headers = {"Accept": "application/json"}
        if use_auth and gh_token:
            creds = base64.b64encode(f"token:{gh_token}".encode("utf-8")).decode("ascii")
            headers["Authorization"] = f"Basic {creds}"
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return str(data["token"])
        except urllib.error.HTTPError as exc:
            if use_auth and exc.code in (401, 403):
                use_auth = False
                continue
            if (exc.code == 403 or exc.code in _TRANSIENT_HTTP_CODES) and attempt < max_attempts - 1:
                time.sleep(delay)
                delay = min(delay * 2.0, 16.0)
                continue
            raise
        except _TRANSIENT_NET_ERRORS:
            if attempt < max_attempts - 1:
                time.sleep(delay)
                delay = min(delay * 2.0, 16.0)
                continue
            raise

    raise RuntimeError(f"Failed to obtain GHCR bearer token for {repo_path}")


def oci_tag_exists(
    feature: str,
    version: str,
    namespace: str = DEFAULT_NAMESPACE,
) -> bool:
    """Check whether an OCI manifest for <namespace>/<feature>:<version> exists on GHCR."""
    repo_path = f"{namespace.removeprefix('ghcr.io/')}/{feature}"
    token = _ghcr_bearer_token(repo_path)
    manifest_url = f"https://ghcr.io/v2/{repo_path}/manifests/{urllib.parse.quote(version, safe='')}"
    req = urllib.request.Request(
        manifest_url,
        method="HEAD",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": (
                "application/vnd.oci.image.manifest.v1+json, "
                "application/vnd.docker.distribution.manifest.v2+json, "
                "application/vnd.oci.image.index.v1+json"
            ),
        },
    )
    try:
        status, _, _ = _ghcr_request(req)
        return 200 <= status < 300
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403, 404):
            return False
        raise


def parse_semver(version: str) -> tuple[int, int, int]:
    """Parse an X.Y.Z semver string into an integer tuple."""
    match = SEMVER_RE.match(version.strip())
    if not match:
        raise ValueError(f"Invalid semver version: {version!r}")
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def get_highest_published_version(
    feature: str,
    namespace: str = DEFAULT_NAMESPACE,
) -> str | None:
    """Return the highest published X.Y.Z semver tag on GHCR for a feature, or None."""
    repo_path = f"{namespace.removeprefix('ghcr.io/')}/{feature}"
    token = _ghcr_bearer_token(repo_path)
    next_url: str | None = f"https://ghcr.io/v2/{repo_path}/tags/list?n=1000"
    highest_tuple: tuple[int, int, int] | None = None
    highest_str: str | None = None

    for _ in range(20):
        if not next_url:
            break
        req = urllib.request.Request(
            next_url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
            },
        )
        try:
            _, headers, body = _ghcr_request(req)
            data = json.loads(body.decode("utf-8"))
            link_header = headers.get("Link", "")
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403, 404):
                return None
            raise

        for tag in data.get("tags") or []:
            if isinstance(tag, str) and SEMVER_RE.match(tag):
                ver_tuple = parse_semver(tag)
                if highest_tuple is None or ver_tuple > highest_tuple:
                    highest_tuple = ver_tuple
                    highest_str = tag

        next_match = re.search(r'<([^>]+)>;\s*rel="next"', link_header)
        if next_match:
            next_url = urllib.parse.urljoin("https://ghcr.io", next_match.group(1))
        else:
            next_url = None

    return highest_str


def needs_publish(
    feature: str,
    version: str,
    namespace: str = DEFAULT_NAMESPACE,
) -> tuple[bool, str | None]:
    """Return (True, highest_published) only if local version is strictly higher than GHCR."""
    highest = get_highest_published_version(feature, namespace)
    if highest is not None:
        if SEMVER_RE.match(version.strip()):
            return (parse_semver(version) > parse_semver(highest), highest)
        return (version != highest, highest)
    if oci_tag_exists(feature, version, namespace):
        return (False, version)
    return (True, None)


def filter_unpublished_features(
    nodes: dict[str, FeatureNode],
    features: list[str],
    namespace: str = DEFAULT_NAMESPACE,
    max_workers: int = 8,
) -> tuple[list[str], list[dict[str, str]]]:
    """Split features into those needing test/publish (version > GHCR) and skipped ones."""
    if not features:
        return [], []

    def _check(feat: str) -> tuple[str, bool, dict[str, str] | None]:
        node = nodes.get(feat)
        if node is None:
            return feat, True, None
        oci_name = node.feature_id or feat
        should_publish, highest = needs_publish(oci_name, node.version, namespace)
        if should_publish:
            return feat, True, None
        return (
            feat,
            False,
            {
                "feature": feat,
                "id": oci_name,
                "version": node.version,
                "published": highest or node.version,
            },
        )

    results_by_feat: dict[str, tuple[bool, dict[str, str] | None]] = {}
    workers = max(1, min(max_workers, len(features)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for feat, should_publish, skip_info in pool.map(_check, features):
            results_by_feat[feat] = (should_publish, skip_info)

    to_test: list[str] = []
    skipped: list[dict[str, str]] = []
    for feat in features:
        should_publish, skip_info = results_by_feat[feat]
        if should_publish:
            to_test.append(feat)
        elif skip_info is not None:
            skipped.append(skip_info)
    return to_test, skipped


def check_version_regressions(
    nodes: dict[str, FeatureNode],
    namespace: str = DEFAULT_NAMESPACE,
    max_workers: int = 8,
) -> list[dict[str, str]]:
    """Return features whose local semver is strictly lower than the highest published GHCR tag."""
    if not nodes:
        return []

    items = sorted(nodes.items())

    def _inspect(item: tuple[str, FeatureNode]) -> dict[str, str] | None:
        feat_dir, node = item
        if not SEMVER_RE.match(node.version):
            return None
        oci_name = node.feature_id or feat_dir
        highest = get_highest_published_version(oci_name, namespace)
        if highest and SEMVER_RE.match(highest):
            if parse_semver(node.version) < parse_semver(highest):
                return {
                    "feature": feat_dir,
                    "id": oci_name,
                    "local_version": node.version,
                    "published_version": highest,
                }
        return None

    regressions: list[dict[str, str]] = []
    workers = max(1, min(max_workers, len(items)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for res in pool.map(_inspect, items):
            if res is not None:
                regressions.append(res)
    return regressions


def wait_for_oci_tag(
    feature: str,
    version: str,
    namespace: str = DEFAULT_NAMESPACE,
    max_attempts: int = 8,
    base_delay: float = 2.0,
) -> bool:
    """Poll GHCR with exponential backoff until the published OCI manifest is visible."""
    delay = base_delay
    for attempt in range(1, max_attempts + 1):
        try:
            if oci_tag_exists(feature, version, namespace):
                return True
        except _TRANSIENT_NET_ERRORS as exc:
            print(f"[attempt {attempt}/{max_attempts}] transient error: {exc}", file=sys.stderr)
        if attempt < max_attempts:
            time.sleep(delay)
            delay = min(delay * 2.0, 30.0)
    return False


def _parse_bool_flag(raw: str) -> bool:
    return raw.strip().lower() in ("1", "true", "yes")


def plan_release(
    nodes: dict[str, FeatureNode],
    *,
    target_wave: str = "all",
    target_features: list[str] | None = None,
    skip_published: bool = True,
    max_wave_slots: int = 3,
    namespace: str = DEFAULT_NAMESPACE,
    max_workers: int = 8,
) -> dict[str, Any]:
    """Compute per-wave release lists (preserving true wave indices) and filter published tags."""
    if target_features:
        name_errors = validate_feature_names(nodes, target_features)
        if name_errors:
            raise ValueError("; ".join(name_errors))
        feature_filter: set[str] | None = set(target_features)
    else:
        feature_filter = None

    full_waves = compute_waves(nodes)
    wave_norm = target_wave.strip() or "all"
    selected_wave_idx: int | None = None
    if wave_norm != "all":
        if not wave_norm.isdigit():
            raise ValueError(
                f"Invalid wave {target_wave!r}: expected 'all' or an integer in 0..{len(full_waves) - 1}"
            )
        selected_wave_idx = int(wave_norm)
        if not (0 <= selected_wave_idx < len(full_waves)):
            raise ValueError(f"Wave {selected_wave_idx} out of range (0..{len(full_waves) - 1})")

    wave_of: dict[str, int] = {}
    candidates: list[str] = []
    for idx, wave_feats in enumerate(full_waves):
        if selected_wave_idx is not None and idx != selected_wave_idx:
            continue
        for feat in wave_feats:
            if feature_filter is not None and feat not in feature_filter:
                continue
            wave_of[feat] = idx
            candidates.append(feat)

    if skip_published and candidates:
        to_publish_flat, skipped_raw = filter_unpublished_features(
            nodes, candidates, namespace=namespace, max_workers=max_workers
        )
    else:
        to_publish_flat = list(candidates)
        skipped_raw = []

    to_publish_set = set(to_publish_flat)
    per_wave: dict[int, list[str]] = {i: [] for i in range(max(max_wave_slots, len(full_waves)))}
    for feat in candidates:
        if feat in to_publish_set:
            per_wave[wave_of[feat]].append(feat)

    overflow = {idx: feats for idx, feats in per_wave.items() if idx >= max_wave_slots and feats}
    if overflow:
        details = ", ".join(f"wave {idx}: {feats}" for idx, feats in sorted(overflow.items()))
        raise ValueError(
            f"Unpublished features found beyond max_wave_slots={max_wave_slots} ({details})"
        )

    skipped = [{**item, "wave": wave_of[item["feature"]]} for item in skipped_raw]
    return {
        "wave_count": len(full_waves),
        "target_wave": wave_norm,
        "waves": {str(i): per_wave.get(i, []) for i in range(max_wave_slots)},
        "wave_csv": {str(i): ",".join(per_wave.get(i, [])) for i in range(max_wave_slots)},
        "total_candidates": len(candidates),
        "total_to_publish": len(to_publish_flat),
        "skipped": skipped,
    }


def format_release_plan_summary(plan: dict[str, Any]) -> str:
    """Render a Markdown step summary for plan_release()."""
    lines = [
        "## DAG Wave Release Plan",
        "",
        f"**Target Wave:** `{plan['target_wave']}` | "
        f"**Unpublished Candidates:** `{plan['total_to_publish']}` / `{plan['total_candidates']}`",
        "",
        "| Wave | Count | Planned Features |",
        "| :---: | :---: | :--- |",
    ]
    for wave_key, feats in sorted(plan["waves"].items(), key=lambda kv: int(kv[0])):
        feat_str = ", ".join(f"`{f}`" for f in feats) if feats else "_none_"
        lines.append(f"| {wave_key} | {len(feats)} | {feat_str} |")

    skipped = plan.get("skipped") or []
    if skipped:
        lines.extend(
            [
                "",
                "<details>",
                f"<summary>Skipped already-published features ({len(skipped)})</summary>",
                "",
                "| Wave | Feature | Local Version | Highest Published |",
                "| :---: | :--- | :---: | :---: |",
            ]
        )
        for item in skipped:
            lines.append(
                f"| {item['wave']} | `{item['id']}` | `{item['version']}` | `{item['published']}` |"
            )
        lines.extend(["", "</details>"])
    lines.append("")
    return "\n".join(lines)


def publish_wave(
    src_root: pathlib.Path,
    wave_index: int,
    features: list[str],
    *,
    repo_namespace: str = "mamanakis/devcontainers-features",
    namespace: str | None = None,
    run_tests: bool = True,
    passed_features: set[str] | None = None,
    dry_run: bool = False,
    max_publish_attempts: int = 3,
    retry_delay_base: float = 5.0,
    summary_path: pathlib.Path | None = None,
    github_output_path: pathlib.Path | None = None,
) -> tuple[list[str], list[str]]:
    """Publish passing features for a single wave, verify wait-oci, and emit GitHub outputs."""
    effective_ns = namespace or f"ghcr.io/{repo_namespace}"
    nodes = load_features(src_root, effective_ns)
    published_all: list[str] = []
    blocked_all: list[str] = []
    failed_publish: list[str] = []
    summary_rows: list[str] = []
    completed = False

    try:
        for feat in features:
            if feat not in nodes:
                raise ValueError(f"Unknown feature in wave {wave_index}: {feat!r}")
            node = nodes[feat]
            feat_id = node.feature_id or feat
            ver = node.version

            should_publish, _ = needs_publish(feat_id, ver, effective_ns)
            if not should_publish:
                print(f"Skipping {feat_id}:{ver} (version <= highest published on GHCR)")
                summary_rows.append(
                    f"| {wave_index} | `{feat_id}` | `{ver}` | Skipped (version <= published) |"
                )
                continue

            if run_tests and (passed_features is None or not ({feat, feat_id} & passed_features)):
                print(f"Skipping {feat_id}:{ver} (did not pass tests)")
                summary_rows.append(f"| {wave_index} | `{feat_id}` | `{ver}` | Skipped (failed tests) |")
                blocked_all.append(feat)
                continue

            if not run_tests:
                lint_script = pathlib.Path(__file__).resolve().parent / "lint_shell.py"
                subprocess.run(
                    [
                        sys.executable,
                        str(lint_script),
                        "--root",
                        str(src_root.resolve().parent),
                        "--src",
                        str(src_root.resolve()),
                        "--features",
                        feat,
                        "--scope",
                        "src",
                        "--require-shellcheck",
                    ],
                    check=True,
                )

            if dry_run:
                print(f"[dry-run] Would publish {feat_id}:{ver}")
                summary_rows.append(
                    f"| {wave_index} | `{feat_id}` | `{ver}` | Dry-run (would publish) |"
                )
                continue

            with tempfile.TemporaryDirectory(prefix=f"wave-{wave_index}-") as stage_tmp:
                shutil.copytree(node.path, pathlib.Path(stage_tmp) / feat_id)
                published = False
                for attempt in range(1, max_publish_attempts + 1):
                    proc = subprocess.run(
                        [
                            "devcontainer",
                            "features",
                            "publish",
                            "-r",
                            "ghcr.io",
                            "-n",
                            repo_namespace,
                            stage_tmp,
                        ]
                    )
                    if proc.returncode == 0:
                        published = True
                        break
                    if attempt < max_publish_attempts:
                        wait_s = retry_delay_base * attempt
                        print(
                            f"Publish attempt {attempt}/{max_publish_attempts} failed for "
                            f"{feat_id}:{ver}; retrying in {wait_s:g}s..."
                        )
                        time.sleep(wait_s)

            if not published:
                print(
                    f"::error title=Publish Failed: {feat_id}::"
                    f"Failed to publish {feat_id}:{ver} after {max_publish_attempts} attempts"
                )
                summary_rows.append(f"| {wave_index} | `{feat_id}` | `{ver}` | Failed to publish |")
                failed_publish.append(f"{feat_id}:{ver}")
                blocked_all.append(feat)
                continue

            if not wait_for_oci_tag(feat_id, ver, namespace=effective_ns):
                print(
                    f"::error title=OCI Visibility Timeout: {feat_id}::"
                    f"Timed out waiting for {feat_id}:{ver} on GHCR"
                )
                summary_rows.append(
                    f"| {wave_index} | `{feat_id}` | `{ver}` | Failed (OCI visibility timeout) |"
                )
                failed_publish.append(f"{feat_id}:{ver}")
                blocked_all.append(feat)
                continue

            published_all.append(feat_id)
            summary_rows.append(f"| {wave_index} | `{feat_id}` | `{ver}` | Published & verified |")
        completed = True
    finally:
        if summary_path and summary_rows:
            block = "\n".join(
                [
                    f"### Wave {wave_index} Release Results",
                    "",
                    "| Wave | Feature | Version | Action |",
                    "| :---: | :--- | :---: | :--- |",
                    *summary_rows,
                    "",
                ]
            )
            with summary_path.open("a", encoding="utf-8") as fh:
                fh.write(block + "\n")
        if github_output_path:
            with github_output_path.open("a", encoding="utf-8") as fh:
                fh.write(f"published_features={json.dumps(published_all)}\n")
                fh.write(f"blocked_features={json.dumps(blocked_all)}\n")
                fh.write(f"publish_completed={'true' if completed else 'false'}\n")

    return published_all, failed_publish


def _parse_blocked_json(raw: str) -> set[str]:
    """Parse a JSON array (or nested array of arrays) of blocked feature names."""
    text = raw.strip()
    if not text:
        return set()
    loaded = json.loads(text)
    result: set[str] = set()

    def _collect(item: Any) -> None:
        if isinstance(item, list):
            for sub in item:
                _collect(sub)
        elif item is not None:
            val = str(item).strip()
            if val:
                result.add(val)

    _collect(loaded)
    return result


def filter_ready_features(
    nodes: dict[str, FeatureNode],
    features: list[str],
    blocked_upstream: set[str],
) -> tuple[list[str], list[dict[str, Any]]]:
    """Partition wave features into ready vs. skipped based on failed upstream dependencies."""
    if not features:
        return [], []

    id_to_dir = {node.feature_id: name for name, node in nodes.items() if node.feature_id}
    blocked_dirs: set[str] = set()
    for item in blocked_upstream:
        if item in nodes:
            blocked_dirs.add(item)
        elif item in id_to_dir:
            blocked_dirs.add(id_to_dir[item])

    if not blocked_dirs:
        return list(features), []

    ready: list[str] = []
    skipped_blocked: list[dict[str, Any]] = []

    for feat in features:
        node = nodes.get(feat)
        if node is None:
            ready.append(feat)
            continue
        matched_blocked: set[str] = set()
        seen: set[str] = set()
        queue = deque(node.deps)
        while queue:
            dep = queue.popleft()
            if dep in seen:
                continue
            seen.add(dep)
            if dep in blocked_dirs:
                matched_blocked.add(dep)
            dep_node = nodes.get(dep)
            if dep_node is not None:
                queue.extend(dep_node.deps)
        if matched_blocked:
            skipped_blocked.append({"feature": feat, "blocked_by": sorted(matched_blocked)})
        else:
            ready.append(feat)

    return ready, skipped_blocked


def format_blocked_summary(wave_index: int | None, skipped_blocked: list[dict[str, Any]]) -> str:
    """Render a Markdown summary table for wave features skipped due to failed upstream dependencies."""
    if not skipped_blocked:
        return ""
    heading = (
        f"### Wave {wave_index} Dependency Gate (Skipped Blocked Features)"
        if wave_index is not None
        else "### Dependency Gate (Skipped Blocked Features)"
    )
    lines = [
        heading,
        "",
        "| Feature | Blocked By Failed Upstream |",
        "| :--- | :--- |",
    ]
    for item in skipped_blocked:
        deps_str = ", ".join(f"`{d}`" for d in item["blocked_by"])
        lines.append(f"| `{item['feature']}` | {deps_str} |")
    lines.append("")
    return "\n".join(lines)


def _latest_nanolayer_version() -> str | None:
    req = urllib.request.Request(
        "https://api.github.com/repos/mamanakis/nanolayer/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "devcontainers-dag"},
    )
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return str(json.loads(resp.read().decode("utf-8")).get("tag_name", "")) or None
    except Exception:
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Devcontainer feature DAG & wave helper")
    parser.add_argument("--src", type=pathlib.Path, default=pathlib.Path("src"))
    parser.add_argument("--namespace", default=DEFAULT_NAMESPACE)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_waves = sub.add_parser("waves", help="Compute topological feature waves")
    p_waves.add_argument("--json", action="store_true", dest="as_json")
    p_waves.add_argument("--changed", default="", help="Comma-separated changed features")
    p_waves.add_argument("--include-dependents", action="store_true")
    p_waves.add_argument("--transitive", action="store_true")

    p_val = sub.add_parser("validate", help="Validate DAG integrity and metadata")
    p_val.add_argument("--strict-pins", action="store_true")
    p_val.add_argument("--strict-ids", action="store_true")

    p_val_feats = sub.add_parser(
        "validate-features",
        help="Validate a list of feature names against src/ with close-match suggestions",
    )
    p_val_feats.add_argument("--features", default="", help="Comma-separated feature names")
    p_val_feats.add_argument("--features-json", default="", help="JSON array of feature names")

    p_mmd = sub.add_parser("mermaid", help="Generate or sync zero-tag Mermaid DAG diagram")
    p_mmd.add_argument("--sync", action="store_true", help="Update --doc in place")
    p_mmd.add_argument("--check", action="store_true", help="Exit 1 if --doc is out of sync")
    p_mmd.add_argument("--doc", type=pathlib.Path, default=pathlib.Path("MAINTAINING.md"))

    p_drift = sub.add_parser("check-drift", help="Check nanolayer and internal pin drift")
    p_drift.add_argument("--json", action="store_true", dest="as_json")
    p_drift.add_argument("--check-nanolayer", action="store_true")

    p_vers = sub.add_parser(
        "check-versions",
        help="Check for features whose local version is lower than the highest published GHCR tag",
    )
    p_vers.add_argument("--workers", type=int, default=8)
    p_vers.add_argument("--json", action="store_true", dest="as_json")
    p_vers.add_argument("--fail-on-regression", action="store_true")

    p_casc = sub.add_parser("cascade", help="Update downstream pins and bump versions")
    p_casc_grp = p_casc.add_mutually_exclusive_group(required=True)
    p_casc_grp.add_argument("--upstream", help="Single upstream feature to cascade")
    p_casc_grp.add_argument(
        "--all",
        action="store_true",
        dest="cascade_all",
        help="Topologically cascade all internal feature pins across waves",
    )
    p_casc.add_argument("--dry-run", action="store_true")

    p_nl = sub.add_parser("bump-nanolayer", help="Repin ensure_nanolayer across features and bump patch versions")
    p_nl.add_argument("--version", required=True, help="Target nanolayer version (e.g. v1.0.0)")
    p_nl.add_argument("--wave", type=int, default=None, help="Limit repin to a single DAG wave (e.g. 0)")
    p_nl.add_argument(
        "--cascade",
        action="store_true",
        help="Also align internal feature pins in a single version bump",
    )
    p_nl.add_argument(
        "--include-templates",
        action="store_true",
        help="Also update ensure_nanolayer pins in templates/*/install.sh",
    )
    p_nl.add_argument("--dry-run", action="store_true")

    p_pr_tests = sub.add_parser(
        "check-pr-tests",
        help="Check whether a merged PR already passed CI - Test Features for the identical git tree",
    )
    p_pr_tests.add_argument("--repo", required=True, help="Repository in owner/name format")
    p_pr_tests.add_argument("--head-sha", required=True, help="Commit SHA on main")
    p_pr_tests.add_argument("--head-tree", required=True, help="Git tree SHA of HEAD^{tree}")
    p_pr_tests.add_argument("--features", default="", help="Comma-separated planned features to publish")
    p_pr_tests.add_argument("--github-output", type=pathlib.Path, default=None)
    p_pr_tests.add_argument("--summary-file", type=pathlib.Path, default=None)

    p_pub = sub.add_parser(
        "is-published",
        help="Exit 0 if version is already published or <= highest published on GHCR, else 1",
    )
    p_pub.add_argument("--feature", required=True)
    p_pub.add_argument("--version", required=True)

    p_filter = sub.add_parser(
        "filter-unpublished",
        help="Filter features to only those whose local version exceeds the highest published GHCR version",
    )
    p_filter.add_argument("--features", default="", help="Comma-separated feature names")
    p_filter.add_argument("--features-json", default="", help="JSON array of feature names")
    p_filter.add_argument("--workers", type=int, default=8)
    p_filter.add_argument("--json", action="store_true", dest="as_json")

    p_wait = sub.add_parser("wait-oci", help="Wait for OCI tag availability on GHCR")
    p_wait.add_argument("--feature", required=True)
    p_wait.add_argument("--version", required=True)
    p_wait.add_argument("--max-attempts", type=int, default=8)
    p_wait.add_argument("--base-delay", type=float, default=2.0)

    p_batches = sub.add_parser("batches", help="Slice wave features into small rollout batches")
    p_batches.add_argument("--size", type=int, default=5, help="Features per batch (default: 5)")
    p_batches.add_argument("--wave", type=int, default=None, help="Filter to a specific wave index")
    p_batches.add_argument("--unpublished", action="store_true", help="Exclude features already published on GHCR")
    p_batches.add_argument("--workers", type=int, default=4, help="Concurrent GHCR lookups (default: 4)")
    p_batches.add_argument("--json", action="store_true", dest="as_json")

    p_canaries = sub.add_parser(
        "canaries",
        help="Select Wave 1 integration canaries for changed Wave 0 features or library_scripts.sh",
    )
    p_canaries.add_argument("--changed", default="", help="Comma-separated changed features")
    p_canaries.add_argument("--changed-json", default="", help="JSON array of changed features")
    p_canaries.add_argument("--library-changed", action="store_true")
    p_canaries.add_argument("--max-per-upstream", type=int, default=2)
    p_canaries.add_argument("--json", action="store_true", dest="as_json")

    p_pr_ver = sub.add_parser(
        "check-pr-versions",
        help="Verify that all modified src/<feature>/ directories bumped their semver vs base branch",
    )
    p_pr_ver.add_argument(
        "--base",
        default=os.environ.get("GITHUB_BASE_REF", "main"),
        help="Base branch to compare changes against (default: GITHUB_BASE_REF or 'main')",
    )

    p_plan = sub.add_parser(
        "plan-release",
        help="Compute unpublished per-wave feature lists for release.yml",
    )
    p_plan.add_argument("--wave", default="all", help="Wave index ('0', '1', ...) or 'all'")
    p_plan.add_argument("--features", default="", help="Optional comma-separated feature subset")
    p_plan.add_argument("--no-skip-published", action="store_true")
    p_plan.add_argument("--max-wave-slots", type=int, default=3)
    p_plan.add_argument("--workers", type=int, default=8)
    p_plan.add_argument("--github-output", type=pathlib.Path, default=None)
    p_plan.add_argument("--summary-file", type=pathlib.Path, default=None)
    p_plan.add_argument("--json", action="store_true", dest="as_json")

    p_ready = sub.add_parser(
        "filter-ready",
        help="Filter a wave's features to exclude dependents of failed upstream features",
    )
    p_ready.add_argument("--wave", type=int, default=None)
    p_ready.add_argument("--features", default="", help="Comma-separated features planned for this wave")
    p_ready.add_argument("--blocked-json", default="[]", help="JSON array of failed upstream features")
    p_ready.add_argument("--github-output", type=pathlib.Path, default=None)
    p_ready.add_argument("--summary-file", type=pathlib.Path, default=None)
    p_ready.add_argument("--json", action="store_true", dest="as_json")

    p_pub_wave = sub.add_parser(
        "publish-wave",
        help="Publish a single wave of features with retries and wait-oci verification",
    )
    p_pub_wave.add_argument("--wave", type=int, required=True)
    p_pub_wave.add_argument("--features", default="", help="Comma-separated features in this wave")
    p_pub_wave.add_argument("--repo-namespace", default="mamanakis/devcontainers-features")
    p_pub_wave.add_argument("--run-tests", default="true", help="'true' or 'false'")
    p_pub_wave.add_argument("--passed-features-json", default="[]")
    p_pub_wave.add_argument("--dry-run", nargs="?", const="true", default="false")
    p_pub_wave.add_argument("--github-output", type=pathlib.Path, default=None)
    p_pub_wave.add_argument("--summary-file", type=pathlib.Path, default=None)

    args = parser.parse_args(argv)

    if args.cmd == "waves":
        nodes = load_features(args.src, args.namespace)
        waves = compute_waves(nodes)
        if args.changed.strip():
            seeds = [s.strip() for s in args.changed.split(",") if s.strip()]
            keep = set(
                expand_dependents(nodes, seeds, transitive=args.transitive)
                if args.include_dependents
                else [s for s in seeds if s in nodes]
            )
            waves = [[f for f in w if f in keep] for w in waves]
            waves = [w for w in waves if w]
        if args.as_json:
            print(json.dumps(waves))
        else:
            for idx, wave in enumerate(waves):
                print(f"Wave {idx} ({len(wave)}): {', '.join(wave)}")
        return 0

    if args.cmd == "validate":
        nodes = load_features(args.src, args.namespace)
        candidate_test_root = args.src.parent / "test"
        test_root = candidate_test_root if candidate_test_root.is_dir() else None
        errors, warnings = validate_graph(
            nodes,
            strict_pins=args.strict_pins,
            strict_ids=args.strict_ids,
            test_root=test_root,
        )
        for w in warnings[:20]:
            print(f"WARNING: {w}", file=sys.stderr)
        if len(warnings) > 20:
            print(f"WARNING: ... and {len(warnings) - 20} more warnings", file=sys.stderr)
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        if errors:
            return 1
        waves = compute_waves(nodes)
        print(f"DAG valid: {len(nodes)} features across {len(waves)} wave(s).")
        return 0

    if args.cmd == "validate-features":
        nodes = load_features(args.src, args.namespace)
        if args.features_json.strip():
            requested = [str(f).strip() for f in json.loads(args.features_json) if str(f).strip()]
        else:
            requested = [s.strip() for s in args.features.split(",") if s.strip()]
        errors = validate_feature_names(nodes, requested)
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        if errors:
            return 1
        print(f"OK: validated {len(requested)} feature name(s).")
        return 0

    if args.cmd == "mermaid":
        nodes = load_features(args.src, args.namespace)
        if args.check:
            in_sync = sync_mermaid_doc(args.doc, nodes, check=True)
            if not in_sync:
                print(f"ERROR: {args.doc} feature DAG section is out of sync.", file=sys.stderr)
                return 1
            print(f"OK: {args.doc} feature DAG section is up to date ({len(nodes)} features).")
            return 0
        if args.sync:
            in_sync = sync_mermaid_doc(args.doc, nodes, check=False)
            print(
                f"{args.doc} feature DAG section {'is up to date' if in_sync else 'updated'} "
                f"({len(nodes)} features)."
            )
            return 0
        print(render_mermaid_section(nodes))
        return 0

    if args.cmd == "check-drift":
        nodes = load_features(args.src, args.namespace)
        waves = compute_waves(nodes)
        wave0_set = set(waves[0]) if waves else set()
        latest_nl = _latest_nanolayer_version() if args.check_nanolayer else None
        nl_drift: list[dict[str, str]] = []
        pin_drift: list[dict[str, str]] = []

        for name, node in sorted(nodes.items()):
            if latest_nl and node.nanolayer_version and node.nanolayer_version != latest_nl:
                nl_drift.append({"feature": name, "current": node.nanolayer_version, "latest": latest_nl})
            for pin in node.pins:
                if pin.dependency in nodes and pin.pinned_version != nodes[pin.dependency].version:
                    pin_drift.append(
                        {
                            "feature": name,
                            "dependency": pin.dependency,
                            "pinned": pin.pinned_version,
                            "upstream_version": nodes[pin.dependency].version,
                        }
                    )

        wave0_nl_drift = [item for item in nl_drift if item["feature"] in wave0_set]
        report: dict[str, Any] = {
            "latest_nanolayer": latest_nl,
            "nanolayer_drift_count": len(nl_drift),
            "wave0_nanolayer_drift_count": len(wave0_nl_drift),
            "pin_drift_count": len(pin_drift),
            "nanolayer_drift": nl_drift,
            "pin_drift": pin_drift,
        }
        if args.as_json:
            print(json.dumps(report, indent=2))
        else:
            print(f"Latest nanolayer: {latest_nl or 'unchecked'}")
            print(f"Nanolayer drift: {len(nl_drift)} feature(s)")
            print(f"Internal pin drift: {len(pin_drift)} reference(s)")
        return 0

    if args.cmd == "check-versions":
        nodes = load_features(args.src, args.namespace)
        regressions = check_version_regressions(nodes, args.namespace, max_workers=args.workers)
        if args.as_json:
            print(
                json.dumps(
                    {"regression_count": len(regressions), "regressions": regressions},
                    indent=2,
                )
            )
        elif regressions:
            for item in regressions:
                print(
                    f"REGRESSION: {item['feature']} ({item['id']}) local {item['local_version']} "
                    f"< published {item['published_version']}"
                )
        else:
            print(f"All {len(nodes)} local feature version(s) are >= highest published GHCR tags.")
        if args.fail_on_regression and regressions:
            return 1
        return 0

    if args.cmd == "cascade":
        if args.cascade_all:
            updated = cascade_all_pins(args.src, args.namespace, dry_run=args.dry_run)
        else:
            updated = cascade_upstream_pin(args.src, args.upstream, args.namespace, dry_run=args.dry_run)
        prefix = "[dry-run] " if args.dry_run else ""
        for name, old_v, new_v in updated:
            print(f"{prefix}{name}: {old_v} -> {new_v}")
        print(f"{prefix}Updated {len(updated)} downstream feature(s).")
        return 0

    if args.cmd == "bump-nanolayer":
        tpl_root = args.src.parent / "templates" if args.include_templates else None
        try:
            updated = bump_nanolayer_version(
                args.src,
                args.version,
                wave=args.wave,
                cascade=args.cascade,
                templates_root=tpl_root,
                namespace=args.namespace,
                dry_run=args.dry_run,
            )
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        prefix = "[dry-run] " if args.dry_run else ""
        for name, old_v, new_v in updated:
            print(f"{prefix}{name}: {old_v} -> {new_v}")
        print(f"{prefix}Repinned nanolayer to {args.version} in {len(updated)} feature(s).")
        return 0

    if args.cmd == "check-pr-tests":
        nodes = load_features(args.src, args.namespace)
        planned = [s.strip() for s in args.features.split(",") if s.strip()]
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        can_skip, reason = check_pr_tests_passed(
            args.repo,
            args.head_sha,
            args.head_tree,
            nodes,
            planned,
            token=token,
        )
        run_tests = "false" if can_skip else "true"
        print(f"run_tests={run_tests} ({reason})")
        if args.github_output:
            with args.github_output.open("a", encoding="utf-8") as fh:
                fh.write(f"run_tests={run_tests}\n")
        if args.summary_file:
            status_label = "Skipped (reusing passing PR checks)" if can_skip else "Required"
            with args.summary_file.open("a", encoding="utf-8") as fh:
                fh.write(f"**Release Tests:** {status_label} — {reason}\n\n")
        return 0

    if args.cmd == "is-published":
        should_publish, highest = needs_publish(args.feature, args.version, args.namespace)
        if not should_publish:
            if highest and highest != args.version:
                print(f"{args.feature}:{args.version} -> not-newer (highest published: {highest})")
            else:
                print(f"{args.feature}:{args.version} -> published")
            return 0
        if highest:
            print(f"{args.feature}:{args.version} -> unpublished (highest published: {highest})")
        else:
            print(f"{args.feature}:{args.version} -> not-found")
        return 1

    if args.cmd == "filter-unpublished":
        nodes = load_features(args.src, args.namespace)
        if args.features_json.strip():
            candidates = [str(f).strip() for f in json.loads(args.features_json) if str(f).strip()]
        else:
            candidates = [s.strip() for s in args.features.split(",") if s.strip()]
        to_test, skipped = filter_unpublished_features(
            nodes, candidates, args.namespace, max_workers=args.workers
        )
        if args.as_json:
            print(json.dumps({"to_test": to_test, "skipped": skipped}))
        else:
            print(f"To test ({len(to_test)}): {', '.join(to_test) or 'none'}")
            for item in skipped:
                print(
                    f"Skipped {item['feature']} ({item['id']}): "
                    f"local {item['version']} <= published {item['published']}"
                )
        return 0

    if args.cmd == "wait-oci":
        ok = wait_for_oci_tag(
            args.feature,
            args.version,
            args.namespace,
            max_attempts=args.max_attempts,
            base_delay=args.base_delay,
        )
        if not ok:
            print(f"ERROR: Timed out waiting for {args.feature}:{args.version} on GHCR", file=sys.stderr)
            return 1
        print(f"Verified {args.feature}:{args.version} manifest on GHCR.")
        return 0

    if args.cmd == "batches":
        nodes = load_features(args.src, args.namespace)
        waves = compute_waves(nodes)
        if args.wave is not None:
            if not (0 <= args.wave < len(waves)):
                print(f"ERROR: Wave {args.wave} out of range (0..{len(waves) - 1})", file=sys.stderr)
                return 1
            selected_waves = [(args.wave, waves[args.wave])]
        else:
            selected_waves = list(enumerate(waves))

        result: list[dict[str, Any]] = []
        for wave_idx, wave_feats in selected_waves:
            feats = wave_feats
            if args.unpublished:
                feats, _ = filter_unpublished_features(
                    nodes, wave_feats, args.namespace, max_workers=args.workers
                )
            for batch_idx, chunk in enumerate(chunk_features(feats, args.size), start=1):
                result.append({"wave": wave_idx, "batch": batch_idx, "features": chunk})

        if args.as_json:
            print(json.dumps(result, indent=2))
        else:
            for item in result:
                csv = ",".join(item["features"])
                print(f"Wave {item['wave']} | Batch {item['batch']} ({len(item['features'])}): {csv}")
        return 0

    if args.cmd == "canaries":
        nodes = load_features(args.src, args.namespace)
        if args.changed_json.strip():
            changed = [str(f).strip() for f in json.loads(args.changed_json) if str(f).strip()]
        else:
            changed = [s.strip() for s in args.changed.split(",") if s.strip()]
        canaries = select_canary_dependents(
            nodes,
            changed,
            max_per_upstream=args.max_per_upstream,
            library_changed=args.library_changed,
        )
        if args.as_json:
            print(json.dumps(canaries))
        else:
            print(", ".join(canaries) if canaries else "none")
        return 0

    if args.cmd == "check-pr-versions":
        try:
            ok = check_pr_version_bumps(args.base)
        except Exception as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        return 0 if ok else 1

    if args.cmd == "plan-release":
        nodes = load_features(args.src, args.namespace)
        requested = [s.strip() for s in args.features.split(",") if s.strip()] or None
        try:
            plan = plan_release(
                nodes,
                target_wave=args.wave,
                target_features=requested,
                skip_published=not args.no_skip_published,
                max_wave_slots=args.max_wave_slots,
                namespace=args.namespace,
                max_workers=args.workers,
            )
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

        if args.github_output:
            with args.github_output.open("a", encoding="utf-8") as fh:
                for wave_key, csv_val in sorted(plan["wave_csv"].items(), key=lambda kv: int(kv[0])):
                    fh.write(f"wave{wave_key}_features={csv_val}\n")
                fh.write(f"total_to_publish={plan['total_to_publish']}\n")
        if args.summary_file:
            with args.summary_file.open("a", encoding="utf-8") as fh:
                fh.write(format_release_plan_summary(plan) + "\n")

        if args.as_json:
            print(json.dumps(plan, indent=2))
        else:
            for wave_key, feats in sorted(plan["waves"].items(), key=lambda kv: int(kv[0])):
                print(f"Wave {wave_key} ({len(feats)}): {', '.join(feats) or 'none'}")
            print(f"Skipped already-published: {len(plan['skipped'])}")
        return 0

    if args.cmd == "filter-ready":
        nodes = load_features(args.src, args.namespace)
        feats = [s.strip() for s in args.features.split(",") if s.strip()]
        blocked_set = _parse_blocked_json(args.blocked_json)
        ready, skipped_blocked = filter_ready_features(nodes, feats, blocked_set)
        skipped_names = [item["feature"] for item in skipped_blocked]

        if args.github_output:
            with args.github_output.open("a", encoding="utf-8") as fh:
                fh.write(f"ready_features={','.join(ready)}\n")
                fh.write(f"skipped_blocked_features={json.dumps(skipped_names)}\n")
        if args.summary_file and skipped_blocked:
            with args.summary_file.open("a", encoding="utf-8") as fh:
                fh.write(format_blocked_summary(args.wave, skipped_blocked) + "\n")

        if args.as_json:
            print(json.dumps({"ready": ready, "skipped_blocked": skipped_blocked}, indent=2))
        else:
            print(f"Ready ({len(ready)}): {', '.join(ready) or 'none'}")
            if skipped_blocked:
                for item in skipped_blocked:
                    print(f"Blocked {item['feature']}: depends on {', '.join(item['blocked_by'])}")
        return 0

    if args.cmd == "publish-wave":
        feats = [s.strip() for s in args.features.split(",") if s.strip()]
        passed_raw = args.passed_features_json.strip()
        passed_set = {str(x).strip() for x in json.loads(passed_raw) if str(x).strip()} if passed_raw else set()
        effective_ns = (
            f"ghcr.io/{args.repo_namespace}"
            if args.namespace == DEFAULT_NAMESPACE and args.repo_namespace
            else args.namespace
        )
        try:
            _, failed = publish_wave(
                args.src,
                args.wave,
                feats,
                repo_namespace=args.repo_namespace,
                namespace=effective_ns,
                run_tests=_parse_bool_flag(args.run_tests),
                passed_features=passed_set,
                dry_run=_parse_bool_flag(args.dry_run),
                summary_path=args.summary_file,
                github_output_path=args.github_output,
            )
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        if failed:
            print(f"Failed to publish in wave {args.wave}: {' '.join(failed)}", file=sys.stderr)
            return 1
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
