#!/usr/bin/env python3
"""Unit tests for scripts/dag.py and scripts/audit_upstreams.py (stdlib only)."""

from __future__ import annotations

import json
import pathlib
import tempfile
import unittest
from unittest import mock

import audit_upstreams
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


if __name__ == "__main__":
    unittest.main()
