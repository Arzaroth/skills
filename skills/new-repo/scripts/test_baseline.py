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

    def test_bad_mapping_and_destinations(self):
        for value in (None, [], [None], [1], [""]):
            with self.subTest(value=value):
                errors = brain.validate({"page.md"}, {"page.md": value})
                self.assertTrue(any("page.md" in error for error in errors))
        links = list(brain.links("brain/doc.md", r"[a](v(2).md) [b](a\(b\).md) [c](https://[bad)"))
        self.assertEqual(links[:2], [(1, "brain/v(2).md"), (1, "brain/a(b).md")])
        self.assertIn("invalid URL", links[2][1])

    def test_audit_includes_deletions(self):
        from unittest.mock import patch
        output = io.StringIO()
        with patch.object(brain, "git", side_effect=["12345678", "\0/commit/abc123\0\nsrc/deleted.rs\0"]), contextlib.redirect_stdout(output):
            brain.audit({"brain/doc.md": ["src/*.rs"]})
        self.assertIn("abc123", output.getvalue())

    def test_security_diff_counts_duplicates(self):
        from unittest.mock import patch
        import security
        item = ("Cargo.lock", "CVE-test", "example")
        with patch.object(security, "snapshot") as snapshot, patch.object(
            security, "findings", side_effect=[[item], [item], [item], [item, item], [item]]
        ):
            self.assertEqual(security.compare("base"), ({}, 1))
            self.assertEqual(security.compare("base"), ({item: 1}, 1))
            self.assertEqual(security.compare(None), ({item: 1}, 0))
            self.assertEqual([call.args[0] for call in snapshot.call_args_list],
                             ["base", "HEAD", "base", "HEAD", "HEAD"])

    def test_leak_scanner_failures_do_not_print_secrets(self):
        import security
        for code, report in [(0, b"bad"), (1, b""), (1, b"[]"), (2, b"[]")]:
            failed = subprocess.CompletedProcess([], code, report, b"private")
            with self.assertRaisesRegex(SystemExit, "Betterleaks failed") as caught:
                security.leak_report(failed)
            self.assertNotIn("private", str(caught.exception))
        self.assertFalse(security.leak_report(subprocess.CompletedProcess([], 0, b"[]")))

    def test_retired_paths_are_reported_without_deleting_local_work(self):
        import json
        manifest = Path(baseline.MANIFEST)
        old = json.loads(manifest.read_text())
        old["files"]["retired"] = "old"
        Path("retired").write_text("keep")
        manifest.write_text(json.dumps(old))
        with self.assertRaisesRegex(SystemExit, "retired"):
            baseline.sync(self.root, apply=True, adopt=True)
        self.assertEqual(Path("retired").read_text(), "keep")

    def test_failed_replace_preserves_original(self):
        from unittest.mock import patch
        original = Path("CLAUDE.md").read_bytes()
        with patch.object(Path, "replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
            baseline.replace(Path("CLAUDE.md"), b"new", 0o644)
        self.assertEqual(Path("CLAUDE.md").read_bytes(), original)

    def git(self, *args):
        return subprocess.check_output(["git", "-c", "user.name=Tests", "-c", "user.email=tests@example.org",
                                        *args], text=True, stderr=subprocess.PIPE).strip()

    def test_snapshot_uses_original_regular_blobs(self):
        import security
        self.git("init", "-q")
        Path(".gitattributes").write_text("*.lock export-ignore\n*.yml export-subst\n")
        Path("app.lock").write_bytes(b"lock\0")
        Path("job.yml").write_text("$Format:%H$")
        Path("outside").symlink_to("/etc")
        self.git("add", ".")
        self.git("commit", "-m", "snapshot")
        root = Path("tree")
        security.snapshot("HEAD", root)
        self.assertEqual((root / "app.lock").read_bytes(), b"lock\0")
        self.assertEqual((root / "job.yml").read_text(), "$Format:%H$")
        self.assertFalse((root / "outside").is_symlink())

    def test_audit_includes_merge_resolution(self):
        self.git("init", "-q", "-b", "main")
        Path("doc.md").touch()
        Path("api.rs").touch()
        self.git("add", ".")
        self.git("commit", "-m", "base")
        self.git("switch", "-c", "side")
        self.git("commit", "--allow-empty", "-m", "side")
        self.git("switch", "main")
        self.git("merge", "--no-ff", "--no-commit", "side")
        Path("api.rs").write_text("merge only")
        self.git("commit", "-am", "merge")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            brain.audit({"doc.md": ["api.rs"]})
        self.assertIn(self.git("rev-parse", "--short", "HEAD"), output.getvalue())

    def test_link_whitespace_and_incomplete_links(self):
        text = '[a]( missing.md ) [b](<a b> "title") [c](api.md\n)\n[d](<bad>\n[e](bad "title"'
        self.assertEqual(list(brain.links("doc.md", text)), [(1, "missing.md"), (1, "a b"), (1, "api.md")])

    def test_audit_runs_both_checks(self):
        Path(".repo/scan").write_text('#!/bin/sh\necho scan\nexit "$SCAN"\n')
        for brain_code in (0, 1):
            Path(".repo/brain.py").write_text(f"print('brain')\nraise SystemExit({brain_code})")
            for scan_code in (0, 1):
                result = subprocess.run(["mise-tasks/audit"], env=dict(os.environ, SCAN=str(scan_code)),
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, brain_code or scan_code)
                self.assertEqual(result.stdout.splitlines(), ["brain", "scan"])

    def test_gate_requires_shared_history(self):
        self.git("init", "-q")
        self.git("commit", "--allow-empty", "-m", "base")
        base = self.git("rev-parse", "HEAD")
        unrelated = self.git("commit-tree", "HEAD^{tree}", "-m", "other")
        for stub in ("mise", ".repo/test", ".repo/scan"):
            Path(stub).write_text('#!/bin/sh\necho "$@"\n')
            Path(stub).chmod(0o755)
        Path(".repo/brain.py").write_text("import sys\nprint(*sys.argv[1:])")
        for ref in ("", unrelated, base):
            env = dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}", BASE_REF=ref)
            result = subprocess.run(["mise-tasks/gate"], capture_output=True, text=True, env=env)
            if ref == base:
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.count(f"--base {ref}"), 2)
            else:
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(result.stdout)
