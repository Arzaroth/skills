import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import baseline

sys.path.insert(0, str(baseline.SOURCE / ".repo"))
import brain


class BaselineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        cwd = Path.cwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(self.root)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(baseline.sync(self.root))
            self.assertFalse(Path(".repo").exists())
            self.assertTrue(baseline.sync(self.root, apply=True))
            self.assertFalse(baseline.sync(self.root))

    def test_conflicts_abort_before_writing(self):
        Path("CLAUDE.md").write_text("mine")
        Path(".repo/scan").unlink()
        with self.assertRaises(SystemExit):
            baseline.sync(self.root, apply=True)
        self.assertFalse(Path(".repo/scan").exists())
        self.assertEqual(Path("CLAUDE.md").read_text(), "mine")

    def test_preserve_project_files(self):
        Path("AGENTS.md").write_text("contracts")
        with contextlib.redirect_stdout(io.StringIO()):
            baseline.sync(self.root, apply=True)
        self.assertEqual(Path("AGENTS.md").read_text(), "contracts")
        self.assertTrue(os.access("mise-tasks/gate", os.X_OK))
        self.assertTrue(Path(".claude/skills/brain/SKILL.md").is_file())

    def test_symlink_parent_is_rejected(self):
        target = Path("redirect")
        Path(".repo").rename(target)
        Path(".repo").symlink_to(target)
        with self.assertRaises(ValueError):
            baseline.sync(self.root, apply=True, adopt=True)

    def test_no_downgrade(self):
        Path(baseline.MANIFEST).write_text('{"version":9999}')
        with self.assertRaises(SystemExit):
            baseline.sync(self.root, apply=True, adopt=True)

    def test_links_skip_examples(self):
        text = "[`lib`](../src/lib.rs#test)\n```md\n[x](gone)\n```\n`[y](gone)`"
        self.assertEqual(list(brain.links("brain/doc.md", text)), [(1, "src/lib.rs")])

    def test_missing_and_orphaned_sources(self):
        Path("brain/features").mkdir(parents=True)
        Path("AGENTS.md").touch()
        Path("brain/BRAIN.md").touch()
        doc = Path("brain/features/example.md")
        doc.write_text("# Feature\n\n## Sources\n\n[Lost](../../missing.rs)")
        errors = brain.validate({str(f) for f in Path(".").rglob("*.md")}, {str(doc): ["src/*.rs"]})
        for expected in ("needs a source link", "Unreachable", "missing missing.rs", "no files match"):
            self.assertTrue(any(expected in error for error in errors), errors)

    def test_contract_impact_is_scoped(self):
        docs = {"brain/a.md": ["src/*"], "brain/b.md": ["src/lib.rs"]}
        changed = {"src/lib.rs"}
        self.assertEqual(len(list(brain.impacted(docs, changed, ""))), 2)
        changed.add("brain/a.md")
        self.assertEqual(len(list(brain.impacted(docs, changed, "Brain-unchanged: brain/b.md | "))), 1)
        self.assertFalse(list(brain.impacted(docs, changed, "Brain-unchanged: brain/b.md | same format")))

    def test_cannot_remove_mapping_to_skip_review(self):
        def git(*args):
            subprocess.run(["git", *args], check=True, capture_output=True)
        git("init", "-q")
        Path("brain").mkdir()
        Path("AGENTS.md").touch()
        Path("brain/BRAIN.md").write_text("[a](a.md)")
        Path("brain/a.md").touch()
        Path("api.rs").touch()
        mapping = Path("brain/impact.json")
        mapping.write_text('{"brain/a.md":["api.rs"]}')
        git("add", ".")
        git("-c", "user.name=Tests", "-c", "user.email=tests@example.org", "commit", "-m", "base")
        mapping.write_text('{"brain/a.md":["AGENTS.md"]}')
        Path("api.rs").write_text("changed")
        result = subprocess.run([sys.executable, ".repo/brain.py", "--base", "HEAD"],
                                text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("api.rs affects brain/a.md", result.stderr)
