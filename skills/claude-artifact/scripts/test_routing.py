import json
from pathlib import Path
import subprocess
import tempfile
import unittest


COMMAND = Path(__file__).resolve().with_name("claude-artifact")


class Routing(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        home = Path(directory.name)
        self.environment = {"HOME": str(home), "PATH": f"{home}:/usr/bin:/bin"}
        remuda = home / "remuda"
        remuda.write_text("#!/usr/bin/env python3\nimport sys, json\nprint(json.dumps(sys.argv[1:]))\n")
        remuda.chmod(0o700)

    def test_passes_arguments_without_interpreting_them(self):
        url = "https://claude.ai/artifact/P"
        for args in [
            ["check"], ["list", "--scope", "all"], ["read", url, "--out", "my copy.html"],
            ["--account", "home", "update", url, "page.html", "--base", "a b.html"],
            ["create", "page.html", "--account", "work", "--title", "A 'quoted' $title"],
            ["delete", url, "--interactive"],
        ]:
            with self.subTest(args=args):
                out = subprocess.check_output([COMMAND, *args], env=self.environment)
                self.assertEqual(json.loads(out), ["artifact", *args])

    def test_skill_is_local(self):
        result = subprocess.check_output([COMMAND, "skill"], env=self.environment)
        self.assertEqual(result, (COMMAND.parents[1] / "SKILL.md").read_bytes())

    def test_missing_remuda_does_not_fall_back_to_claude(self):
        self.environment["PATH"] = "/usr/bin:/bin"
        result = subprocess.run([COMMAND, "check"], env=self.environment, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"requires Remuda", result.stderr)


if __name__ == "__main__":
    unittest.main()
