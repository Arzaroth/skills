import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import fleet


class FleetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.public = self.root / "fleet.json"
        self.public.write_text(json.dumps({"owner/library": {"node": "22"}}))
        self.private = self.root / "local.json"
        self.private.write_text(json.dumps({"private": {"owner/service": {"uv": "1"}}}))

    def run_fleet(self, *args):
        with patch.object(sys, "argv", ["fleet.py", *map(str, args)]), contextlib.redirect_stdout(io.StringIO()) as output:
            result = fleet.main()
        return result, output.getvalue()

    def test_grouped_layout_requires_the_complete_template_and_action(self):
        actual = fleet.expected_files(True)
        actual[fleet.baseline.TEST_ACTION] = ("local", False)
        with patch.object(fleet, "remote", return_value=(actual, {"node": "22"})):
            self.assertEqual(self.run_fleet(self.public, "--remote"), (0, "owner/library OK\n"))
            del actual[fleet.baseline.TEST_ACTION]
            actual[".github/workflows/evidence.yml"] = ("modified", False)
            result, output = self.run_fleet(self.public, "--remote")
            self.assertEqual(result, 1)
            self.assertIn(fleet.baseline.TEST_ACTION, output)
            self.assertIn(".github/workflows/evidence.yml", output)

    def test_remote_refuses_the_whole_batch_before_any_request(self):
        with patch.object(fleet, "remote") as remote:
            with self.assertRaisesRegex(SystemExit, "require --root"):
                self.run_fleet(self.public, self.private, "--remote")
            remote.assert_not_called()

    def test_public_remote_still_checks_the_configured_pins(self):
        with patch.object(fleet, "snapshot", return_value={}), patch.object(fleet, "remote", return_value=({}, {"node": "22"})) as remote:
            self.assertEqual(self.run_fleet(self.public, "--remote"), (0, "owner/library OK\n"))
            remote.assert_called_once_with("owner/library")

    def test_combined_local_check_runs_decision_audits_and_reports_private_drift(self):
        with (
            patch.object(fleet, "snapshot", return_value={}),
            patch.object(fleet, "local", side_effect=[({}, {"node": "22"}), ({}, {"uv": "2"})]),
            patch.object(fleet, "decisions", return_value=[]) as decisions,
        ):
            result, output = self.run_fleet(self.public, self.private, "--root", self.root)
            self.assertEqual(result, 1)
            self.assertIn("owner/library OK", output)
            self.assertIn("owner/service uv expected 1, found 2", output)
            self.assertEqual([c.args[0] for c in decisions.call_args_list], [self.root / "library", self.root / "service"])

    def test_private_worktree_can_be_checked_alone(self):
        with (
            patch.object(fleet, "snapshot", return_value={}),
            patch.object(fleet, "local", return_value=({}, {"uv": "1"})) as local,
            patch.object(fleet, "decisions", return_value=[]),
        ):
            self.assertEqual(self.run_fleet(self.private, "--root", self.root, "--worktree", "feat/task"), (0, "owner/service OK\n"))
            local.assert_called_once_with(self.root / "service.worktrees/feat/task", {})

    def test_invalid_inventories_cannot_hide_or_replace_a_checkout(self):
        for invalid in (
            {"private": {}},
            {"private": {"other/library": {}}},
            {"private": {"owner/library": {"node": "23"}}},
            {"private": {"owner/..": {}}},
            {"private": {"owner/service": []}},
            {"private": {"owner/service": {}}, "owner/project": {}},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(SystemExit):
                self.private.write_text(json.dumps(invalid))
                fleet.load_inventory([self.public, self.private], remote=False)
