import collections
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

    def test_grouped_pr_checks_round_trip(self):
        checks = Path(".github/workflows/baseline.yml")
        evidence = Path(".github/workflows/evidence.yml")
        before = {p: p.read_bytes() for p in (checks, evidence, Path(baseline.MANIFEST))}
        action = Path(baseline.TEST_ACTION)
        action.parent.mkdir(parents=True)
        action.write_text("project owned")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(baseline.sync(self.root, group_pr_checks=True))
            self.assertEqual(evidence.read_bytes(), before[evidence])
            self.assertTrue(baseline.sync(self.root, apply=True, group_pr_checks=True))
            self.assertFalse(baseline.sync(self.root))
        audit = checks.read_text()
        pr = evidence.read_text()
        self.assertEqual(audit, before[checks].decode().replace("  pull_request:\n", ""))
        self.assertIn("  workflow_dispatch:", audit)
        self.assertIn("  schedule:", audit)
        self.assertIn("types: [opened, synchronize, reopened, ready_for_review]", pr)
        self.assertEqual(pr.count("  pull_request:\n"), 1)
        self.assertEqual(pr.count("  contents: read"), 1)
        self.assertIn(audit.split("\njobs:\n")[1], pr)
        self.assertIn(before[evidence].decode().split("\njobs:\n")[1], pr)
        for job in ("baseline", "compare", "test"):
            self.assertEqual(pr.count(f"\n  {job}:\n"), 1)
        self.assertNotIn("needs:", pr)
        self.assertIn("uses: ./.github/actions/pr-test", pr)
        self.assertEqual(pr.count("persist-credentials: false"), 3)
        self.assertEqual(pr.count("github.event.repository.private"), 3)
        subprocess.run([sys.executable, ".repo/stack.py"], check=True)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(baseline.sync(self.root, apply=True, group_pr_checks=False))
        self.assertEqual({p: p.read_bytes() for p in before}, before)
        self.assertEqual(action.read_text(), "project owned")

    def test_grouping_requires_project_action_and_respects_conflicts(self):
        with self.assertRaisesRegex(SystemExit, "project test action"):
            baseline.sync(self.root, apply=True, group_pr_checks=True)
        action = Path(baseline.TEST_ACTION)
        action.parent.mkdir(parents=True)
        action.touch()
        evidence = Path(".github/workflows/evidence.yml")
        evidence.write_text("local")
        with self.assertRaisesRegex(SystemExit, "Local edits"):
            baseline.sync(self.root, apply=True, group_pr_checks=True)
        self.assertEqual(evidence.read_text(), "local")
        self.assertIn("  pull_request:", Path(".github/workflows/baseline.yml").read_text())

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

    def brain_index(self, links=""):
        Path("brain/BRAIN.md").write_text("[Decisions](/brain/decisions/README.md)\n" + links)

    def test_decision_directory_only_reaches_record_files(self):
        self.brain_index()
        Path("AGENTS.md").touch()
        record = Path("brain/decisions/DEC-20261218-a3f8c2-sample.md")
        record.write_text("[bad](missing.md)")
        Path("brain/decisions/other.md").touch()
        files = {str(f) for f in Path(".").rglob("*.md")}
        errors = brain.validate(files, {"brain/BRAIN.md": ["AGENTS.md"]})
        self.assertCountEqual(errors, [
            f"{record}:1 missing brain/decisions/missing.md",
            "Unreachable from brain/BRAIN.md: brain/decisions/other.md",
        ])
        Path("brain/BRAIN.md").write_text("Index")
        errors = brain.validate(files, {"brain/BRAIN.md": ["AGENTS.md"]})
        self.assertIn(f"Unreachable from brain/BRAIN.md: {record}", errors)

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
        Path("AGENTS.md").touch()
        self.brain_index("[a](a.md)")
        Path("brain/a.md").touch()
        Path("api.rs").touch()
        mapping = Path("brain/impact.json")
        mapping.write_text('{"brain/a.md":["api.rs"]}')
        git("add", ".")
        git("-c", "user.name=Tests", "-c", "user.email=tests@example.org", "commit", "-m", "base")
        mapping.write_text('{"brain/a.md":["AGENTS.md"]}')
        Path("api.rs").write_text("changed")
        command = [sys.executable, ".repo/brain.py", "--base", "HEAD"]
        dirty = subprocess.run(command, text=True, capture_output=True)
        self.assertNotEqual(dirty.returncode, 0)
        self.assertIn("Commit changes", dirty.stderr)
        subprocess.run(command[:2], check=True)
        self.git("commit", "-am", "change mapping and implementation")
        result = subprocess.run([sys.executable, ".repo/brain.py", "--base", "HEAD^"],
                                text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("api.rs affects brain/a.md", result.stderr)

    def test_bad_mapping_and_destinations(self):
        for value in (None, [], [None], [1], [""]):
            with self.subTest(value=value):
                errors = brain.validate({"page.md"}, {"page.md": value})
                self.assertTrue(any("page.md" in error for error in errors))
        errors = []
        links = list(brain.links("brain/doc.md", r"[a](v(2).md) [b](a\(b\).md) [c](https://[bad)", errors=errors))
        self.assertEqual(links[:2], [(1, "brain/v(2).md"), (1, "brain/a(b).md")])
        self.assertEqual(errors, ["brain/doc.md:1 invalid URL https://[bad"])

    def test_audit_includes_deletions(self):
        from unittest.mock import patch
        output = io.StringIO()
        with patch.object(brain, "git", side_effect=["12345678", "src/deleted.rs\0", "\0/commit/abc123\0\nsrc/deleted.rs\0"]), contextlib.redirect_stdout(output):
            brain.audit({"brain/doc.md": ["src/*.rs"]})
        self.assertIn("abc123", output.getvalue())

    def test_security_diff_counts_duplicates(self):
        from unittest.mock import patch
        import security
        item = ("Cargo.lock", "CVE-test", "example")
        with patch.object(security, "snapshot") as snapshot, patch.object(security, "git_renames", return_value=[]), patch.object(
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

    def test_audit_sees_a_merge_restoring_the_second_parent_version(self):
        self.git("init", "-q", "-b", "main")
        Path("api.rs").write_text("old")
        self.git("add", "api.rs")
        self.git("commit", "-m", "original")
        self.git("switch", "-c", "side")
        self.git("commit", "--allow-empty", "-m", "side")
        self.git("switch", "main")
        Path("api.rs").write_text("new")
        Path("doc.md").write_text("new")
        self.git("add", "api.rs", "doc.md")
        self.git("commit", "-m", "document the new contract")
        self.git("merge", "--no-ff", "--no-commit", "side")
        self.git("restore", "--source=side", "--staged", "--worktree", "api.rs")
        self.git("commit", "-m", "use second parent contents")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            brain.audit({"doc.md": ["api.rs"]})
        self.assertIn(self.git("rev-parse", "--short", "HEAD"), output.getvalue())

    def test_clean_merge_of_documented_changes_needs_no_review(self):
        self.git("init", "-q", "-b", "main")
        Path("api.rs").write_text("old")
        self.git("add", "api.rs")
        self.git("commit", "-m", "original")
        self.git("switch", "-c", "side")
        Path("api.rs").write_text("new")
        Path("doc.md").write_text("new")
        self.git("add", "api.rs", "doc.md")
        self.git("commit", "-m", "document the new contract")
        self.git("switch", "main")
        self.git("merge", "--no-ff", "-m", "land feature", "side")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            brain.audit({"doc.md": ["api.rs"]})
        self.assertEqual(output.getvalue(), "")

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
        Path(".repo/stack.py").write_text("")
        Path(".repo/decisions.py").write_text("")
        Path(".repo/reviewers.py").write_text("")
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
        Path(".repo/decisions.py").write_text("")
        Path(".repo/reviewers.py").write_text("")
        Path(".repo/brain.py").write_text("import sys\nprint(*sys.argv[1:])")
        self.git("add", ".")
        self.git("commit", "-m", "stubs")
        for ref in ("", unrelated, base):
            env = dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}", BASE_REF=ref)
            result = subprocess.run(["mise-tasks/gate"], capture_output=True, text=True, env=env)
            if ref == base:
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.count(f"--base {ref}"), 2)
            else:
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(result.stdout)

    def test_wrapped_links_and_code_spans(self):
        text = "[found](\n../AGENTS.md)\n[missing](\ngone.md)\n`` ` [example](ignored.md) ` ``\n[real](last.md)"
        self.assertEqual(list(brain.links("brain/doc.md", text)), [
            (1, "AGENTS.md"), (3, "brain/gone.md"), (6, "brain/last.md"),
        ])

    def test_actionlint_tracks_unchanged_lines_not_identical_messages(self):
        import security
        current = Path("current")
        current.mkdir()
        Path("ci.yml").write_text("first:\n  bad\nsecond:\n  good\n")
        diagnostic = dict(filepath="ci.yml", line=2, column=3, kind="syntax", message="bad")
        (current / "ci.yml").write_text("\nfirst:\n  bad\nsecond:\n  good\n")
        shifted = list(security.lint_findings(self.root, [diagnostic], current))
        self.assertEqual(shifted, [("ci.yml:3:3", "actionlint/syntax", "bad")])
        (current / "ci.yml").write_text("first:\n  good\nsecond:\n  bad\n")
        self.assertFalse(list(security.lint_findings(self.root, [diagnostic], current)))

    def test_shallow_history_blocks_both_scan_modes(self):
        import security
        from unittest.mock import patch
        for args in ([], ["--base", "main"]):
            with patch.object(sys, "argv", ["security.py", *args]), patch.object(
                security, "git", side_effect=["", "true"]
            ), self.assertRaisesRegex(SystemExit, "git fetch --unshallow"):
                security.main()

    def test_next_heading_cannot_supply_a_missing_source(self):
        Path("brain/features").mkdir(parents=True)
        Path("AGENTS.md").touch()
        Path("brain/BRAIN.md").write_text("[Feature](features/example.md)")
        doc = Path("brain/features/example.md")
        files = {"AGENTS.md", "brain/BRAIN.md", str(doc)}
        for heading in ("## Notes", "  ## Notes", "# Appendix"):
            doc.write_text(f"# Feature\n\n## Sources\n{heading}\n[Guide](../../AGENTS.md)")
            self.assertEqual(brain.validate(files, {str(doc): ["AGENTS.md"]}),
                             [f"{doc} must end with Sources"])

    def test_links_stay_inside_markdown_blocks(self):
        text = "- literal `\n- [broken](missing.md)\n- literal `\n\n[x](\n\nno.md)\n[y](<foo\nbar>)"
        self.assertEqual(list(brain.links("doc.md", text)), [(2, "missing.md")])
        self.assertFalse(list(brain.links("doc.md", "prefix `wrapped\n[x](no.md)` suffix")))

    def test_step_ids_survive_job_reordering_and_display_name_edits(self):
        import security
        before, after = Path("before"), Path("after")
        first = "build:\n  steps:\n    - name: Old\n      id: test\n      run: bad\n"
        second = "lint:\n  steps:\n    - run: bad\n      id: one\n    - run: good\n      id: two\n"
        before.write_text(first + second)
        after.write_text(second + first.replace("Old", "New"))
        self.assertEqual(security.matching_lines(before, after)[5], 11)
        after.write_text(first + second.replace("bad", "good").replace("good\n      id: two", "bad\n      id: two"))
        self.assertNotIn(8, security.matching_lines(before, after))

    def test_merge_patches_in_both_security_modes(self):
        from unittest.mock import patch
        import security
        for args, revisions in (([], "--all"), (["--base", "main"], "base..HEAD")):
            with patch.object(sys, "argv", ["security.py", *args]), patch.object(
                security, "git", side_effect=["", "false", "base", ""]
            ), patch.object(security, "compare", return_value=(collections.Counter(), 0)), patch.object(
                subprocess, "run", side_effect=[subprocess.CompletedProcess([], 0, data) for data in (b"[]", b'{"results":[]}')]
            ) as run, contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as result:
                security.main()
            self.assertEqual(result.exception.code, 0)
            leaks, semgrep = (call.args[0] for call in run.call_args_list)
            self.assertEqual(leaks[leaks.index("--config") + 1], ".repo/betterleaks.toml")
            self.assertIn("--strict", semgrep)
            self.assertIn("--error", semgrep)
            self.assertEqual(semgrep[semgrep.index("--timeout") + 1], "10")
            self.assertEqual(semgrep[semgrep.index("--timeout-threshold") + 1], "0")
            mode = "remerge" if args else "first-parent"
            self.assertIn(f"--log-opts=--diff-merges={mode} {revisions}", run.call_args_list[0].args[0])

    def test_document_inputs_must_resolve_inside_the_checkout(self):
        self.git("init", "-q")
        Path("AGENTS.md").symlink_to("source.md")
        self.brain_index("[a](a.md)")
        Path("source.md").touch()
        page = Path("brain/a.md")
        mapping = Path("brain/impact.json")
        mapping.write_text('{"brain/a.md":["AGENTS.md"]}')
        page.touch()
        command = [sys.executable, ".repo/brain.py"]
        subprocess.run(command, check=True)
        with tempfile.TemporaryDirectory() as external:
            outside = Path(external) / "outside"
            Path("alias").symlink_to(external, target_is_directory=True)
            for path in (page, mapping):
                with self.subTest(path=path):
                    outside.write_text("[example](private-target)" if path == page else mapping.read_text())
                    path.unlink()
                    path.symlink_to("../alias/outside")
                    result = subprocess.run(command, text=True, capture_output=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(f"{path}: outside the checkout", result.stderr)
                    self.assertNotIn("private-target", result.stderr)
                    path.unlink()
                    path.touch()

    def test_ignored_symlink_cannot_supply_a_checkout_link(self):
        self.git("init", "-q")
        Path("AGENTS.md").touch()
        self.brain_index("[a](/build/guide.md)")
        Path("brain/impact.json").write_text('{"brain/BRAIN.md":["AGENTS.md"]}')
        Path(".gitignore").write_text("build/\n")
        Path("build").mkdir()
        Path("build/guide.md").symlink_to("../AGENTS.md")
        command = [sys.executable, ".repo/brain.py"]
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid local alias build/guide.md", result.stderr)
        self.git("add", "-f", "build/guide.md")
        subprocess.run(command, check=True)
        Path("alias").symlink_to("brain", target_is_directory=True)
        self.brain_index("[map](/alias/impact.json)")
        self.git("add", "alias")
        subprocess.run(command, check=True)
        Path("brain/local.md").symlink_to("../AGENTS.md")
        Path(".gitignore").write_text("build/\nbrain/local.md\n")
        self.brain_index("[ignored](/alias/local.md)")
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid local alias brain/local.md", result.stderr)

    def test_raw_block_examples_cannot_cite_sources(self):
        Path("AGENTS.md").touch()
        Path("brain/features").mkdir(parents=True)
        Path("brain/BRAIN.md").write_text("[Feature](features/example.md)")
        doc = Path("brain/features/example.md")
        files = {"AGENTS.md", "brain/BRAIN.md", str(doc)}
        for tag in ("pre", "SCRIPT", "style", "textarea"):
            text = f"<{tag} class='sample'>\n[example](missing.md)\n\n[src](../../AGENTS.md)\n</{tag}>"
            doc.write_text("# Example\n\n## Sources\n" + text)
            self.assertEqual(brain.validate(files, {str(doc): ["AGENTS.md"]}), [f"{doc} needs a source link"])
            self.assertEqual(list(brain.links("guide.md", text + "\n[real](file.md)")), [(6, "file.md")])

    def test_alias_read_errors_preserve_the_link_location(self):
        from unittest.mock import patch
        with patch.object(brain, "unchecked_alias", side_effect=OSError):
            errors = []
            links = brain.links("guide.md", "\n[x](f.md)\n[y](b.md)", checkout={"f.md"}, errors=errors)
            self.assertEqual(list(links), [(3, "b.md")])
            self.assertEqual(errors, ["guide.md:2 invalid local target f.md"])

    def test_html_blocks_end_at_closers_and_keep_literal_quotes(self):
        text = "> - <pre>\n>   [literal](example.md)\n>  [real](missing.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(3, "missing.md")])
        text = "- > <pre>\n  > [literal](example.md)\n  [real](missing.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(3, "missing.md")])
        for text in ("- <pre>\n  > [x](bad.md)\n  </pre>", "<pre>\n</style>", "<pre></TEXTAREA>"):
            self.assertEqual(list(brain.links("guide.md", text + "\n[x](ok.md)")),
                             [(len(text.splitlines()) + 1, "ok.md")])
        self.assertEqual(list(brain.links("guide.md", "[outer [inner][x]](missing.md)\n\n[x]: <>")), [])

    def test_reference_parentheses_and_escaped_angle_destinations(self):
        for target in ("bad)", "(bad", "bad)("):
            self.assertEqual(list(brain.links("a.md", f"[x]\n\n[x]: {target}")), [])
        for raw, expected in ((r"<a\>b.md>", "a>b.md"), (r"<a\<b.md>", "a<b.md"),
                              ("<a).md>", "a).md"), (r"a\).md", "a).md"), ("a(b).md", "a(b).md")):
            for text in (f"[x]({raw})", f"[x]\n\n[x]: {raw}"):
                self.assertEqual(list(brain.links("a.md", text)), [(1, expected)])

    def test_links_resolve_only_inside_the_repository(self):
        Path("skills").mkdir()
        Path("skills/guide.md").touch()
        Path("alias").symlink_to("skills")
        Path("outside").symlink_to("..")
        text = "[guide](alias/guide.md) [bad](outside/guide.md)"
        errors = []
        targets = list(brain.links("AGENTS.md", text, errors=errors))
        self.assertEqual(targets, [(1, "skills/guide.md")])
        self.assertEqual(errors, ["AGENTS.md:1 invalid local target outside/guide.md"])
        Path("AGENTS.md").write_text("[guide](alias/guide.md)")
        self.assertIn("AGENTS.md:1 missing skills/guide.md",
                      brain.validate({"AGENTS.md"}, {"AGENTS.md": ["AGENTS.md"]}))

    def test_identical_zizmor_findings_in_different_jobs(self):
        import json
        from unittest.mock import patch
        import security
        workflows = Path(".github/workflows")
        workflows.mkdir(parents=True, exist_ok=True)
        (workflows / "ci.yml").touch()
        def report(job):
            location = {
                "symbolic": {"kind": "Primary", "key": {"Local": {"verbatim_path": ".github/workflows/ci.yml"}},
                             "route": {"route": [{"Key": "jobs"}, {"Key": job}]}},
                "concrete": {"feature": "same text"},
            }
            return json.dumps([{"ident": "example", "locations": [location]}])
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"[]")), patch.object(
            subprocess, "check_output", side_effect=[report("test"), "{}", report("deploy"), "{}"]
        ):
            self.assertNotEqual(list(security.findings(self.root)), list(security.findings(self.root)))

    def test_heading_and_alias_boundaries(self):
        text = "# Literal `\n[broken](missing.md)\nend `"
        self.assertEqual(list(brain.links("doc.md", text)), [(2, "missing.md")])
        Path("skills/subdir").mkdir(parents=True)
        Path("skills/subdir/keep").touch()
        Path("alias").symlink_to("skills/subdir")
        Path("skills/guide.md").touch()
        Path("AGENTS.md").write_text("[guide](alias/../guide.md)")
        files = {"skills/guide.md", "skills/subdir/keep", "AGENTS.md"}
        self.assertEqual(brain.validate(files, {"AGENTS.md": ["AGENTS.md"]}, {"alias"}), ["Missing brain/BRAIN.md"])
        self.assertEqual(list(brain.links("doc.md", "[guide](alias/../guide.md)")),
                         [(1, "skills/guide.md")])

    def test_step_name_distinguishes_findings_without_ids(self):
        import security
        before, after = Path("before"), Path("after")
        text = "steps:\n  - name: Build\n    run: bad\n  - name: Deploy\n    run: good\n"
        before.write_text(text)
        after.write_text(text.replace("bad", "good").replace("Deploy\n    run: good", "Deploy\n    run: bad"))
        self.assertNotIn(3, security.matching_lines(before, after))
        def location(step, row):
            return {
                "symbolic": {"route": {"route": [{"Key": "steps"}, {"Index": step}]}},
                "concrete": {"location": {"start_point": {"row": row}}, "feature": "run: bad"},
            }
        key = security.zizmor_key(self.root, before, location(0, 2))
        self.assertNotEqual(key, security.zizmor_key(self.root, after, location(1, 4)))
        after.write_text(text.replace("steps:\n", "steps:\n  - run: clean\n"))
        self.assertEqual(key, security.zizmor_key(self.root, after, location(1, 3)))

    def test_repeated_step_names_and_comments_before_ids(self):
        import security
        before, after = Path("before"), Path("after")
        text = "steps:\n  - name: Run\n    if: a\n    run: bad\n  - name: Run\n    if: b\n    run: good\n"
        before.write_text(text)
        after.write_text(text.replace("bad", "good").replace("if: b\n    run: good", "if: b\n    run: bad"))
        self.assertNotIn(4, security.matching_lines(before, after))
        before.write_text("steps:\n  - name: Run\n    id: stable\n    run: bad\n")
        after.write_text("steps:\n  - name: Test\n  # comment\n    id: stable\n    run: bad\n")
        self.assertEqual(security.matching_lines(before, after)[4], 5)

    def test_escaped_backtick_is_not_a_code_span(self):
        text = "Literal \\`\n[broken](missing.md) then `code`"
        self.assertEqual(list(brain.links("doc.md", text)), [(2, "missing.md")])

    def test_octopus_merge_uses_first_parent_patches(self):
        import security
        from unittest.mock import patch
        with patch.object(security, "git", return_value="abc") as git:
            self.assertEqual(security.leak_history("base"), [
                "--diff-merges=remerge base..HEAD",
                "--diff-merges=first-parent --min-parents=3 base..HEAD",
            ])
            git.assert_called_once_with("rev-list", "--min-parents=3", "--max-count=1", "base..HEAD")

    def test_repeated_step_insertions_preserve_existing_diagnostics(self):
        import security
        before, after = Path("before"), Path("after")
        before.write_text("steps:\n  - name: Run\n    run: bad\n")
        after.write_text("steps:\n  - name: Run\n    run: clean\n  - name: Run\n    run: bad\n")
        self.assertEqual(security.matching_lines(before, after)[3], 5)

    def test_fenced_code_cannot_join_a_split_source_link(self):
        Path("brain/features").mkdir(parents=True)
        Path("AGENTS.md").touch()
        Path("brain/BRAIN.md").write_text("[Feature](features/example.md)")
        doc = Path("brain/features/example.md")
        doc.write_text("# Feature\n\n## Sources\n[Guide](\n```\ncode\n```\n../../AGENTS.md)")
        errors = brain.validate({"AGENTS.md", "brain/BRAIN.md", str(doc)}, {str(doc): ["AGENTS.md"]})
        self.assertIn(f"{doc} needs a source link", errors)
        for boundary in ("---", "***", "===", "_ _ _"):
            links = brain.links("doc.md", f"intro `\n{boundary}\n[bad](missing.md) `")
            self.assertEqual(list(links), [(3, "missing.md")])

    def test_reference_links_connect_pages_and_cite_sources(self):
        Path("AGENTS.md").touch()
        Path("brain/features").mkdir(parents=True)
        index = Path("brain/BRAIN.md")
        index.write_text("[New page][New  page]\n\n[new page]: features/new.md")
        doc = Path("brain/features/new.md")
        doc.write_text('# Feature\n\n[code]: <../../AGENTS.md> "guide"\n\n## Sources\n\n[Guide][code]')
        files = {"AGENTS.md", str(index), str(doc)}
        mapping = {str(doc): ["AGENTS.md"]}
        self.assertEqual(brain.validate(files, mapping), [])
        doc.write_text("# Feature\n\n[Guide][code]\n\n## Sources\n\n[code]: ../../AGENTS.md")
        self.assertEqual(brain.validate(files, mapping), [f"{doc} needs a source link"])
        index.write_text("[New page][new]\n\n[new]: missing.md")
        errors = brain.validate(files, mapping)
        self.assertIn("brain/BRAIN.md:1 missing brain/missing.md", errors)
        self.assertIn(f"Unreachable from brain/BRAIN.md: {doc}", errors)

    def test_inline_triple_backticks_do_not_start_a_fence(self):
        text = "```example```\n[see](here.md)\n\n```md\n[ref]: hidden.md\n```\n[page][ref]\n\n[ref]: visible.md"
        self.assertEqual(list(brain.links("guide.md", text)), [(2, "here.md"), (7, "visible.md")])

    def test_collapsed_shortcut_and_external_references(self):
        text = "[one][]\n[two]\n[web][ext]\n\n[one]: a.md\n[two]: b.md\n[ext]: https://example.org"
        self.assertEqual(list(brain.links("guide.md", text)), [(1, "a.md"), (2, "b.md")])

    def test_code_labels_and_punctuation_in_references(self):
        text = "[`one`][] and [`two`][]\nSee [note]: details\n\n[`one`]: a.md\n[`two`]: b.md\n[note]: c.md"
        self.assertEqual(list(brain.links("guide.md", text)), [(1, "a.md"), (1, "b.md"), (2, "c.md")])

    def test_setext_heading_ends_sources_but_a_rule_can_precede_them(self):
        Path("AGENTS.md").touch()
        Path("brain/features").mkdir(parents=True)
        Path("brain/BRAIN.md").write_text("[Feature](features/example.md)")
        doc = Path("brain/features/example.md")
        files = {"AGENTS.md", "brain/BRAIN.md", str(doc)}
        for heading in ("Appendix\n===", "Appendix\n---", "---"):
            doc.write_text(f"# Feature\n\n## Sources\n\n{heading}\n\n[Guide](../../AGENTS.md)")
            errors = brain.validate(files, {str(doc): ["AGENTS.md"]})
            self.assertEqual(errors, [] if heading == "---" else [f"{doc} must end with Sources"])

    def test_definitions_must_start_the_paragraph(self):
        text = "See [impl]\n[impl]: bad.md\n\n[first]: one.md\n[second]: two.md\nSee [first] [second]"
        self.assertEqual(list(brain.links("guide.md", text)), [(6, "one.md"), (6, "two.md")])

    def test_link_titles_do_not_cite_sources(self):
        text = """[impl]: code.rs

[site](https://example.org "[impl]")
[site](<https://example.org> '[impl]')
[impl]"""
        self.assertEqual(list(brain.links("guide.md", text)), [(5, "code.rs")])

    def test_thematic_break_after_a_source_list(self):
        Path("AGENTS.md").touch()
        Path("brain/features").mkdir(parents=True)
        Path("brain/BRAIN.md").write_text("[Feature](features/example.md)")
        doc = Path("brain/features/example.md")
        files = {"AGENTS.md", "brain/BRAIN.md", str(doc)}
        for marker in ("-", "1.", ">"):
            doc.write_text(f"# Feature\n\n## Sources\n\n{marker} [Guide](../../AGENTS.md)\n---")
            self.assertEqual(brain.validate(files, {str(doc): ["AGENTS.md"]}), [])

    def test_history_checks_reject_a_depth_one_clone(self):
        self.git("init", "-q")
        Path("AGENTS.md").touch()
        self.brain_index("[a](a.md)")
        Path("brain/a.md").touch()
        Path("brain/impact.json").write_text('{"brain/a.md":["AGENTS.md"]}')
        self.git("add", ".")
        self.git("commit", "-m", "docs")
        Path("AGENTS.md").write_text("changed")
        self.git("commit", "-am", "drift")
        self.git("clone", "--depth=1", self.root.as_uri(), "shallow")
        command = [sys.executable, ".repo/brain.py"]
        subprocess.run(command, cwd="shallow", check=True)
        for args in (["--audit"], ["--base", "HEAD"]):
            result = subprocess.run(command + args, cwd="shallow", text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("git fetch --unshallow", result.stderr)
        self.git("-C", "shallow", "fetch", "--unshallow")
        output = subprocess.check_output(command + ["--audit"], cwd="shallow", text=True)
        self.assertIn("Review brain/a.md", output)

    def test_root_relative_links_are_scoped_to_the_checkout(self):
        text = "[root](/brain/BRAIN.md) [about](/guide%20book.md#read) [web](//example.org/page)"
        self.assertEqual(list(brain.links("brain/doc.md", text)), [(1, "brain/BRAIN.md"), (1, "guide book.md")])
        errors = []
        self.assertEqual(list(brain.links("doc.md", "[bad](/../private.md)", errors=errors)), [])
        self.assertEqual(errors, ["doc.md:1 invalid local target ../private.md"])

    def test_comments_cannot_supply_sources_or_reachability(self):
        Path("AGENTS.md").touch()
        Path("brain/features").mkdir(parents=True)
        index = Path("brain/BRAIN.md")
        index.write_text("<!-- [Feature](features/example.md) -->")
        doc = Path("brain/features/example.md")
        doc.write_text("# Feature\n\n## Sources\n\n<!--\n[code]: ../../AGENTS.md\n[Guide](../../AGENTS.md)\n-->\n[code]")
        files = {"AGENTS.md", str(index), str(doc)}
        errors = brain.validate(files, {str(doc): ["AGENTS.md"]})
        self.assertIn(f"{doc} needs a source link", errors)
        self.assertIn(f"Unreachable from brain/BRAIN.md: {doc}", errors)

    def test_block_comments_separate_code_and_hide_closing_line(self):
        for prefix in ("", "> "):
            text = f"{prefix}Press ` to toggle.\n{prefix}<!-- hidden ` [example](missing.md) -->"
            self.assertEqual(list(brain.links("guide.md", text)), [])
        Path("AGENTS.md").touch()
        Path("brain/features").mkdir(parents=True)
        Path("brain/BRAIN.md").write_text("[Feature](features/example.md)")
        doc = Path("brain/features/example.md")
        files = {"AGENTS.md", "brain/BRAIN.md", str(doc)}
        for comment in ("<!-- note -->", "<!--\ncomment\n-->"):
            doc.write_text(f"# Feature\n\n{comment} ## Sources\n[impl](../../AGENTS.md)")
            self.assertEqual(brain.validate(files, {str(doc): ["AGENTS.md"]}), [f"{doc} must end with Sources"])
        text = "Inline <!-- note --> [one](a)\n<!-- note --> [hidden](b)\n[two](c)"
        self.assertEqual(list(brain.links("guide.md", text)), [(1, "a"), (3, "c")])

        text = "Intro\n    <!-- note --> [doc](real.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(2, "real.md")])

    def test_timeout_distinguishes_renamed_steps_before_fallback(self):
        import security
        before, after = Path("before"), Path("after")
        step = "  - name: {}\n    timeout-minutes: {}\n    run: bad\n"
        before.write_text("steps:\n" + step.format("First", 2) + step.format("Second", 5))
        after.write_text("steps:\n" + step.format("Next", 5) + step.format("Last", 2))
        matches = security.matching_lines(before, after)
        self.assertEqual((matches[4], matches[7]), (7, 4))

    def test_anonymous_timeout_edit_preserves_zizmor_finding(self):
        import security
        current = Path("current")
        current.mkdir()
        path = Path("workflow.yml")
        path.write_text("steps:\n  - run: example\n")
        loc = {"symbolic": {"route": {"route": [{"Key": "steps"}, {"Index": 0}]}},
               "concrete": {"location": {"start_point": {"row": 1}}, "feature": "run: example"}}
        updated = current / path
        updated.write_text(path.read_text() + "    timeout-minutes: 1\n")
        self.assertEqual(security.zizmor_key(self.root, path, loc, current), security.zizmor_key(current, path, loc))
        updated.write_text(path.read_text() + "    if: condition\n")
        self.assertNotIn(2, security.matching_lines(path, updated))

    def test_character_references_in_link_destinations(self):
        for marker in ("&#35;", "&#x23;", "&num;"):
            for text in (f"[lib](src/lib.rs{marker}L1)", f"[lib]\n\n[lib]: src/lib.rs{marker}L1"):
                self.assertEqual(list(brain.links("guide.md", text)), [(1, "src/lib.rs")])
        for raw, expected in ((r"x\&amp;y", "x&amp;y"), ("x&amp;y", "x&y"), ("&notreal;", "&notreal;")):
            self.assertEqual(list(brain.links("guide.md", f"[link]({raw})")), [(1, expected)])

    def test_only_the_visible_title_can_mark_a_page_planned(self):
        Path("AGENTS.md").touch()
        Path("brain/features").mkdir(parents=True)
        Path("brain/BRAIN.md").write_text("[Feature](features/example.md)")
        doc = Path("brain/features/example.md")
        files = {"AGENTS.md", "brain/BRAIN.md", str(doc)}
        for title, planned in (("<!-- formerly (Planned) -->\n# Feature", False),
                               ("\n# Feature (Planned)", True),
                               ("# Feature `(Planned)`", False),
                               ('# [Feature](https://example.org "formerly (Planned) feature")', False),
                               ("# Feature **(Planned)**", True),
                               ("# [Feature](https://a.org)[ (Planned)](https://b.org)", True),
                               ("# Feature [(Planned)](https://a.org)[-only](https://b.org)", False),
                               ("# Feature [(Planned)](https://example.org)-only", False),
                               ("# Feature ![Roadmap [v2] (Planned) status][badge]", False),
                               ("# Feature ![Roadmap (Planned)](https://example.org/badge.svg)", False),
                               ("# Feature ![Roadmap (Planned)][badge]", False),
                               ("# [Feature (Planned)](../../AGENTS.md)", True),
                               ("# Feature\n\n## Roadmap (Planned)", False)):
            doc.write_text(f"{title}\n\n## Sources\nDocumentation pending.")
            expected = [] if planned else [f"{doc} needs a source link"]
            self.assertEqual(brain.validate(files, {str(doc): ["AGENTS.md"]}), expected)

    def test_links_after_comments_keep_their_lines(self):
        text = "Before <!-- [ignored](x) --> [one](a)\n<!--\n[ignore](z)\n-->\n[two](b)\n`<!--` [three](c)"
        self.assertEqual(list(brain.links("doc.md", text)), [(1, "a"), (5, "b"), (6, "c")])

    def test_indented_examples_and_literal_brackets_are_not_links(self):
        text = "## Sources\n\n    [example](hidden.md)\n\n\\[text](example.md)\n\n- A list\n    [nested](actual.md)"
        self.assertEqual(list(brain.links("doc.md", text)), [(8, "actual.md")])

    def test_indented_code_after_rules_and_setext_headings(self):
        for boundary in ("---", "***", "_ _ _", "- - -", "Title\n===", "Title\n--", "Title\n- "):
            text = boundary + "\n    [example](hidden.md)\n[doc](real.md)"
            with self.subTest(boundary=boundary):
                self.assertEqual(list(brain.links("guide.md", text)), [(len(text.splitlines()), "real.md")])

    def test_a_single_dash_can_start_a_list_with_a_link_on_the_next_line(self):
        for marker in ("-", "- ", "* ", "1."):
            text = marker + "\n    [doc](real.md)"
            with self.subTest(marker=marker):
                self.assertEqual(list(brain.links("guide.md", text)), [(2, "real.md")])

    def test_empty_list_markers_cannot_interrupt_a_paragraph(self):
        for marker in ("+", "* ", "1."):
            text = f"[A\n{marker}\nB](missing.md)"
            self.assertEqual(list(brain.links("guide.md", text)), [(3, "missing.md")])
        text = "- first\n-\n    [doc](real.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(3, "real.md")])

    def test_renaming_a_step_keeps_its_existing_actionlint_finding(self):
        import security
        before, after = Path("before"), Path("after")
        before.write_text("steps:\n  - name: Build\n    run: bad\n  - name: Deploy\n    run: good\n")
        after.write_text(before.read_text().replace("Build", "Compile"))
        self.assertEqual(security.matching_lines(before, after)[3], 3)
        after.write_text("steps:\n  - name: Compile\n    run: good\n  - name: Deploy\n    run: bad\n")
        self.assertNotIn(3, security.matching_lines(before, after))
        after.write_text("# preface\n" + before.read_text().replace("Build", "Compile"))
        self.assertEqual(security.matching_lines(before, after)[3], 4)
        after.write_text("steps:\n  - name: Deploy\n    run: bad\n  - name: Build\n    run: good\n")
        self.assertNotIn(3, security.matching_lines(before, after))
        after.write_text("steps:\n  - name: One\n    run: bad\n  - name: Two\n    run: bad\n")
        self.assertNotIn(3, security.matching_lines(before, after))

    def test_literal_comment_in_code_spanning_a_soft_break(self):
        text = "Use `<!--\nexample` here.\n\n[doc](missing.md)"
        self.assertEqual(list(brain.links("doc.md", text)), [(4, "missing.md")])

    def test_only_leading_tabs_change_indentation(self):
        text = "  abc\t[doc](real.md)\n\n\t[example](hidden.md)"
        self.assertEqual(list(brain.links("doc.md", text)), [(1, "real.md")])

    def test_gate_rejects_dirty_and_shallow_trees_before_running_tools(self):
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-m", "base")
        self.git("commit", "--allow-empty", "-m", "next")
        self.git("clone", "--depth=1", self.root.as_uri(), "shallow")
        self.git("config", "status.showUntrackedFiles", "no")
        for cwd, hint in ((".", "Commit changes"), ("shallow", "git fetch --unshallow")):
            result = subprocess.run(["mise-tasks/gate"], cwd=cwd, text=True, capture_output=True,
                                    env=dict(os.environ, BASE_REF="HEAD"))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(hint, result.stderr)
            self.assertFalse(result.stdout)

    def test_sources_heading_accepts_atx_spacing_and_closing_hashes(self):
        Path("AGENTS.md").touch()
        Path("brain/features").mkdir(parents=True)
        Path("brain/BRAIN.md").write_text("[Feature](features/example.md)")
        doc = Path("brain/features/example.md")
        files = {"AGENTS.md", "brain/BRAIN.md", str(doc)}
        for heading in ("  ## Sources ##", "## Sources   ", "##\tSources"):
            doc.write_text(f"# Feature\n\n{heading}\n[Guide](../../AGENTS.md)")
            self.assertEqual(brain.validate(files, {str(doc): ["AGENTS.md"]}), [])

        doc.write_text("")
        self.assertEqual(brain.validate(files, {str(doc): ["AGENTS.md"]}), [f"{doc} must end with Sources"])
        doc.write_text("# Feature (Planned)\n\n## Sources\n[unused]: missing.md")
        self.assertEqual(brain.validate(files, {str(doc): ["AGENTS.md"]}), [f"{doc} must end with Sources"])
        doc.write_text("# Feature\n\n- Detail\n  ## Sources\n  [Guide](../../AGENTS.md)")
        self.assertEqual(brain.validate(files, {str(doc): ["AGENTS.md"]}), [f"{doc} must end with Sources"])

    def test_inline_comment_cannot_hide_a_later_paragraph(self):
        for separator in ("\n\n", "\n## Sources\n", "\n- ", "\n1. "):
            text = "Use <!-- to start a comment." + separator + "[link](missing.md) -->"
            self.assertEqual(list(brain.links("guide.md", text)), [(text.count("\n") + 1, "missing.md")])
        text = "Use <!-- to start a comment.\n\n[link](missing.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(3, "missing.md")])
        text = "1. first <!--\n2. [link](missing.md) -->"
        self.assertEqual(list(brain.links("guide.md", text)), [(2, "missing.md")])
        for prefix in ("", "2. ", "23) "):
            text = f"Text <!-- hidden\n{prefix}[link](ignored.md) --> [link](real.md)"
            self.assertEqual(list(brain.links("guide.md", text)), [(2, "real.md")])

    def test_images_are_checked_but_cannot_connect_pages_or_cite_sources(self):
        Path("AGENTS.md").touch()
        Path("brain/features").mkdir(parents=True)
        index = Path("brain/BRAIN.md")
        doc = Path("brain/features/example.md")
        files = {"AGENTS.md", str(index), str(doc)}
        mapping = {str(doc): ["AGENTS.md"]}
        for pattern in ("![x]({})", "![x][id]\n\n[id]: {}", "![x][]\n\n[x]: {}", "![x]\n\n[x]: {}"):
            index.write_text(pattern.format("features/example.md"))
            doc.write_text("# Feature\n\n## Sources\n" + pattern.format("../../AGENTS.md"))
            self.assertCountEqual(brain.validate(files, mapping), [
                f"{doc} needs a source link", f"Unreachable from brain/BRAIN.md: {doc}"
            ])
        index.write_text("![see [feature](features/example.md)](diagram.png)")
        doc.write_text("# Feature\n\n## Sources\n![see [doc][d]](diagram.png)\n\n[d]: ../../AGENTS.md")
        self.assertIn(f"{doc} needs a source link", brain.validate(files, mapping))
        self.assertIn(f"Unreachable from brain/BRAIN.md: {doc}", brain.validate(files, mapping))
        doc.write_text("# Feature\n\n## Sources\n![see [doc](../../AGENTS.md)][logo]\n\n[logo]: ../../AGENTS.md")
        self.assertIn(f"{doc} needs a source link", brain.validate(files, mapping))
        index.write_text("[![x](missing.png)](features/example.md)")
        doc.write_text("# Feature\n\n## Sources\n" + r"\![x](../../AGENTS.md)")
        self.assertEqual(brain.validate(files, mapping), ["brain/BRAIN.md:1 missing brain/missing.png"])

    def test_list_comment_ends_on_dedent(self):
        text = "- <!-- note\n  [hidden](x.md)\n\n## Sources\n[doc](real.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(5, "real.md")])

        text = "- text <!--\n[hidden](missing.md) -->\n\n[visible](real.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(4, "real.md")])

        for separator in ("***", "_ _ _", "---", "==="):
            text = f"- text <!--\n{separator}\n[doc](missing.md) -->"
            self.assertEqual(list(brain.links("guide.md", text)), [(3, "missing.md")])

            text = f"100. text <!--\n     {separator}\n     [doc](missing.md) -->"
            self.assertEqual(list(brain.links("guide.md", text)), [(3, "missing.md")])

    def test_inner_link_disables_outer_link_but_an_image_does_not(self):
        text = "[outer [inner](existing.md)](orphan.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(1, "existing.md")])
        text = "[outer [ref](bad destination)](missing.md)\n\n[ref]: real.md"
        self.assertEqual(list(brain.links("guide.md", text)), [(1, "real.md")])
        text = "[outer ![alt [inner](inner.md)]](outer.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(1, "inner.md")])
        text = "[outer ![alt [inner](inner.md)](icon.png)](outer.md)"
        self.assertEqual(list(brain.links("guide.md", text, images=[])), [(1, "outer.md")])
        text = "[![icon](icon.png)](target.md)"
        self.assertEqual(list(brain.links("guide.md", text, images=[])), [(1, "target.md")])

    def test_escaped_title_delimiters(self):
        for title in (r'"The \"public\" API"', r"'It\'s here'", r"(The \(public\) API)"):
            for text in (f"[a](file.md {title})", f"[a]\n\n[a]: file.md {title}"):
                self.assertEqual(list(brain.links("guide.md", text)), [(1, "file.md")])

    def test_shortcut_reference_only_when_inline_destination_fails(self):
        text = "[src](not a link) [src](valid.md)\n\n[src]: missing.md"
        self.assertCountEqual(brain.links("guide.md", text), [(1, "missing.md"), (1, "valid.md")])

    def test_fenced_backticks_and_block_comment_closing_line(self):
        text = "> ~~~\n> `\n> ~~~\n> <!--\n> [example](missing.md)\n> -->\n> `"
        self.assertEqual(list(brain.links("guide.md", text)), [])
        text = "<!-- example --> [hidden](ignored.md)\nText <!-- note --> [shown](real.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(2, "real.md")])

    def test_shortcut_after_image_is_a_link(self):
        images = []
        text = "![alt][img][doc]\n\n[img]: icon.png\n[doc]: real.md"
        self.assertEqual(list(brain.links("guide.md", text, images=images)), [(1, "real.md")])
        self.assertEqual(images, [(1, "icon.png")])

    def test_escaped_brackets_in_reference_labels(self):
        text = r"[guide][api\[v2\]]" + "\n\n" + r"[api\[v2\]]: missing.md"
        self.assertEqual(list(brain.links("guide.md", text)), [(1, "missing.md")])

    def test_soft_break_in_reference_labels(self):
        for link in ("[model\ncatalog][]", "[doc][model\ncatalog]", "[model catalog]"):
            text = "[model\ncatalog]: missing.md\n\n" + link
            self.assertEqual(list(brain.links("guide.md", text)), [(4, "missing.md")])

    def test_step_ids_are_optional_but_distinct_ids_do_not_match(self):
        import security
        before, after = Path("before"), Path("after")
        step = "  - name: Run\n    run: bad\n"
        named = step.replace("    run:", "    id: stable\n    run:")
        before.write_text("steps:\n" + step)
        after.write_text("steps:\n" + named)
        self.assertEqual(security.matching_lines(before, after)[3], 4)
        self.assertEqual(security.matching_lines(after, before)[4], 3)
        before.write_text("steps:\n" + named.replace("stable", "other"))
        self.assertNotIn(4, security.matching_lines(before, after))
        before.write_text("steps:\n" + step * 2)
        self.assertNotIn(4, security.matching_lines(after, before))
        before.write_text("steps:\n  - run: bad\n")
        after.write_text("steps:\n  - id: check\n    run: bad\n")
        self.assertEqual(security.matching_lines(before, after)[2], 3)
        self.assertEqual(security.matching_lines(after, before)[3], 2)

    def test_octopus_reports_only_new_resolution_lines(self):
        import security
        self.git("init", "-q", "-b", "main")
        self.git("commit", "--allow-empty", "-m", "root")
        for branch in ("base", "side"):
            self.git("switch", "-c", branch, "main")
            Path(branch).write_text("inherited\n")
            self.git("add", branch)
            if branch == "base":
                Path("notes!.txt").write_text("inherited")
                Path("notes").mkdir()
                Path("notes/index.md").touch()
                self.git("add", "notes!.txt", "notes/index.md")
                Path("surrounded").write_text("before\ninherited\nafter\n")
                Path("old name").write_text("identical inherited line\n" * 5)
                self.git("add", "surrounded", "old name")
            self.git("commit", "-m", branch)
        self.git("switch", "main")
        self.git("commit", "--allow-empty", "-m", "branch")
        self.git("merge", "--no-ff", "--no-commit", "base", "side")
        Path("base").write_text("inherited\nresolution\n")
        Path("surrounded").write_text("new before\ninherited\nnew after\n")
        self.git("mv", "old name", "new\rname")
        with Path("new\rname").open("a") as out:
            out.write("new line\n")
        Path("side").chmod(0o755)
        self.git("commit", "-am", "merge")
        item = {"Commit": self.git("rev-parse", "HEAD"), "File": "base", "StartLine": 1}
        self.assertTrue(security.introduced_by_merge(dict(item, File="bundle.zip!file.txt")))
        self.assertTrue(security.introduced_by_merge(dict(item, File="unmapped")))
        self.assertFalse(security.introduced_by_merge(dict(item, File="notes!.txt")))
        self.assertFalse(security.introduced_by_merge(item))
        self.assertTrue(security.introduced_by_merge(dict(item, StartLine=2)))
        self.assertFalse(security.introduced_by_merge(dict(item, File="side")))
        self.assertFalse(security.introduced_by_merge(dict(item, File="new\rname")))
        self.assertTrue(security.introduced_by_merge(dict(item, File="new\rname", StartLine=6)))
        self.git("config", "diff.interHunkContext", "1")
        self.assertFalse(security.introduced_by_merge(dict(item, File="surrounded", StartLine=2)))
        self.assertTrue(security.introduced_by_merge(dict(item, File="surrounded", StartLine=3)))

        import json
        inherited = dict(item, RuleID="fixture")
        introduced = dict(inherited, StartLine=2)
        for items, expected in (([inherited], False), ([inherited, introduced], True)):
            output = io.StringIO()
            report = subprocess.CompletedProcess([], 1, json.dumps(items))
            with contextlib.redirect_stdout(output):
                self.assertEqual(security.leak_report(report, octopus=True), expected)
            self.assertNotIn("base:1 ", output.getvalue())
            self.assertEqual("base:2 " in output.getvalue(), expected)

    def test_trivy_compares_installed_versions(self):
        import security
        import json
        from unittest.mock import patch
        def report(version):
            finding = {"VulnerabilityID": "CVE-fixture", "PkgName": "demo", "InstalledVersion": version}
            return json.dumps({"Results": [{"Target": "Cargo.lock", "Vulnerabilities": [finding]}]})
        reports = [report("1"), report("1"), report("1"), report("2")]
        with patch.object(security, "snapshot"), patch.object(security, "git_renames", return_value=[]), patch.object(
            subprocess, "check_output", side_effect=reports
        ):
            self.assertEqual(security.compare("base"), ({}, 1))
            self.assertEqual(security.compare("base"), ({("Cargo.lock", "CVE-fixture", "demo@2"): 1}, 0))

    def test_malformed_base_map_identifies_the_revision(self):
        self.git("init", "-q")
        Path("AGENTS.md").touch()
        self.brain_index()
        mapping = Path("brain/impact.json")
        mapping.write_text("{")
        self.git("add", ".")
        self.git("commit", "-m", "malformed")
        base = self.git("rev-parse", "HEAD")
        mapping.write_text('{"brain/BRAIN.md":["AGENTS.md"]}')
        self.git("commit", "-am", "repair")
        result = subprocess.run([sys.executable, ".repo/brain.py", "--base", "HEAD^"],
                                text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(result.stderr.startswith(f"{base}:brain/impact.json:"), result.stderr)

    def test_compare_shifted_renamed_and_duplicated_diagnostics(self):
        import security
        from unittest.mock import patch
        path = ".github/workflows/test.yml"
        step = "      - name: Build\n        if: bad\n        run: build\n"
        workflow = "jobs:\n  first:\n    steps:\n" + step + "  second:\n    steps:\n" + step
        head = "# header\n" + workflow.replace("Build", "Compile", 1)
        def snapshot(ref, root):
            (root / path).parent.mkdir(parents=True)
            (root / path).write_text(workflow if ref == "base" else head)
        def findings(root, current=None, renames=None, locations=None):
            diagnostics = [
                dict(filepath=path, line=i, column=9, kind="expression", message="invalid")
                for i, line in enumerate((root / path).read_text().splitlines(), 1) if "if: bad" in line
            ]
            return security.lint_findings(root, diagnostics, current)
        with patch.object(security, "snapshot", snapshot), patch.object(
            security, "findings", findings
        ), patch.object(security, "git_renames", return_value=[]):
            self.assertEqual(security.compare("base"), ({}, 2))
            head += step
            key = (f"{path}:14:9", "actionlint/expression", "invalid")
            self.assertEqual(security.compare("base"), ({key: 1}, 2))

    def test_workflow_rename_maps_both_scanners_and_keeps_extra_occurrences(self):
        import security
        self.git("init", "-q")
        path = Path(".github/workflows/check.yml")
        dest = path.with_name("renamed check.yaml")
        step = "  - run: build\n"
        path.write_text("steps:\n" + step)
        self.git("add", ".")
        self.git("commit", "-m", "base")
        path.rename(dest)
        self.git("add", "-A")
        self.git("commit", "-m", "rename")
        renames = dict(security.git_renames("HEAD^", "HEAD"))
        self.assertEqual(renames, {str(path): str(dest)})
        before = self.root / "before"
        (before / path).parent.mkdir(parents=True)
        (before / path).write_text(dest.read_text())
        dest.write_text("# header\n" + dest.read_text() + step)
        def diagnostic(file, line):
            return dict(filepath=str(file), line=line, column=5, kind="expression", message="invalid")
        previous = collections.Counter(security.lint_findings(before, [diagnostic(path, 2)], self.root, renames))
        current = collections.Counter(security.lint_findings(self.root, [diagnostic(dest, i) for i in (3, 4)]))
        self.assertEqual(current - previous, {(f"{dest}:4:5", "actionlint/expression", "invalid"): 1})
        loc = {"symbolic": {"route": {"route": [{"Key": "steps"}, {"Index": 0}]}},
               "concrete": {"location": {"start_point": {"row": 1}}, "feature": "run: build"}}
        key = security.zizmor_key(before, path, loc, self.root, dest)
        loc["concrete"]["location"]["start_point"]["row"] = 2
        self.assertEqual(key, security.zizmor_key(self.root, dest, loc))

    def test_zizmor_matches_a_renamed_step_against_the_current_tree(self):
        import security
        current = Path("current")
        current.mkdir()
        path = Path("workflow.yml")
        path.write_text("steps:\n  - name: Build\n    run: bad\n")
        (current / path).write_text(path.read_text().replace("Build", "Compile"))
        loc = {"symbolic": {"route": {"route": [{"Key": "steps"}, {"Index": 0}]}},
               "concrete": {"location": {"start_point": {"row": 2}}, "feature": "run: bad"}}
        self.assertEqual(security.zizmor_key(self.root, path, loc, current), security.zizmor_key(current, path, loc))

    def test_definitions_in_list_continuations_and_nested_quotes(self):
        for marker in ("10. ", "100. ", "- - "):
            text = f"{marker}See [Guide][g].\n\n{' ' * len(marker)}[g]: guide.md"
            self.assertEqual(list(brain.links("doc.md", text)), [(1, "guide.md")])
        for prefix in ("- > ", "10. > ", "> - > "):
            text = f"See [spec].\n\n{prefix}[spec]: missing.md"
            self.assertEqual(list(brain.links("guide.md", text)), [(1, "missing.md")])

    def test_unnamed_step_keys_can_move_but_script_lines_stay_ordered(self):
        import security
        before, after = Path("before"), Path("after")
        before.write_text("steps:\n  - run: echo ok\n    if: bogus\n")
        after.write_text("steps:\n  - if: bogus\n    run: echo ok\n")
        self.assertEqual(security.matching_lines(before, after), {1: 1, 2: 3, 3: 2})
        before.write_text("steps:\n  - run: |\n      first\n      second\n    if: bogus\n")
        after.write_text("steps:\n  - if: bogus\n    run: |\n      second\n      first\n")
        self.assertNotIn(5, security.matching_lines(before, after))

    def test_quote_boundaries_and_contained_definitions(self):
        text = "Press ` to toggle.\n> See [spec](missing.md) and `code`."
        self.assertEqual(list(brain.links("guide.md", text)), [(2, "missing.md")])
        self.assertEqual(list(brain.links("guide.md", "> `example\n> [link](hidden.md)`")), [])
        for prefix in ("> ", "- ", "1. ", "> > "):
            text = "See [spec].\n\n" + prefix + r"[spec]: target\(x\).md"
            self.assertEqual(list(brain.links("guide.md", text)), [(1, "target(x).md")])
        text = r"[spec]: <target\(x\)%20two.md>" + "\n\n[spec]"
        self.assertEqual(list(brain.links("guide.md", text)), [(3, "target(x) two.md")])

    def test_code_delimiters_after_pairs_of_backslashes(self):
        for count in range(5):
            text = "\\" * count + "`[example](missing.md)`"
            expected = [(1, "missing.md")] if count % 2 else []
            self.assertEqual(list(brain.links("guide.md", text)), expected)

    def test_hidden_untracked_files_block_committed_checks(self):
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-m", "base")
        self.git("config", "status.showUntrackedFiles", "no")
        Path("untracked.md").touch()
        for tool in ("brain", "security"):
            result = subprocess.run([sys.executable, f".repo/{tool}.py", "--base", "HEAD"],
                                    text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Commit changes", result.stderr)

    def test_list_fences_do_not_hide_later_sources(self):
        for prefix in ("- ", "12. ", "  15. ", "- - ", "1. - "):
            indent = " " * len(prefix)
            text = f"{prefix}~~~md\n{indent}[x](example.md)\n{indent}~~~\n## Sources\n[x](real.md)"
            self.assertEqual(list(brain.links("guide.md", text)), [(5, "real.md")])
        text = "- - ~~~\n    [x](example.md)\n    ~~~\n    [x](real.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(4, "real.md")])
        text = "- ~~~\n  [x](example.md)\n\n[x](real.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(4, "real.md")])

    def test_escaped_comment_openers(self):
        for count in range(5):
            text = "\\" * count + "<!-- [real](a.md) <!-- [example](b.md) -->\n[doc](c.md)"
            expected = [(1, "a.md")] if count % 2 else []
            self.assertEqual(list(brain.links("guide.md", text)), expected + [(2, "c.md")])

    def test_reference_titles_can_continue_on_later_lines(self):
        for title in ('"[example](missing)"', "'first\n[example](missing)'", "(first\nsecond)"):
            text = f"[source]: lib.rs\n{title}\n\n## Sources\n\n[source]"
            self.assertEqual(list(brain.links("guide.md", text)), [(len(text.splitlines()), "lib.rs")])

    def test_backticks_in_separate_link_titles_cannot_open_a_code_span(self):
        text = '[a](ok "`")\n[b](missing "`")\n`example\n[c](hidden)`'
        self.assertEqual(list(brain.links("guide.md", text)), [(1, "ok"), (2, "missing")])

    def test_reference_definition_before_a_thematic_break_is_not_a_heading(self):
        Path("AGENTS.md").touch()
        Path("brain/features").mkdir(parents=True)
        Path("brain/BRAIN.md").write_text("[Feature](features/example.md)")
        doc = Path("brain/features/example.md")
        files = {"AGENTS.md", "brain/BRAIN.md", str(doc)}
        doc.write_text("# Feature\n\n## Sources\n\n[src]\n\n[src]: ../../AGENTS.md\n---")
        self.assertEqual(brain.validate(files, {str(doc): ["AGENTS.md"]}), [])

    def test_adding_a_name_to_an_anonymous_step_preserves_its_finding(self):
        import security
        before, after = Path("before"), Path("after")
        before.write_text("steps:\n  - run: bad\n")
        after.write_text("steps:\n  - name: label\n    run: bad\n")
        self.assertEqual(security.matching_lines(before, after)[2], 3)
        self.assertEqual(security.matching_lines(after, before)[3], 2)

    def test_explanation_expires_when_the_contract_changes_again(self):
        self.git("init", "-q")
        Path("api.rs").touch()
        self.git("add", "api.rs")
        self.git("commit", "-m", "root")
        base = self.git("rev-parse", "HEAD")
        mapping = {"brain/api.md": ["api.rs"]}
        reason = "Brain-unchanged: brain/api.md | private helper only"
        Path("api.rs").write_text("private")
        self.git("commit", "-am", "helper", "-m", reason)
        self.git("commit", "--allow-empty", "-m", "unrelated")
        self.assertEqual(list(brain.current_explanations(base, mapping)), [reason])
        Path("api.rs").write_text("public")
        self.git("commit", "-am", "new public API")
        self.assertEqual(list(brain.current_explanations(base, mapping)), [])

    def test_secret_scan_ranges_include_merge_resolutions_and_exclude_base(self):
        import security
        self.git("init", "-q", "-b", "main")
        def add(marker):
            Path(marker).write_text(f"fixture-{marker}\n")
            self.git("add", marker)
            self.git("commit", "-m", marker)
        add("base")
        base = self.git("rev-parse", "HEAD")
        for branch in ("side", "left", "right"):
            self.git("switch", "-c", branch, base)
            add(branch)
        self.git("switch", "main")
        add("normal")
        self.git("merge", "--no-ff", "--no-commit", "side")
        add("resolution")
        self.git("merge", "--no-ff", "--no-commit", "left", "right")
        add("octopus")
        def markers(start):
            return {line for options in security.leak_history(start)
                    for line in self.git("log", "-p", *options.split()).splitlines()
                    if line.startswith("+fixture-")}
        branch = {"+fixture-" + name for name in ("normal", "side", "left", "right", "resolution", "octopus")}
        self.assertEqual(markers(base), branch)
        self.assertEqual(markers(None), branch | {"+fixture-base"})

    def test_code_and_container_boundaries(self):
        for text, number in (("> ~~~\n> <!--\n> ~~~\n\n[real](missing.md)", 5),
                             ("- outer\n  10. inner\n\n    [real](missing.md)", 4),
                             ("(`[x](example.md`) [real](missing.md)", 1),
                             ("](example.md) [real](missing.md)", 1)):
            self.assertEqual(list(brain.links("guide.md", text)), [(number, "missing.md")])

    def test_quote_markers_in_fences_and_comment_examples_in_lists(self):
        for text in ("~~~\n> [example](ignored.md)\n~~~", "- Show `<!--\n  here`", "1. Show `<!--\n   here`"):
            doc = text + "\n\n## Sources\n\n[doc](real.md)"
            self.assertEqual(list(brain.links("guide.md", doc)), [(len(doc.splitlines()), "real.md")])

    def test_gate_stops_before_mise_on_unstaged_and_staged_changes(self):
        self.git("init", "-q")
        Path("mise").write_text("#!/bin/sh\necho invoked\nexit 1\n")
        Path("mise").chmod(0o755)
        self.git("add", ".")
        self.git("commit", "-m", "base")
        Path(".repo/scan").write_text("changed")
        env = dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}", BASE_REF="HEAD")
        for staged in (False, True):
            if staged:
                self.git("add", ".repo/scan")
            result = subprocess.run(["mise-tasks/gate"], capture_output=True, text=True, env=env)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Commit changes", result.stderr)
            self.assertFalse(result.stdout)

    def test_trivy_disables_snapshot_config_and_ignore_files(self):
        import security
        from unittest.mock import patch
        with patch.object(security, "snapshot"), patch.object(security, "git_renames", return_value=[]), patch.object(
            subprocess, "check_output", return_value=b'{"Results":[]}'
        ) as trivy:
            self.assertEqual(security.compare("base"), ({}, 0))
            self.assertEqual(trivy.call_count, 2)
            for call in trivy.call_args_list:
                command = call.args[0]
                self.assertEqual(command[0:2], ["trivy", "fs"])
                for flag in ("--config", "--ignorefile"):
                    self.assertEqual(command[command.index(flag) + 1], "")

    def test_gate_pins_base_before_tests_move_the_ref(self):
        self.git("init", "-q")
        self.git("commit", "--allow-empty", "-m", "root")
        base = self.git("rev-parse", "HEAD")
        upstream = self.git("commit-tree", "HEAD^{tree}", "-p", base, "-m", "upstream")
        self.git("branch", "moving", upstream)
        Path("mise").write_text("#!/bin/sh\ngit branch -f moving HEAD\n")
        Path(".repo/test").write_text("#!/bin/sh\nexit 0\n")
        Path(".repo/decisions.py").write_text("")
        Path(".repo/reviewers.py").write_text("")
        Path(".repo/brain.py").write_text("import sys\nprint(*sys.argv[1:])")
        Path(".repo/scan").write_text('#!/bin/sh\necho "$@"\n')
        for stub in ("mise", ".repo/test", ".repo/scan"):
            Path(stub).chmod(0o755)
        self.git("add", ".")
        self.git("commit", "-m", "stubs")
        self.git("update-ref", "refs/remotes/origin/master", "HEAD")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/master")
        env = dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}", BASE_REF="moving")
        result = subprocess.run(["mise-tasks/gate"], capture_output=True, text=True, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git("rev-parse", "moving"), self.git("rev-parse", "HEAD"))
        self.assertEqual(result.stdout.splitlines(), [f"--base {base}"] * 2)
        self.assertNotIn("no branch changes", result.stderr)
        result = subprocess.run(["mise-tasks/gate"], capture_output=True, text=True, env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("no branch changes", result.stderr)
        self.assertIn("BASE_REF", result.stderr)

    def test_list_fences_and_indented_examples_respect_container_boundaries(self):
        for text, expected in (("- ~~~\n  example\n> [real](a.md)", [(3, "a.md")]),
                               ("- ~~~\n  > [example](ignored.md)\n  ~~~", []),
                               ("-     [example](ignored.md)", []),
                               ("-    [real](a.md)", [(1, "a.md")]),
                               ("> text\n>\n>     [example](ignored.md)", [])):
            self.assertEqual(list(brain.links("guide.md", text)), expected)

    def test_scan_wrapper_exit_status_with_stub_scanners(self):
        self.git("init", "-q")
        tools = self.root / "stubs"
        tools.mkdir()
        commands = {
            "mise": 'while [ "$1" != -- ]; do shift; done; shift; exec "$@"',
            "betterleaks": "echo '[]'",
            "semgrep": """
echo '{"results":[]}'
if [ "$SCENARIO" = failed ]; then exit 2; fi
if [ "$SCENARIO" = excluded ] && [ -f .semgrepignore ] && grep -qx fixture sample.py; then
    case " $* " in *" --x-ignore-semgrepignore-files "*) exit 1 ;; esac
fi
""",
            "zizmor": "echo '[]'",
            "actionlint": "echo '[]'",
            "trivy": """
case "$SCENARIO" in
    clean) echo '{}'; exit 0 ;;
    malformed) echo 'not json'; exit 0 ;;
    new) if [ ! -f changed ]; then echo '{}'; exit 0; fi ;;
esac
echo '{"Results":[{"Target":"Cargo.lock","Vulnerabilities":[{"VulnerabilityID":"CVE-fixture","PkgName":"demo","InstalledVersion":"1"}]}]}'
""",
        }
        for name, body in commands.items():
            tool = tools / name
            noise = "" if name == "mise" else "echo '::warning::raw scanner stderr' >&2\n"
            tool.write_text("#!/bin/sh\nset -eu\n" + noise + body + "\n")
            tool.chmod(0o755)
        self.git("add", ".")
        self.git("commit", "-m", "base")
        Path("changed").touch()
        Path(".semgrepignore").write_text("sample.py\n")
        Path("sample.py").write_text("fixture\n")
        self.git("add", "changed", ".semgrepignore", "sample.py")
        self.git("commit", "-m", "head")
        for scenario in ("clean", "existing", "new", "malformed", "failed", "excluded"):
            with self.subTest(scenario=scenario):
                env = dict(os.environ, PATH=f"{tools}:{os.environ['PATH']}", SCENARIO=scenario)
                result = subprocess.run([".repo/scan", "--base", "HEAD^"], env=env,
                                        capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode == 0, scenario in {"clean", "existing"}, result.stderr)
                self.assertNotIn("raw scanner stderr", result.stderr)
                if scenario == "existing":
                    self.assertIn("1 existing", result.stdout)
                if scenario == "new":
                    self.assertIn("CVE-fixture (demo@1)", result.stdout)

    def test_unclosed_quoted_comment_stops_at_the_end_of_the_quote(self):
        text = "> <!-- note\n> [hidden](ignored.md)\n\n## Sources\n\n[doc](real.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(6, "real.md")])
        text = "<!-- note\n> [hidden](ignored.md)\n-->\n[doc](real.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(4, "real.md")])

    def test_comment_openers_in_link_titles_are_literal(self):
        for link in ('[doc](one.md "Syntax: <!--")', '[doc](<one.md> "Syntax: <!--")'):
            text = link + "\n[more](two.md)"
            self.assertEqual(list(brain.links("guide.md", text)), [(1, "one.md"), (2, "two.md")])
        text = '[doc]: one.md\n"Syntax: <!--"\n\n[doc]\n[more](two.md)'
        self.assertCountEqual(brain.links("guide.md", text), [(4, "one.md"), (5, "two.md")])

    def test_workflow_scanners_ignore_checkout_configuration(self):
        import json
        import security
        from unittest.mock import patch
        Path(".github/actionlint.yaml").write_text("invalid: config")
        Path(".github/workflows/caller.yml").write_text("on: push")
        directory = Path(".github/workflows/examples.yml")
        directory.mkdir()
        (directory / "README.md").write_text("examples")
        for path in (Path(".github/actions/one/action.yml"), Path("tools/two/action.yaml")):
            path.parent.mkdir(parents=True)
            path.write_text("name: local")
        def lint(args, *, cwd, stdout, stderr):
            self.assertEqual(stderr, subprocess.DEVNULL)
            self.assertNotIn(str(directory), args)
            self.assertNotEqual(cwd, self.root)
            self.assertTrue((cwd / ".git").is_dir())
            self.assertFalse(list((cwd / ".git").iterdir()))
            self.assertFalse((cwd / ".github/actionlint.yaml").exists())
            for path in (".github/actions/one/action.yml", "tools/two/action.yaml"):
                self.assertEqual((cwd / path).read_text(), "name: local")
            for name in ("caller.yml", "baseline.yml"):
                path = Path(".github/workflows") / name
                self.assertEqual((cwd / path).read_bytes(), path.read_bytes())
            issue = {"filepath": ".github/workflows/caller.yml", "line": 2, "column": 4,
                     "kind": "workflow-call", "message": f"open {cwd.resolve()}/.github/workflows/missing.yml: missing"}
            return subprocess.CompletedProcess(args, 1, json.dumps([issue]))
        with patch.object(subprocess, "run", side_effect=lint) as actionlint, \
                patch.object(subprocess, "check_output", side_effect=[b"[]", b"{}"]) as scanners:
            self.assertEqual(list(security.findings(self.root)), [
                (".github/workflows/caller.yml:2:4", "actionlint/workflow-call", "open .github/workflows/missing.yml: missing")
            ])
        actionlint.assert_called_once()
        self.assertIn("--no-config", scanners.call_args_list[0].args[0])

    def test_unique_step_name_matches_across_timeout_change(self):
        import security
        before, after = Path("before"), Path("after")
        step = "  - name: Build\n    timeout-minutes: 2\n    run: bad\n"
        before.write_text("steps:\n" + step)
        after.write_text(before.read_text().replace("minutes: 2", "minutes: 3"))
        self.assertEqual(security.matching_lines(before, after)[4], 4)
        before.write_text("steps:\n" + step + step)
        after.write_text(before.read_text().replace("minutes: 2", "minutes: 3"))
        self.assertNotIn(4, security.matching_lines(before, after))

    def test_quoted_fence_in_a_list_and_directory_links(self):
        text = "- > ~~~\n  > [example](ignored.md)\n  > ~~~\n\n[doc](real.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(5, "real.md")])
        text = "- > ~~~\n  > code\n> [real](a.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(3, "a.md")])
        text = "100. > ~~~\n     > [ignored](x.md)\n     > ~~~\n[doc](real.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(4, "real.md")])
        Path("manifest.json").touch()
        text = "[file](manifest.json/) [dir](.repo/) [encoded](manifest.json%2F)"
        errors = []
        self.assertEqual(list(brain.links("guide.md", text, errors=errors)), [(1, ".repo")])
        self.assertEqual(errors, ["guide.md:1 not a directory manifest.json"] * 2)

    def test_audit_keeps_a_newline_at_the_start_of_a_filename(self):
        from unittest.mock import patch
        log = "\0/commit/abc123\0\n\nModels.js\0"
        output = io.StringIO()
        with patch.object(brain, "git", side_effect=["12345678", "Models.js\0", log]), contextlib.redirect_stdout(output):
            brain.audit({"brain/doc.md": ["Models.js"]})
        self.assertEqual(output.getvalue(), "")

    def test_ordered_list_interruptions_in_code_spans(self):
        for marker in ("2.", "23)", "0.", "0000000001."):
            text = f"Text `Literal\n{marker} [Example](missing.md) `"
            self.assertEqual(list(brain.links("guide.md", text)), [])
        for marker in ("1.", "001)"):
            text = f"Text `Literal\n{marker} [Example](missing.md) `"
            self.assertEqual(list(brain.links("guide.md", text)), [(2, "missing.md")])

    def test_inline_comment_in_list_quote(self):
        text = "- > a <!-- b\n  > [x](ignored.md) --> [y](visible.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(2, "visible.md")])
        text = "- > a <!-- b\n  [x](hidden.md) -->"
        self.assertEqual(list(brain.links("guide.md", text)), [])
        text = "- > a <!-- b\n> [x](visible.md) -->"
        self.assertEqual(list(brain.links("guide.md", text)), [(2, "visible.md")])
        text = "> 100. > a <!-- b\n>      > [x](ignored.md) --> [y](visible.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(2, "visible.md")])

    def test_missing_component_before_dotdot_is_not_a_source(self):
        Path("AGENTS.md").touch()
        Path("alias").symlink_to("missing/../AGENTS.md")
        for path in ("missing/../AGENTS.md", "alias"):
            text = f"[bad]({path})"
            errors = []
            self.assertEqual(list(brain.links("guide.md", text, checkout={"AGENTS.md", "alias"}, errors=errors)), [])
            self.assertEqual(errors, [f"guide.md:1 invalid local target {path}"])

    def test_link_to_tracked_markdown_alias_reaches_both_paths(self):
        Path("AGENTS.md").touch()
        Path("brain/topic.md").touch()
        Path("brain/alias.md").symlink_to("topic.md")
        Path("brain/BRAIN.md").write_text("[topic](alias.md)")
        files = {"AGENTS.md", "brain/BRAIN.md", "brain/topic.md", "brain/alias.md"}
        self.assertEqual(brain.validate(files, {"brain/topic.md": ["AGENTS.md"]}), [])

    def test_html_container_links_require_a_blank_line(self):
        for tag in ("div", "DETAILS", "table"):
            text = f"<{tag}>\n[hidden](a.md)\n</{tag}>\n[hidden](b.md)\n\n[visible](c.md)"
            self.assertEqual(list(brain.links("doc.md", text)), [(6, "c.md")])

    def test_setext_underlines_follow_paragraph_context(self):
        Path("AGENTS.md").touch()
        Path("brain/features").mkdir(parents=True)
        Path("brain/BRAIN.md").write_text("[Feature](features/example.md)")
        doc = Path("brain/features/example.md")
        files = {"AGENTS.md", "brain/BRAIN.md", str(doc)}
        mapping = {str(doc): ["AGENTS.md"]}
        doc.write_text("# Feature\n\n## Sources\n- [code](../../AGENTS.md)\nmore details\n---")
        self.assertEqual(brain.validate(files, mapping), [])
        doc.write_text("# Feature\n\n## Sources\n\nNotes\n    continued\n---\n[src](../../AGENTS.md)")
        self.assertEqual(brain.validate(files, mapping), [f"{doc} must end with Sources"])

    def test_explicit_step_id_can_move_to_the_first_field(self):
        import security
        before, after = Path("before"), Path("after")
        before.write_text("steps:\n  - uses: bad\n    id: build\n")
        after.write_text("steps:\n  - id: build\n    uses: bad\n")
        self.assertEqual(security.matching_lines(before, after)[2], 3)
        after.write_text("steps:\n  - id: other\n    uses: bad\n")
        self.assertNotIn(2, security.matching_lines(before, after))
        before.write_text("jobs:\n  id:\n    steps:\n      - uses: bad\n        id: build\n")
        after.write_text("jobs:\n  id:\n    steps:\n      - id: other\n        uses: bad\n")
        self.assertNotIn(4, security.matching_lines(before, after))
        after.write_text(after.read_text().replace("other", "build"))
        self.assertEqual(security.matching_lines(before, after)[4], 5)

    def test_quoted_fence_cannot_extend_code_into_an_inline_comment(self):
        for prefix in ("> ", "> > ", "  > "):
            for fence in ("~~~", "```"):
                lines = [fence, "`", fence, "text <!--", "[example](missing.md)", "-->", "`", "[doc](real.md)"]
                text = "\n".join(prefix + line for line in lines)
                self.assertEqual(list(brain.links("guide.md", text)), [(8, "real.md")])
        text = "> Show `<!--\n> here` and [doc](real.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(2, "real.md")])

    def test_inline_comment_cannot_close_in_an_html_block(self):
        for tag in ("div", "details", "pre", "SCRIPT"):
            text = f"Text <!-- [visible](missing.md)\n<{tag}>\n-->"
            self.assertEqual(list(brain.links("guide.md", text)), [(1, "missing.md")])
        text = "Text <!-- [hidden](ignored.md)\n<span> --> [visible](real.md)"
        self.assertEqual(list(brain.links("guide.md", text)), [(2, "real.md")])

    def test_aligned_workflow_sequence_keeps_its_steps_parent(self):
        import security
        before, after = Path("before"), Path("after")
        before.write_text("steps:\n- run: ok\n- uses: bad\nenv:\n  name: value\n")
        after.write_text("steps:\n- run: ok\n- id: build\n  uses: bad\nenv:\n  name: value\n")
        self.assertEqual(security.matching_lines(before, after)[3], 4)
        self.assertEqual(security.matching_lines(after, before)[4], 3)
        self.assertEqual(list(security.workflow_lines(after))[-2][0], ((0, b"env:"),))
        before.write_text(after.read_text().replace("build", "other"))
        self.assertNotIn(4, security.matching_lines(before, after))

    def test_comments_on_steps_do_not_move_aligned_diagnostics(self):
        import security
        before, after = Path("before"), Path("after")
        before.write_text("steps:\n- id: compile\n  run: bad\n")
        for key in ("steps: # build", "steps:  ", "steps:\t# note"):
            after.write_text(before.read_text().replace("steps:", key))
            self.assertEqual(security.matching_lines(before, after)[3], 3)

    def test_inline_tags_and_uri_autolinks_do_not_contribute_links(self):
        text = 'See <span title="[example](missing.md)">[text](ok.md)</span> <https://example/[foo](bad.md)>'
        self.assertEqual(list(brain.links("doc.md", text)), [(1, "ok.md")])
        self.assertEqual(list(brain.links("doc.md", "[a](<file.md>)")), [(1, "file.md")])

    def test_nonbreaking_space_does_not_open_an_html_block(self):
        text = "<div\u00a0>\n[bad](missing.md)\n\n"
        self.assertEqual(list(brain.links("doc.md", text)), [(2, "missing.md")])

    def test_code_in_reference_labels_folds_case_only_for_lookup(self):
        text = "[API][`Foo`]\n\n[`foo`]: API.md"
        self.assertEqual(list(brain.links("doc.md", text)), [(1, "API.md")])

    def test_document_read_error_includes_cause(self):
        Path("invalid.md").write_bytes(b"\xff")
        with self.assertRaisesRegex(SystemExit, "invalid.md: cannot read document: .*decode"):
            brain.read_document("invalid.md")

    def test_quoted_steps_preserve_id_matching(self):
        import security
        before, after = Path("before"), Path("after")
        for key in ('"steps"', "'steps'"):
            before.write_text(f"{key}: # job steps\n- run: bad\n")
            after.write_text(f"{key}:\n- id: build\n  run: bad\n")
            self.assertEqual(security.matching_lines(before, after)[2], 3)
            before.write_text(after.read_text().replace("build", "other"))
            self.assertNotIn(3, security.matching_lines(before, after))

    def test_invalid_closing_tag_does_not_hide_links(self):
        text = 'See </span title="[guide](missing.md)">'
        self.assertEqual(list(brain.links("doc.md", text)), [(1, "missing.md")])

    def test_unique_unnamed_action_survives_unrelated_step_edits(self):
        import security
        before, after = Path("before"), Path("after")
        step = "  - uses: owner/action@v1\n    with:\n      input: bad\n"
        edited = step.replace("    with:", "    continue-on-error: true\n    with:")
        before.write_text("steps:\n" + step)
        after.write_text("steps:\n" + edited)
        self.assertEqual(security.matching_lines(before, after)[4], 5)
        after.write_text("steps:\n" + edited * 2)
        self.assertNotIn(4, security.matching_lines(before, after))

    def test_trivy_follows_a_moved_lockfile_but_counts_copies(self):
        import json
        import security
        from unittest.mock import patch
        self.git("init", "-q")
        Path("Cargo.lock").write_text("package")
        self.git("add", "Cargo.lock")
        self.git("commit", "-m", "base")
        Path("app").mkdir()
        Path("Cargo.lock").rename("app/Cargo.lock")
        self.git("add", "-A", "--", "Cargo.lock", "app")
        self.git("commit", "-m", "move")
        finding = {"VulnerabilityID": "CVE-fixture", "PkgName": "demo", "InstalledVersion": "1"}
        def report(command, cwd, stderr):
            self.assertEqual(stderr, subprocess.DEVNULL)
            return json.dumps({"Results": [
                {"Target": path.relative_to(cwd).as_posix(), "Vulnerabilities": [finding]}
                for path in cwd.rglob("Cargo.lock")
            ]})
        original = subprocess.check_output
        def run(command, *args, **kwargs):
            if command[0] == "trivy":
                return report(command, **kwargs)
            return original(command, *args, **kwargs)
        with patch.object(subprocess, "check_output", run):
            self.assertEqual(security.compare("HEAD^"), ({}, 1))
            Path("Cargo.lock").write_text("package")
            self.git("add", "Cargo.lock")
            self.git("commit", "-m", "copy")
            self.assertEqual(security.compare("HEAD^"), ({("Cargo.lock", "CVE-fixture", "demo@1"): 1}, 1))

    def test_action_match_does_not_displace_timeout_matching(self):
        import security
        before, after = Path("before"), Path("after")
        step = "  - uses: owner/action@v1\n    timeout-minutes: 2\n    with:\n      input: bad\n"
        before.write_text("steps:\n" + step)
        after.write_text("steps:\n" + step.replace("- uses:", "- name: run\n    uses:").replace("minutes: 2", "minutes: 3"))
        self.assertEqual(security.matching_lines(before, after)[5], 6)
        self.assertEqual(security.matching_lines(after, before)[6], 5)

    def test_action_matching_preserves_quoted_step_identities(self):
        import security
        before, after = Path("before"), Path("after")
        for quote in ("'", '"'):
            step = f"steps:\n  - {quote}id{quote}: first\n    uses: owner/action@v1\n"
            before.write_text(step)
            after.write_text(step.replace("first", "second"))
            self.assertNotIn(3, security.matching_lines(before, after))
            named = step.replace("id", "name")
            before.write_text(named)
            after.write_text(named.replace("first", "second") + "    continue-on-error: true\n")
            self.assertNotIn(3, security.matching_lines(before, after))

    def test_complete_html_tags_only_open_blocks_outside_paragraphs(self):
        for tag in ("<span>", "</span>", '<custom-tag title="a > b">'):
            text = f"\n{tag}\n[hidden](a.md)\n\n[shown](b.md)"
            self.assertEqual(list(brain.links("doc.md", text)), [(5, "b.md")])
            text = f"paragraph\n{tag}\n[shown](a.md)"
            self.assertEqual(list(brain.links("doc.md", text)), [(3, "a.md")])
        self.assertEqual(list(brain.links("doc.md", "<https://a.org>\n[shown](a.md)")), [(2, "a.md")])

    def test_planned_marker_in_an_attribute_is_not_visible(self):
        self.assertFalse(brain.planned_title('<span title="Feature (Planned) preview">Feature</span>'))
        self.assertTrue(brain.planned_title("Feature <em>(Planned)</em>"))

    def test_document_aliases_require_the_entire_chain_in_git(self):
        self.git("init", "-q")
        self.brain_index()
        Path(".gitignore").write_text("private/\n")
        Path("private").mkdir()
        Path("private/text").touch()
        Path("private/map").write_text('{"brain/BRAIN.md":["AGENTS.md"]}')
        Path("private/hop").symlink_to("../brain/BRAIN.md")
        Path("AGENTS.md").symlink_to("private/text")
        Path("brain/impact.json").symlink_to("../private/map")
        self.git("add", ".")
        for path, target in (("brain/impact.json", "private/map"), ("AGENTS.md", "private/text"), ("AGENTS.md", "private/hop")):
            if target == "private/hop":
                Path(path).unlink()
                Path(path).symlink_to(target)
            result = subprocess.run([sys.executable, ".repo/brain.py"], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(f"{path}: unavailable in a clean checkout", result.stderr)
            self.git("add", "-f", target)
        subprocess.run([sys.executable, ".repo/brain.py"], check=True)

    @unittest.skipIf(os.name == "nt", "Windows does not support control characters in file names")
    def test_inventory_preserves_carriage_returns(self):
        self.git("init", "-q")
        Path("AGENTS.md").touch()
        Path("brain/impact.json").write_text('{"brain/BRAIN.md":["AGENTS.md"]}')
        Path("brain/BRAIN.md").write_text("[page](a%0Db.md)")
        Path("brain/a\rb.md").write_text("[bad](missing.md)")
        self.git("add", ".")
        result = subprocess.run([sys.executable, ".repo/brain.py"], capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"brain/a\rb.md:1 missing brain/missing.md", result.stderr)

    def test_actionlint_tracks_reindented_steps_and_relative_columns(self):
        import security
        current = Path("current")
        current.mkdir()
        path = Path("ci.yml")
        workflow = "jobs:\n  build:\n    steps:\n"
        step = "    - name: Example\n      run: bad\n"
        path.write_text(workflow + step)
        target = current / path
        target.write_text(workflow + "".join("  " + line for line in step.splitlines(True)))
        diagnostic = dict(filepath=str(path), line=5, column=12, kind="syntax", message="bad")
        before = list(security.lint_findings(self.root, [diagnostic], current))
        after = list(security.lint_findings(current, [dict(diagnostic, column=14)]))
        self.assertEqual(before, after)
        target.write_text(target.read_text().replace("build:", "other:"))
        self.assertFalse(list(security.lint_findings(self.root, [diagnostic], current)))

    def test_map_alias_cannot_depend_on_an_empty_directory(self):
        self.git("init", "-q")
        Path("AGENTS.md").touch()
        Path("brain/scratch").mkdir(parents=True)
        self.brain_index()
        Path("brain/map.json").write_text('{"brain/BRAIN.md":["AGENTS.md"]}')
        Path("brain/impact.json").symlink_to("scratch/../map.json")
        self.git("add", ".")
        command = [sys.executable, ".repo/brain.py"]
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("brain/impact.json: unavailable in a clean checkout", result.stderr)
        Path("brain/scratch/keep").touch()
        self.git("add", "brain/scratch/keep")
        subprocess.run(command, check=True)

    def test_duplicate_step_names_allow_unique_timeout_only_matches(self):
        import security
        before, after = Path("before"), Path("after")
        step = "  - name: Test\n    run: {}\n"
        first, second = step.format("bad"), step.format("other")
        before.write_text("steps:\n" + first + second)
        after.write_text("steps:\n" + first.replace("    run:", "    timeout-minutes: 2\n    run:") + second)
        self.assertEqual(security.matching_lines(before, after)[3], 4)
        after.write_text("steps:\n" + first.replace("    run:", "    timeout-minutes: 2\n    run:") * 2)
        self.assertNotIn(3, security.matching_lines(before, after))

    def test_code_markers_inside_literal_tags_cannot_open_code(self):
        for text in ('<span title="`"> [src](missing.md) <span title="`">',
                     '<span title="[x](a`b)">[real](missing.md)</span> and `code`'):
            self.assertEqual(list(brain.links("doc.md", text)), [(1, "missing.md")])
        text = '`<span title="x"> [hidden](x.md)\n</span>` [shown](y.md)'
        self.assertEqual(list(brain.links("doc.md", text)), [(2, "y.md")])

    def test_inline_comments_continue_lazily_but_not_across_blocks(self):
        for prefix in ("- > a <!--", "> a <!--"):
            for indent in ("", "  "):
                text = prefix + "\n" + indent + "[hidden](x.md) --> [shown](y.md)"
                self.assertEqual(list(brain.links("doc.md", text)), [(2, "y.md")])
            for separator in ("\n\n", "\n## ", "\n- "):
                text = prefix + separator + "[shown](y.md) -->"
                self.assertEqual(list(brain.links("doc.md", text)), [(1 + separator.count("\n"), "y.md")])

    def test_quoted_heading_ends_inline_comments(self):
        for prefix in ("> # Heading", "- > ## Heading", "# Heading"):
            text = prefix + " <!--\n[shown](missing.md) -->"
            self.assertEqual(list(brain.links("doc.md", text)), [(2, "missing.md")])

    def test_nested_quote_can_omit_an_inner_marker(self):
        for prefix in ("", "> ", "> > "):
            text = "> > text <!--\n" + prefix + "[hidden](x.md) --> [shown](y.md)"
            self.assertEqual(list(brain.links("doc.md", text)), [(2, "y.md")])

    def test_bare_destinations_cannot_escape_spaces(self):
        self.assertEqual(list(brain.links("doc.md", r"[bad](my\ file.md)")), [])
        for dest in ("my%20file.md", "<my file.md>"):
            self.assertEqual(list(brain.links("doc.md", f"[ok]({dest})")), [(1, "my file.md")])
        self.assertEqual(list(brain.links("doc.md", r"[ok](a\(b\).md)")), [(1, "a(b).md")])

    def test_first_field_can_move_under_a_named_step_with_a_stable_id(self):
        import security
        before, after = Path("before"), Path("after")
        before.write_text("steps:\n  - run: bad\n    id: build\n")
        after.write_text("steps:\n  - name: Build\n    run: bad\n    id: build\n")
        self.assertEqual(security.matching_lines(before, after)[2], 3)
        self.assertEqual(security.matching_lines(after, before)[3], 2)
        after.write_text(after.read_text().replace("id: build", "id: another"))
        self.assertNotIn(2, security.matching_lines(before, after))

    def test_gate_rejects_an_implicit_fork_head(self):
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-m", "branch tip")
        self.git("update-ref", "refs/remotes/origin/master", "HEAD")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/master")
        env = os.environ.copy()
        env.pop("BASE_REF", None)
        result = subprocess.run(["mise-tasks/gate"], capture_output=True, text=True, env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no branch changes", result.stderr)
        self.assertIn("BASE_REF", result.stderr)

    def test_html_instructions_declarations_and_cdata_end_at_their_delimiter(self):
        for start, close in (("<?example", "?>"), ("<!DOCTYPE html", ">"), ("<![CDATA[", "]]>")):
            for prefix in ("", "> "):
                text = "\n".join(prefix + s for s in (start, "", "[raw](missing.md)", close + " [raw](bad.md)",
                                                     "[real](ok.md)"))
                self.assertEqual(list(brain.links("guide.md", text)), [(5, "ok.md")])
            text = start + close + " [raw](missing.md)\n[shown](ok.md)"
            self.assertEqual(list(brain.links("guide.md", text)), [(2, "ok.md")])
            text = "Text <!-- [real](ok.md)\n" + start + "\n-->\n" + close
            self.assertEqual(list(brain.links("guide.md", text)), [(1, "ok.md")])
        self.assertEqual(list(brain.links("guide.md", "<?example\n[example](missing.md)\n?>")), [])
        self.assertEqual(list(brain.links("guide.md", "<!foo\n[real](ok.md)")), [(2, "ok.md")])

    def test_raw_directives_and_standalone_tags_cannot_provide_sources(self):
        Path("AGENTS.md").touch()
        Path("brain/features").mkdir(parents=True)
        Path("brain/BRAIN.md").write_text("[Feature](features/example.md)")
        doc = Path("brain/features/example.md")
        files = {"AGENTS.md", "brain/BRAIN.md", str(doc)}
        for start, close in (("<?example", "?>"), ("<!DOCTYPE html", ">"), ("<![CDATA[", "]]>"), ("<span>", "</span>")):
            doc.write_text(f"# Example\n\n## Sources\n\n{start}\n[src](../../AGENTS.md)\n{close}")
            self.assertEqual(brain.validate(files, {str(doc): ["AGENTS.md"]}), [f"{doc} needs a source link"])

    def test_anonymous_script_matches_only_unique_unchanged_lines(self):
        import security
        before, after = Path("before"), Path("after")
        for marker in ("|", ">-", "|+"):
            step = f"  - run: {marker}\n      echo bad\n"
            edited = step + "      echo added\n"
            before.write_text("steps:\n" + step)
            after.write_text("steps:\n" + edited)
            self.assertEqual(security.matching_lines(before, after)[3], 3)
            self.assertNotIn(4, security.matching_lines(after, before))
            after.write_text("steps:\n" + edited * 2)
            self.assertNotIn(3, security.matching_lines(before, after))
            self.assertNotIn(3, security.matching_lines(after, before))
            after.write_text("steps:\n" + edited.replace("echo added", "echo bad"))
            self.assertNotIn(3, security.matching_lines(before, after))
            after.write_text("steps:\n" + edited + "    shell: bash\n")
            self.assertNotIn(3, security.matching_lines(before, after))

    def test_repeated_commands_preserve_script_order(self):
        import security
        before, after = Path("before"), Path("after")
        before.write_text("steps:\n  - run: |\n      A\n      B\n      A\n")
        after.write_text("steps:\n  - run: |\n      A\n      A\n      B\n")
        self.assertNotIn(4, security.matching_lines(before, after))
        after.write_text("steps:\n  - run: |\n      A\n      extra\n      B\n      A\n")
        self.assertEqual(security.matching_lines(before, after)[4], 5)

    def test_literal_comment_openers_in_tag_attributes(self):
        for attr in ('title="<!--"', "title='<!-- example'"):
            text = f"<span {attr}>[bad](missing.md)</span> <!-- [hidden](ignored.md) -->"
            self.assertEqual(list(brain.links("guide.md", text)), [(1, "missing.md")])

    def test_dot_suffix_requires_a_directory_after_decoding(self):
        Path("existing-file.md").touch()
        Path("folder").mkdir()
        for suffix in ("/.", "/%2E", "%2F.", "/./.", "/"):
            errors = []
            text = f"[bad](existing-file.md{suffix}) [ok](folder{suffix})"
            self.assertEqual(list(brain.links("guide.md", text, errors=errors)), [(1, "folder")])
            self.assertEqual(errors, ["guide.md:1 not a directory existing-file.md"])

    def test_step_id_and_timeout_can_change_together(self):
        import security
        before, after = Path("ci.yml"), Path("new/ci.yml")
        after.parent.mkdir()
        original = "  - run: bad\n"
        edited = "  - id: build\n    timeout-minutes: 10\n    run: bad\n"
        before.write_text("steps:\n" + original)
        after.write_text("steps:\n" + edited)
        diagnostic = dict(filepath="ci.yml", line=2, column=10, kind="syntax", message="bad")
        self.assertEqual(list(security.lint_findings(self.root, [diagnostic], after.parent)),
                         [("ci.yml:4:10", "actionlint/syntax", "bad")])
        self.assertEqual(security.matching_lines(after, before)[4], 2)
        for key in ('"timeout-minutes"', "'timeout-minutes'"):
            after.write_text("steps:\n" + edited.replace("timeout-minutes", key))
            self.assertEqual(security.matching_lines(before, after)[2], 4)
            self.assertEqual(security.matching_lines(after, before)[4], 2)
        after.write_text("steps:\n" + edited)
        before.write_text("steps:\n" + original * 2)
        self.assertNotIn(4, security.matching_lines(after, before))
        before.write_text("steps:\n  - id: another\n    run: bad\n")
        self.assertNotIn(3, security.matching_lines(before, after))
        before.write_text("steps:\n  - run: bad\n    shell: bash\n")
        self.assertNotIn(2, security.matching_lines(before, after))

    def test_gate_compares_diverged_default_and_explicit_targets(self):
        self.git("init", "-q")
        self.git("commit", "--allow-empty", "-m", "root")
        base = self.git("rev-parse", "HEAD")
        upstream = self.git("commit-tree", "HEAD^{tree}", "-p", base, "-m", "upstream")
        self.git("update-ref", "refs/remotes/origin/master", upstream)
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/master")
        for stub in ("mise", ".repo/test", ".repo/scan"):
            Path(stub).write_text('#!/bin/sh\necho "$0" "$@"\n')
            Path(stub).chmod(0o755)
        Path(".repo/decisions.py").write_text("")
        Path(".repo/reviewers.py").write_text("")
        Path(".repo/brain.py").write_text("import sys\nprint(*sys.argv)")
        self.git("add", ".")
        self.git("commit", "-m", "topic")
        env = dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}")
        env.pop("BASE_REF", None)
        for override in (False, True):
            if override:
                self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/other")
                env["BASE_REF"] = "origin/master"
            result = subprocess.run(["mise-tasks/gate"], capture_output=True, text=True, env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines()[-2:], [f".repo/brain.py --base {base}", f".repo/scan --base {base}"])

    def test_lazy_quotes_preserve_link_text_until_a_new_block(self):
        for text in ("> [read\nmore](missing.md)", "> > [read\n> more](missing.md)"):
            self.assertEqual(list(brain.links("guide.md", text)), [(2, "missing.md")])
        for prefix in ("\n", "## ", "- ", "> > "):
            self.assertFalse(list(brain.links("guide.md", "> [read\n" + prefix + "more](missing.md)")))

    def test_git_document_inventory_and_page_explanations(self):
        self.git("init", "-q")
        self.git("config", "core.filemode", "true")
        Path("AGENTS.md").touch()
        Path("src").mkdir()
        Path("src/lib.rs").touch()
        self.brain_index("[A](a.md) [B](b.md)")
        for name in ("a", "b"):
            Path(f"brain/{name}.md").write_text("# Page\n\n## Sources\n[impl](../src/lib.rs)")
        Path("brain/impact.json").write_text('{"brain/a.md":["src/*"], "brain/b.md":["src/*"]}')
        self.git("add", ".")
        self.git("commit", "-m", "root")
        base = self.git("rev-parse", "HEAD")

        def validate():
            return subprocess.run([sys.executable, ".repo/brain.py", "--base", base], capture_output=True, text=True)

        Path("src/lib.rs").write_text("v2")
        Path("brain/b.md").chmod(0o755)
        self.git("commit", "-am", "second", "-m", "Brain-unchanged: brain/a.md | internal")
        result = validate()
        self.assertIn("affects brain/b.md", result.stderr)
        self.assertNotIn("affects brain/a.md", result.stderr)
        self.git("commit", "--allow-empty", "-m", "explain", "-m", "Brain-unchanged: brain/b.md | internal")
        result = validate()
        self.assertEqual(result.returncode, 0, result.stderr)
        Path("src/lib.rs").write_text("v3")
        self.git("commit", "-am", "third")
        result = validate()
        for name in ("a", "b"):
            self.assertIn(f"affects brain/{name}.md", result.stderr)

    def test_dangling_unlinked_page_fails_inventory(self):
        self.git("init", "-q")
        Path("AGENTS.md").touch()
        Path("brain/BRAIN.md").write_text("Index")
        Path("brain/impact.json").write_text('{"brain/BRAIN.md":["AGENTS.md"]}')
        Path("brain/orphan.md").symlink_to("missing.md")
        self.git("add", ".")
        self.git("commit", "-m", "root")
        result = subprocess.run([sys.executable, ".repo/brain.py"], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("brain/orphan.md", result.stderr)

    def test_standalone_step_marker_keeps_diagnostics_with_their_id(self):
        import security
        before, after = Path("before"), Path("after")
        for marker in ("-", "-   ", "- # first field follows"):
            for spaces in (2, 4):
                def workflow(first, second):
                    text = "jobs:\n  build:\n    steps:\n"
                    for name, run in (("one", first), ("two", second)):
                        pad = " " * (6 + spaces)
                        text += f"      {marker}\n{pad}id: {name}\n{pad}run: {run}\n"
                    return text

                before.write_text(workflow("flagged", "ok"))
                after.write_text(workflow("ok", "flagged"))
                self.assertNotIn(6, security.matching_lines(before, after))
                after.write_text(workflow("flagged", "edited"))
                self.assertEqual(security.matching_lines(before, after)[6], 6)

    def test_explicit_step_ids_with_spaces_are_distinct(self):
        import security
        before, after = Path("before"), Path("after")
        for field in ("id ", "'id' ", '"id"\t'):
            text = f"jobs:\n  main:\n    steps:\n      - {field}: a\n        uses: owner/action@v1\n"
            before.write_text(text)
            after.write_text(text.replace(": a\n", ": b\n"))
            self.assertNotIn(5, security.matching_lines(before, after))

    def test_named_script_and_indented_job_retain_diagnostics(self):
        import security
        before, after = Path("before"), Path("after")
        prefix = "jobs:\n  main:\n    runs-on: ubuntu-latest\n    steps:\n"
        script = "      - run: |\n          echo bad\n"
        before.write_text(prefix + script)
        after.write_text(prefix + script.replace("- run", "- name: Demo\n        run"))
        self.assertEqual(security.matching_lines(before, after)[6], 7)
        self.assertEqual(security.matching_lines(after, before)[7], 6)
        before.write_text(prefix + "      - run: echo bad\n")
        after.write_text(before.read_text().replace("\n    ", "\n      "))
        self.assertEqual(security.matching_lines(before, after)[5], 5)
        after.write_text(after.read_text().replace("main:", "other:"))
        self.assertNotIn(5, security.matching_lines(before, after))

    def test_only_known_incomplete_scans_are_advisory(self):
        import json
        import security
        timeout = {"type": "Timeout", "level": "warn", "code": 2, "path": "big.rs",
                   "rule_id": "shell", "message": "PRIVATE_LITERAL"}
        partial = dict(timeout, type=["PartialParsing", [{"text": "PRIVATE_LITERAL"}]], code=3)
        fatal = dict(timeout, type="RuleParseError", level="error")
        finding = {"check_id": "tls", "path": "lib.rs", "start": {"line": 2, "col": 9}}
        cases = [
            (2, [timeout], [], False), (3, [partial], [], False),
            (3, [dict(partial, type="ParseError", spans=[{}])], [], False),
            (2, [timeout, partial], [], False), (2, [timeout], [finding], True),
            (1, [timeout], [], True), (2, [], [], True), (7, [timeout], [], True),
            (2, [timeout, fatal], [], True), (0, [fatal], [], True),
            (2, [dict(timeout, level="error")], [], True),
            (3, [dict(partial, type="ParseError")], [], True),
        ]
        for status, errors, results, expected in cases:
            report = subprocess.CompletedProcess([], status, json.dumps({"errors": errors, "results": results}))
            with self.subTest(status=status, errors=errors), contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(security.semgrep_report(report), expected)
                self.assertNotIn("PRIVATE_LITERAL", out.getvalue())
                if not expected:
                    self.assertIn("incomplete scan", out.getvalue())
                    self.assertIn("big.rs", out.getvalue())

    def test_ignore_only_root_fingerprint_lines(self):
        import re
        import tomllib
        config = tomllib.loads(Path(".repo/betterleaks.toml").read_text())
        self.assertTrue(config["extend"]["useDefault"])
        rule, = config["allowlists"]
        self.assertEqual(rule["condition"], "AND")
        self.assertEqual(rule["regexTarget"], "line")
        path, = rule["paths"]
        line, = rule["regexes"]
        self.assertTrue(re.search(path, ".betterleaksignore"))
        for name in ("sub/.betterleaksignore", ".betterleaksignore.bak", "source.rs"):
            self.assertFalse(re.search(path, name))
        fingerprint = "a" * 40 + ":src/app.rs:generic-password:30641"
        self.assertTrue(re.search(line, fingerprint + "\n"))
        for text in ("password:30641", "prefix " + fingerprint, fingerprint + " extra"):
            self.assertFalse(re.search(line, text))

    def test_semgrep_reports_metadata_only(self):
        import security
        import json
        result = {"check_id": "bad-tls", "path": "app.py", "start": {"line": 2, "col": 9},
                  "extra": {"lines": "PRIVATE_LITERAL"}}
        for status in (0, 1, 2):
            report = subprocess.CompletedProcess([], status, json.dumps({"results": [result]}), "PRIVATE_LITERAL")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertTrue(security.semgrep_report(report))
            self.assertIn('app.py":2:9', out.getvalue())
            self.assertIn('bad-tls', out.getvalue())
            self.assertNotIn("PRIVATE_LITERAL", out.getvalue())
        with self.assertRaisesRegex(SystemExit, "Invalid Semgrep output"):
            security.semgrep_report(subprocess.CompletedProcess([], 0, b"bad"))

    def test_zizmor_reports_one_based_occurrences(self):
        import security
        from unittest.mock import patch
        import json
        path = ".github/workflows/test.yml"
        def snapshot(ref, root):
            (root / path).parent.mkdir(parents=True)
            (root / path).write_text("a\nb\nc\n")
        def finding(row):
            return {"ident": "unsafe", "locations": [{
                "symbolic": {"kind": "Primary", "route": {"route": []}, "key": {"Local": {"verbatim_path": path}}},
                "concrete": {"feature": "same", "location": {"start_point": {"row": row, "column": 4}}},
            }]}
        with patch.object(security, "snapshot", snapshot), patch.object(
            security, "git_renames", return_value=[]
        ), patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"[]")), patch.object(
            subprocess, "check_output", side_effect=[b"[]", b"{}", json.dumps([finding(1), finding(2)]), b"{}"]
        ):
            added, existing = security.compare("base")
            self.assertEqual(existing, 0)
            self.assertEqual({key[0] for key in added}, {path + ":2:5", path + ":3:5"})

    def test_scanner_cache_uses_the_wrapper_pins_and_only_trusted_writes(self):
        workflow = Path(".github/workflows/baseline.yml").read_text()
        tools = Path(".repo/scan").read_text().split("exec mise x ")[1].split(" -- ")[0]
        self.assertIn("install: true\n", workflow)
        self.assertIn(f"install_args: {tools}\n", workflow)
        self.assertRegex(tools, r"(?:^| )uv@\d+\.\d+\.\d+(?: |$)")
        self.assertIn("pipx:semgrep@", tools)
        self.assertIn("hashFiles('.repo/scan')", workflow)
        self.assertIn("cache_save: ${{ github.event_name != 'pull_request' && github.ref_name == github.event.repository.default_branch }}", workflow)
