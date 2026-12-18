import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import baseline
import fleet

sys.path.insert(0, str(baseline.SOURCE / ".repo"))
import decisions
import stack


def record(number="0101", kind="Rule", status="active"):
    return f"""# DEC-{number} Sample cutoff

**Kind** {kind}
**Status** {status}
**Who** Maintainer requested expiry. Agent picked the cutoff.
**When** 2026-12-18
**What** Set MAX_AGE to 60
**Why** Avoid stale results after a refresh
**Where** `app.py` MAX_AGE
**Tests** `test.py`
**Evidence** Local fixture
**Revisit** When cache persistence changes
"""


class DecisionTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(contextlib.chdir(directory))
        self.enterContext(
            patch.dict(
                os.environ,
                GIT_AUTHOR_NAME="Test",
                GIT_COMMITTER_NAME="Test",
                GIT_AUTHOR_EMAIL="test@example.invalid",
                GIT_COMMITTER_EMAIL="test@example.invalid",
            )
        )
        decisions.git("init", "-q")
        decisions.ROOT.mkdir(parents=True)
        self.doc = decisions.ROOT / "DEC-0101-sample.md"
        self.doc.write_text(record())
        Path("app.py").write_text("MAX_AGE = 60")
        Path("test.py").touch()
        self.commit("base")

    def commit(self, title, body=""):
        decisions.git("add", ".")
        decisions.git("commit", "-qm", title, "-m", body)

    def test_required_facts(self):
        for field in decisions.FIELDS:
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.doc.write_text(record().replace(f"**{field}**", "removed"))
                decisions.registry()
        for bad in ("gone.py", "../app.py"):
            self.doc.write_text(record().replace("app.py", bad))
            with self.assertRaises(ValueError):
                decisions.registry()

    def test_history(self):
        self.doc.write_text(record(status="superseded"))
        successor = decisions.ROOT / "DEC-0102-next.md"
        successor.write_text(record("0102", "ADR") + "**Supersedes** DEC-0101\n")
        with self.assertRaisesRegex(ValueError, "Alternatives"):
            decisions.registry()
        successor.write_text(
            successor.read_text()
            + "**Alternatives** Push invalidation\n**Consequences** More reads\n"
        )
        self.assertIn("DEC-0102", decisions.render(decisions.registry()))
        self.doc.unlink()
        with self.assertRaisesRegex(ValueError, "predecessor"):
            decisions.registry()

    def test_index_and_why(self):
        with patch("sys.argv", ["decisions.py", "index"]):
            decisions.main()
        with patch("sys.argv", ["decisions.py", "check"]):
            decisions.main()
            decisions.INDEX.write_text("stale")
            with self.assertRaisesRegex(ValueError, "index"):
                decisions.main()
        for query in ("app.py", "MAX_AGE", "DEC-0101", "cutoff"):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                decisions.explain(decisions.registry(), query)
                self.assertIn("Avoid stale", out.getvalue())

    def test_range_requires_current_evidence_for_each_file(self):
        base = decisions.git("rev-parse", "HEAD").strip()
        Path("app.py").write_text("MAX_AGE = 30")
        Path("other").touch()
        self.commit("change", "Decision: DEC-0101")
        with self.assertRaisesRegex(ValueError, "other"):
            decisions.check_range(decisions.registry(), base)
        Path("other").write_text("renamed variable")
        self.commit("rename", "Decision-unchanged: other | Rename only")
        decisions.check_range(decisions.registry(), base)
        Path("app.py").write_text("MAX_AGE = 20")
        self.commit("change again")
        with self.assertRaisesRegex(ValueError, "app.py"):
            decisions.check_range(decisions.registry(), base)
        self.doc.write_text(record().replace("60", "20"))
        self.commit("document")
        decisions.check_range(decisions.registry(), base)

    def test_lock_and_independent_comparison(self):
        root = Path.cwd()
        with contextlib.redirect_stdout(io.StringIO()):
            baseline.sync(root, apply=True)
        stack.check(root)
        Path(".mise.toml").write_text('[tools]\nnode="22"')
        expected = fleet.snapshot(root)
        path = Path("mise-tasks/why")
        path.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "why"):
            stack.check(root)
        path.chmod(0o755)
        path.write_text("different")
        with self.assertRaisesRegex(ValueError, "why"):
            stack.check(root)
        manifest = Path(baseline.MANIFEST)
        lock = json.loads(manifest.read_text())
        lock["files"][str(path)] = baseline.digest(path)
        manifest.write_text(json.dumps(lock))
        stack.check(root)
        actual, pins = fleet.local(root, expected)
        self.assertEqual(pins, {"node": "22"})
        self.assertEqual(fleet.compare(expected, actual), [baseline.MANIFEST, str(path)])

    def test_remote_comparison_uses_one_tree_and_never_executes_project_code(self):
        import base64

        tree = {
            "tree": [
                {"path": ".mise.toml", "mode": "100644", "sha": "aaa"},
                {"path": "mise-tasks/gate", "mode": "100755", "sha": "bbb"},
                {"path": ".repo/scan", "mode": "120000", "sha": "ccc"},
            ]
        }
        payload = {"content": base64.b64encode(b'[tools]\nnode = "22"').decode()}
        responses = [io.BytesIO(json.dumps(data).encode()) for data in (tree, payload)]
        with patch.object(fleet, "urlopen", side_effect=responses):
            files, pins = fleet.remote("owner/project")
        self.assertEqual(pins, {"node": "22"})
        self.assertEqual(files["mise-tasks/gate"], ("bbb", True))
        self.assertNotIn(".repo/scan", files)

    def test_missing_legacy_and_deleted_records_fail(self):
        decisions.LEGACY.write_text("Old design")
        self.commit("archive")
        self.doc.unlink()
        (decisions.ROOT / "DEC-0102-next.md").write_text(record("0102"))
        self.commit("discard")
        with self.assertRaisesRegex(ValueError, "Keep historical"):
            decisions.check_range(decisions.registry(), "HEAD^")
        decisions.LEGACY.unlink()
        self.commit("discard history")
        with self.assertRaisesRegex(ValueError, "Keep historical"):
            decisions.check_range(decisions.registry(), "HEAD^")

    def test_missing_tool_config_preserves_the_file_comparison(self):
        actual, pins = fleet.local(Path.cwd(), {"missing-script": ("abc", False)})
        self.assertEqual(pins, {".mise.toml": "missing"})
        self.assertEqual(actual, {})
