#!/usr/bin/env python3
"""Unit tests for CI helper scripts (stdlib only)."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import audit_upstreams
import bump
import dag


def _write_feature(
    root: pathlib.Path,
    feat_id: str,
    version: str,
    install_sh: str = "#!/bin/sh\n",
    installs_after: list[str] | None = None,
) -> None:
    feat_dir = root / feat_id
    feat_dir.mkdir(parents=True, exist_ok=True)
    meta = {
        "id": feat_id,
        "version": version,
        "name": feat_id,
        "installsAfter": installs_after or [],
    }
    (feat_dir / "devcontainer-feature.json").write_text(
        json.dumps(meta, indent=4) + "\n", encoding="utf-8"
    )
    (feat_dir / "install.sh").write_text(install_sh, encoding="utf-8")


class TestDagTools(unittest.TestCase):
    def test_waves_and_dependents(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp)
            _write_feature(src, "base", "1.0.2")
            _write_feature(
                src,
                "mid",
                "1.0.0",
                install_sh=f'ensure_nanolayer nl "v0.7.0"\n"{dag.DEFAULT_NAMESPACE}/base:1.0.2"\n',
            )
            _write_feature(
                src,
                "leaf",
                "1.0.0",
                install_sh=f'"{dag.DEFAULT_NAMESPACE}/mid:1.0.0"\n',
            )

            nodes = dag.load_features(src)
            waves = dag.compute_waves(nodes)
            self.assertEqual(waves, [["base"], ["mid"], ["leaf"]])
            self.assertEqual(dag.expand_dependents(nodes, ["base"], transitive=False), ["base", "mid"])
            self.assertEqual(dag.expand_dependents(nodes, ["base"], transitive=True), ["base", "leaf", "mid"])

            errors, warnings = dag.validate_graph(nodes, strict_pins=True)
            self.assertEqual(errors, [])
            self.assertEqual(warnings, [])

    def test_cycle_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp)
            _write_feature(src, "a", "1.0.0", install_sh=f'"{dag.DEFAULT_NAMESPACE}/b:1.0.0"\n')
            _write_feature(src, "b", "1.0.0", install_sh=f'"{dag.DEFAULT_NAMESPACE}/a:1.0.0"\n')
            nodes = dag.load_features(src)
            with self.assertRaises(ValueError):
                dag.compute_waves(nodes)

    def test_cascade_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp)
            _write_feature(src, "gh-release", "1.0.30")
            _write_feature(
                src,
                "act",
                "1.0.18",
                install_sh=f'"{dag.DEFAULT_NAMESPACE}/gh-release:1"\n--option repo=\'nektos/act\'\n',
            )

            first = dag.cascade_upstream_pin(src, "gh-release")
            self.assertEqual(first, [("act", "1.0.18", "1.0.19")])
            self.assertIn("gh-release:1.0.30", (src / "act" / "install.sh").read_text(encoding="utf-8"))

            second = dag.cascade_upstream_pin(src, "gh-release")
            self.assertEqual(second, [])

    def test_id_mismatch_is_warning_not_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp)
            feat_dir = src / "codename-goose-cli"
            feat_dir.mkdir(parents=True)
            (feat_dir / "devcontainer-feature.json").write_text(
                json.dumps({"id": "codename-goose", "version": "1.0.0", "name": "goose"}),
                encoding="utf-8",
            )
            nodes = dag.load_features(src)
            errors, warnings = dag.validate_graph(nodes)
            self.assertEqual(errors, [])
            self.assertTrue(any("does not match directory name" in w for w in warnings))

    def test_chunk_features(self) -> None:
        self.assertEqual(dag.chunk_features(["a", "b", "c", "d", "e"], 2), [["a", "b"], ["c", "d"], ["e"]])
        self.assertEqual(dag.chunk_features([], 5), [])
        with self.assertRaises(ValueError):
            dag.chunk_features(["a"], 0)

    def test_needs_publish_semver_comparison(self) -> None:
        with mock.patch.object(dag, "get_highest_published_version", return_value="1.0.9"):
            self.assertEqual(dag.needs_publish("act", "1.0.10"), (True, "1.0.9"))
            self.assertEqual(dag.needs_publish("act", "1.0.9"), (False, "1.0.9"))
            self.assertEqual(dag.needs_publish("act", "1.0.8"), (False, "1.0.9"))

        with (
            mock.patch.object(dag, "get_highest_published_version", return_value=None),
            mock.patch.object(dag, "oci_tag_exists", return_value=False),
        ):
            self.assertEqual(dag.needs_publish("new-feat", "1.0.0"), (True, None))

    def test_filter_unpublished_features(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp)
            _write_feature(src, "act", "1.0.18")
            _write_feature(src, "akamai-cli", "1.0.10")
            nodes = dag.load_features(src)

            def fake_needs_publish(feat: str, ver: str, _ns: str = dag.DEFAULT_NAMESPACE):
                if feat == "act":
                    return (False, "1.0.18")
                return (True, "1.0.9")

            with mock.patch.object(dag, "needs_publish", side_effect=fake_needs_publish):
                to_test, skipped = dag.filter_unpublished_features(nodes, ["act", "akamai-cli"])
                self.assertEqual(to_test, ["akamai-cli"])
                self.assertEqual(
                    skipped,
                    [{"feature": "act", "id": "act", "version": "1.0.18", "published": "1.0.18"}],
                )

    def test_extract_upstream_repos(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp)
            _write_feature(src, "act", "1.0.18", install_sh="--option repo='nektos/act' --option binaryNames='act'")
            _write_feature(src, "bash-command", "1.0.0", install_sh="echo hi")
            self.assertEqual(audit_upstreams.extract_upstream_repos(src), {"act": "nektos/act"})


def _load_version_checker():
    repo_root = pathlib.Path(__file__).resolve().parent.parent
    script_path = repo_root / ".github" / "scripts" / "version-checker.py"
    spec = importlib.util.spec_from_file_location("version_checker", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestBumpScript(unittest.TestCase):
    def test_bump_dry_run_does_not_modify_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp)
            _write_feature(src, "act", "1.0.9")
            buf = io.StringIO()
            with (
                mock.patch.object(bump, "TARGET_ROOTS", [src]),
                mock.patch.object(sys, "argv", ["bump.py", "--dry-run"]),
                contextlib.redirect_stdout(buf),
            ):
                rc = bump.main()

            self.assertEqual(rc, 0)
            self.assertIn("incremented patch version", buf.getvalue())
            meta = json.loads((src / "act" / "devcontainer-feature.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["version"], "1.0.9")

    def test_bump_increments_patch_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp)
            _write_feature(src, "act", "1.0.9")
            _write_feature(src, "opa", "2.3.0")
            buf = io.StringIO()
            with (
                mock.patch.object(bump, "TARGET_ROOTS", [src]),
                mock.patch.object(sys, "argv", ["bump.py"]),
                contextlib.redirect_stdout(buf),
            ):
                rc = bump.main()

            self.assertEqual(rc, 0)
            act_ver = json.loads((src / "act" / "devcontainer-feature.json").read_text(encoding="utf-8"))["version"]
            opa_ver = json.loads((src / "opa" / "devcontainer-feature.json").read_text(encoding="utf-8"))["version"]
            self.assertEqual(act_ver, "1.0.10")
            self.assertEqual(opa_ver, "2.3.1")

    def test_bump_handles_no_matching_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp)
            buf = io.StringIO()
            with (
                mock.patch.object(bump, "TARGET_ROOTS", [src]),
                mock.patch.object(sys, "argv", ["bump.py"]),
                contextlib.redirect_stdout(buf),
            ):
                rc = bump.main()

            self.assertEqual(rc, 0)
            self.assertIn("No devcontainer-feature.json files", buf.getvalue())


class TestVersionChecker(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.vc = _load_version_checker()

    def test_parse_version_numeric_ordering(self) -> None:
        self.assertEqual(self.vc.parse_version("1.0.10"), (1, 0, 10))
        self.assertGreater(self.vc.parse_version("1.0.10"), self.vc.parse_version("1.0.9"))
        self.assertGreater(self.vc.parse_version("2.0.0"), self.vc.parse_version("1.9.9"))

    def test_is_version_bump_required_cases(self) -> None:
        cases = [
            ("1.0.0", None, False),      # new feature
            ("1.0.10", "1.0.9", False),  # numeric patch bump
            ("1.0.9", "1.0.9", True),    # unchanged
            ("1.0.8", "1.0.9", True),    # downgraded
        ]
        for head_ver, base_ver, expected in cases:
            with self.subTest(head=head_ver, base=base_ver):
                buf = io.StringIO()
                with (
                    mock.patch.object(self.vc, "get_version_from_branch", side_effect=[head_ver, base_ver]),
                    contextlib.redirect_stdout(buf),
                ):
                    self.assertEqual(self.vc.is_version_bump_required("src/act", "main"), expected)

    def test_get_version_from_branch_missing_file_returns_none(self) -> None:
        err = subprocess.CalledProcessError(
            returncode=128,
            cmd=["git", "show"],
            stderr=b"fatal: path 'src/new/devcontainer-feature.json' exists on disk, but not in 'origin/main'\n",
        )
        with mock.patch.object(self.vc.subprocess, "run", side_effect=err):
            self.assertIsNone(self.vc.get_version_from_branch("src/new", "main"))

    def test_get_version_from_branch_reads_version(self) -> None:
        completed = subprocess.CompletedProcess(
            args=["git", "show"],
            returncode=0,
            stdout=b'{"id": "act", "version": "1.0.18"}\n',
            stderr=b"",
        )
        with mock.patch.object(self.vc.subprocess, "run", return_value=completed):
            self.assertEqual(self.vc.get_version_from_branch("src/act", "HEAD"), "1.0.18")

    def test_main_exits_nonzero_when_bump_missing(self) -> None:
        buf = io.StringIO()
        with (
            mock.patch.object(sys, "argv", ["version-checker.py", "--base-branch", "main"]),
            mock.patch.object(self.vc, "get_changed_files", return_value=["src/act/install.sh", "README.md"]),
            mock.patch.object(self.vc, "is_version_bump_required", return_value=True) as mock_check,
            contextlib.redirect_stdout(buf),
            self.assertRaises(SystemExit) as ctx,
        ):
            self.vc.main()

        self.assertEqual(ctx.exception.code, 1)
        mock_check.assert_called_once_with("src/act", "main")


if __name__ == "__main__":
    unittest.main()
