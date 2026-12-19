import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from baseline import SOURCE
from test_decisions import Repo, decisions

sys.path.insert(0, str(SOURCE / ".repo"))
import evidence


class Evidence(unittest.TestCase):
    def test_summary(self):
        self.assertEqual(
            evidence.metrics([(n, 21 - n) for n in range(1, 21)]), [10.5, 19, 20]
        )

    def test_pairing(self):
        calls = []

        class Scenario:
            WORKLOAD = "sample"
            SCENE = None

            @staticmethod
            def prepare(root):
                return [root.name]

        def timed(root, cmd):
            self.assertEqual(cmd, [root.name])
            calls.append(root.name)
            return len(calls), 1

        with (
            tempfile.TemporaryDirectory() as temp,
            patch.object(evidence, "snapshot"),
            patch.object(evidence, "measure", timed),
        ):
            report = evidence.compare(Scenario, "a", "b", Path(temp))
        self.assertEqual(calls, ["base", "head", "head", "base"] * 6)
        self.assertEqual(report["metrics"], [[13, 24, 1], [14, 23, 1]])
        self.assertNotIn("images", report)

    def test_deleted_files(self):
        with patch.object(
            evidence.subprocess, "check_output", return_value=b"src/a\x00doc b\x00"
        ) as command:
            self.assertEqual(evidence.changes("base", "head"), ["src/a", "doc b"])
            self.assertEqual(command.call_args.args[0][-3:], ["base", "head", "--"])


class Comparison(Repo):
    def setUp(self):
        super().setUp()
        Path(".repo").mkdir()
        Path(".repo/scenario.py").touch()
        self.scenario = SimpleNamespace(
            NODE=True, PATHS=("app.py",), WORKLOAD="sample", SCENE=None, prepare=lambda root: [root.name]
        )
        self.enterContext(patch.dict(sys.modules, scenario=self.scenario))
        self.enterContext(patch.dict(os.environ, GITHUB_ACTIONS="false", GITHUB_STEP_SUMMARY="summary"))
        self.commit("harness")
        self.base = decisions.git("rev-parse", "HEAD").strip()
        Path("app.py").write_text("feature")
        self.commit("feature")
        self.head = decisions.git("rev-parse", "HEAD").strip()
        os.environ.update(BASE=self.base, HEAD=self.head)

    def invoke(self, action):
        with patch.object(sys, "argv", ["evidence.py", action]), contextlib.redirect_stdout(io.StringIO()) as out:
            evidence.main()
        return out.getvalue()

    def test_divergence_preserves_artifact_identity_and_compares_only_pr_changes(self):
        decisions.git("checkout", "-qb", "target", self.base)
        Path("unrelated").touch()
        self.commit("base only")
        tip = decisions.git("rev-parse", "HEAD").strip()
        decisions.git("checkout", "-q", "--detach", self.head)
        os.environ["BASE"] = tip
        snapshots = []

        def prepare(root):
            snapshots.append(((root / "app.py").read_text(), (root / "unrelated").exists()))
            return ["sample"]

        self.scenario.prepare = prepare
        self.scenario.PATHS = ("unrelated",)
        self.assertNotIn("run=yes", self.invoke("scope"))
        self.scenario.PATHS = ("app.py",)
        self.assertIn("run=yes", self.invoke("scope"))
        with patch.object(evidence, "measure", return_value=(1, 2)):
            self.invoke("compare")
        report = json.loads(Path("comparison.json").read_text())
        self.assertEqual(snapshots, [("MAX_AGE = 60", False), ("feature", False)])
        self.assertEqual((report["base"], report["head"]), (tip, self.head))
        self.assertEqual(report["measured_base"], self.base)
        self.assertIn(self.base[:12], report["workload"])
        self.assertIn(self.base[:12], Path("summary").read_text())

    def test_node_pin_and_fallback(self):
        self.assertIn("node_version=22\n", self.invoke("scope"))
        for pin in ('"24.22.2"', '{version = "24.22.2"}'):
            Path(".mise.toml").write_text("[tools]\nnode = " + pin)
            self.assertIn("node_version=24.22.2\n", self.invoke("scope"))
        Path(".mise.toml").write_text('[tools]\nnode = "22\\nrun=yes"')
        with self.assertRaises(ValueError):
            self.invoke("scope")
        self.scenario.NODE = False
        self.assertNotIn("node_version=", self.invoke("scope"))
        workflow = (SOURCE / ".github/workflows/evidence.yml").read_text()
        self.assertIn("node-version: ${{ steps.scope.outputs.node_version }}", workflow)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux measurements")
    def test_sample_timeout_stops_the_process_group(self):
        wrapper = Path("timer").absolute()
        wrapper.write_text('#!/bin/sh\nshift 4\n"$@" &\necho $! > child\nwait\n')
        wrapper.chmod(0o755)
        with (
            patch.object(evidence, "TIMER", str(wrapper)),
            patch.object(evidence, "SAMPLE_TIMEOUT", 0.5),
            self.assertRaises(subprocess.TimeoutExpired),
        ):
            evidence.measure(Path.cwd(), ["sleep", "3"])
        child = Path("/proc", Path("child").read_text().strip(), "stat")
        for _ in range(50):
            try:
                if child.read_text().split()[2] == "Z":
                    return
            except FileNotFoundError:
                return
            time.sleep(0.01)
        self.fail("sample child survived the timeout")
