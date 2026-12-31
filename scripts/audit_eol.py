#!/usr/bin/env python3
"""Audit Linux distro images and default runtime versions against endoflife.date."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import re
import sys
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from typing import Any, Callable

API_BASE = "https://endoflife.date/api/v1/products"

DEBIAN_CODENAMES = {
    "jessie": "8",
    "stretch": "9",
    "buster": "10",
    "bullseye": "11",
    "bookworm": "12",
    "trixie": "13",
    "forky": "14",
}
UBUNTU_CODENAMES = {
    "trusty": "14.04",
    "xenial": "16.04",
    "bionic": "18.04",
    "focal": "20.04",
    "jammy": "22.04",
    "lunar": "23.04",
    "mantic": "23.10",
    "noble": "24.04",
    "oracular": "24.10",
    "plucky": "25.04",
}

DISTRO_TAG_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "debian",
        re.compile(
            r"(?:devcontainers/base:|debian:)(?:debian[-_]?)?"
            r"(jessie|stretch|buster|bullseye|bookworm|trixie|forky|1[0-4]|[89])(?:\b|[-_])",
            re.IGNORECASE,
        ),
    ),
    (
        "ubuntu",
        re.compile(
            r"(?:devcontainers/base:|ubuntu:)(?:ubuntu[-_]?)?"
            r"(trusty|xenial|bionic|focal|jammy|lunar|mantic|noble|oracular|plucky|\d{2}\.\d{2})(?:\b|[-_])",
            re.IGNORECASE,
        ),
    ),
    (
        "alpine",
        re.compile(
            r"(?:devcontainers/base:|alpine:)(?:alpine[-_]?)?(3\.\d+)(?:\b|[-_.])",
            re.IGNORECASE,
        ),
    ),
)

OPTION_PRODUCT_MAP: dict[str, str] = {
    "jdkversion": "eclipse-temurin",
    "javaversion": "eclipse-temurin",
    "pythonversion": "python",
    "nodeversion": "nodejs",
    "goversion": "go",
    "dotnetversion": "dotnet",
    "rubyversion": "ruby",
    "postgresversion": "postgresql",
}

VERSION_NUM_RE = re.compile(r"^v?(\d+(?:\.\d+)?)")


@dataclass(frozen=True)
class EolFinding:
    source: str
    feature: str
    product: str
    release: str
    eol_date: str
    status: str  # OK, WARNING, EOL, UNKNOWN
    detail: str


def fetch_product_releases(product: str) -> list[dict[str, Any]]:
    """Fetch normalized release records from endoflife.date v1 API."""
    url = f"{API_BASE}/{product}"
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "devcontainers-audit-eol"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    if isinstance(payload, dict):
        result = payload.get("result")
        if isinstance(result, dict) and isinstance(result.get("releases"), list):
            return result["releases"]
    if isinstance(payload, list):
        return payload
    return []


def _normalize_release_id(product: str, raw: str) -> str:
    val = raw.strip().lower()
    if product == "debian":
        return DEBIAN_CODENAMES.get(val, val)
    if product == "ubuntu":
        return UBUNTU_CODENAMES.get(val, val)
    if product in ("eclipse-temurin", "nodejs", "postgresql"):
        return val.split(".", 1)[0]
    return val


def _extract_eol_info(record: dict[str, Any]) -> tuple[bool | None, str]:
    """Return (is_eol_flag_or_none, eol_date_iso_or_empty) from v1 or v0 API record."""
    if "eolFrom" in record or "isEol" in record:
        eol_from = record.get("eolFrom")
        is_eol = record.get("isEol")
        return (bool(is_eol) if isinstance(is_eol, bool) else None), (str(eol_from) if eol_from else "")
    eol_val = record.get("eol")
    if isinstance(eol_val, bool):
        return eol_val, ""
    if isinstance(eol_val, str):
        return None, eol_val
    return None, ""


def _match_release_record(
    product: str,
    release: str,
    records: list[dict[str, Any]],
) -> dict[str, Any] | None:
    norm = _normalize_release_id(product, release)
    for rec in records:
        name = str(rec.get("name") or rec.get("cycle") or "").strip().lower()
        codename = str(rec.get("codename") or "").strip().lower()
        if norm == name or (codename and norm == codename):
            return rec
    return None


def classify_release(
    product: str,
    release: str,
    records: list[dict[str, Any]],
    *,
    today: dt.date | None = None,
    warn_days: int = 90,
) -> tuple[str, str, str]:
    """Return (status, eol_date_str, detail) for a product release."""
    ref_date = today or dt.datetime.now(dt.timezone.utc).date()
    rec = _match_release_record(product, release, records)
    if rec is None:
        return "UNKNOWN", "", f"Release '{release}' not found in endoflife.date/{product}"

    is_eol_flag, eol_str = _extract_eol_info(rec)
    eol_date: dt.date | None = None
    if re.match(r"^\d{4}-\d{2}-\d{2}", eol_str):
        try:
            eol_date = dt.date.fromisoformat(eol_str[:10])
        except ValueError:
            eol_date = None

    if eol_date is not None:
        if eol_date < ref_date or is_eol_flag is True:
            return "EOL", eol_date.isoformat(), f"Reached EOL on {eol_date.isoformat()}"
        days_left = (eol_date - ref_date).days
        if days_left <= warn_days:
            return "WARNING", eol_date.isoformat(), f"Reaches EOL in {days_left} day(s) ({eol_date.isoformat()})"
        return "OK", eol_date.isoformat(), f"Supported until {eol_date.isoformat()}"

    if is_eol_flag is True:
        return "EOL", "eol", "Marked EOL upstream"
    return "OK", "active", "Active upstream support"


def discover_references(
    root: pathlib.Path = pathlib.Path("."),
    feature: str | None = None,
    include_workflows: bool = True,
) -> list[tuple[str, str, str, str]]:
    """Return unique (source_rel_path, feature_name, product, release) tuples."""
    found: list[tuple[str, str, str, str]] = []
    seen: set[tuple[str, str, str, str]] = set()

    def _add(rel_path: str, feat: str, product: str, release: str) -> None:
        norm = _normalize_release_id(product, release)
        key = (rel_path, feat, product, norm)
        if key not in seen:
            seen.add(key)
            found.append(key)

    def _scan_text(path: pathlib.Path, feat: str) -> None:
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        for product, pattern in DISTRO_TAG_PATTERNS:
            for match in pattern.finditer(text):
                _add(rel, feat, product, match.group(1))

    src_root = root / "src"
    test_root = root / "test"

    feat_names: list[str]
    if feature:
        feat_names = [feature]
    elif src_root.is_dir():
        feat_names = sorted(p.name for p in src_root.iterdir() if p.is_dir())
    else:
        feat_names = []

    for feat in feat_names:
        meta_path = src_root / feat / "devcontainer-feature.json"
        if meta_path.is_file():
            _scan_text(meta_path, feat)
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                meta = {}
            options = meta.get("options") if isinstance(meta, dict) else None
            if isinstance(options, dict):
                rel = meta_path.relative_to(root).as_posix()
                for opt_name, opt_spec in options.items():
                    product = OPTION_PRODUCT_MAP.get(opt_name.lower())
                    if not product or not isinstance(opt_spec, dict):
                        continue
                    default_val = str(opt_spec.get("default") or "").strip().lower()
                    if not default_val or default_val in ("latest", "none", "lts", "os-provided", "system"):
                        continue
                    ver_match = VERSION_NUM_RE.match(default_val)
                    if ver_match:
                        _add(rel, feat, product, ver_match.group(1))

        install_sh = src_root / feat / "install.sh"
        if install_sh.is_file():
            _scan_text(install_sh, feat)

        feat_test_dir = test_root / feat
        if feat_test_dir.is_dir():
            for test_file in sorted(feat_test_dir.iterdir()):
                if test_file.is_file() and test_file.suffix in (".json", ".sh"):
                    _scan_text(test_file, feat)

    if include_workflows and not feature:
        wf_dir = root / ".github" / "workflows"
        if wf_dir.is_dir():
            for wf in sorted(wf_dir.glob("*.yml")):
                _scan_text(wf, "workflow")

    return found


def audit_eol(
    root: pathlib.Path = pathlib.Path("."),
    *,
    feature: str | None = None,
    include_workflows: bool = True,
    today: dt.date | None = None,
    warn_days: int = 90,
    fetcher: Callable[[str], list[dict[str, Any]]] = fetch_product_releases,
) -> list[EolFinding]:
    """Scan repository references and classify each against endoflife.date."""
    refs = discover_references(root, feature=feature, include_workflows=include_workflows)
    cache: dict[str, list[dict[str, Any]] | None] = {}
    findings: list[EolFinding] = []

    for source, feat, product, release in refs:
        if product not in cache:
            try:
                cache[product] = fetcher(product)
            except (urllib.error.URLError, json.JSONDecodeError, OSError):
                cache[product] = None

        records = cache[product]
        if records is None:
            findings.append(
                EolFinding(source, feat, product, release, "", "UNKNOWN", f"Failed to query endoflife.date/{product}")
            )
            continue

        status, eol_date, detail = classify_release(
            product, release, records, today=today, warn_days=warn_days
        )
        findings.append(EolFinding(source, feat, product, release, eol_date, status, detail))

    order = {"EOL": 0, "WARNING": 1, "UNKNOWN": 2, "OK": 3}
    return sorted(findings, key=lambda f: (order.get(f.status, 9), f.feature, f.product, f.release))


def format_markdown(findings: list[EolFinding]) -> str:
    eol_count = sum(1 for f in findings if f.status == "EOL")
    warn_count = sum(1 for f in findings if f.status == "WARNING")
    lines = [
        f"Scanned **{len(findings)}** distro/runtime reference(s) — "
        f"**{eol_count}** EOL, **{warn_count}** approaching EOL.",
        "",
    ]
    actionable = [f for f in findings if f.status in ("EOL", "WARNING")]
    if actionable:
        lines.extend(
            [
                "| Feature / Scope | File | Product | Release | EOL Date | Status |",
                "| :--- | :--- | :--- | :---: | :---: | :---: |",
            ]
        )
        for item in actionable:
            lines.append(
                f"| `{item.feature}` | `{item.source}` | `{item.product}` | `{item.release}` | "
                f"`{item.eol_date or 'unknown'}` | **{item.status}** |"
            )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit distros and runtime defaults against endoflife.date")
    parser.add_argument("--root", type=pathlib.Path, default=pathlib.Path("."))
    parser.add_argument("--feature", default=None, help="Audit a single feature")
    parser.add_argument("--warn-days", type=int, default=90, help="Warn if EOL is within N days (default: 90)")
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--fail-on-eol", action="store_true")
    args = parser.parse_args(argv)

    findings = audit_eol(
        args.root,
        feature=args.feature,
        include_workflows=args.feature is None,
        warn_days=args.warn_days,
    )
    if args.as_json:
        print(json.dumps([asdict(f) for f in findings], indent=2))
    else:
        print(format_markdown(findings))

    if args.fail_on_eol and any(f.status == "EOL" for f in findings):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
