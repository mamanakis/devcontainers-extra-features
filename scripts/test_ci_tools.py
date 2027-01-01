#!/usr/bin/env python3
"""Unit tests for CI helper scripts (stdlib only)."""

from __future__ import annotations

import contextlib
import functools
import http.server
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest import mock

import datetime as dt

import archive_feature
import audit_conventions
import audit_eol
import audit_upstreams
import bump
import ci_test_helpers
import dag
import feature_status
import generate_scenarios
import lint_shell
import sync_library_scripts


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
                install_sh=f'ensure_nanolayer nl "v0.8.0"\n"{dag.DEFAULT_NAMESPACE}/base:1.0.2"\n',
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

    def test_cascade_all_multi_wave_single_bump(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp)
            _write_feature(src, "gh-release", "1.0.29")
            _write_feature(src, "apt-get-packages", "1.0.10")
            _write_feature(
                src,
                "uv",
                "1.0.5",
                install_sh=f'"{dag.DEFAULT_NAMESPACE}/gh-release:1.0"\n',
            )
            _write_feature(
                src,
                "uv-tool",
                "1.0.2",
                install_sh=(
                    f'"{dag.DEFAULT_NAMESPACE}/apt-get-packages:1"\n'
                    f'"{dag.DEFAULT_NAMESPACE}/uv:1"\n'
                ),
            )

            updated = dag.cascade_all_pins(src)
            self.assertEqual(
                updated,
                [("uv", "1.0.5", "1.0.6"), ("uv-tool", "1.0.2", "1.0.3")],
            )
            uv_tool_bytes = (src / "uv-tool" / "install.sh").read_bytes()
            self.assertNotIn(b"\r\n", uv_tool_bytes)
            self.assertIn(b"apt-get-packages:1.0.10", uv_tool_bytes)
            self.assertIn(b"uv:1.0.6", uv_tool_bytes)
            self.assertEqual(dag.cascade_all_pins(src), [])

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

            strict_errors, strict_warnings = dag.validate_graph(nodes, strict_ids=True)
            self.assertTrue(any("does not match directory name" in e for e in strict_errors))
            self.assertEqual(strict_warnings, [])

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

    def test_ghcr_requests_retry_on_timeouts_and_transient_http_errors(self) -> None:
        import urllib.error

        class _FakeResp:
            def __init__(self, body: bytes, status: int = 200, headers: dict[str, str] | None = None) -> None:
                self._body = body
                self.status = status
                self.headers = headers or {}

            def read(self) -> bytes:
                return self._body

            def __enter__(self) -> _FakeResp:
                return self

            def __exit__(self, *_args: object) -> None:
                return None

        token_calls = {"n": 0}

        def fake_token_urlopen(_req: object, timeout: float = 0) -> _FakeResp:
            token_calls["n"] += 1
            if token_calls["n"] == 1:
                raise TimeoutError("The read operation timed out")
            return _FakeResp(b'{"token": "tok-abc"}')

        with (
            mock.patch.object(dag.urllib.request, "urlopen", side_effect=fake_token_urlopen),
            mock.patch.object(dag.time, "sleep"),
        ):
            self.assertEqual(dag._ghcr_bearer_token("mamanakis/devcontainers-features/act"), "tok-abc")
        self.assertEqual(token_calls["n"], 2)

        tag_calls = {"n": 0}

        def fake_tags_urlopen(_req: object, timeout: float = 0) -> _FakeResp:
            tag_calls["n"] += 1
            if tag_calls["n"] == 1:
                raise TimeoutError("The read operation timed out")
            if tag_calls["n"] == 2:
                raise urllib.error.HTTPError("https://ghcr.io", 503, "Service Unavailable", {}, None)
            return _FakeResp(b'{"tags": ["1.0.8", "1.0.10", "latest"]}')

        with (
            mock.patch.object(dag, "_ghcr_bearer_token", return_value="tok-abc"),
            mock.patch.object(dag.urllib.request, "urlopen", side_effect=fake_tags_urlopen),
            mock.patch.object(dag.time, "sleep"),
        ):
            self.assertEqual(dag.get_highest_published_version("act"), "1.0.10")
        self.assertEqual(tag_calls["n"], 3)

        head_calls = {"n": 0}

        def fake_head_urlopen(_req: object, timeout: float = 0) -> _FakeResp:
            head_calls["n"] += 1
            if head_calls["n"] == 1:
                raise TimeoutError("The read operation timed out")
            return _FakeResp(b"", status=200)

        with (
            mock.patch.object(dag, "_ghcr_bearer_token", return_value="tok-abc"),
            mock.patch.object(dag.urllib.request, "urlopen", side_effect=fake_head_urlopen),
            mock.patch.object(dag.time, "sleep"),
        ):
            self.assertTrue(dag.oci_tag_exists("act", "1.0.10"))
        self.assertEqual(head_calls["n"], 2)

        with (
            mock.patch.object(dag, "oci_tag_exists", side_effect=[TimeoutError("read timed out"), True]),
            mock.patch.object(dag.time, "sleep"),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertTrue(dag.wait_for_oci_tag("act", "1.0.10", max_attempts=3, base_delay=0.0))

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

    def test_check_version_regressions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp)
            _write_feature(src, "downgraded", "1.0.8")
            _write_feature(src, "current", "1.0.9")
            _write_feature(src, "bumped", "1.0.10")
            nodes = dag.load_features(src)

            published_map = {
                "downgraded": "1.0.9",
                "current": "1.0.9",
                "bumped": "1.0.9",
            }
            with mock.patch.object(
                dag,
                "get_highest_published_version",
                side_effect=lambda feat, _ns=dag.DEFAULT_NAMESPACE: published_map.get(feat),
            ):
                regs = dag.check_version_regressions(nodes)
                self.assertEqual(
                    regs,
                    [
                        {
                            "feature": "downgraded",
                            "id": "downgraded",
                            "local_version": "1.0.8",
                            "published_version": "1.0.9",
                        }
                    ],
                )

    def test_extract_upstream_repos(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp)
            _write_feature(src, "act", "1.0.18", install_sh="--option repo='nektos/act' --option binaryNames='act'")
            _write_feature(src, "bash-command", "1.0.0", install_sh="echo hi")
            self.assertEqual(audit_upstreams.extract_upstream_repos(src), {"act": "nektos/act"})

    def test_select_canary_dependents(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp)
            _write_feature(src, "gh-release", "1.0.30", install_sh="#!/bin/sh\n. ./library_scripts.sh\n")
            _write_feature(
                src,
                "act",
                "1.0.18",
                install_sh=f'#!/bin/sh\n. ./library_scripts.sh\n"{dag.DEFAULT_NAMESPACE}/gh-release:1.0.30"\n',
            )
            _write_feature(
                src,
                "age",
                "1.0.5",
                install_sh=f'#!/bin/sh\n. ./library_scripts.sh\n"{dag.DEFAULT_NAMESPACE}/gh-release:1.0.30"\n',
            )
            _write_feature(
                src,
                "zig",
                "1.0.4",
                install_sh=f'#!/bin/sh\n. ./library_scripts.sh\n"{dag.DEFAULT_NAMESPACE}/gh-release:1.0.30"\n',
            )
            nodes = dag.load_features(src)

            self.assertEqual(dag.select_canary_dependents(nodes, ["gh-release"]), ["act", "age"])
            self.assertEqual(dag.select_canary_dependents(nodes, ["zig"]), [])
            self.assertEqual(
                dag.select_canary_dependents(nodes, [], library_changed=True),
                ["act", "age"],
            )
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = dag.main(["--src", str(src), "canaries", "--changed-json", '["gh-release"]', "--json"])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out.getvalue()), ["act", "age"])

    def test_plan_release_preserves_true_waves_and_filters_published(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src = root / "src"
            _write_feature(src, "npm-package", "1.1.1")
            _write_feature(src, "gh-release", "1.0.29")
            _write_feature(
                src,
                "nx-npm",
                "1.0.14",
                install_sh=f'"{dag.DEFAULT_NAMESPACE}/npm-package:1.1.1"\n',
            )
            _write_feature(
                src,
                "bun",
                "1.0.5",
                install_sh=f'"{dag.DEFAULT_NAMESPACE}/gh-release:1.0.29"\n',
            )
            _write_feature(
                src,
                "bun-package",
                "1.0.2",
                install_sh=f'"{dag.DEFAULT_NAMESPACE}/bun:1.0.5"\n',
            )
            nodes = dag.load_features(src)

            def fake_needs_publish(feat: str, ver: str, _ns: str = dag.DEFAULT_NAMESPACE):
                if feat in ("gh-release", "bun"):
                    return (False, ver)
                return (True, "1.0.0")

            gh_out = root / "github_output.txt"
            summary_md = root / "summary.md"
            with mock.patch.object(dag, "needs_publish", side_effect=fake_needs_publish):
                plan = dag.plan_release(nodes, target_wave="all")
                self.assertEqual(plan["waves"], {"0": ["npm-package"], "1": ["nx-npm"], "2": ["bun-package"]})
                self.assertEqual(plan["total_to_publish"], 3)
                self.assertEqual({s["feature"]: s["wave"] for s in plan["skipped"]}, {"gh-release": 0, "bun": 1})

                # Selecting a Wave 1 subset with target_wave="1" preserves true wave index 1
                wave1_only = dag.plan_release(nodes, target_wave="1", target_features=["nx-npm"])
                self.assertEqual(wave1_only["waves"], {"0": [], "1": ["nx-npm"], "2": []})

                with contextlib.redirect_stdout(io.StringIO()):
                    rc = dag.main(
                        [
                            "--src",
                            str(src),
                            "plan-release",
                            "--github-output",
                            str(gh_out),
                            "--summary-file",
                            str(summary_md),
                        ]
                    )
                self.assertEqual(rc, 0)

            out_text = gh_out.read_text(encoding="utf-8")
            self.assertIn("wave0_features=npm-package\n", out_text)
            self.assertIn("wave1_features=nx-npm\n", out_text)
            self.assertIn("wave2_features=bun-package\n", out_text)
            self.assertIn("DAG Wave Release Plan", summary_md.read_text(encoding="utf-8"))

            with self.assertRaises(ValueError):
                dag.plan_release(nodes, target_wave="9", skip_published=False)
            with self.assertRaises(ValueError):
                dag.plan_release(nodes, target_features=["nx-nmp"], skip_published=False)
            with self.assertRaises(ValueError):
                dag.plan_release(nodes, max_wave_slots=2, skip_published=False)

    def test_publish_wave_retries_gates_tests_and_records_partial_publishes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src = root / "src"
            _write_feature(src, "act", "1.0.19")
            _write_feature(src, "opa", "1.0.6")
            _write_feature(src, "broken", "1.0.2")

            gh_out = root / "out.txt"
            summary_md = root / "summary.md"
            attempts = {"act": 0, "broken": 0}

            def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
                stage_dir = pathlib.Path(cmd[-1])
                staged_feat = next(p.name for p in stage_dir.iterdir())
                attempts[staged_feat] += 1
                if staged_feat == "act" and attempts["act"] == 1:
                    return subprocess.CompletedProcess(args=cmd, returncode=1)
                if staged_feat == "broken":
                    return subprocess.CompletedProcess(args=cmd, returncode=1)
                return subprocess.CompletedProcess(args=cmd, returncode=0)

            with (
                mock.patch.object(dag, "needs_publish", return_value=(True, "1.0.0")),
                mock.patch.object(dag, "wait_for_oci_tag", return_value=True),
                mock.patch.object(dag.subprocess, "run", side_effect=fake_run),
                mock.patch.object(dag.time, "sleep"),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                published, failed = dag.publish_wave(
                    src,
                    1,
                    ["act", "opa", "broken"],
                    run_tests=True,
                    passed_features={"act", "broken"},
                    max_publish_attempts=2,
                    retry_delay_base=0.0,
                    summary_path=summary_md,
                    github_output_path=gh_out,
                )

            # 'act' succeeded on retry 2, 'opa' skipped (failed tests), 'broken' failed publish
            self.assertEqual(published, ["act"])
            self.assertEqual(failed, ["broken:1.0.2"])
            self.assertEqual(attempts["act"], 2)
            out_text = gh_out.read_text(encoding="utf-8")
            self.assertIn('published_features=["act"]', out_text)
            self.assertIn('blocked_features=["opa", "broken"]', out_text)
            self.assertIn("publish_completed=true", out_text)
            summary_text = summary_md.read_text(encoding="utf-8")
            self.assertIn("Skipped (failed tests)", summary_text)
            self.assertIn("Published & verified", summary_text)
            self.assertIn("Failed to publish", summary_text)

    def test_filter_ready_features_skips_blocked_upstream_dependents(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src = root / "src"
            _write_feature(src, "gh-release", "1.0.32")
            _write_feature(src, "homebrew-package", "1.0.18")
            _write_feature(
                src,
                "act",
                "1.0.20",
                install_sh=f'"{dag.DEFAULT_NAMESPACE}/gh-release:1.0.32"\n',
            )
            _write_feature(
                src,
                "btop-homebrew",
                "1.0.5",
                install_sh=f'"{dag.DEFAULT_NAMESPACE}/homebrew-package:1.0.18"\n',
            )
            _write_feature(
                src,
                "btop-wrapper",
                "1.0.1",
                install_sh=f'"{dag.DEFAULT_NAMESPACE}/btop-homebrew:1.0.5"\n',
            )
            nodes = dag.load_features(src)

            ready, skipped = dag.filter_ready_features(
                nodes,
                ["act", "btop-homebrew", "btop-wrapper"],
                {"homebrew-package"},
            )
            self.assertEqual(ready, ["act"])
            self.assertEqual(
                skipped,
                [
                    {"feature": "btop-homebrew", "blocked_by": ["homebrew-package"]},
                    {"feature": "btop-wrapper", "blocked_by": ["homebrew-package"]},
                ],
            )

            gh_out = root / "out.txt"
            summary_md = root / "summary.md"
            with contextlib.redirect_stdout(io.StringIO()):
                rc = dag.main(
                    [
                        "--src",
                        str(src),
                        "filter-ready",
                        "--wave",
                        "1",
                        "--features",
                        "act,btop-homebrew",
                        "--blocked-json",
                        '["homebrew-package"]',
                        "--github-output",
                        str(gh_out),
                        "--summary-file",
                        str(summary_md),
                    ]
                )
            self.assertEqual(rc, 0)
            out_text = gh_out.read_text(encoding="utf-8")
            self.assertIn("ready_features=act\n", out_text)
            self.assertIn('skipped_blocked_features=["btop-homebrew"]\n', out_text)
            self.assertIn("Wave 1 Dependency Gate", summary_md.read_text(encoding="utf-8"))

            nested_out = io.StringIO()
            with contextlib.redirect_stdout(nested_out):
                rc_nested = dag.main(
                    [
                        "--src",
                        str(src),
                        "filter-ready",
                        "--wave",
                        "2",
                        "--features",
                        "act,btop-wrapper",
                        "--blocked-json",
                        '[["homebrew-package"],[]]',
                        "--json",
                    ]
                )
            self.assertEqual(rc_nested, 0)
            nested_payload = json.loads(nested_out.getvalue())
            self.assertEqual(nested_payload["ready"], ["act"])
            self.assertEqual(
                nested_payload["skipped_blocked"],
                [{"feature": "btop-wrapper", "blocked_by": ["homebrew-package"]}],
            )

    def test_bump_nanolayer_wave0_then_wave1_cascade_and_templates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src = root / "src"
            tpl = root / "templates" / "gh-release"
            tpl.mkdir(parents=True)
            (tpl / "install.sh").write_text(
                '#!/bin/sh\nensure_nanolayer nanolayer_location "v0.8.0"\n', encoding="utf-8"
            )
            _write_feature(
                src,
                "gh-release",
                "1.0.31",
                install_sh='#!/bin/sh\nensure_nanolayer nanolayer_location "v0.8.0"\n',
            )
            _write_feature(
                src,
                "act",
                "1.0.20",
                install_sh=(
                    '#!/bin/sh\nensure_nanolayer nanolayer_location "v0.8.0"\n'
                    f'"{dag.DEFAULT_NAMESPACE}/gh-release:1.0.31"\n'
                ),
            )

            # Phase 1: Wave 0 only
            w0_updated = dag.bump_nanolayer_version(src, "v1.0.0", wave=0)
            self.assertEqual(w0_updated, [("gh-release", "1.0.31", "1.0.32")])
            self.assertIn('"v1.0.0"', (src / "gh-release" / "install.sh").read_text(encoding="utf-8"))
            self.assertIn('"v0.8.0"', (src / "act" / "install.sh").read_text(encoding="utf-8"))

            # Phase 2: Wave 1+ with cascade + templates (single patch bump for act)
            w1_updated = dag.bump_nanolayer_version(
                src, "1.0.0", cascade=True, templates_root=root / "templates"
            )
            self.assertEqual(w1_updated, [("act", "1.0.20", "1.0.21")])
            act_sh = (src / "act" / "install.sh").read_text(encoding="utf-8")
            self.assertIn('"v1.0.0"', act_sh)
            self.assertIn("gh-release:1.0.32", act_sh)
            self.assertIn('"v1.0.0"', (tpl / "install.sh").read_text(encoding="utf-8"))

            # Idempotent on re-run
            self.assertEqual(
                dag.bump_nanolayer_version(src, "v1.0.0", cascade=True, templates_root=root / "templates"),
                [],
            )
            with self.assertRaises(ValueError):
                dag.bump_nanolayer_version(src, "not-a-semver")

    def test_check_pr_tests_passed_tree_match_and_safety_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp) / "src"
            _write_feature(src, "gh-release", "1.0.32")
            _write_feature(
                src,
                "act",
                "1.0.21",
                install_sh=f'"{dag.DEFAULT_NAMESPACE}/gh-release:1.0.32"\n',
            )
            nodes = dag.load_features(src)

            # Intra-batch dependency (Wave 0 + Wave 1) forces per-wave testing
            can_skip, reason = dag.check_pr_tests_passed(
                "o/r", "sha_main", "tree_abc", nodes, ["gh-release", "act"]
            )
            self.assertFalse(can_skip)
            self.assertIn("intra-batch dependencies", reason)

            def fake_api_ok(path: str, _tok: str | None):
                if path.endswith("/commits/sha_main/pulls"):
                    return (200, [{"number": 42, "merged_at": "2027-01-01T00:00:00Z", "head": {"sha": "sha_pr"}}])
                if path.endswith("/git/commits/sha_pr"):
                    return (200, {"tree": {"sha": "tree_abc"}})
                if "/actions/runs?head_sha=sha_pr" in path:
                    return (200, {"workflow_runs": [{"id": 999, "name": "CI - Test Features", "conclusion": "success"}]})
                if path.endswith("/actions/runs/999/jobs?per_page=100"):
                    return (
                        200,
                        {
                            "jobs": [
                                {"name": "test (act)", "conclusion": "success"},
                                {"name": "summary", "conclusion": "success"},
                            ]
                        },
                    )
                return (404, None)

            can_skip_ok, reason_ok = dag.check_pr_tests_passed(
                "o/r", "sha_main", "tree_abc", nodes, ["act"], api_get=fake_api_ok
            )
            self.assertTrue(can_skip_ok)
            self.assertIn("PR #42", reason_ok)

            # Different tree SHA (e.g., merge conflict edit) forces re-testing
            can_skip_diff, reason_diff = dag.check_pr_tests_passed(
                "o/r", "sha_main", "tree_different", nodes, ["act"], api_get=fake_api_ok
            )
            self.assertFalse(can_skip_diff)
            self.assertIn("differs from main HEAD tree", reason_diff)

            # Skipped test job forces re-testing
            def fake_api_skipped(path: str, tok: str | None):
                if path.endswith("/actions/runs/999/jobs?per_page=100"):
                    return (
                        200,
                        {
                            "jobs": [
                                {"name": "test", "conclusion": "skipped"},
                                {"name": "summary", "conclusion": "success"},
                            ]
                        },
                    )
                return fake_api_ok(path, tok)

            can_skip_sk, reason_sk = dag.check_pr_tests_passed(
                "o/r", "sha_main", "tree_abc", nodes, ["act"], api_get=fake_api_skipped
            )
            self.assertFalse(can_skip_sk)
            self.assertIn("did not execute feature tests", reason_sk)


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

    def test_bump_levels_glob_regex_and_features(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp)
            _write_feature(src, "jbang-sdkman", "2.0.19")
            _write_feature(src, "kscript-sdkman", "1.4.3")
            _write_feature(src, "act", "1.0.9")

            # Glob minor bump on *-sdkman resets patch to 0 and leaves act untouched
            with contextlib.redirect_stdout(io.StringIO()):
                rc = bump.main(["--src", str(src), "--glob", "*-sdkman", "--level", "minor"])
            self.assertEqual(rc, 0)
            self.assertEqual(
                json.loads((src / "jbang-sdkman" / "devcontainer-feature.json").read_text(encoding="utf-8"))["version"],
                "2.1.0",
            )
            self.assertEqual(
                json.loads((src / "kscript-sdkman" / "devcontainer-feature.json").read_text(encoding="utf-8"))["version"],
                "1.5.0",
            )
            self.assertEqual(
                json.loads((src / "act" / "devcontainer-feature.json").read_text(encoding="utf-8"))["version"],
                "1.0.9",
            )

            # Regex major bump resets minor and patch to 0
            with contextlib.redirect_stdout(io.StringIO()):
                rc = bump.main(["--src", str(src), "--regex", r"^jbang-", "--level", "major"])
            self.assertEqual(rc, 0)
            self.assertEqual(
                json.loads((src / "jbang-sdkman" / "devcontainer-feature.json").read_text(encoding="utf-8"))["version"],
                "3.0.0",
            )

            # Explicit feature list with 'fix' alias
            with contextlib.redirect_stdout(io.StringIO()):
                rc = bump.main(["--src", str(src), "--features", "act", "--level", "fix"])
            self.assertEqual(rc, 0)
            self.assertEqual(
                json.loads((src / "act" / "devcontainer-feature.json").read_text(encoding="utf-8"))["version"],
                "1.0.10",
            )

            # Unknown explicit feature, missing required filter, empty match, and invalid regex return non-zero
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(bump.main(["--src", str(src), "--features", "nonexistent"]), 1)
                self.assertEqual(bump.main(["--src", str(src), "--require-filter"]), 2)
                self.assertEqual(bump.main(["--src", str(src), "--glob", "no-match-*", "--fail-on-empty"]), 1)
                self.assertEqual(bump.main(["--src", str(src), "--regex", "*-sdkman"]), 2)

    def test_bump_cascade_updates_pins_without_double_bumping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp)
            _write_feature(src, "gh-release", "1.0.30")
            _write_feature(
                src,
                "act",
                "1.0.18",
                install_sh=f'"{dag.DEFAULT_NAMESPACE}/gh-release:1.0.30"\n',
            )
            _write_feature(
                src,
                "opa",
                "1.0.5",
                install_sh=f'"{dag.DEFAULT_NAMESPACE}/gh-release:1.0.30"\n',
            )

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = bump.main(
                    [
                        "--src",
                        str(src),
                        "--features",
                        "gh-release,act",
                        "--level",
                        "minor",
                        "--cascade",
                        "--json",
                    ]
                )
            self.assertEqual(rc, 0)
            payload = json.loads(out.getvalue())
            self.assertEqual(payload["bumped_count"], 2)
            self.assertEqual(payload["cascaded_count"], 2)

            # gh-release and act bumped once via --level minor; opa patch-bumped via --cascade
            self.assertEqual(
                json.loads((src / "gh-release" / "devcontainer-feature.json").read_text(encoding="utf-8"))["version"],
                "1.1.0",
            )
            self.assertEqual(
                json.loads((src / "act" / "devcontainer-feature.json").read_text(encoding="utf-8"))["version"],
                "1.1.0",
            )
            self.assertEqual(
                json.loads((src / "opa" / "devcontainer-feature.json").read_text(encoding="utf-8"))["version"],
                "1.0.6",
            )
            self.assertIn("gh-release:1.1.0", (src / "act" / "install.sh").read_text(encoding="utf-8"))
            self.assertIn("gh-release:1.1.0", (src / "opa" / "install.sh").read_text(encoding="utf-8"))


class TestVersionChecker(unittest.TestCase):
    def test_parse_semver_numeric_ordering(self) -> None:
        self.assertEqual(dag.parse_semver("1.0.10"), (1, 0, 10))
        self.assertGreater(dag.parse_semver("1.0.10"), dag.parse_semver("1.0.9"))
        self.assertGreater(dag.parse_semver("2.0.0"), dag.parse_semver("1.9.9"))

    def test_is_version_bump_required_cases(self) -> None:
        cases = [
            ("1.0.0", None, False),      # new feature
            (None, "1.0.9", False),      # removed feature
            ("1.0.10", "1.0.9", False),  # numeric patch bump
            ("1.0.9", "1.0.9", True),    # unchanged
            ("1.0.8", "1.0.9", True),    # downgraded
        ]
        for head_ver, base_ver, expected in cases:
            with self.subTest(head=head_ver, base=base_ver):
                buf = io.StringIO()
                with (
                    mock.patch.object(dag, "get_version_from_branch", side_effect=[head_ver, base_ver]),
                    contextlib.redirect_stdout(buf),
                ):
                    self.assertEqual(dag.is_version_bump_required("src/act", "main"), expected)

    def test_get_version_from_branch_missing_file_returns_none(self) -> None:
        missing = subprocess.CompletedProcess(
            args=["git", "show"],
            returncode=128,
            stdout=b"",
            stderr=b"fatal: path 'src/new/devcontainer-feature.json' exists on disk, but not in 'origin/main'\n",
        )
        with mock.patch.object(dag.subprocess, "run", return_value=missing):
            self.assertIsNone(dag.get_version_from_branch("src/new", "main"))

    def test_get_version_from_branch_reads_version(self) -> None:
        completed = subprocess.CompletedProcess(
            args=["git", "show"],
            returncode=0,
            stdout=b'{"id": "act", "version": "1.0.18"}\n',
            stderr=b"",
        )
        with mock.patch.object(dag.subprocess, "run", return_value=completed):
            self.assertEqual(dag.get_version_from_branch("src/act", "HEAD"), "1.0.18")

    def test_check_pr_versions_cli_exits_nonzero_when_bump_missing(self) -> None:
        buf = io.StringIO()
        with (
            mock.patch.object(dag, "get_changed_files", return_value=["src/act/install.sh", "README.md"]),
            mock.patch.object(dag, "is_version_bump_required", return_value=True) as mock_check,
            contextlib.redirect_stdout(buf),
        ):
            rc = dag.main(["check-pr-versions", "--base", "main"])

        self.assertEqual(rc, 1)
        mock_check.assert_called_once_with("src/act", "main")


class TestSyncLibraryScripts(unittest.TestCase):
    def _setup_repo(self, root: pathlib.Path, canonical: bytes = b"#!/bin/sh\necho canonical\n") -> None:
        (root / "scripts").mkdir(parents=True, exist_ok=True)
        (root / "scripts" / "library_scripts.sh").write_bytes(canonical)
        (root / "templates" / "gh-release").mkdir(parents=True, exist_ok=True)
        (root / "templates" / "gh-release" / "library_scripts.sh").write_bytes(canonical)
        (root / "src" / "act").mkdir(parents=True, exist_ok=True)
        (root / "src" / "act" / "library_scripts.sh").write_bytes(b"#!/bin/sh\necho drifted\n")

    def test_check_detects_drift_without_modifying_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self._setup_repo(root)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = sync_library_scripts.main(["--root", str(root), "--check"])

            self.assertEqual(rc, 1)
            self.assertIn("Drift detected in 1/2", err.getvalue())
            self.assertEqual(
                (root / "src" / "act" / "library_scripts.sh").read_bytes(),
                b"#!/bin/sh\necho drifted\n",
            )

    def test_sync_updates_drifted_files_and_check_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            canonical = b"#!/bin/sh\necho canonical\n"
            self._setup_repo(root, canonical=canonical)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc_sync = sync_library_scripts.main(["--root", str(root)])
                rc_check = sync_library_scripts.main(["--root", str(root), "--check"])

            self.assertEqual(rc_sync, 0)
            self.assertEqual(rc_check, 0)
            self.assertIn("Updated 1/2", out.getvalue())
            self.assertIn("OK: all 2", out.getvalue())
            self.assertEqual((root / "src" / "act" / "library_scripts.sh").read_bytes(), canonical)

    def test_missing_source_returns_exit_code_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = sync_library_scripts.main(["--root", str(root), "--check"])

            self.assertEqual(rc, 2)
            self.assertIn("canonical template not found", err.getvalue())

    def test_creates_missing_library_script_when_install_sources_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            canonical = b"#!/bin/sh\necho canonical\n"
            self._setup_repo(root, canonical=canonical)

            # Feature sourcing library_scripts.sh without an existing copy
            (root / "src" / "new-feat").mkdir(parents=True)
            (root / "src" / "new-feat" / "install.sh").write_text(
                "#!/bin/sh\n. ./library_scripts.sh\n", encoding="utf-8"
            )
            # Standalone feature that does NOT source library_scripts.sh
            (root / "src" / "standalone").mkdir(parents=True)
            (root / "src" / "standalone" / "install.sh").write_text(
                "#!/bin/sh\necho standalone\n", encoding="utf-8"
            )

            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(sync_library_scripts.main(["--root", str(root), "--check"]), 1)

            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(sync_library_scripts.main(["--root", str(root)]), 0)
                self.assertEqual(sync_library_scripts.main(["--root", str(root), "--check"]), 0)

            self.assertEqual((root / "src" / "new-feat" / "library_scripts.sh").read_bytes(), canonical)
            self.assertFalse((root / "src" / "standalone" / "library_scripts.sh").exists())

    def test_normalizes_crlf_line_endings_to_lf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self._setup_repo(root, canonical=b"#!/bin/sh\r\necho canonical\r\n")
            with contextlib.redirect_stdout(io.StringIO()):
                rc_sync = sync_library_scripts.main(["--root", str(root)])
                rc_check = sync_library_scripts.main(["--root", str(root), "--check"])

            self.assertEqual(rc_sync, 0)
            self.assertEqual(rc_check, 0)
            self.assertEqual(
                (root / "scripts" / "library_scripts.sh").read_bytes(),
                b"#!/bin/sh\necho canonical\n",
            )
            self.assertEqual(
                (root / "src" / "act" / "library_scripts.sh").read_bytes(),
                b"#!/bin/sh\necho canonical\n",
            )


def _find_posix_sh() -> str | None:
    return shutil.which("sh") or shutil.which("sh", path=r"C:\Program Files\Git\bin")


def _to_sh_path(path: pathlib.Path) -> str:
    resolved = path.resolve()
    if os.name == "nt":
        drive = resolved.drive.rstrip(":").lower()
        rest = resolved.as_posix().split(":", 1)[-1]
        return f"/{drive}{rest}"
    return resolved.as_posix()


@contextlib.contextmanager
def _serve_directory(directory: pathlib.Path):
    class _QuietHandler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            pass

    handler = functools.partial(_QuietHandler, directory=str(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@unittest.skipIf(_find_posix_sh() is None, "POSIX sh not available")
class TestLibraryScriptsShell(unittest.TestCase):
    sh_bin: str
    lib_sh: str

    @classmethod
    def setUpClass(cls) -> None:
        sh_bin = _find_posix_sh()
        assert sh_bin is not None
        cls.sh_bin = sh_bin
        repo_root = pathlib.Path(__file__).resolve().parent.parent
        cls.lib_sh = _to_sh_path(repo_root / "scripts" / "library_scripts.sh")

    def _run_sh(self, script: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        merged_env = os.environ.copy()
        for proxy_var in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
            merged_env.pop(proxy_var, None)
        merged_env["NO_PROXY"] = "127.0.0.1,localhost"
        merged_env["no_proxy"] = "127.0.0.1,localhost"
        if env:
            merged_env.update(env)
        full_script = f'. "{self.lib_sh}"\n{script}'
        return subprocess.run(
            [self.sh_bin, "-c", full_script],
            text=True,
            capture_output=True,
            env=merged_env,
        )

    def test_version_and_arch_helpers(self) -> None:
        proc = self._run_sh(
            """
            set -e
            [ "$(_normalize_version 'v0.8.0')" = "0.8.0" ]
            [ "$(_normalize_version 'nanolayer 0.8.0')" = "0.8.0" ]
            [ "$(_normalize_version '  nanolayer v0.6.0rc4 ')" = "0.6.0rc4" ]
            [ "$(detect_arch amd64)" = "x86_64" ]
            [ "$(detect_arch arm64)" = "aarch64" ]
            [ "$(detect_arch armhf)" = "armv7l" ]
            echo OK
            """
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("OK", proc.stdout)

    def test_validate_csv_tokens(self) -> None:
        proc = self._run_sh(
            """
            set -eu
            validate_csv_tokens "packages" "htop" "true"
            validate_csv_tokens "packages" "htop,nonexistent-pkg|tree,curl" "true"
            validate_csv_tokens "ppas" "ppa:git-core/ppa,ppa:deadsnakes/ppa" "false"
            if validate_csv_tokens "packages" "" "true" 2>/dev/null; then exit 1; fi
            if validate_csv_tokens "packages" ",htop" "true" 2>/dev/null; then exit 1; fi
            if validate_csv_tokens "packages" "htop," "true" 2>/dev/null; then exit 1; fi
            if validate_csv_tokens "packages" "htop,,tree" "true" 2>/dev/null; then exit 1; fi
            if validate_csv_tokens "packages" "-y" "true" 2>/dev/null; then exit 1; fi
            if validate_csv_tokens "packages" "htop,-y" "true" 2>/dev/null; then exit 1; fi
            if validate_csv_tokens "packages" "|tree" "true" 2>/dev/null; then exit 1; fi
            if validate_csv_tokens "packages" "htop|" "true" 2>/dev/null; then exit 1; fi
            if validate_csv_tokens "packages" "htop||tree" "true" 2>/dev/null; then exit 1; fi
            if validate_csv_tokens "packages" "htop|-y" "true" 2>/dev/null; then exit 1; fi
            if validate_csv_tokens "ppas" "-o" "false" 2>/dev/null; then exit 1; fi
            echo VALID_CSV_OK
            """
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("VALID_CSV_OK", proc.stdout)

    def test_validation_and_failed_download_atomicity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            out_file = _to_sh_path(tmp_path / "out.bin")
            with _serve_directory(tmp_path) as base_url:
                proc = self._run_sh(
                    f"""
                    if ensure_nanolayer "bad-name" "v0.8.0" 2>/dev/null; then exit 1; fi
                    if ensure_nanolayer "_nl_reserved" "v0.8.0" 2>/dev/null; then exit 1; fi
                    if ensure_nanolayer "ok_name" "v0.8.0/../bad" 2>/dev/null; then exit 1; fi
                    if clean_download "{base_url}/missing.tgz" "{out_file}" 2>/dev/null; then exit 1; fi
                    [ ! -e "{out_file}" ]
                    echo VALIDATED
                    """,
                    env={"CLEAN_DOWNLOAD_RETRIES": "2", "CLEAN_DOWNLOAD_RETRY_DELAY": "0"},
                )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertIn("VALIDATED", proc.stdout)

    def test_ensure_nanolayer_download_and_auto_cleanup_on_exit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            rel_dir = tmp_path / "v0.8.0"
            rel_dir.mkdir(parents=True)
            bin_src = tmp_path / "nanolayer"
            bin_src.write_bytes(b"#!/bin/sh\necho 'nanolayer 0.8.0'\n")
            tar_path = rel_dir / "nanolayer-aarch64-unknown-linux-musl.tgz"
            with tarfile.open(tar_path, "w:gz") as tf:
                info = tarfile.TarInfo(name="nanolayer")
                data = bin_src.read_bytes()
                info.size = len(data)
                info.mode = 0o755
                tf.addfile(info, io.BytesIO(data))

            record_file = tmp_path / "nl_path.txt"
            record_sh = _to_sh_path(record_file)

            with _serve_directory(tmp_path) as base_url:
                proc = self._run_sh(
                    f"""
                    set -e
                    url="prev_url"
                    ensure_nanolayer nl_bin "v0.8.0"
                    [ "$url" = "prev_url" ]
                    [ -x "$nl_bin" ]
                    [ "$("$nl_bin" --version)" = "nanolayer 0.8.0" ]
                    printf '%s' "$nl_bin" > "{record_sh}"
                    """,
                    env={
                        "NANOLAYER_FORCE_CLI_INSTALLATION": "1",
                        "NANOLAYER_OS": "Linux",
                        "NANOLAYER_ARCH": "arm64",
                        "NANOLAYER_LIBC": "musl",
                        "NANOLAYER_RELEASE_URL_BASE": base_url,
                    },
                )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            extracted_sh_path = record_file.read_text(encoding="utf-8").strip()
            # Verify the EXIT trap removed the temporary directory after script completion
            check = self._run_sh(
                f'[ -n "{extracted_sh_path}" ] && [ ! -e "{extracted_sh_path}" ] && echo CLEANED'
            )
            self.assertEqual(check.returncode, 0, msg=check.stderr)
            self.assertIn("CLEANED", check.stdout)


class TestFeatureStatus(unittest.TestCase):
    def test_render_badge_svg_escapes_xml(self) -> None:
        svg = feature_status.render_badge_svg("version", "v1.0.0 <rc&1>", "#007ec6")
        self.assertIn("<svg ", svg)
        self.assertIn("v1.0.0 &lt;rc&amp;1&gt;", svg)
        self.assertIn("#007ec6", svg)

    def test_extract_tar_build_date(self) -> None:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            info = tarfile.TarInfo(name="./install.sh")
            payload = b"#!/bin/sh\n"
            info.size = len(payload)
            info.mtime = 1798675200  # 2026-12-31T00:00:00Z
            tf.addfile(info, io.BytesIO(payload))
        self.assertEqual(feature_status.extract_tar_build_date(buf.getvalue()), "2026-12-31")
        self.assertIsNone(feature_status.extract_tar_build_date(b"not-a-tar"))

    def test_update_status_merges_incrementally_and_handles_id_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src = root / "src"
            out_dir = root / "out"
            _write_feature(src, "act", "1.0.19")
            feat_dir = src / "codename-goose-cli"
            feat_dir.mkdir(parents=True)
            (feat_dir / "devcontainer-feature.json").write_text(
                json.dumps({"id": "codename-goose", "version": "1.0.2", "name": "goose"}),
                encoding="utf-8",
            )
            nodes = dag.load_features(src)

            prior = {
                "schema_version": 1,
                "features": {
                    "act": {
                        "id": "act",
                        "version": "1.0.18",
                        "published_version": "1.0.18",
                        "ci_status": "passing",
                        "ci_updated_at": "2026-12-30",
                        "build_date": "2026-12-30",
                    },
                    "archived-feat": {"id": "archived-feat", "version": "1.0.0"},
                },
            }

            state = feature_status.update_status_state(
                nodes,
                prior,
                failed={"codename-goose-cli"},
                published={"codename-goose"},
                build_date="2026-12-31",
            )
            self.assertNotIn("archived-feat", state["features"])
            # Unchanged skipped feature preserves prior CI status & build date while showing pending version bump
            act_entry = state["features"]["act"]
            self.assertEqual(act_entry["ci_status"], "passing")
            self.assertEqual(act_entry["build_date"], "2026-12-30")
            act_specs = feature_status.badge_specs_for_entry(act_entry)
            self.assertEqual(act_specs["version"][1], "v1.0.19 (pending)")

            # Mismatched dir vs OCI id matches both failed (dir) and published (id)
            goose_entry = state["features"]["codename-goose-cli"]
            self.assertEqual(goose_entry["ci_status"], "failing")
            self.assertEqual(goose_entry["published_version"], "1.0.2")
            self.assertEqual(goose_entry["build_date"], "2026-12-31")

            stale_dir = out_dir / "badges" / "archived-feat"
            stale_dir.mkdir(parents=True, exist_ok=True)
            (stale_dir / "version.svg").write_text("<svg/>", encoding="utf-8")
            extra_svg = out_dir / "badges" / "act" / "obsolete.svg"
            extra_svg.parent.mkdir(parents=True, exist_ok=True)
            extra_svg.write_text("<svg/>", encoding="utf-8")

            feature_status.write_status_artifacts(state, out_dir)
            self.assertTrue((out_dir / "README.md").is_file())
            self.assertIn("Do not delete this branch", (out_dir / "README.md").read_text(encoding="utf-8"))
            self.assertTrue((out_dir / "status.json").is_file())
            self.assertTrue((out_dir / "badges" / "act" / "version.svg").is_file())
            self.assertTrue((out_dir / "badges" / "codename-goose-cli" / "ci.svg").is_file())
            self.assertFalse(stale_dir.exists())
            self.assertFalse(extra_svg.exists())

    def test_published_without_tests_resets_stale_failing_ci_and_infer_ci(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp) / "src"
            _write_feature(src, "stale-fail", "1.0.2")
            _write_feature(src, "cached-pub", "1.0.0")
            nodes = dag.load_features(src)

            prior = {
                "schema_version": 1,
                "features": {
                    "stale-fail": {
                        "id": "stale-fail",
                        "version": "1.0.1",
                        "published_version": "1.0.1",
                        "ci_status": "failing",
                        "ci_updated_at": "2026-12-29",
                        "build_date": "2026-12-29",
                    },
                    "cached-pub": {
                        "id": "cached-pub",
                        "version": "1.0.0",
                        "published_version": "1.0.0",
                        "ci_status": "unknown",
                        "ci_updated_at": None,
                        "build_date": "2026-12-28",
                    },
                },
            }

            state = feature_status.update_status_state(
                nodes,
                prior,
                published={"stale-fail"},
                build_date="2026-12-31",
                infer_ci_from_published=True,
            )

            republished = state["features"]["stale-fail"]
            self.assertEqual(republished["published_version"], "1.0.2")
            self.assertEqual(republished["ci_status"], "passing")
            self.assertEqual(republished["ci_updated_at"], "2026-12-31")
            self.assertEqual(republished["build_date"], "2026-12-31")

            inferred = state["features"]["cached-pub"]
            self.assertEqual(inferred["ci_status"], "passing")
            self.assertEqual(inferred["ci_updated_at"], "2026-12-28")

    def test_sync_readme_replaces_markers_and_checks_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src = root / "src"
            _write_feature(src, "act", "1.0.18")
            _write_feature(src, "zig", "1.0.4")
            nodes = dag.load_features(src)

            readme = root / "README.md"
            readme.write_text(
                "# Demo\n\n<!-- BEGIN FEATURE STATUS -->\nold\n<!-- END FEATURE STATUS -->\n",
                encoding="utf-8",
            )

            self.assertFalse(feature_status.sync_readme(readme, nodes, check=True))
            self.assertFalse(feature_status.sync_readme(readme, nodes, check=False))
            self.assertTrue(feature_status.sync_readme(readme, nodes, check=True))

            text = readme.read_text(encoding="utf-8")
            self.assertIn("[`act`](./src/act)", text)
            self.assertIn("badges/zig/build.svg", text)

    def test_fetch_ghcr_build_date_retries_on_timeout(self) -> None:
        class _FakeResp:
            def __init__(self, body: bytes, status: int = 200) -> None:
                self._body = body
                self.status = status
                self.headers: dict[str, str] = {}

            def read(self) -> bytes:
                return self._body

            def __enter__(self) -> _FakeResp:
                return self

            def __exit__(self, *_args: object) -> None:
                return None

        calls = {"n": 0}
        manifest_body = json.dumps(
            {"annotations": {"org.opencontainers.image.created": "2026-12-31T12:00:00Z"}}
        ).encode("utf-8")

        def fake_urlopen(_req: object, timeout: float = 0) -> _FakeResp:
            calls["n"] += 1
            if calls["n"] == 1:
                raise TimeoutError("The read operation timed out")
            return _FakeResp(manifest_body)

        with (
            mock.patch.object(dag, "_ghcr_bearer_token", return_value="tok-abc"),
            mock.patch.object(dag.urllib.request, "urlopen", side_effect=fake_urlopen),
            mock.patch.object(dag.time, "sleep"),
        ):
            self.assertEqual(feature_status.fetch_ghcr_build_date("act", "1.0.19"), "2026-12-31")
        self.assertEqual(calls["n"], 2)

    def test_plan_scheduled_tests_and_upstream_tracking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp) / "src"
            _write_feature(src, "gh-release", "1.0.31")
            _write_feature(
                src,
                "act",
                "1.0.20",
                install_sh=(
                    "#!/bin/sh\nset -e\n. ./library_scripts.sh\n"
                    'ensure_nanolayer nl "v0.8.0"\n'
                    f'"$nl" install devcontainer-feature "{dag.DEFAULT_NAMESPACE}/gh-release:1.0.31" '
                    "--option repo='nektos/act'\n"
                ),
            )
            _write_feature(
                src,
                "delta-a",
                "1.0.1",
                install_sh=(
                    "#!/bin/sh\nset -e\n. ./library_scripts.sh\n"
                    'ensure_nanolayer nl "v0.8.0"\n'
                    f'"$nl" install devcontainer-feature "{dag.DEFAULT_NAMESPACE}/gh-release:1.0.31" '
                    "--option repo='org/delta-a'\n"
                ),
            )
            _write_feature(
                src,
                "delta-b",
                "1.0.1",
                install_sh=(
                    "#!/bin/sh\nset -e\n. ./library_scripts.sh\n"
                    'ensure_nanolayer nl "v0.8.0"\n'
                    f'"$nl" install devcontainer-feature "{dag.DEFAULT_NAMESPACE}/gh-release:1.0.31" '
                    "--option repo='org/delta-b'\n"
                ),
            )
            _write_feature(src, "standalone-tool", "1.0.0", install_sh="#!/bin/sh\necho standalone\n")
            nodes = dag.load_features(src)

            prior = {
                "schema_version": 1,
                "features": {
                    "act": {"id": "act", "version": "1.0.20", "last_tested_upstream": "v0.2.70"},
                    "delta-a": {"id": "delta-a", "version": "1.0.1", "last_tested_upstream": "v1.0.0"},
                    "delta-b": {"id": "delta-b", "version": "1.0.1", "last_tested_upstream": "v2.0.0"},
                },
            }
            upstream_results = [
                audit_upstreams.UpstreamAuditResult("act", "nektos/act", "OK", "Active", latest_tag="v0.2.70"),
                audit_upstreams.UpstreamAuditResult("delta-a", "org/delta-a", "OK", "Active", latest_tag="v1.1.0"),
                audit_upstreams.UpstreamAuditResult("delta-b", "org/delta-b", "OK", "Active", latest_tag="v2.1.0"),
            ]

            # Hard cap of 3 picks Tier 1 (gh-release + act) + 1 Tier 2 (delta-a), deferring delta-b
            plan = feature_status.plan_scheduled_tests(
                nodes, prior, upstream_results, max_features=3, canary_per_wave0=1
            )
            self.assertEqual(plan["tier1_core_canaries"], ["gh-release", "act"])
            self.assertEqual(plan["tier2_upstream_delta"], ["delta-a"])
            self.assertEqual(plan["tier3_hybrid_standalone"], [])
            self.assertEqual(plan["deferred_delta"], ["delta-b"])
            self.assertEqual(plan["selected"], ["gh-release", "act", "delta-a"])

            # Advancing upstream versions only on passed features; failed stays at old tag; missing gets seeded
            updated = feature_status.update_status_state(
                nodes,
                prior,
                passed={"delta-a"},
                failed={"delta-b"},
                upstream_versions={"act": "v0.2.70", "delta-a": "v1.1.0", "delta-b": "v2.1.0"},
                seed_missing_upstream=True,
                build_date="2027-01-01",
            )
            self.assertEqual(updated["features"]["delta-a"]["last_tested_upstream"], "v1.1.0")
            self.assertEqual(updated["features"]["delta-b"]["last_tested_upstream"], "v2.0.0")


class TestFeatureTemplatesAndWorkflow(unittest.TestCase):
    def test_templates_align_with_generator_workflow_and_conventions(self) -> None:
        import re

        repo_root = pathlib.Path(__file__).resolve().parent.parent
        wf_text = (repo_root / ".github" / "workflows" / "generate-gh-feature.yml").read_text(encoding="utf-8")
        tpl_root = repo_root / "templates"

        referenced_vars: set[str] = set()
        for sub in ("gh-release", "test"):
            for path in (tpl_root / sub).iterdir():
                if not path.is_file() or path.name in ("boilerplate.yml", "library_scripts.sh"):
                    continue
                content = path.read_text(encoding="utf-8")
                for expr in re.findall(r"\{\{-?(.*?)-?\}\}", content, flags=re.DOTALL):
                    referenced_vars.update(re.findall(r"\.([A-Z][A-Za-z0-9_]*)", expr))

        expected_vars = {
            "ID",
            "Description",
            "Repository",
            "BinaryNames",
            "BinaryVersionCommands",
            "BinaryNonLatestVersions",
        }
        self.assertEqual(referenced_vars, expected_vars)
        for var in expected_vars:
            self.assertRegex(wf_text, rf"(?m)^\s+{re.escape(var)}:")
            self.assertIn(f'"{var}":', wf_text)

        raw_meta = (tpl_root / "gh-release" / "devcontainer-feature.json").read_text(encoding="utf-8")
        rendered_meta = json.loads(
            raw_meta.replace("{{.ID}}", "demo-tool").replace("{{.Description}}", "Demo CLI")
        )
        self.assertEqual(rendered_meta["id"], "demo-tool")
        self.assertEqual(list(rendered_meta["options"].keys()), ["version"])
        self.assertIn(
            f"{dag.DEFAULT_NAMESPACE}/gh-release",
            rendered_meta["installsAfter"],
        )

        raw_sh = (tpl_root / "gh-release" / "install.sh").read_text(encoding="utf-8")
        rendered_sh = raw_sh.replace("{{.Repository}}", "owner/demo").replace("{{.BinaryNames}}", "demo")
        match = audit_upstreams.REPO_OPTION_RE.search(rendered_sh)
        self.assertIsNotNone(match)
        assert match is not None
        self.assertEqual(match.group(1), "owner/demo")
        self.assertIn('--option version="${VERSION:-latest}"', rendered_sh)

    def test_release_and_test_workflows_enforce_wave_order_and_artifact_isolation(self) -> None:
        repo_root = pathlib.Path(__file__).resolve().parent.parent
        test_wf = (repo_root / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
        rel_wf = (repo_root / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        wave_wf = (repo_root / ".github" / "workflows" / "release-wave.yml").read_text(encoding="utf-8")

        self.assertIn("artifact_prefix:", test_wf)
        self.assertIn("format('{0}-test-results-*', inputs.artifact_prefix)", test_wf)

        for wave_idx in (0, 1, 2):
            self.assertIn(f"wave-{wave_idx}:", rel_wf)
            self.assertIn(f"wave: {wave_idx}", rel_wf)
        self.assertIn("uses: ./.github/workflows/release-wave.yml", rel_wf)
        self.assertIn("--max-wave-slots 3", rel_wf)
        self.assertIn("blocked_upstream_features:", rel_wf)
        self.assertIn("publish_completed == 'true'", rel_wf)
        self.assertLess(rel_wf.index("wave-0:"), rel_wf.index("wave-1:"))
        self.assertLess(rel_wf.index("wave-1:"), rel_wf.index("wave-2:"))

        self.assertIn("scripts/dag.py filter-ready", wave_wf)
        self.assertIn("uses: ./.github/workflows/test.yml", wave_wf)
        self.assertIn("artifact_prefix: wave-${{ inputs.wave }}", wave_wf)
        self.assertIn("scripts/dag.py publish-wave", wave_wf)
        self.assertIn("uses: ./.github/workflows/update-status.yml", wave_wf)

        sched_wf = (repo_root / ".github" / "workflows" / "test-scheduled.yml").read_text(encoding="utf-8")
        status_wf = (repo_root / ".github" / "workflows" / "update-status.yml").read_text(encoding="utf-8")
        maint_wf = (repo_root / ".github" / "workflows" / "maintenance.yml").read_text(encoding="utf-8")
        arch_wf = (repo_root / ".github" / "workflows" / "archive-feature.yml").read_text(encoding="utf-8")
        dep_cfg = (repo_root / ".github" / "dependabot.yml").read_text(encoding="utf-8")

        self.assertIn('paths:\n      - "src/**"', rel_wf)
        self.assertIn("scripts/dag.py check-pr-tests", rel_wf)
        self.assertIn("needs.plan.outputs.run_tests == 'true'", rel_wf)
        self.assertIn('cron: "0 2 1 * *"', sched_wf)
        self.assertIn("plan-scheduled", sched_wf)
        self.assertIn("skip_published: false", sched_wf)
        self.assertIn("seed_missing_upstream: true", sched_wf)
        self.assertIn("sync-failure-issue:", sched_wf)
        self.assertIn("gh issue close", sched_wf)
        self.assertIn("upstream_versions_json:", status_wf)
        self.assertIn("--upstream-versions-file", status_wf)
        self.assertIn("nanolayer-repin-pr:", maint_wf)
        self.assertIn("scripts/dag.py bump-nanolayer", maint_wf)
        self.assertIn("auto-fix-pr:", maint_wf)
        self.assertIn("scripts/dag.py cascade --all", maint_wf)
        self.assertIn("gh issue close", maint_wf)
        self.assertIn("@devcontainers/cli", maint_wf)
        self.assertIn("scripts/archive_feature.py", arch_wf)
        self.assertIn("dag.py mermaid --check", arch_wf)
        self.assertIn("groups:", dep_cfg)


class TestCiTestHelpers(unittest.TestCase):
    def test_bin_features(self) -> None:
        self.assertEqual(ci_test_helpers.bin_features(["a", "b", "c", "d", "e"], max_baskets=2), ["a,c,e", "b,d"])
        self.assertEqual(ci_test_helpers.bin_features([], max_baskets=4), [])

    def test_inject_token_env_feature_and_scenarios(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            feat = root / "devcontainer-feature.json"
            feat.write_text('// comment\n{"id": "act", "version": "1.0.0"}\n', encoding="utf-8")
            scen = root / "scenarios.json"
            scen.write_text('{"test_defaults": {"image": "mcr.microsoft.com/devcontainers/base:debian"}}\n', encoding="utf-8")

            self.assertEqual(ci_test_helpers.inject_token_env("feature", [feat], "tok123"), 1)
            self.assertEqual(ci_test_helpers.inject_token_env("scenarios", [scen], "tok123"), 1)

            feat_data = json.loads(feat.read_text(encoding="utf-8"))
            self.assertEqual(feat_data["containerEnv"]["GITHUB_TOKEN"], "tok123")
            scen_data = json.loads(scen.read_text(encoding="utf-8"))
            self.assertEqual(scen_data["test_defaults"]["containerEnv"]["GH_TOKEN"], "tok123")

    def test_extract_error_collect_and_group_failures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            test_log = root / "act_test.log"
            lint_log = root / "act_lint.log"
            test_log.write_text("#12 0.5 ERROR: Unable to locate package foo\n", encoding="utf-8")
            lint_log.write_text("", encoding="utf-8")

            details_path = root / "fail_act.details"
            excerpt = ci_test_helpers.extract_error("act", False, True, test_log, lint_log, details_path)
            self.assertIn("Unable to locate package foo", excerpt)
            self.assertTrue(details_path.is_file())

            (root / "row_act.md").write_text("| `act` | ❌ | ✅ | **FAIL** |\n", encoding="utf-8")
            (root / "row_opa.md").write_text("| `opa` | ✅ | ✅ | **PASS** |\n", encoding="utf-8")
            passed, failed = ci_test_helpers.collect_results(root)
            self.assertEqual(passed, ["opa"])
            self.assertEqual(failed, ["act"])

            grouped = ci_test_helpers.group_failures([details_path])
            self.assertIn("Unable to locate package foo", grouped)
            self.assertIn("`act`", grouped)


class TestPhase2AutomationScripts(unittest.TestCase):
    def test_validate_feature_names_and_schema_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src = root / "src"
            test_root = root / "test"
            _write_feature(src, "act", "1.0.0")
            _write_feature(src, "cuba-sdkman", "1.0.0")
            nodes = dag.load_features(src)

            errs = dag.validate_feature_names(nodes, ["act", "cuba-sdkmn", "unknown-xyz"])
            self.assertEqual(len(errs), 2)
            self.assertIn("Did you mean: cuba-sdkman", errs[0])

            # Malformed dependsOn + option default + scenarios.json option value
            bad_meta = {
                "id": "bad",
                "version": "1.0.0",
                "dependsOn": {"ghcr.io/foo/bar": "not-a-dict"},
                "installsAfter": "not-a-list",
                "options": {"flag": {"type": "boolean", "default": "true"}},
            }
            (src / "bad").mkdir(parents=True)
            (src / "bad" / "devcontainer-feature.json").write_text(json.dumps(bad_meta), encoding="utf-8")
            (test_root / "bad").mkdir(parents=True)
            (test_root / "bad" / "scenarios.json").write_text(
                json.dumps({"s1": {"features": {"bad": {"flag": ["invalid-list"]}}}}),
                encoding="utf-8",
            )

            nodes_with_bad = dag.load_features(src)
            val_errors, _ = dag.validate_graph(nodes_with_bad, test_root=test_root)
            self.assertTrue(any("dependsOn" in e for e in val_errors))
            self.assertTrue(any("installsAfter" in e for e in val_errors))
            self.assertTrue(any("boolean option 'flag'" in e for e in val_errors))
            self.assertTrue(any("scenario 's1'" in e for e in val_errors))

    def test_mermaid_generation_and_sync(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src = root / "src"
            _write_feature(src, "gh-release", "1.0.30")
            _write_feature(src, "apt-get-packages", "1.0.5")
            _write_feature(
                src,
                "mid-tool",
                "1.0.0",
                install_sh=(
                    f'"{dag.DEFAULT_NAMESPACE}/gh-release:1.0.30"\n'
                    f'"{dag.DEFAULT_NAMESPACE}/apt-get-packages:1.0.5"\n'
                ),
            )
            _write_feature(
                src,
                "leaf-tool",
                "1.0.0",
                install_sh=f'"{dag.DEFAULT_NAMESPACE}/mid-tool:1.0.0"\n',
            )
            nodes = dag.load_features(src)
            doc = root / "MAINTAINING.md"
            doc.write_text("# Doc\n\n<!-- BEGIN FEATURE DAG -->\nold\n<!-- END FEATURE DAG -->\n", encoding="utf-8")

            self.assertFalse(dag.sync_mermaid_doc(doc, nodes, check=True))
            self.assertFalse(dag.sync_mermaid_doc(doc, nodes, check=False))
            self.assertTrue(dag.sync_mermaid_doc(doc, nodes, check=True))

            rendered = doc.read_text(encoding="utf-8")
            self.assertIn("High-Level Wave Overview", rendered)
            self.assertIn("Multi-Hop & Multi-Dependency Subgraph", rendered)
            self.assertIn("`mid-tool`", rendered)
            self.assertIn("leaf-tool", rendered)

    def test_audit_eol_classification_and_discovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src = root / "src"
            _write_feature(src, "demo", "1.0.0")
            (root / "test" / "demo").mkdir(parents=True)
            (root / "test" / "demo" / "scenarios.json").write_text(
                json.dumps(
                    {
                        "old_debian": {"image": "mcr.microsoft.com/devcontainers/base:buster"},
                        "soon_ubuntu": {"image": "mcr.microsoft.com/devcontainers/base:jammy"},
                        "fresh_debian": {"image": "mcr.microsoft.com/devcontainers/base:trixie"},
                    }
                ),
                encoding="utf-8",
            )

            fake_api = {
                "debian": [
                    {"name": "10", "codename": "Buster", "eolFrom": "2024-06-30", "isEol": True},
                    {"name": "13", "codename": "Trixie", "eolFrom": "2028-06-30", "isEol": False},
                ],
                "ubuntu": [
                    {"name": "22.04", "codename": "Jammy", "eolFrom": "2027-02-15", "isEol": False},
                ],
            }
            findings = audit_eol.audit_eol(
                root,
                feature="demo",
                today=dt.date(2026, 12, 31),
                warn_days=90,
                fetcher=lambda prod: fake_api.get(prod, []),
            )
            by_release = {(f.product, f.release): f.status for f in findings}
            self.assertEqual(by_release[("debian", "10")], "EOL")
            self.assertEqual(by_release[("ubuntu", "22.04")], "WARNING")
            self.assertEqual(by_release[("debian", "13")], "OK")

    def test_multi_ecosystem_audit_upstreams(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp)
            _write_feature(src, "btop-homebrew", "1.0.0", install_sh='homebrew-package:1 --option package="btop"')
            _write_feature(src, "jbang-sdkman", "1.0.0", install_sh='sdkman-package:1 --option candidate="jbang"')
            _write_feature(
                src,
                "groovy-sdkman",
                "1.0.0",
                install_sh=(
                    'ghcr.io/ebaskoro/devcontainer-features/sdkman:1.0.0 --option candidate=\'none\' --option version=\'none\'\n'
                    'ghcr.io/ebaskoro/devcontainer-features/sdkman:1.0.0 --option candidate=\'groovy\' --option version="$VERSION"\n'
                ),
            )
            _write_feature(src, "eslint-npm", "1.0.0", install_sh='npm-package:1 --option package="eslint"')
            _write_feature(src, "ruff-pipx", "1.0.0", install_sh='pipx-package:1 --option package="ruff"')
            _write_feature(
                src,
                "alp-asdf",
                "1.0.0",
                install_sh='asdf-package:1 --option plugin="alp" --option pluginRepo="https://github.com/org/asdf-alp"',
            )

            targets = audit_upstreams.extract_upstream_targets(src)
            ecosystems = {t.feature: t.ecosystem for t in targets}
            identifiers = {t.feature: t.identifier for t in targets}
            self.assertEqual(
                ecosystems,
                {
                    "btop-homebrew": "homebrew",
                    "jbang-sdkman": "sdkman",
                    "groovy-sdkman": "sdkman",
                    "eslint-npm": "npm",
                    "ruff-pipx": "pipx",
                    "alp-asdf": "asdf",
                },
            )
            self.assertEqual(identifiers["groovy-sdkman"], "groovy")

            sdk_res = audit_upstreams.audit_target(
                audit_upstreams.UpstreamTarget("jbang-sdkman", "sdkman", "jbang"),
                None,
                sdkman_candidates={"java", "kotlin"},
            )
            self.assertEqual(sdk_res.status, "MISSING")

            with mock.patch.object(
                audit_upstreams,
                "_http_get_json",
                return_value=(200, {"deprecated": True, "disabled": False, "versions": {"stable": "1.2.3"}}),
            ):
                brew_res = audit_upstreams.audit_target(
                    audit_upstreams.UpstreamTarget("btop-homebrew", "homebrew", "btop"), None
                )
                self.assertEqual(brew_res.status, "DEPRECATED")

            # Homebrew alias resolution (e.g. mongodb-atlas -> mongodb-atlas-cli)
            def fake_brew_json(url: str) -> tuple[int, dict | None]:
                if url.endswith("/mongodb-atlas.json"):
                    return (404, None)
                if url.endswith("/mongodb-atlas-cli.json"):
                    return (200, {"deprecated": False, "disabled": False, "versions": {"stable": "1.40.0"}})
                return (404, None)

            with (
                mock.patch.object(audit_upstreams, "_http_get_json", side_effect=fake_brew_json),
                mock.patch.object(
                    audit_upstreams,
                    "_http_get_text",
                    return_value=(200, "../Formula/m/mongodb-atlas-cli.rb\n"),
                ),
            ):
                alias_res = audit_upstreams.audit_target(
                    audit_upstreams.UpstreamTarget("mongodb-atlas-cli-homebrew", "homebrew", "mongodb-atlas"), None
                )
                self.assertEqual(alias_res.status, "OK")
                self.assertEqual(alias_res.latest_tag, "1.40.0")
                self.assertIn("mongodb-atlas-cli", alias_res.detail)

            # npm packages with @latest / @version specifiers (unscoped & scoped)
            seen_npm_urls: list[str] = []

            def fake_npm_json(url: str) -> tuple[int, dict | None]:
                seen_npm_urls.append(url)
                return (200, {"version": "1.1295.0"})

            with mock.patch.object(audit_upstreams, "_http_get_json", side_effect=fake_npm_json):
                snyk_res = audit_upstreams.audit_target(
                    audit_upstreams.UpstreamTarget("snyk-cli", "npm", "snyk@latest"), None
                )
                scoped_res = audit_upstreams.audit_target(
                    audit_upstreams.UpstreamTarget("scoped-cli", "npm", "@scope/pkg@latest"), None
                )
                self.assertEqual(snyk_res.status, "OK")
                self.assertEqual(scoped_res.status, "OK")
                self.assertEqual(
                    seen_npm_urls,
                    [
                        "https://registry.npmjs.org/snyk/latest",
                        "https://registry.npmjs.org/@scope%2Fpkg/latest",
                    ],
                )

    def test_archive_feature_moves_and_syncs_docs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src = root / "src"
            _write_feature(src, "gh-release", "1.0.30")
            _write_feature(
                src,
                "old-tool",
                "1.2.3",
                install_sh=f'"{dag.DEFAULT_NAMESPACE}/gh-release:1.0.30"\n--option repo=\'org/old-tool\'\n',
            )
            (root / "test" / "old-tool").mkdir(parents=True)
            (root / "test" / "old-tool" / "test.sh").write_text("#!/bin/sh\n", encoding="utf-8")
            (root / "README.md").write_text(
                "# Repo\n\n<!-- BEGIN FEATURE STATUS -->\n<!-- END FEATURE STATUS -->\n",
                encoding="utf-8",
            )
            (root / "MAINTAINING.md").write_text(
                "# Maintaining\n\n"
                "<!-- BEGIN FEATURE DAG -->\n<!-- END FEATURE DAG -->\n\n"
                "#### Upstream Repository Archived\n\n"
                "| Feature | Upstream Repo | Status | Final Published Version | Reason |\n"
                "| :--- | :--- | :---: | :---: | :--- |\n"
                "| `existing` | `org/existing` | Archived | `1.0.0` | Done. |\n",
                encoding="utf-8",
            )

            info = archive_feature.archive_feature("old-tool", "Upstream archived.", root=root)
            self.assertEqual(info["upstream"], "org/old-tool")
            self.assertFalse((root / "src" / "old-tool").exists())
            self.assertTrue((root / "archive" / "src" / "old-tool" / "devcontainer-feature.json").is_file())
            self.assertTrue((root / "archive" / "test" / "old-tool" / "test.sh").is_file())
            maint_text = (root / "MAINTAINING.md").read_text(encoding="utf-8")
            self.assertIn("| `old-tool` | `org/old-tool` | Archived | `1.2.3` | Upstream archived. |", maint_text)
            self.assertNotIn("old-tool", (root / "README.md").read_text(encoding="utf-8"))


class TestFeatureClassificationAndWorkarounds(unittest.TestCase):
    def test_classify_tiers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp) / "src"
            _write_feature(src, "gh-release", "1.0.29")
            _write_feature(
                src,
                "wrapper-feat",
                "1.0.0",
                install_sh=(
                    "#!/bin/sh\nset -e\n"
                    "# Fail if not root\n"
                    'if [ "$(id -u)" -ne 0 ]; then\n    echo "run as root"\n    exit 1\nfi\n'
                    ". ./library_scripts.sh\n"
                    'ensure_nanolayer nl "v0.8.0"\n'
                    f'"$nl" install devcontainer-feature "{dag.DEFAULT_NAMESPACE}/gh-release:1.0.29" '
                    "--option repo='org/tool'\n"
                ),
            )
            _write_feature(
                src,
                "hybrid-feat",
                "1.0.0",
                install_sh=(
                    "#!/bin/sh\nset -e\n. ./library_scripts.sh\n"
                    'ensure_nanolayer nl "v0.8.0"\n'
                    f'"$nl" install devcontainer-feature "{dag.DEFAULT_NAMESPACE}/gh-release:1.0.29"\n'
                    "curl -fsSL https://example.com/setup.sh | sh\n"
                ),
            )
            _write_feature(src, "bun-package", "1.0.5", install_sh='#!/bin/sh\nensure_nanolayer nl "v0.8.0"\n')
            _write_feature(src, "uv-tool", "1.0.5", install_sh='#!/bin/sh\nensure_nanolayer nl "v0.8.0"\n')
            _write_feature(src, "standalone-feat", "1.0.0", install_sh="#!/bin/sh\necho standalone\n")

            nodes = dag.load_features(src)
            tiers = {
                name: audit_conventions.classify_feature(
                    name, node, (node.path / "install.sh").read_text(encoding="utf-8")
                )["tier"]
                for name, node in nodes.items()
            }
            self.assertEqual(tiers["gh-release"], "wave0-core")
            self.assertEqual(tiers["bun-package"], "wave0-core")
            self.assertEqual(tiers["uv-tool"], "wave0-core")
            self.assertEqual(tiers["wrapper-feat"], "wrapper")
            self.assertEqual(tiers["hybrid-feat"], "hybrid")
            self.assertEqual(tiers["standalone-feat"], "standalone")

    def test_detect_workarounds_catches_make_gpp_build_deps(self) -> None:
        sh = (
            'ensure_nanolayer nl "v0.8.0"\n'
            '"$nl" install devcontainer-feature "ghcr.io/mamanakis/devcontainers-features/apt-get-packages:1.0.10" '
            "--option packages='python3,make,g++'\n"
            '"$nl" install devcontainer-feature "ghcr.io/mamanakis/devcontainers-features/npm-package:1.0.7" '
            "--option package='n8n'\n"
        )
        found = audit_conventions.detect_workarounds(sh, "v0.8.0")
        self.assertEqual([w["id"] for w in found], ["NL-BUILD-DEPS"])
        self.assertTrue(found[0]["ready_to_retire"])


class TestPhase5And6Tools(unittest.TestCase):
    def test_audit_conventions_detects_workarounds_drift_and_eol(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src = root / "src"
            (root / "scripts").mkdir(parents=True)
            (root / "scripts" / "library_scripts.sh").write_bytes(b"#!/bin/sh\n# canonical\n")
            _write_feature(src, "gh-release", "1.0.30")
            _write_feature(
                src,
                "custom-tool",
                "1.0.0",
                install_sh=(
                    "#!/bin/sh\nset -e\n. ./library_scripts.sh\n"
                    'ensure_nanolayer nl "v0.6.0"\n'
                    f'"$nl" install devcontainer-feature "{dag.DEFAULT_NAMESPACE}/gh-release:1.0.29" '
                    "--option additionalFlags='--no-filter-assets-by-architecture' "
                    "--option assetRegex='tool_linuxamd64'\n"
                    'case "$(uname -m)" in x86_64) ;; esac\n'
                ),
            )
            (src / "custom-tool" / "library_scripts.sh").write_bytes(b"#!/bin/sh\n# stale\n")
            meta_p = src / "custom-tool" / "devcontainer-feature.json"
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
            meta["options"] = {"version": {"type": "string", "default": "latest"}, "extraFlag": {"type": "boolean", "default": False}}
            meta_p.write_text(json.dumps(meta, indent=4) + "\n", encoding="utf-8")

            (root / "test" / "custom-tool").mkdir(parents=True)
            (root / "test" / "custom-tool" / "scenarios.json").write_text(
                json.dumps({"old": {"image": "mcr.microsoft.com/devcontainers/base:buster"}}),
                encoding="utf-8",
            )

            reports = audit_conventions.audit_features(root, features=["custom-tool"])
            self.assertEqual(len(reports), 1)
            rep = reports[0]
            wa_ids = {w["id"] for w in rep.workarounds}
            self.assertIn("NL-ARCH-X86", wa_ids)
            self.assertIn("NL-COMPACT-ARCH", wa_ids)
            self.assertTrue(any("library_scripts.sh out of sync" in i for i in rep.issues))
            self.assertEqual(rep.eol_images, ["debian:10"])
            self.assertIn("extraFlag", rep.uncovered_options)
            self.assertTrue(any("pin drift" in w for w in rep.warnings))
            self.assertTrue(any("nanolayer drift" in w for w in rep.warnings))
            self.assertTrue(audit_conventions.is_ready_to_retire("v0.8.0", "v0.8.0"))
            self.assertFalse(audit_conventions.is_ready_to_retire("unreleased", "v0.8.0"))

    def test_generate_scenarios_orthogonal_packing_alpine_and_heavy_pruning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src = root / "src"
            _write_feature(
                src,
                "smart-tool",
                "1.0.0",
                install_sh="#!/bin/sh\nif [ -x /sbin/apk ]; then echo alpine; fi\n",
            )
            meta_p = src / "smart-tool" / "devcontainer-feature.json"
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
            meta["options"] = {
                "version": {"type": "string", "default": "latest", "proposals": ["latest", "2.1.0"]},
                "enableCache": {"type": "boolean", "default": False},
                "compiler": {"type": "string", "default": "dmd", "enum": ["dmd", "ldc", "gdc"]},
                "installHLS": {"type": "boolean", "default": True},
            }
            meta_p.write_text(json.dumps(meta, indent=4) + "\n", encoding="utf-8")

            with contextlib.redirect_stdout(io.StringIO()):
                rc_write = generate_scenarios.main(["smart-tool", "--root", str(root), "--write"])
                rc_check = generate_scenarios.main(["smart-tool", "--root", str(root), "--check"])
            self.assertEqual(rc_write, 0)
            self.assertEqual(rc_check, 0)

            scen = json.loads((root / "test" / "smart-tool" / "scenarios.json").read_text(encoding="utf-8"))
            self.assertIn("test_options_packed", scen)
            packed = scen["test_options_packed"]["features"]["smart-tool"]
            self.assertEqual(packed["version"], "2.1.0")
            self.assertTrue(packed["enableCache"])
            self.assertEqual(packed["compiler"], "ldc")
            self.assertFalse(packed["installHLS"])
            self.assertIn("test_compiler_gdc", scen)
            self.assertIn("test_alpine", scen)
            self.assertTrue((root / "test" / "smart-tool" / "test.sh").is_file())
            packed_sh = (root / "test" / "smart-tool" / "test_options_packed.sh").read_text(encoding="utf-8")
            self.assertIn('# Options exercised:', packed_sh)
            self.assertIn('version="2.1.0"', packed_sh)
            self.assertIn("enableCache=true", packed_sh)

    def test_generate_scenarios_detects_musl_libc_and_direct_gh_release_binary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src = root / "src"
            _write_feature(
                src,
                "musl-tool",
                "1.0.0",
                install_sh=(
                    "#!/bin/sh\n"
                    'libc=$(detect_libc)\n'
                    '"$nl" install gh-release org/musl-tool mycli,mycli-aux --version "$VERSION"\n'
                ),
            )
            with contextlib.redirect_stdout(io.StringIO()):
                rc = generate_scenarios.main(["musl-tool", "--root", str(root), "--write"])
            self.assertEqual(rc, 0)
            scen = json.loads((root / "test" / "musl-tool" / "scenarios.json").read_text(encoding="utf-8"))
            self.assertIn("test_alpine", scen)
            self.assertEqual(scen["test_alpine"]["image"], generate_scenarios.ALPINE_BASE_IMAGE)
            test_sh = (root / "test" / "musl-tool" / "test.sh").read_text(encoding="utf-8")
            self.assertIn("command -v mycli", test_sh)


class TestLintShell(unittest.TestCase):
    def _setup_shell_repo(self, root: pathlib.Path) -> bytes:
        canonical = b"#!/bin/sh\necho canonical\n"
        (root / "scripts").mkdir(parents=True, exist_ok=True)
        (root / "scripts" / "library_scripts.sh").write_bytes(canonical)
        (root / "templates" / "gh-release").mkdir(parents=True, exist_ok=True)
        (root / "templates" / "gh-release" / "library_scripts.sh").write_bytes(canonical)
        (root / "templates" / "gh-release" / "install.sh").write_text(
            '#!/bin/sh\necho "{{.Repository}}"\n', encoding="utf-8"
        )
        (root / "templates" / "test").mkdir(parents=True, exist_ok=True)
        (root / "templates" / "test" / "test.sh").write_text(
            '#!/usr/bin/env bash\ncheck "{{.BinaryNames}}"\n', encoding="utf-8"
        )

        _write_feature(root / "src", "act", "1.0.0", install_sh="#!/bin/sh\n. ./library_scripts.sh\n")
        (root / "src" / "act" / "library_scripts.sh").write_bytes(canonical)
        (root / "test" / "act").mkdir(parents=True, exist_ok=True)
        (root / "test" / "act" / "test.sh").write_text(
            "#!/usr/bin/env bash\nsource dev-container-features-test-lib\n", encoding="utf-8"
        )
        return canonical

    def test_collect_targets_skips_templates_and_dedupes_synced_library(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self._setup_shell_repo(root)
            targets, deduped = lint_shell.collect_shell_targets(root)
            rels = [t.rel_path for t in targets]
            self.assertEqual(deduped, 1)
            self.assertIn("scripts/library_scripts.sh", rels)
            self.assertIn("templates/gh-release/library_scripts.sh", rels)
            self.assertIn("src/act/install.sh", rels)
            self.assertIn("test/act/test.sh", rels)
            self.assertNotIn("src/act/library_scripts.sh", rels)
            self.assertNotIn("templates/gh-release/install.sh", rels)
            self.assertNotIn("templates/test/test.sh", rels)

    def test_missing_shellcheck_and_mocked_json1_findings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self._setup_shell_repo(root)

            with (
                mock.patch.object(lint_shell, "find_shellcheck", return_value=None),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(lint_shell.main(["--root", str(root)]), 0)
                self.assertEqual(lint_shell.main(["--root", str(root), "--require-shellcheck"]), 2)

            fake_json = json.dumps(
                {
                    "comments": [
                        {
                            "file": "src/act/install.sh",
                            "line": 2,
                            "column": 3,
                            "level": "error",
                            "code": 2068,
                            "message": "Double quote array expansions to avoid re-splitting elements.",
                        }
                    ]
                }
            )

            def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
                if "src/act/install.sh" in cmd:
                    return subprocess.CompletedProcess(args=cmd, returncode=1, stdout=fake_json, stderr="")
                return subprocess.CompletedProcess(args=cmd, returncode=0, stdout='{"comments": []}', stderr="")

            out_json = io.StringIO()
            out_md = io.StringIO()
            with (
                mock.patch.object(lint_shell, "find_shellcheck", return_value="/usr/bin/shellcheck"),
                mock.patch.object(lint_shell.subprocess, "run", side_effect=fake_run),
            ):
                with contextlib.redirect_stdout(out_json):
                    rc_fail = lint_shell.main(["--root", str(root), "--json"])
                with contextlib.redirect_stdout(out_md):
                    rc_nofail = lint_shell.main(["--root", str(root), "--markdown", "--no-fail"])
                reports = audit_conventions.audit_features(
                    root, features=["act"], check_shellcheck=True, shellcheck_bin="/usr/bin/shellcheck"
                )

            self.assertEqual(rc_fail, 1)
            self.assertEqual(rc_nofail, 0)
            payload = json.loads(out_json.getvalue())
            self.assertEqual(payload["finding_count"], 1)
            self.assertEqual(payload["affected_features"], ["act"])
            self.assertIn("`SC2068`", out_md.getvalue())
            self.assertTrue(any("ShellCheck error(s): 1 finding(s) (SC2068)" in i for i in reports[0].issues))


if __name__ == "__main__":
    unittest.main()
