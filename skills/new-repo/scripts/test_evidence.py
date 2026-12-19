import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from baseline import SOURCE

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
