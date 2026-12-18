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


class Repo(unittest.TestCase):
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


class DecisionTests(Repo):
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

    @patch("decisions.secrets.token_hex", side_effect=["a3f8c2", "b4a1f0"])
    def test_parallel_branches_can_create_the_same_slug(self, token):
        base = decisions.git("rev-parse", "HEAD").strip()
        names = set()
        for branch in ("left", "right"):
            decisions.git("checkout", "-qb", branch, base)
            path = decisions.create("same-slug")
            key = path.read_text().split()[1]
            self.assertRegex(key, r"^DEC-[0-9]{8}-[0-9a-f]{6}$")
            self.assertEqual(path.name, key + "-same-slug.md")
            names.add(key)
            path.write_text(record(key[4:]))
            self.commit(branch)
            decisions.check_range(decisions.registry(), base)
        decisions.git("merge", "-q", "--no-edit", "left")
        self.assertEqual(len(names), 2)
        self.assertEqual(set(decisions.registry()), names | {"DEC-0101"})
        decisions.check_range(decisions.registry(), base)
        self.assertEqual(len(decisions.paths("diff", "--name-only", "-z", base, "HEAD")), 2)

    def test_scaffold_retries_collisions_and_rejects_unfinished_fields(self):
        with patch("decisions.secrets.token_hex", side_effect=["abc123", "abc123", "012def"]):
            first = decisions.create("sample")
            second = decisions.create("other", adr=True)
        self.assertIn("-abc123-sample.md", first.name)
        self.assertIn("-012def-other.md", second.name)
        self.assertIn("**Kind** ADR", second.read_text())
        self.assertIn("**Alternatives** TODO", second.read_text())
        self.assertNotIn("**Consequences**", first.read_text())
        with self.assertRaisesRegex(ValueError, "missing Who"):
            decisions.registry()
        for slug in ("", "a/../b", "Upper", "a--b", "a-", None):
            with self.assertRaises(ValueError):
                decisions.create(slug)

    def test_new_records_require_valid_dated_unique_ids(self):
        for number in ("20260230-abc123", "20260101-z12345"):
            path = decisions.ROOT / f"DEC-{number}-bad.md"
            path.write_text(record(number))
            with self.assertRaises(ValueError):
                decisions.registry()
            path.unlink()
        (decisions.ROOT / "DEC-0102-another.md").write_text(record("0102"))
        self.commit("sequential")
        with self.assertRaisesRegex(ValueError, "decision new"):
            decisions.check_range(decisions.registry(), "HEAD^")
        for slug in ("one", "two"):
            (decisions.ROOT / f"DEC-20261218-a1b2c3-{slug}.md").write_text(record("20261218-a1b2c3"))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            decisions.registry()

    def test_target_advanced_with_same_id(self):
        base = decisions.git("rev-parse", "HEAD").strip()
        for branch in ("left", "right"):
            decisions.git("checkout", "-qb", branch, base)
            (decisions.ROOT / f"DEC-20261218-a1b2c3-{branch}.md").write_text(record("20261218-a1b2c3"))
            self.commit(branch)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            decisions.check_range(decisions.registry(), "left")

    def test_backfill_supersedes_legacy_and_supports_dated_trailer(self):
        self.doc.write_text(record(status="superseded"))
        path = decisions.ROOT / "DEC-20261218-123456-backfill.md"
        path.write_text(record("20261218-123456").replace("2026-12-18", "2025-01-01")
                        + "**Supersedes** DEC-0101\n")
        self.commit("backfill")
        results = decisions.render(decisions.registry())
        self.assertLess(results.index("2025-01-01"), results.index("2026-12-18"))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            decisions.explain(decisions.registry(), "DEC-0101")
            self.assertNotIn("backfill", out.getvalue())
            self.assertNotIn("Supersedes", out.getvalue())
        Path("app.py").write_text("MAX_AGE = 30")
        self.commit("implementation", "Decision: DEC-20261218-123456")
        decisions.check_range(decisions.registry(), "HEAD^")

    def test_index_and_why(self):
        decisions.GUIDE.write_text("Directory guide")
        with patch("sys.argv", ["decisions.py", "index"]), contextlib.redirect_stdout(io.StringIO()) as out:
            decisions.main()
            self.assertIn("DEC-0101", out.getvalue())
            self.assertEqual(decisions.GUIDE.read_text(), "Directory guide")
        with patch("sys.argv", ["decisions.py", "check"]):
            decisions.main()
            decisions.GUIDE.unlink()
            with self.assertRaisesRegex(ValueError, "README"):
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
        decisions.LEGACY.write_text("### 0007 Old design\n")
        self.commit("archive")
        self.doc.unlink()
        (decisions.ROOT / "DEC-0102-next.md").write_text(record("0102"))
        self.commit("discard")
        with self.assertRaisesRegex(ValueError, "Keep historical"):
            decisions.check_range(decisions.registry(), "HEAD^")
        decisions.LEGACY.unlink()
        self.commit("discard history")
        with self.assertRaisesRegex(ValueError, "Migrate"):
            decisions.check_range(decisions.registry(), "HEAD^")

    def test_missing_tool_config_preserves_the_file_comparison(self):
        actual, pins = fleet.local(Path.cwd(), {"missing-script": ("abc", False)})
        self.assertEqual(pins, {".mise.toml": "missing"})
        self.assertEqual(actual, {})


class CoverageTests(Repo):
    def run_main(self, action):
        decisions.GUIDE.write_text("Guide")
        with patch("sys.argv", ["decisions.py", action]), contextlib.redirect_stdout(io.StringIO()) as out:
            try:
                decisions.main()
            finally:
                self.output = out.getvalue()

    def test_patterns_cover_families_of_files(self):
        for name in ("tests/a.py", "tests/unit/b.py", ".agents/skills/brain"):
            Path(name).parent.mkdir(parents=True, exist_ok=True)
            Path(name).write_text("case")
        with self.assertRaisesRegex(ValueError, "not cited") as caught:
            self.run_main("check")
        self.assertIn("tests/a.py", str(caught.exception))
        self.assertNotIn("app.py", str(caught.exception))
        self.doc.write_text(record().replace("`test.py`", "`test.py` `tests/**` `.agents/skills/*`"))
        self.run_main("check")
        self.assertLessEqual({"tests/unit/b.py", ".agents/skills/brain"}, decisions.registry()["DEC-0101"]["covers"])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            decisions.explain(decisions.registry(), "tests/unit/b.py")
        self.assertIn("Avoid stale", out.getvalue())
        for bad, message in (
            ("`**/*.py`", "named file"),
            ("`*`", "named file"),
            ("`tests/**.py`", "whole path segment"),
            ("`docs/*.py`", "matches no"),
            ("`tests/*#run`", "single file"),
        ):
            with self.subTest(pattern=bad):
                self.doc.write_text(record().replace("`test.py`", bad))
                with self.assertRaisesRegex(ValueError, message):
                    decisions.registry()

    def test_symbols_fail_once_renamed(self):
        self.doc.write_text(record().replace("`app.py` MAX_AGE", "`app.py#MAX_AGE`"))
        decisions.registry()
        Path("app.py").write_text("MAX_AGE_SECONDS = 60")
        with self.assertRaisesRegex(ValueError, "no longer contains MAX_AGE"):
            decisions.registry()
        self.doc.write_text(record().replace("`app.py` MAX_AGE", "`app.py#Cache.MAX_AGE`"))
        Path("app.py").write_text("class Cache:\n    MAX_AGE = 60")
        decisions.registry()
        self.doc.write_text(record().replace("`app.py` MAX_AGE", "`app.py#bad name`"))
        with self.assertRaisesRegex(ValueError, "Invalid symbol"):
            decisions.registry()

    def test_audit_and_check_fail_on_uncited_files(self):
        Path("extra.py").touch()
        with self.assertRaisesRegex(ValueError, "Decision audit failed"):
            self.run_main("audit")
        self.assertIn("1 tracked files without a decision\nextra.py", self.output)
        with self.assertRaisesRegex(ValueError, "1 tracked files are not cited"):
            self.run_main("check")
        Path("extra.py").unlink()
        self.run_main("audit")
        self.assertIn("0 tracked files without a decision", self.output)

    def test_legacy_entries_move_under_their_numbers(self):
        decisions.LEGACY.write_text("# Decisions\n\n### 0003 Sync shape\n\n## 0004 - Packaging\n")
        self.commit("legacy")
        base = decisions.git("rev-parse", "HEAD").strip()
        (decisions.ROOT / "DEC-0003-sync-shape.md").write_text(record("0003"))
        self.commit("migrate one")
        decisions.check_range(decisions.registry(), base)
        decisions.LEGACY.unlink()
        self.commit("drop legacy")
        with self.assertRaisesRegex(ValueError, r"Migrate .*'0004'"):
            decisions.check_range(decisions.registry(), base)
        (decisions.ROOT / "DEC-0004-packaging.md").write_text(record("0004"))
        self.commit("migrate two")
        decisions.check_range(decisions.registry(), base)
        (decisions.ROOT / "DEC-0005-invented.md").write_text(record("0005"))
        self.commit("invented number")
        with self.assertRaisesRegex(ValueError, "DEC-0005-invented.md: use mise run decision new"):
            decisions.check_range(decisions.registry(), base)

    def test_guidance_must_not_point_at_retired_registers(self):
        Path("brain/architecture").mkdir(parents=True)
        decisions.LEGACY.write_text("### 0003 Sync shape\n")
        Path("CHANGELOG.md").write_text("Moved brain/decisions.md entries\n")
        Path("GUIDE.md").write_text("Decision 0003 in `brain/decisions.md` is the design.\n")
        self.assertEqual(decisions.stale_guidance(decisions.workspace()), [])
        Path("AGENTS.md").write_text("Capture the WHY in `brain/decisions.md`.\nName it DEC-NNNN.\n")
        Path("brain/BRAIN.md").write_text("[Decisions](decisions/INDEX.md)\n")
        Path("brain/architecture/sync.md").write_text("See [0003](../decisions.md#0003-sync-shape).\n")
        problems = decisions.stale_guidance(decisions.workspace())
        self.assertEqual(
            [p.split(" ", 1)[0] for p in problems],
            ["AGENTS.md:1", "AGENTS.md:2", "brain/BRAIN.md:1"],
        )
        decisions.LEGACY.unlink()
        problems = decisions.stale_guidance(decisions.workspace())
        self.assertIn("GUIDE.md:1 sends readers to brain/decisions.md", problems)
        self.assertIn("brain/architecture/sync.md:1 sends readers to brain/decisions.md", problems)
        self.assertFalse(any(p.startswith("CHANGELOG") for p in problems))
        with self.assertRaisesRegex(ValueError, "Update guidance"):
            self.run_main("check")

    def test_guidance_check_reads_source_but_not_managed_or_binary_files(self):
        Path("src").mkdir()
        Path("src/sync.rs").write_text("// The why is in brain/decisions.md.\n")
        Path("src/logo.png").write_bytes(b"\x89PNG\0brain/decisions.md")
        Path(".repo").mkdir(exist_ok=True)
        Path(".repo/tool.py").write_text('LEGACY = "brain/decisions.md"\n')
        Path(".repo/baseline.json").write_text('{"files": {".repo/tool.py": "x"}}')
        self.assertEqual(
            decisions.stale_guidance(decisions.workspace()),
            ["src/sync.rs:1 sends readers to brain/decisions.md"],
        )

    def test_retired_index_must_move(self):
        (decisions.ROOT / "INDEX.md").write_text("Old guide")
        with self.assertRaisesRegex(ValueError, "Move the guide"):
            decisions.registry()

    def test_fleet_runs_the_template_audit_in_each_checkout(self):
        decisions.GUIDE.write_text("Guide")
        self.assertEqual(fleet.decisions(Path.cwd()), [])
        Path("extra.py").touch()
        (failure,) = fleet.decisions(Path.cwd())
        self.assertIn("extra.py", failure)
        self.assertIn("Decision audit failed", failure)
