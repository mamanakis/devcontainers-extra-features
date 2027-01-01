#!/usr/bin/env python3
"""Generate per-feature SVG status badges, GHCR build-date backfills, and README tables."""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import html
import io
import json
import pathlib
import re
import shutil
import sys
import tarfile
import urllib.parse
import urllib.request
from typing import Any

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import audit_conventions  # noqa: E402
import audit_upstreams  # noqa: E402
import dag  # noqa: E402

DEFAULT_REPO = "mamanakis/devcontainers-features"
DEFAULT_STATUS_BRANCH = "status"
BEGIN_MARKER = "<!-- BEGIN FEATURE STATUS -->"
END_MARKER = "<!-- END FEATURE STATUS -->"

COLOR_BLUE = "#007ec6"
COLOR_GREEN = "#2ea44f"
COLOR_RED = "#cb2431"
COLOR_YELLOW = "#dfb317"
COLOR_GREY = "#9f9f9f"

ALPHA_BUCKETS: tuple[tuple[str, str, str], ...] = (
    ("A-C", "a", "c"),
    ("D-G", "d", "g"),
    ("H-L", "h", "l"),
    ("M-P", "m", "p"),
    ("Q-S", "q", "s"),
    ("T-Z", "t", "z"),
)


def _text_width(text: str) -> int:
    """Estimate pixel width for 11px Verdana/DejaVu Sans badge labels."""
    narrow = set("ijlI1|.,:;!'` ")
    wide = set("mwMW@%")
    width = 0.0
    for ch in text:
        if ch in narrow:
            width += 4.2
        elif ch in wide:
            width += 8.8
        else:
            width += 6.5
    return max(24, int(round(width)) + 12)


def render_badge_svg(label: str, message: str, color: str) -> str:
    """Render a flat Shields-style SVG badge using stdlib only."""
    safe_label = html.escape(label, quote=True)
    safe_msg = html.escape(message, quote=True)
    safe_color = html.escape(color, quote=True)

    lw = _text_width(label)
    mw = _text_width(message)
    total = lw + mw
    lx = lw * 5
    mx = (lw + mw / 2.0) * 10
    ltlen = max(10, (lw - 10) * 10)
    mtlen = max(10, (mw - 10) * 10)

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{total}" height="20" '
        f'role="img" aria-label="{safe_label}: {safe_msg}">\n'
        f"  <title>{safe_label}: {safe_msg}</title>\n"
        f'  <linearGradient id="s" x2="0" y2="100%">\n'
        f'    <stop offset="0" stop-color="#bbb" stop-opacity=".1"/>\n'
        f'    <stop offset="1" stop-opacity=".1"/>\n'
        f"  </linearGradient>\n"
        f'  <clipPath id="r"><rect width="{total}" height="20" rx="3" fill="#fff"/></clipPath>\n'
        f'  <g clip-path="url(#r)">\n'
        f'    <rect width="{lw}" height="20" fill="#555"/>\n'
        f'    <rect x="{lw}" width="{mw}" height="20" fill="{safe_color}"/>\n'
        f'    <rect width="{total}" height="20" fill="url(#s)"/>\n'
        f"  </g>\n"
        f'  <g fill="#fff" text-anchor="middle" '
        f'font-family="Verdana,Geneva,DejaVu Sans,sans-serif" '
        f'text-rendering="geometricPrecision" font-size="110">\n'
        f'    <text aria-hidden="true" x="{int(lx)}" y="150" fill="#010101" '
        f'fill-opacity=".3" transform="scale(.1)" textLength="{ltlen}">{safe_label}</text>\n'
        f'    <text x="{int(lx)}" y="140" transform="scale(.1)" fill="#fff" '
        f'textLength="{ltlen}">{safe_label}</text>\n'
        f'    <text aria-hidden="true" x="{int(round(mx))}" y="150" fill="#010101" '
        f'fill-opacity=".3" transform="scale(.1)" textLength="{mtlen}">{safe_msg}</text>\n'
        f'    <text x="{int(round(mx))}" y="140" transform="scale(.1)" fill="#fff" '
        f'textLength="{mtlen}">{safe_msg}</text>\n'
        f"  </g>\n"
        f"</svg>\n"
    )


def extract_tar_build_date(tar_bytes: bytes) -> str | None:
    """Extract YYYY-MM-DD UTC build date from an OCI feature layer tarball."""
    try:
        with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:*") as tf:
            mtimes = [m.mtime for m in tf.getmembers() if m.mtime and m.mtime > 0]
    except (tarfile.TarError, OSError, EOFError):
        return None
    if not mtimes:
        return None
    ts = dt.datetime.fromtimestamp(max(mtimes), tz=dt.timezone.utc)
    return ts.strftime("%Y-%m-%d")


def fetch_ghcr_build_date(
    feature_oci_id: str,
    version: str,
    namespace: str = dag.DEFAULT_NAMESPACE,
) -> str | None:
    """Fetch the publish/build date (YYYY-MM-DD) of a published feature tag from GHCR."""
    repo_path = f"{namespace.removeprefix('ghcr.io/')}/{feature_oci_id}"
    try:
        token = dag._ghcr_bearer_token(repo_path)
    except dag._TRANSIENT_NET_ERRORS:
        return None
    manifest_url = (
        f"https://ghcr.io/v2/{repo_path}/manifests/{urllib.parse.quote(version, safe='')}"
    )
    req = urllib.request.Request(
        manifest_url,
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
        _, _, body = dag._ghcr_request(req, timeout=20.0)
        manifest = json.loads(body.decode("utf-8"))
    except (*dag._TRANSIENT_NET_ERRORS, json.JSONDecodeError, KeyError):
        return None

    created = str((manifest.get("annotations") or {}).get("org.opencontainers.image.created") or "")
    if re.match(r"^\d{4}-\d{2}-\d{2}", created):
        return created[:10]

    layers = manifest.get("layers") or []
    if not layers or not isinstance(layers[0], dict):
        return None
    digest = layers[0].get("digest")
    if not digest:
        return None

    blob_url = f"https://ghcr.io/v2/{repo_path}/blobs/{urllib.parse.quote(str(digest), safe=':')}"
    blob_req = urllib.request.Request(blob_url, headers={"Authorization": f"Bearer {token}"})
    try:
        _, _, blob_body = dag._ghcr_request(blob_req, timeout=20.0)
        return extract_tar_build_date(blob_body)
    except dag._TRANSIENT_NET_ERRORS:
        return None


def _parse_list_arg(csv_val: str = "", json_val: str = "") -> set[str]:
    items: set[str] = set()
    if json_val.strip():
        loaded = json.loads(json_val)
        if isinstance(loaded, list):
            items.update(str(x).strip() for x in loaded if str(x).strip())
    if csv_val.strip():
        items.update(s.strip() for s in csv_val.split(",") if s.strip())
    return items


def update_status_state(
    nodes: dict[str, dag.FeatureNode],
    existing_state: dict[str, Any] | None = None,
    *,
    passed: set[str] | None = None,
    failed: set[str] | None = None,
    published: set[str] | None = None,
    upstream_versions: dict[str, str] | None = None,
    seed_missing_upstream: bool = False,
    build_date: str | None = None,
    backfill_ghcr: bool = False,
    infer_ci_from_published: bool = False,
    namespace: str = dag.DEFAULT_NAMESPACE,
    max_workers: int = 8,
    now_utc: dt.datetime | None = None,
) -> dict[str, Any]:
    """Merge feature versions, CI test outcomes, upstream tags, and GHCR build dates into status JSON."""
    now = now_utc or dt.datetime.now(dt.timezone.utc)
    today = build_date or now.strftime("%Y-%m-%d")
    passed_set = passed or set()
    failed_set = failed or set()
    published_set = published or set()
    upstream_map = upstream_versions or {}

    prior_features: dict[str, Any] = {}
    if isinstance(existing_state, dict) and isinstance(existing_state.get("features"), dict):
        prior_features = existing_state["features"]

    merged: dict[str, dict[str, Any]] = {}
    need_ghcr: list[tuple[str, str]] = []

    for feat_dir, node in sorted(nodes.items()):
        oci_id = node.feature_id or feat_dir
        prev = prior_features.get(feat_dir) if isinstance(prior_features.get(feat_dir), dict) else {}
        keys = {feat_dir, oci_id}

        pub_ver = prev.get("published_version")
        b_date = prev.get("build_date")
        ci_status = str(prev.get("ci_status") or "unknown")
        ci_updated = prev.get("ci_updated_at")
        last_upstream = prev.get("last_tested_upstream")

        is_failed = bool(keys & failed_set)
        is_passed = bool(keys & passed_set)
        is_published = bool(keys & published_set)

        if is_failed:
            ci_status = "failing"
            ci_updated = today
        elif is_passed:
            ci_status = "passing"
            ci_updated = today

        if is_published:
            pub_ver = node.version
            b_date = today
            if not is_failed:
                ci_status = "passing"
                ci_updated = today

        observed_upstream = str(upstream_map.get(feat_dir) or upstream_map.get(oci_id) or "").strip()
        if observed_upstream:
            if is_passed or (is_published and not is_failed):
                last_upstream = observed_upstream
            elif seed_missing_upstream and not last_upstream and not is_failed:
                last_upstream = observed_upstream

        entry: dict[str, Any] = {
            "id": oci_id,
            "version": node.version,
            "published_version": pub_ver,
            "ci_status": ci_status,
            "ci_updated_at": ci_updated,
            "build_date": b_date,
        }
        if last_upstream:
            entry["last_tested_upstream"] = last_upstream
        merged[feat_dir] = entry

        if backfill_ghcr and (not pub_ver or not b_date):
            need_ghcr.append((feat_dir, oci_id))

    if need_ghcr:
        def _lookup(item: tuple[str, str]) -> tuple[str, str | None, str | None]:
            feat_dir, oci_id = item
            highest = dag.get_highest_published_version(oci_id, namespace)
            fetched_date = fetch_ghcr_build_date(oci_id, highest, namespace) if highest else None
            return feat_dir, highest, fetched_date

        workers = max(1, min(max_workers, len(need_ghcr)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            for feat_dir, highest, fetched_date in pool.map(_lookup, need_ghcr):
                entry = merged[feat_dir]
                if highest and not entry["published_version"]:
                    entry["published_version"] = highest
                if fetched_date and not entry["build_date"]:
                    entry["build_date"] = fetched_date

    if infer_ci_from_published:
        for entry in merged.values():
            if entry["published_version"] and entry["ci_status"] == "unknown":
                entry["ci_status"] = "passing"
                entry["ci_updated_at"] = entry["build_date"] or today

    return {
        "schema_version": 1,
        "updated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "features": merged,
    }


def plan_scheduled_tests(
    nodes: dict[str, dag.FeatureNode],
    existing_state: dict[str, Any] | None = None,
    upstream_results: list[audit_upstreams.UpstreamAuditResult] | None = None,
    *,
    max_features: int = 40,
    canary_per_wave0: int = 1,
) -> dict[str, Any]:
    """Select monthly canary + upstream-delta features up to max_features."""
    if max_features < 0:
        raise ValueError("max_features must be >= 0")

    prior_features: dict[str, Any] = {}
    if isinstance(existing_state, dict) and isinstance(existing_state.get("features"), dict):
        prior_features = existing_state["features"]

    upstream_map: dict[str, str] = {}
    for res in upstream_results or []:
        if res.status == "OK" and res.latest_tag and res.feature in nodes:
            upstream_map[res.feature] = res.latest_tag

    wave0_cores: list[str] = []
    hybrid_standalone: list[str] = []
    for name, node in sorted(nodes.items()):
        install_sh = node.path / "install.sh"
        sh_text = install_sh.read_text(encoding="utf-8", errors="replace") if install_sh.is_file() else ""
        tier = audit_conventions.classify_feature(name, node, sh_text)["tier"]
        if tier == "wave0-core":
            wave0_cores.append(name)
        elif tier in ("hybrid", "standalone"):
            hybrid_standalone.append(name)

    wave0_canaries = dag.select_canary_dependents(
        nodes, wave0_cores, max_per_upstream=canary_per_wave0
    )

    tier1_all: list[str] = []
    seen: set[str] = set()
    for feat in wave0_cores + wave0_canaries:
        if feat not in seen:
            tier1_all.append(feat)
            seen.add(feat)

    tier2_all: list[str] = []
    for feat in sorted(upstream_map):
        if feat in seen:
            continue
        prev = prior_features.get(feat)
        prev_tag = prev.get("last_tested_upstream") if isinstance(prev, dict) else None
        if prev_tag and str(prev_tag) != upstream_map[feat]:
            tier2_all.append(feat)
            seen.add(feat)

    tier3_all = [feat for feat in hybrid_standalone if feat not in seen]

    ordered = tier1_all + tier2_all + tier3_all
    selected = ordered[:max_features] if max_features > 0 else []
    selected_set = set(selected)

    return {
        "max_features": max_features,
        "selected": selected,
        "selected_csv": ",".join(selected),
        "tier1_core_canaries": [f for f in tier1_all if f in selected_set],
        "tier2_upstream_delta": [f for f in tier2_all if f in selected_set],
        "tier3_hybrid_standalone": [f for f in tier3_all if f in selected_set],
        "deferred_delta": [f for f in tier2_all if f not in selected_set],
        "upstream_versions": upstream_map,
    }


def format_scheduled_plan_summary(plan: dict[str, Any]) -> str:
    """Render a Markdown summary table for plan_scheduled_tests()."""
    selected = plan["selected"]
    lines = [
        "## Monthly Scheduled Test Plan (Tiered Canaries + Upstream-Delta)",
        "",
        f"**Selected:** `{len(selected)}` / `{plan['max_features']}` max | "
        f"**Tracked Upstreams:** `{len(plan['upstream_versions'])}`",
        "",
        "| Tier | Count | Features |",
        "| :--- | :---: | :--- |",
    ]
    tiers = (
        ("Tier 1: Wave 0 Cores & Canaries", plan["tier1_core_canaries"]),
        ("Tier 2: Upstream-Delta Changed", plan["tier2_upstream_delta"]),
        ("Tier 3: Hybrid & Standalone Canaries", plan["tier3_hybrid_standalone"]),
    )
    for label, feats in tiers:
        feat_str = ", ".join(f"`{f}`" for f in feats) if feats else "_none_"
        lines.append(f"| {label} | {len(feats)} | {feat_str} |")

    deferred = plan.get("deferred_delta") or []
    if deferred:
        lines.extend(
            [
                "",
                f"_Deferred upstream-delta features due to cap ({len(deferred)}):_ "
                + ", ".join(f"`{f}`" for f in deferred),
            ]
        )
    lines.append("")
    return "\n".join(lines)


def badge_specs_for_entry(entry: dict[str, Any]) -> dict[str, tuple[str, str, str]]:
    """Return (label, message, color) tuples for version, ci, and build badges."""
    local_ver = str(entry.get("version") or "0.0.0")
    pub_ver = entry.get("published_version")

    if pub_ver:
        pub_str = str(pub_ver)
        if (
            dag.SEMVER_RE.match(local_ver)
            and dag.SEMVER_RE.match(pub_str)
            and dag.parse_semver(local_ver) > dag.parse_semver(pub_str)
        ):
            ver_spec = ("version", f"v{local_ver} (pending)", COLOR_YELLOW)
        else:
            ver_spec = ("version", f"v{pub_str}", COLOR_BLUE)
    else:
        ver_spec = ("version", f"v{local_ver} (unpublished)", COLOR_GREY)

    ci_raw = str(entry.get("ci_status") or "unknown").lower()
    if ci_raw == "passing":
        ci_spec = ("ci", "passing", COLOR_GREEN)
    elif ci_raw == "failing":
        ci_spec = ("ci", "failing", COLOR_RED)
    else:
        ci_spec = ("ci", "unknown", COLOR_GREY)

    b_date = entry.get("build_date")
    if b_date:
        build_spec = ("build", str(b_date), COLOR_BLUE)
    else:
        build_spec = ("build", "unpublished", COLOR_GREY)

    return {
        "version": ver_spec,
        "ci": ci_spec,
        "build": build_spec,
    }


STATUS_BRANCH_README = """# Feature Status Branch

> **Do not delete this branch.** This is an orphan branch that must remain in the repository.

## Why this branch exists

This branch stores generated status artifacts for all devcontainer features in `main`:

- **`badges/<feature>/{version,ci,build}.svg`** — Live SVG status badges embedded in the `main` branch `README.md`. Deleting this branch will immediately break all feature badge images in `README.md`.
- **`status.json`** — Persistent state tracking each feature's published version, CI test status, and GHCR build date across incremental workflow runs. Deleting this branch will lose accumulated CI status history.

## Maintenance

This branch is automatically maintained by [`.github/workflows/update-status.yml`](../../blob/main/.github/workflows/update-status.yml) using `scripts/feature_status.py` during releases, scheduled tests, and CI runs. Do not edit files on this branch manually—changes will be overwritten on the next run.
"""


def write_status_artifacts(state: dict[str, Any], out_dir: pathlib.Path) -> None:
    """Write README.md, status.json, and per-feature SVG badges into out_dir, pruning removed features."""
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "README.md").write_text(STATUS_BRANCH_README, encoding="utf-8", newline="\n")
    status_path = out_dir / "status.json"
    status_path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")

    badges_root = out_dir / "badges"
    badges_root.mkdir(parents=True, exist_ok=True)
    features: dict[str, Any] = state.get("features") or {}

    for child in badges_root.iterdir():
        if child.name not in features:
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink()

    for feat_dir, entry in sorted(features.items()):
        feat_badge_dir = badges_root / feat_dir
        feat_badge_dir.mkdir(parents=True, exist_ok=True)
        expected_files: set[str] = set()
        for kind, (label, message, color) in badge_specs_for_entry(entry).items():
            filename = f"{kind}.svg"
            expected_files.add(filename)
            svg = render_badge_svg(label, message, color)
            (feat_badge_dir / filename).write_text(svg, encoding="utf-8", newline="\n")
        for existing_file in feat_badge_dir.iterdir():
            if existing_file.name not in expected_files:
                if existing_file.is_dir() and not existing_file.is_symlink():
                    shutil.rmtree(existing_file)
                else:
                    existing_file.unlink()


def _bucket_for_feature(name: str) -> str:
    first = name[:1].lower()
    for label, start, end in ALPHA_BUCKETS:
        if start <= first <= end:
            return label
    return "0-9 & Other"


def render_readme_section(
    nodes: dict[str, dag.FeatureNode],
    repo: str = DEFAULT_REPO,
    status_branch: str = DEFAULT_STATUS_BRANCH,
) -> str:
    """Render the collapsible alphabetical feature badge tables for README.md."""
    base_url = f"https://raw.githubusercontent.com/{repo}/{status_branch}/badges"
    grouped: dict[str, list[str]] = {label: [] for label, _, _ in ALPHA_BUCKETS}
    grouped["0-9 & Other"] = []

    for feat_dir in sorted(nodes):
        grouped[_bucket_for_feature(feat_dir)].append(feat_dir)

    lines: list[str] = [
        BEGIN_MARKER,
        f"Status badges for all **{len(nodes)}** features are published to the "
        f"[`{status_branch}`](https://github.com/{repo}/tree/{status_branch}) branch "
        f"during release and scheduled CI runs.",
        "",
    ]

    first_open = True
    for bucket_label in [b[0] for b in ALPHA_BUCKETS] + ["0-9 & Other"]:
        feats = grouped[bucket_label]
        if not feats:
            continue
        open_attr = " open" if first_open else ""
        first_open = False
        lines.extend(
            [
                f"<details{open_attr}>",
                f"<summary><b>Features {bucket_label}</b> ({len(feats)})</summary>",
                "",
                "| Feature | Version | CI Status | Build Date |",
                "| :--- | :---: | :---: | :---: |",
            ]
        )
        for feat in feats:
            ver_badge = f"![version]({base_url}/{feat}/version.svg)"
            ci_badge = f"![ci]({base_url}/{feat}/ci.svg)"
            build_badge = f"![build]({base_url}/{feat}/build.svg)"
            lines.append(f"| [`{feat}`](./src/{feat}) | {ver_badge} | {ci_badge} | {build_badge} |")
        lines.extend(["", "</details>", ""])

    lines.append(END_MARKER)
    return "\n".join(lines)


def sync_readme(
    readme_path: pathlib.Path,
    nodes: dict[str, dag.FeatureNode],
    repo: str = DEFAULT_REPO,
    status_branch: str = DEFAULT_STATUS_BRANCH,
    check: bool = False,
) -> bool:
    """Insert or update the feature status section in README.md. Returns True if already in sync."""
    original = readme_path.read_text(encoding="utf-8")
    section = render_readme_section(nodes, repo=repo, status_branch=status_branch)

    if BEGIN_MARKER in original and END_MARKER in original:
        pattern = re.compile(
            rf"{re.escape(BEGIN_MARKER)}.*?{re.escape(END_MARKER)}",
            re.DOTALL,
        )
        updated = pattern.sub(lambda _: section, original, count=1)
    else:
        sep = "" if original.endswith("\n") else "\n"
        updated = f"{original}{sep}\n## Feature Status\n\n{section}\n"

    in_sync = updated == original
    if not check and not in_sync:
        readme_path.write_text(updated, encoding="utf-8", newline="\n")
    return in_sync


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage feature status badges and README status table")
    parser.add_argument("--src", type=pathlib.Path, default=pathlib.Path("src"))
    parser.add_argument("--namespace", default=dag.DEFAULT_NAMESPACE)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_upd = sub.add_parser("update", help="Update status.json and render SVG badges")
    p_upd.add_argument("--src", type=pathlib.Path, default=argparse.SUPPRESS)
    p_upd.add_argument("--namespace", default=argparse.SUPPRESS)
    p_upd.add_argument("--state-file", type=pathlib.Path, default=None)
    p_upd.add_argument("--out-dir", type=pathlib.Path, required=True)
    p_upd.add_argument("--passed", default="", help="Comma-separated passed features")
    p_upd.add_argument("--passed-json", default="", help="JSON array of passed features")
    p_upd.add_argument("--failed", default="", help="Comma-separated failed features")
    p_upd.add_argument("--failed-json", default="", help="JSON array of failed features")
    p_upd.add_argument("--published", default="", help="Comma-separated newly published features")
    p_upd.add_argument("--published-json", default="", help="JSON array of newly published features")
    p_upd.add_argument("--upstream-versions-file", type=pathlib.Path, default=None)
    p_upd.add_argument("--seed-missing-upstream", action="store_true")
    p_upd.add_argument("--build-date", default="", help="Explicit YYYY-MM-DD build date override")
    p_upd.add_argument("--backfill-ghcr", action="store_true")
    p_upd.add_argument("--infer-ci-from-published", action="store_true")
    p_upd.add_argument("--workers", type=int, default=8)

    p_plan = sub.add_parser(
        "plan-scheduled",
        help="Plan monthly tiered canary + upstream-delta test batch",
    )
    p_plan.add_argument("--src", type=pathlib.Path, default=argparse.SUPPRESS)
    p_plan.add_argument("--namespace", default=argparse.SUPPRESS)
    p_plan.add_argument("--state-file", type=pathlib.Path, default=None)
    p_plan.add_argument("--max-features", type=int, default=40)
    p_plan.add_argument("--canary-per-wave0", type=int, default=1)
    p_plan.add_argument("--workers", type=int, default=8)
    p_plan.add_argument("--github-output", type=pathlib.Path, default=None)
    p_plan.add_argument("--summary-file", type=pathlib.Path, default=None)
    p_plan.add_argument("--upstream-versions-out", type=pathlib.Path, default=None)
    p_plan.add_argument("--json", action="store_true", dest="as_json")

    p_rdm = sub.add_parser("readme", help="Sync feature status badge tables into README.md")
    p_rdm.add_argument("--src", type=pathlib.Path, default=argparse.SUPPRESS)
    p_rdm.add_argument("--namespace", default=argparse.SUPPRESS)
    p_rdm.add_argument("--readme", type=pathlib.Path, default=pathlib.Path("README.md"))
    p_rdm.add_argument("--repo", default=DEFAULT_REPO)
    p_rdm.add_argument("--status-branch", default=DEFAULT_STATUS_BRANCH)
    p_rdm.add_argument("--check", action="store_true")

    args = parser.parse_args(argv)
    nodes = dag.load_features(args.src, args.namespace)

    if args.cmd == "update":
        existing: dict[str, Any] | None = None
        state_path = args.state_file or (args.out_dir / "status.json")
        if state_path.is_file():
            existing = json.loads(state_path.read_text(encoding="utf-8"))

        upstream_versions: dict[str, str] = {}
        if args.upstream_versions_file and args.upstream_versions_file.is_file():
            loaded_up = json.loads(args.upstream_versions_file.read_text(encoding="utf-8"))
            if isinstance(loaded_up, dict):
                upstream_versions = {
                    str(k): str(v) for k, v in loaded_up.items() if str(k).strip() and str(v).strip()
                }

        state = update_status_state(
            nodes,
            existing,
            passed=_parse_list_arg(args.passed, args.passed_json),
            failed=_parse_list_arg(args.failed, args.failed_json),
            published=_parse_list_arg(args.published, args.published_json),
            upstream_versions=upstream_versions,
            seed_missing_upstream=args.seed_missing_upstream,
            build_date=args.build_date.strip() or None,
            backfill_ghcr=args.backfill_ghcr,
            infer_ci_from_published=args.infer_ci_from_published,
            namespace=args.namespace,
            max_workers=args.workers,
        )
        write_status_artifacts(state, args.out_dir)
        print(f"Wrote status.json and SVG badges for {len(state['features'])} feature(s) to {args.out_dir}")
        return 0

    if args.cmd == "plan-scheduled":
        existing_plan_state: dict[str, Any] | None = None
        if args.state_file and args.state_file.is_file():
            existing_plan_state = json.loads(args.state_file.read_text(encoding="utf-8"))

        token = audit_upstreams._resolve_token()
        upstream_results = audit_upstreams.audit_all(
            args.src, max_workers=args.workers, token=token
        )
        plan = plan_scheduled_tests(
            nodes,
            existing_plan_state,
            upstream_results,
            max_features=args.max_features,
            canary_per_wave0=args.canary_per_wave0,
        )
        if args.upstream_versions_out:
            args.upstream_versions_out.write_text(
                json.dumps(plan["upstream_versions"], sort_keys=True),
                encoding="utf-8",
            )
        if args.github_output:
            with args.github_output.open("a", encoding="utf-8") as fh:
                fh.write(f"features_csv={plan['selected_csv']}\n")
                fh.write(f"selected_count={len(plan['selected'])}\n")
                fh.write(
                    f"upstream_versions_json={json.dumps(plan['upstream_versions'], separators=(',', ':'), sort_keys=True)}\n"
                )
        if args.summary_file:
            with args.summary_file.open("a", encoding="utf-8") as fh:
                fh.write(format_scheduled_plan_summary(plan) + "\n")

        if args.as_json:
            print(json.dumps(plan, indent=2))
        else:
            print(format_scheduled_plan_summary(plan))
        return 0

    if args.cmd == "readme":
        in_sync = sync_readme(
            args.readme,
            nodes,
            repo=args.repo,
            status_branch=args.status_branch,
            check=args.check,
        )
        if args.check and not in_sync:
            print(f"ERROR: {args.readme} feature status section is out of sync.", file=sys.stderr)
            return 1
        print(f"{args.readme} feature status section {'is up to date' if in_sync else 'updated'} ({len(nodes)} features).")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
