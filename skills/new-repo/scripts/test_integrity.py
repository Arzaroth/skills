import collections
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path, PureWindowsPath
from unittest.mock import patch

import baseline
from test_decisions import Repo, decisions, record, stack
import brain
import security


class DecisionIntegrity(Repo):
    def test_new_family_record_explains_retired_member(self):
        Path("src").mkdir()
        for name in ("live", "retired"):
            Path("src", name).touch()
        self.commit("family")
        Path("src/retired").unlink()
        (decisions.ROOT / "DEC-20261219-abcdef-family.md").write_text(record("20261219-abcdef").replace("app.py", "src/*"))
        self.commit("retire")
        decisions.check_range(decisions.registry(), "HEAD^")

    def test_rename_checks_both_ends_against_the_same_record(self):
        Path("app.py").rename("new.py")
        with self.assertRaisesRegex(ValueError, "missing or unsafe"):
            decisions.registry()
        self.doc.write_text(record().replace("app.py", "new.py"))
        self.commit("rename")
        decisions.check_range(decisions.registry(), "HEAD^")
        Path("new.py").write_text("new")
        self.commit("other change")
        with self.assertRaisesRegex(ValueError, "new.py"):
            decisions.check_range(decisions.registry(), "HEAD^")

    def test_cited_family_does_not_cover_unrelated_or_later_deletions(self):
        Path("src").mkdir()
        for name in ("live", "first", "second"):
            Path("src", name).touch()
        Path("other").touch()
        self.doc.write_text(record().replace("app.py", "src/*"))
        self.commit("family")
        Path("src/first").unlink()
        self.commit("retire", "Decision: DEC-0101")
        decisions.check_range(decisions.registry(), "HEAD^")
        Path("src/second").unlink()
        Path("other").unlink()
        self.commit("more")
        with self.assertRaises(ValueError) as error:
            decisions.check_range(decisions.registry(), "HEAD~2")
        self.assertEqual(str(error.exception).splitlines()[1:], ["other", "src/second"])

    def test_mode_change_is_not_an_explanation(self):
        self.doc.chmod(0o755)
        Path("app.py").write_text("MAX_AGE = 5")
        self.commit("mode")
        with self.assertRaisesRegex(ValueError, "app.py"):
            decisions.check_range(decisions.registry(), "HEAD^")

    def test_ignored_record_cannot_supply_coverage(self):
        extra = decisions.ROOT / "DEC-0102-local.md"
        Path(".git/info/exclude").write_text(extra.as_posix() + "\n")
        Path("other").touch()
        extra.write_text(record("0102").replace("app.py", "other"))
        self.assertEqual(decisions.uncovered(decisions.registry(), {"other"}), ["other"])

    def test_metadata_fields_are_reserved(self):
        for name in ("covers", "path", "text", "title"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "reserved"):
                self.doc.write_text(record() + f"**{name}** shadow\n")
                decisions.registry()


class ScannerIntegrity(Repo):
    def test_job_comments_preserve_diagnostics_but_job_and_command_changes_do_not(self):
        before, after = Path("before"), Path("after")
        original = "jobs:\n  build:\n    steps:\n      - run: bad\n"
        before.write_text(original)
        for text, expected in (
            (original.replace("build:", "build: # run on CI"), True),
            (original.replace("jobs:", "jobs: # group"), True),
            (original.replace("build:", "deploy: # run on CI"), False),
            (original.replace("bad", "different"), False),
        ):
            with self.subTest(text=text):
                after.write_text(text)
                self.assertEqual(security.matching_lines(before, after).get(4) == 4, expected)

    def test_untrusted_findings_produce_only_single_line_messages(self):
        data = "::warning::name\r\n::error::alert\n##[add-mask]x\x1b"
        leak = dict(File=data, StartLine=1, RuleID=data, Commit="abcdef", Secret="PRIVATE")
        finding = dict(path=data, start=dict(line=1, col=1), check_id=data)
        reports = [
            subprocess.CompletedProcess([], 1, json.dumps(obj))
            for obj in ([leak], {"results": [finding]})
        ]
        added = collections.Counter({(data, data, data): 1})
        with (
            patch.object(sys, "argv", ["security.py"]),
            patch.object(security, "git", side_effect=["", "false"]),
            patch.object(security, "compare", return_value=(added, 0)),
            patch.object(subprocess, "run", side_effect=reports),
            contextlib.redirect_stdout(io.StringIO()) as out,
            self.assertRaises(SystemExit) as result,
        ):
            security.main()
        self.assertEqual(result.exception.code, 1)
        self.assertEqual(len(out.getvalue().splitlines()), 4)
        self.assertNotRegex(out.getvalue(), r"(?m)^\s*::|##\[|\x1b|PRIVATE")
        self.assertIn("alert", out.getvalue())


class Runners(unittest.TestCase):
    def test_public_pull_requests_never_reach_a_private_runner(self):
        workflows = baseline.SOURCE / ".github/workflows"
        for file in workflows.glob("*.yml"):
            jobs = [line.strip() for line in file.read_text().splitlines() if "runs-on:" in line]
            self.assertTrue(jobs, file.name)
            for job in jobs:
                self.assertRegex(job, r"^runs-on: \$\{\{ \(github\.event_name == 'schedule' \|\| github\.event\.repository\.private\) && .* \|\| 'ubuntu-latest' \}\}$")


class Portability(Repo):
    def test_decision_keys_use_git_separators(self):
        Path("app.py").write_text("MAX_AGE = 20")
        self.doc.write_text(record().replace("60", "20"))
        self.commit("update")
        registry = decisions.registry()
        registry["DEC-0101"]["path"] = PureWindowsPath(self.doc)
        decisions.check_range(registry, "HEAD^")
        Path("README.md").write_text("See brain/decisions/INDEX.md")
        with patch.object(decisions, "RETIRED_INDEX", PureWindowsPath(decisions.RETIRED_INDEX)):
            self.assertTrue(decisions.stale_guidance({"README.md"}))

    def test_impact_validation_is_case_sensitive_even_on_case_folding_hosts(self):
        with patch.object(os.path, "normcase", side_effect=str.lower):
            errors = brain.validate({"README.md", "app.py"}, {"README.md": ["App.*"]})
        self.assertIn("README.md: no files match App.*", errors)

    def test_windows_uses_index_mode_and_checkout_eol_only(self):
        root = Path.cwd()
        with contextlib.redirect_stdout(io.StringIO()):
            baseline.sync(root, apply=True)
        self.commit("baseline")
        script = Path("mise-tasks/check")
        decisions.git("config", "core.autocrlf", "true")
        script.unlink()
        decisions.git("checkout-index", "-f", "--", script.as_posix())
        script.chmod(0o644)
        self.assertIn(b"\r\n", script.read_bytes())
        with self.assertRaisesRegex(ValueError, "mise-tasks/check"):
            stack.check(root)
        with patch.object(stack, "WINDOWS", True):
            stack.check(root)
            script.write_bytes(script.read_bytes() + b"echo changed\r\n")
            with self.assertRaisesRegex(ValueError, "mise-tasks/check"):
                stack.check(root)
            decisions.git("checkout-index", "-f", "--", script.as_posix())
            decisions.git("update-index", "--chmod=-x", script.as_posix())
            with self.assertRaisesRegex(ValueError, "mise-tasks/check"):
                stack.check(root)
