import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "assets/baseline/.repo/reviewers.py"


class ReviewerLimits(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        (self.bin / "git").symlink_to(shutil.which("git"))
        self.repo = self.root / "repo"
        (self.repo / ".repo").mkdir(parents=True)
        self.git("init", "-q")
        self.commit("base")
        self.base = self.git("rev-parse", "HEAD")

    def git(self, *args):
        command = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args]
        return subprocess.check_output(command, cwd=self.repo, text=True).strip()

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-qm", message, "--allow-empty")

    def change(self, count):
        for i in range(count):
            (self.repo / f"file {i}.py").write_text(f"value = {i}\n")
        self.commit("change")

    def ocr(self, output):
        tool = self.bin / "ocr"
        log = "open(sys.argv[0] + '.log', 'a').write(' '.join(sys.argv[1:]))"
        tool.write_text(f"#!{sys.executable}\nimport sys\n{log}\nprint({output!r})\n")
        tool.chmod(0o755)

    def run_check(self, config, base=True):
        if config is not None:
            text = config if isinstance(config, str) else json.dumps(config)
            (self.repo / ".repo/reviewers.json").write_text(text)
        command = [sys.executable, str(SCRIPT)] + (["--base", self.base] if base else [])
        env = dict(os.environ, PATH=str(self.bin))
        return subprocess.run(
            command, cwd=self.repo, env=env, capture_output=True, text=True, check=False
        )

    def test_every_project_declares_valid_reviewers(self):
        self.assertIn("Add .repo/reviewers.json", self.run_check(None, base=False).stderr)
        for config in ("{", [], {}, {"other": 3}, {"ocr": 0}, {"ocr": True}, {"ocr": "30"}):
            with self.subTest(config=config):
                self.assertEqual(self.run_check(config, base=False).returncode, 1)
        self.assertEqual(self.run_check({"ocr": 30, "coderabbit": 149}, base=False).returncode, 0)

    def test_coderabbit_counts_every_changed_file(self):
        self.change(3)
        self.assertEqual(self.run_check({"coderabbit": 3}).returncode, 0)
        result = self.run_check({"coderabbit": 2})
        self.assertEqual(result.returncode, 1)
        self.assertIn("at most 2 changed files. This branch has 3.", result.stderr)

    def test_a_rename_counts_once(self):
        self.change(1)
        self.base = self.git("rev-parse", "HEAD")
        self.git("mv", "file 0.py", "moved.py")
        self.commit("move")
        self.assertEqual(self.run_check({"coderabbit": 1}).returncode, 0)

    def test_ocr_counts_only_reviewable_files(self):
        self.change(3)
        self.ocr(json.dumps({"reviewable_count": 2}))
        self.assertEqual(self.run_check({"ocr": 2}).returncode, 0)
        self.assertIn("--preview", (self.bin / "ocr.log").read_text())
        result = self.run_check({"ocr": 1})
        self.assertEqual(result.returncode, 1)
        self.assertIn("at most 1 reviewable files. This branch has 2.", result.stderr)

    def test_small_branches_never_need_ocr(self):
        self.change(2)
        self.ocr("broken")
        self.assertEqual(self.run_check({"ocr": 2}).returncode, 0)
        self.assertFalse((self.bin / "ocr.log").exists())
        self.assertEqual(self.run_check({"ocr": 1}).returncode, 1)

    def test_missing_ocr_is_reported(self):
        self.change(2)
        result = self.run_check({"ocr": 1})
        self.assertEqual(result.returncode, 0)
        self.assertIn("Install ocr", result.stdout)


if __name__ == "__main__":
    unittest.main()
