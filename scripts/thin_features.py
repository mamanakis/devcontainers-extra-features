#!/usr/bin/env python3
"""Declarative thin-feature classifier, template renderer, and CI drift checker."""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from collections import Counter
from typing import Any

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import bump  # noqa: E402
import dag  # noqa: E402

DEFAULT_NANOLAYER_VERSION = "v0.7.0"
DEFAULT_TEMPLATES_DIR = pathlib.Path("templates") / "thin"

FAMILY_UPSTREAM: dict[str, str] = {
    "gh-release": "gh-release",
    "apt-get": "apt-get-packages",
    "homebrew": "homebrew-package",
    "npm": "npm-package",
    "pipx": "pipx-package",
    "asdf": "asdf-package",
    "sdkman": "sdkman",
}
UPSTREAM_TO_FAMILY: dict[str, str] = {v: k for k, v in FAMILY_UPSTREAM.items()}
WAVE0_CORE_FEATURES: frozenset[str] = dag.WAVE0_BASE_FEATURES | frozenset({"bash-command"})

BUILTIN_TEMPLATES: dict[str, str] = {
    "gh-release": (
        "#!/bin/sh\nset -e\n\n. ./library_scripts.sh\n\n"
        'ensure_nanolayer nanolayer_location "{{NANOLAYER_VERSION}}"\n\n'
        '"$nanolayer_location" \\\n    install \\\n    devcontainer-feature \\\n'
        '    "{{NAMESPACE}}/gh-release:{{UPSTREAM_VERSION}}" \\\n'
        "    --option repo='{{REPO}}' \\\n"
        "    --option binaryNames='{{BINARY_NAMES}}' \\\n"
        '    --option version="${{{VERSION_ENV}}:-{{VERSION_DEFAULT}}}"{{EXTRA_OPTIONS}}\n\n'
        "echo 'Done!'\n"
    ),
    "apt-get": (
        "#!/bin/sh\nset -e\n\n. ./library_scripts.sh\n\n"
        'ensure_nanolayer nanolayer_location "{{NANOLAYER_VERSION}}"\n\n'
        '"$nanolayer_location" \\\n    install \\\n    devcontainer-feature \\\n'
        '    "{{NAMESPACE}}/apt-get-packages:{{UPSTREAM_VERSION}}" \\\n'
        "    --option packages='{{PACKAGES}}'{{EXTRA_OPTIONS}}\n\n"
        "echo 'Done!'\n"
    ),
    "homebrew": (
        "#!/bin/sh\nset -e\n\n. ./library_scripts.sh\n\n"
        'ensure_nanolayer nanolayer_location "{{NANOLAYER_VERSION}}"\n\n'
        '"$nanolayer_location" \\\n    install \\\n    devcontainer-feature \\\n'
        '    "{{NAMESPACE}}/homebrew-package:{{UPSTREAM_VERSION}}" \\\n'
        "    --option package='{{PACKAGE}}' \\\n"
        '    --option version="${{{VERSION_ENV}}:-{{VERSION_DEFAULT}}}"{{EXTRA_OPTIONS}}\n\n'
        "echo 'Done!'\n"
    ),
    "npm": (
        "#!/bin/sh\nset -e\n\n. ./library_scripts.sh\n\n"
        'ensure_nanolayer nanolayer_location "{{NANOLAYER_VERSION}}"\n\n'
        '"$nanolayer_location" \\\n    install \\\n    devcontainer-feature \\\n'
        '    "{{NAMESPACE}}/npm-package:{{UPSTREAM_VERSION}}" \\\n'
        "    --option package='{{PACKAGE}}' \\\n"
        '    --option version="${{{VERSION_ENV}}:-{{VERSION_DEFAULT}}}"{{EXTRA_OPTIONS}}\n\n'
        "echo 'Done!'\n"
    ),
    "pipx": (
        "#!/bin/sh\nset -e\n\n. ./library_scripts.sh\n\n"
        'ensure_nanolayer nanolayer_location "{{NANOLAYER_VERSION}}"\n\n'
        '"$nanolayer_location" \\\n    install \\\n    devcontainer-feature \\\n'
        '    "{{NAMESPACE}}/pipx-package:{{UPSTREAM_VERSION}}" \\\n'
        "    --option package='{{PACKAGE}}' \\\n"
        '    --option version="${{{VERSION_ENV}}:-{{VERSION_DEFAULT}}}"{{EXTRA_OPTIONS}}\n\n'
        "echo 'Done!'\n"
    ),
    "asdf": (
        "#!/bin/sh\nset -e\n\n. ./library_scripts.sh\n\n"
        'ensure_nanolayer nanolayer_location "{{NANOLAYER_VERSION}}"\n\n'
        '"$nanolayer_location" \\\n    install \\\n    devcontainer-feature \\\n'
        '    "{{NAMESPACE}}/asdf-package:{{UPSTREAM_VERSION}}" \\\n'
        "    --option plugin='{{PLUGIN}}' \\\n"
        '    --option version="${{{VERSION_ENV}}:-{{VERSION_DEFAULT}}}"{{EXTRA_OPTIONS}}\n\n'
        "echo 'Done!'\n"
    ),
    "sdkman": (
        "#!/bin/sh\nset -e\n\n. ./library_scripts.sh\n\n"
        'ensure_nanolayer nanolayer_location "{{NANOLAYER_VERSION}}"\n\n'
        '"$nanolayer_location" \\\n    install \\\n    devcontainer-feature \\\n'
        '    "{{NAMESPACE}}/sdkman:{{UPSTREAM_VERSION}}" \\\n'
        "    --option candidate='{{CANDIDATE}}' \\\n"
        '    --option version="${{{VERSION_ENV}}:-{{VERSION_DEFAULT}}}"{{EXTRA_OPTIONS}}\n\n'
        "echo 'Done!'\n"
    ),
}


def init_templates(templates_dir: pathlib.Path = DEFAULT_TEMPLATES_DIR) -> list[pathlib.Path]:
    """Write canonical thin-feature install.sh.tmpl files with LF line endings."""
    written: list[pathlib.Path] = []
    for kind, content in sorted(BUILTIN_TEMPLATES.items()):
        target = templates_dir / kind / "install.sh.tmpl"
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = content.replace("\r\n", "\n").encode("utf-8")
        if not target.is_file() or target.read_bytes() != payload:
            target.write_bytes(payload)
            written.append(target)
    return written

COMMENT_LINE_RE = re.compile(r"^\s*#.*$", re.MULTILINE)
ROOT_CHECK_BLOCK_RE = re.compile(
    r'if\s+\[\s*"\$\(id -u\)"\s*-ne\s*0\s*\];\s*then[\s\S]*?\bfi\b',
    re.MULTILINE,
)
BESPOKE_LOGIC_RE = re.compile(
    r"(?:^|[;\s|&])(?:curl|wget|tar|unzip|apt-get(?!-packages)|apk|dnf|yum|case|if|for|while|clean_download|updaterc)\b",
    re.MULTILINE,
)


def _strip_standard_boilerplate(install_sh_text: str) -> str:
    cleaned = COMMENT_LINE_RE.sub("", install_sh_text)
    cleaned = ROOT_CHECK_BLOCK_RE.sub("", cleaned)
    return cleaned


def has_bespoke_shell_logic(install_sh_text: str) -> bool:
    """Return True if install.sh contains bespoke OS or package-manager shell logic."""
    return bool(BESPOKE_LOGIC_RE.search(_strip_standard_boilerplate(install_sh_text)))


def _shell_single_quote(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


def _format_option_arg(key: str, value: Any) -> str:
    raw = str(value)
    if raw.startswith("$"):
        return f' \\\n    --option {key}="{raw}"'
    return f" \\\n    --option {key}={_shell_single_quote(raw)}"


def _build_extra_options(kind: str, cfg: dict[str, Any]) -> str:
    parts: list[str] = []

    if kind == "apt-get" and cfg.get("ppas"):
        ppas = cfg["ppas"]
        ppa_str = ",".join(str(p).strip() for p in ppas if str(p).strip()) if isinstance(ppas, list) else str(ppas)
        if ppa_str:
            parts.append(_format_option_arg("ppas", ppa_str))

    if kind in ("npm", "asdf") and cfg.get("buildDeps"):
        raw_deps = cfg["buildDeps"]
        deps_str = (
            ",".join(str(d).strip() for d in raw_deps if str(d).strip())
            if isinstance(raw_deps, list)
            else str(raw_deps).strip()
        )
        if deps_str:
            parts.append(_format_option_arg("buildDeps", deps_str))

    if kind == "npm":
        if cfg.get("nodeVersion"):
            parts.append(_format_option_arg("nodeVersion", str(cfg["nodeVersion"]).strip()))
        if cfg.get("force") is True or str(cfg.get("force", "")).lower() == "true":
            parts.append(_format_option_arg("force", "true"))

    if kind == "asdf" and cfg.get("pluginRepo"):
        parts.append(_format_option_arg("pluginRepo", str(cfg["pluginRepo"])))

    if kind == "sdkman":
        if cfg.get("jdkVersionEnv"):
            default_jdk = str(cfg.get("jdkVersionDefault") or "latest")
            parts.append(_format_option_arg("jdkVersion", f"${{{cfg['jdkVersionEnv']}:-{default_jdk}}}"))
        if cfg.get("jdkDistroEnv"):
            default_distro = str(cfg.get("jdkDistroDefault") or "tem")
            parts.append(_format_option_arg("jdkDistro", f"${{{cfg['jdkDistroEnv']}:-{default_distro}}}"))

    extra = cfg.get("extraOptions")
    if isinstance(extra, dict):
        for key, val in extra.items():
            parts.append(_format_option_arg(str(key), val))

    return "".join(parts)


def render_thin_install_sh(
    x_thin: dict[str, Any],
    upstream_version: str,
    *,
    templates_dir: pathlib.Path = DEFAULT_TEMPLATES_DIR,
    namespace: str = dag.DEFAULT_NAMESPACE,
    nanolayer_version: str = DEFAULT_NANOLAYER_VERSION,
) -> str:
    """Render canonical install.sh content for a declarative x-thin feature config."""
    if not isinstance(x_thin, dict):
        raise ValueError("'x-thin' must be a JSON object")

    kind = str(x_thin.get("kind") or "").strip()
    if kind not in FAMILY_UPSTREAM:
        supported = ", ".join(sorted(FAMILY_UPSTREAM))
        raise ValueError(f"Unsupported x-thin kind {kind!r} (expected one of: {supported})")

    tmpl_path = templates_dir / kind / "install.sh.tmpl"
    if not tmpl_path.is_file():
        raise FileNotFoundError(f"Thin feature template not found: {tmpl_path}")

    nl_ver = str(x_thin.get("nanolayerVersion") or nanolayer_version).strip()
    ver_env = str(x_thin.get("versionEnv") or "VERSION").strip()
    ver_default = str(x_thin.get("versionDefault") or "latest").strip()

    replacements: dict[str, str] = {
        "NANOLAYER_VERSION": nl_ver,
        "NAMESPACE": namespace,
        "UPSTREAM_VERSION": upstream_version,
        "VERSION_ENV": ver_env,
        "VERSION_DEFAULT": ver_default,
        "EXTRA_OPTIONS": _build_extra_options(kind, x_thin),
    }

    if kind == "gh-release":
        repo = str(x_thin.get("repo") or "").strip()
        binary_names = str(x_thin.get("binaryNames") or "").strip()
        if not repo or not binary_names:
            raise ValueError("gh-release x-thin requires non-empty 'repo' and 'binaryNames'")
        replacements["REPO"] = repo
        replacements["BINARY_NAMES"] = binary_names
    elif kind == "apt-get":
        raw_pkgs = x_thin.get("packages")
        if isinstance(raw_pkgs, list):
            pkgs = ",".join(str(p).strip() for p in raw_pkgs if str(p).strip())
        else:
            pkgs = str(raw_pkgs or "").strip()
        if not pkgs:
            raise ValueError("apt-get x-thin requires non-empty 'packages'")
        replacements["PACKAGES"] = pkgs
    elif kind in ("homebrew", "npm", "pipx"):
        pkg = str(x_thin.get("package") or "").strip()
        if not pkg:
            raise ValueError(f"{kind} x-thin requires non-empty 'package'")
        replacements["PACKAGE"] = pkg
    elif kind == "asdf":
        plugin = str(x_thin.get("plugin") or "").strip()
        if not plugin:
            raise ValueError("asdf x-thin requires non-empty 'plugin'")
        replacements["PLUGIN"] = plugin
    elif kind == "sdkman":
        candidate = str(x_thin.get("candidate") or "").strip()
        if not candidate:
            raise ValueError("sdkman x-thin requires non-empty 'candidate'")
        replacements["CANDIDATE"] = candidate

    rendered = tmpl_path.read_text(encoding="utf-8").replace("\r\n", "\n")
    for key, val in replacements.items():
        rendered = rendered.replace(f"{{{{{key}}}}}", val)

    if not rendered.endswith("\n"):
        rendered += "\n"
    return rendered


def classify_feature(
    feat_name: str,
    node: dag.FeatureNode,
    meta: dict[str, Any],
    install_sh_text: str,
) -> dict[str, Any]:
    """Classify a feature into wave0-core, thin-managed, thin-candidate, hybrid, or standalone."""
    x_thin = meta.get("x-thin")
    if feat_name in WAVE0_CORE_FEATURES:
        return {"feature": feat_name, "tier": "wave0-core", "family": UPSTREAM_TO_FAMILY.get(feat_name, feat_name)}

    if isinstance(x_thin, dict) and x_thin.get("kind"):
        return {"feature": feat_name, "tier": "thin-managed", "family": str(x_thin["kind"])}

    uses_nanolayer = "ensure_nanolayer" in install_sh_text or "nanolayer" in install_sh_text
    stripped_sh = _strip_standard_boilerplate(install_sh_text)
    if len(node.deps) == 1 and node.deps[0] in UPSTREAM_TO_FAMILY and uses_nanolayer:
        if not has_bespoke_shell_logic(install_sh_text):
            return {
                "feature": feat_name,
                "tier": "thin-candidate",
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
            "tier": "thin-candidate",
            "family": "sdkman",
        }

    if uses_nanolayer or node.deps:
        return {
            "feature": feat_name,
            "tier": "hybrid",
            "family": ",".join(node.deps) if node.deps else "nanolayer",
        }

    return {"feature": feat_name, "tier": "standalone", "family": "none"}


def classify_all(
    src_root: pathlib.Path = pathlib.Path("src"),
    *,
    feature: str | None = None,
    namespace: str = dag.DEFAULT_NAMESPACE,
) -> list[dict[str, Any]]:
    """Classify all features (or a single feature) under src_root."""
    nodes = dag.load_features(src_root, namespace)
    if feature:
        if feature not in nodes:
            raise ValueError(f"Unknown feature: {feature}")
        names = [feature]
    else:
        names = sorted(nodes)

    results: list[dict[str, Any]] = []
    for name in names:
        node = nodes[name]
        meta = json.loads((node.path / "devcontainer-feature.json").read_text(encoding="utf-8"))
        install_sh = node.path / "install.sh"
        sh_text = install_sh.read_text(encoding="utf-8", errors="replace") if install_sh.is_file() else ""
        results.append(classify_feature(name, node, meta, sh_text))
    return results


def sync_thin_features(
    root: pathlib.Path = pathlib.Path("."),
    *,
    src_root: pathlib.Path | None = None,
    templates_dir: pathlib.Path | None = None,
    feature: str | None = None,
    bump_level: str | None = None,
    check: bool = False,
    dry_run: bool = False,
    namespace: str = dag.DEFAULT_NAMESPACE,
    nanolayer_version: str = DEFAULT_NANOLAYER_VERSION,
) -> tuple[list[dict[str, Any]], int]:
    """Sync or check all thin-managed features. Returns (changed_or_drifted, total_managed)."""
    resolved_src = src_root if src_root is not None else root / "src"
    resolved_tpl = templates_dir if templates_dir is not None else root / DEFAULT_TEMPLATES_DIR
    lib_src = root / "scripts" / "library_scripts.sh"
    canonical_lib: bytes | None = None
    if lib_src.is_file():
        canonical_lib = lib_src.read_bytes().replace(b"\r\n", b"\n")

    nodes = dag.load_features(resolved_src, namespace)
    if feature:
        if feature not in nodes:
            raise ValueError(f"Unknown feature: {feature}")
        names = [feature]
    else:
        names = sorted(nodes)

    drifted: list[dict[str, Any]] = []
    managed_count = 0

    for name in names:
        node = nodes[name]
        meta_path = node.path / "devcontainer-feature.json"
        raw_meta = meta_path.read_text(encoding="utf-8")
        meta = json.loads(raw_meta)
        x_thin = meta.get("x-thin")
        if not isinstance(x_thin, dict):
            continue

        managed_count += 1
        kind = str(x_thin.get("kind") or "").strip()
        if kind not in FAMILY_UPSTREAM:
            raise ValueError(f"{name}: unsupported x-thin kind {kind!r}")

        upstream_feat = FAMILY_UPSTREAM[kind]
        if upstream_feat not in nodes:
            raise ValueError(f"{name}: upstream Wave 0 feature '{upstream_feat}' not found in {resolved_src}")
        upstream_ver = nodes[upstream_feat].version

        expected_sh = render_thin_install_sh(
            x_thin,
            upstream_ver,
            templates_dir=resolved_tpl,
            namespace=namespace,
            nanolayer_version=nanolayer_version,
        )
        install_sh_path = node.path / "install.sh"
        current_sh = (
            install_sh_path.read_bytes().decode("utf-8", errors="replace")
            if install_sh_path.is_file()
            else ""
        )

        reasons: list[str] = []
        if current_sh != expected_sh:
            reasons.append("install.sh")
        if check and has_bespoke_shell_logic(current_sh):
            reasons.append("bespoke-shell-logic")

        expected_after_ref = f"{namespace}/{upstream_feat}"
        installs_after = meta.get("installsAfter")
        after_list = list(installs_after) if isinstance(installs_after, list) else []
        meta_changed = False
        if not any(isinstance(entry, str) and entry.split(":", 1)[0] == expected_after_ref for entry in after_list):
            after_list.append(expected_after_ref)
            meta["installsAfter"] = after_list
            meta_changed = True
            reasons.append("installsAfter")

        lib_target = node.path / "library_scripts.sh"
        lib_changed = False
        if canonical_lib is not None:
            if not lib_target.is_file() or lib_target.read_bytes() != canonical_lib:
                lib_changed = True
                reasons.append("library_scripts.sh")

        if not reasons:
            continue

        old_ver = node.version
        new_ver = old_ver
        if bump_level and not check:
            maj, minor, patch = dag.parse_semver(old_ver)
            nmaj, nmin, npat = bump.bump_semver_tuple(maj, minor, patch, bump_level)
            new_ver = f"{nmaj}.{nmin}.{npat}"
            meta["version"] = new_ver
            meta_changed = True

        drifted.append(
            {
                "feature": name,
                "kind": kind,
                "upstream": f"{upstream_feat}:{upstream_ver}",
                "reasons": reasons,
                "old_version": old_ver,
                "new_version": new_ver,
            }
        )

        if not check and not dry_run:
            if current_sh != expected_sh:
                install_sh_path.write_bytes(expected_sh.encode("utf-8"))
                try:
                    install_sh_path.chmod(0o755)
                except OSError:
                    pass
            if lib_changed and canonical_lib is not None:
                lib_target.write_bytes(canonical_lib)
                try:
                    lib_target.chmod(0o755)
                except OSError:
                    pass
            if meta_changed:
                meta_path.write_text(json.dumps(meta, indent=4) + "\n", encoding="utf-8", newline="\n")

    return drifted, managed_count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Classify, render, and verify thin redirect features")
    parser.add_argument("--root", type=pathlib.Path, default=pathlib.Path("."))
    parser.add_argument("--src", type=pathlib.Path, default=None)
    parser.add_argument("--templates", type=pathlib.Path, default=None)
    parser.add_argument("--namespace", default=dag.DEFAULT_NAMESPACE)
    parser.add_argument("--nanolayer-version", default=DEFAULT_NANOLAYER_VERSION)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify zero drift across all thin-managed features (shorthand for 'check')",
    )

    sub = parser.add_subparsers(dest="cmd")

    p_cls = sub.add_parser("classify", help="Classify features by architecture tier")
    p_cls.add_argument("--feature", default=None)
    p_cls.add_argument("--json", action="store_true", dest="as_json")

    p_sync = sub.add_parser("sync", help="Render install.sh and sync metadata for thin-managed features")
    p_sync.add_argument("--feature", default=None)
    p_sync.add_argument("--bump", choices=("patch", "minor", "major"), default=None)
    p_sync.add_argument("--dry-run", action="store_true")

    p_chk = sub.add_parser("check", help="Check all thin-managed features for template/pin drift")
    p_chk.add_argument("--feature", default=None)

    sub.add_parser("init-templates", help="Write canonical templates/thin/<kind>/install.sh.tmpl files")

    args = parser.parse_args(argv)
    src_root = args.src if args.src is not None else args.root / "src"

    if args.cmd == "init-templates":
        tpl_dir = args.templates if args.templates is not None else args.root / DEFAULT_TEMPLATES_DIR
        written = init_templates(tpl_dir)
        print(f"Initialized {len(written)}/{len(BUILTIN_TEMPLATES)} thin template(s) under {tpl_dir}.")
        return 0

    if args.cmd == "classify":
        try:
            items = classify_all(src_root, feature=args.feature, namespace=args.namespace)
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

        counts = Counter(item["tier"] for item in items)
        if args.as_json:
            print(json.dumps({"counts": dict(sorted(counts.items())), "features": items}, indent=2))
        else:
            print(f"Classified {len(items)} feature(s):")
            for tier in ("wave0-core", "thin-managed", "thin-candidate", "hybrid", "standalone"):
                print(f"  - {tier}: {counts.get(tier, 0)}")
            if args.feature:
                item = items[0]
                print(f"Feature '{item['feature']}': tier={item['tier']} family={item['family']}")
        return 0

    if args.cmd == "check" or (args.cmd is None and args.check):
        feat_arg = getattr(args, "feature", None)
        try:
            drifted, total = sync_thin_features(
                args.root,
                src_root=args.src,
                templates_dir=args.templates,
                feature=feat_arg,
                check=True,
                namespace=args.namespace,
                nanolayer_version=args.nanolayer_version,
            )
        except (ValueError, FileNotFoundError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

        if drifted:
            print(f"Drift detected in {len(drifted)}/{total} thin-managed feature(s):", file=sys.stderr)
            for item in drifted:
                print(
                    f"  - {item['feature']} ({item['kind']} -> {item['upstream']}): "
                    f"{', '.join(item['reasons'])}",
                    file=sys.stderr,
                )
            return 1
        print(f"OK: {total} thin-managed feature(s) verified with zero drift.")
        return 0

    if args.cmd == "sync":
        try:
            updated, total = sync_thin_features(
                args.root,
                src_root=args.src,
                templates_dir=args.templates,
                feature=args.feature,
                bump_level=args.bump,
                check=False,
                dry_run=args.dry_run,
                namespace=args.namespace,
                nanolayer_version=args.nanolayer_version,
            )
        except (ValueError, FileNotFoundError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

        prefix = "[dry-run] " if args.dry_run else ""
        for item in updated:
            ver_note = (
                f" ({item['old_version']} -> {item['new_version']})"
                if item["new_version"] != item["old_version"]
                else ""
            )
            print(
                f"{prefix}{item['feature']}: synced {', '.join(item['reasons'])} "
                f"[{item['upstream']}]{ver_note}"
            )
        print(f"{prefix}Synced {len(updated)}/{total} thin-managed feature(s).")
        return 0

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
