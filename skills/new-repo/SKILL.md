---
name: new-repo
description: Set up a personal project or audit and upgrade its shared repository baseline. Covers stack checks, coverage, security, agent guidance, brain maintenance, skills, hosting, mirrors and release policy.
---

# Repository setup

Read `~/.config/skills/new-repo/config.md` for ownership, hosts, identity,
stack examples, coverage, licensing, roadmap and memory settings. If absent,
offer the adjacent config.example.md. Keep private settings outside the repo.
Use the bundled baseline for shared policy. Consult siblings for stack-specific
build, packaging and distribution details only.

## Existing projects

Run the following from this skill directory against a dedicated worktree.
The first command reports drift and exits nonzero if changes are needed.

```sh
python3 scripts/baseline.py <repo>
python3 scripts/baseline.py <repo> --apply
```

The manifest tracks managed files and their hashes. Preserve any project
constraints in AGENTS.md or a linked guide before replacing old instructions.
For conflicts, preview with `--adopt`, inspect every affected file, then apply
with both flags only after reconciling local changes. Keep project-specific
checks and release policy local. Review the diff and run the project's gate.

### Optional grouped PR checks

For one Actions notification per PR run, provide a project-owned composite
action at `.github/actions/pr-test/action.yml`. It runs after checkout with
read-only contents access and a 25-minute job limit. The test job uses
Ubuntu 24.04 or the private repository's configured runner. Keep projects
that need a different runner, permissions or a matrix on the default layout.

Preview with `python3 scripts/baseline.py <repo> --group-pr-checks`, then
repeat with `--apply`. In the same change remove the PR trigger from the old
test workflow. Keep its push triggers and reuse the action there. Check that
`evidence.yml` is the only PR entry point for these checks and that
`compare`, `baseline` and `test` share a run ID. They run independently,
including when a draft becomes ready, and share cancellation on a new push.
Manual and weekly audits stay in `baseline.yml`. The combined run must
succeed for consumers that require a successful evidence workflow.

The manifest records the choice for future syncs. Use an updated copy of
this skill for grouped projects. To revert, sync with `--no-group-pr-checks`
and restore the project's PR test trigger together. Verify independent
publisher pins before enrolling a project that requires a baseline status.

## Keep projects aligned

The tracked template in the skills repository owns managed files. Edit it once,
test it, then update the installed skill and sync each approved worktree.
Use the [decision format](references/decisions.md) for every new rule. The
checks fail until every tracked file outside narrative Markdown is cited by an
active record, so seed the register from verified history first. Move numbered
entries from a legacy brain/decisions.md under their numbers, give the rest new
records, update every citation and delete the file. Link
`brain/decisions/README.md` from brain/BRAIN.md and add the decision
instructions to AGENTS.md. Use `mise run decision new <slug>` or append `--adr`.
Preserve historical IDs and OpenSpec links. Use `mise run decision index` to
list decisions by date.

For a fleet with an inventory, compare the installed copy, project files and
tool versions from the skills checkout with
`python3 skills/new-repo/scripts/fleet.py fleet.json --root ~/repos --installed ~/.agents/skills/new-repo`.
Local runs also execute the template's decision audit in each checkout, which
catches uncited files and guidance pointing at retired registers.
Add `--worktree chore/repo-baseline` for the rollout branches. Use `--remote`
instead of `--root` for a read-only check of public default branches.
Register public projects and intentional tool pins in fleet.json after review.
Keep private projects in `~/.local/share/skills/new-repo/fleet.private.json`
outside version control with mode 0600. Wrap the same mapping in a single
`private` key. For local checks pass that file instead of fleet.json or pass
both files before `--root`. Local output names the projects. The checker
rejects private inventories with `--remote`.
The local manifest verifies one installed version. The scheduled fleet check
also catches an intact but outdated version. Never overwrite local exceptions
or regenerate independent trust pins just to clear a failing check.

## New projects

Confirm the design, available name on the configured hosts and registries,
stack, layout, family, visibility, licence, distribution and initial scope.
Ask only for unresolved decisions. Read the configured memories. Use layered
green commits, the configured branch and identity, and branches within the
reviewer limits.

1. Initialize the project, licence, ignores, pinned tools, locked dependencies
   and a compiling skeleton with a meaningful test. Include Worktrunk settings
   only where ignored inputs are needed.
2. Add the stack's CI with read-only permissions, actions pinned by SHA,
   checkout credentials disabled and all supported targets. Enforce the
   configured line coverage floor from the first push, excluding only test
   infrastructure. Include local coverage summary and check commands.
3. Create project-owned files as described below. Install the bundled files
   with `python3 scripts/baseline.py <repo> --apply`. Review the generated
   GitHub workflow against the configured CI host, runner and trust boundary.
   For a private repo with its own runner, set the Actions variable
   `PRIVATE_RUNNER` to a JSON list of labels, for example
   `gh variable set PRIVATE_RUNNER -b '["self-hosted", "my-runner"]'`. The
   managed workflows then run there. Public repos stay on GitHub's runners.
   Complete the first decision records before checking.
4. Write README, ROADMAP, TODO, CHANGELOG with Unreleased and the root SVG
   icon. Follow the configured roadmap format and get the icon approved.
5. Check links and run the local checks. Before origin exists use
   `mise run check`, `.repo/test` and `mise run audit` on committed history.
   On a feature branch, fetch the PR target branch and pass its remote-tracking
   ref to the gate. For a PR targeting `master` on `origin`, run
   `git fetch origin master` and `BASE_REF=origin/master mise run gate`.
   The branch gate rejects an empty range. On a fork, fetch the upstream
   target and set `BASE_REF` to that ref. Use `mise run audit` for a full
   scan when there are no branch changes.
6. For authorized publication follow [hosts and mirrors](references/hosts.md).
   Confirm the default branch SHA on each host and check CI. Update configured
   memories and report the URLs, identity, visibility, checks, coverage,
   commit layers and anything deferred.

## Project-owned files

- Keep AGENTS.md concise. Link the brain, identify invariants, the test
  environment, target repository, reviewer policy, merge strategy and release
  constraints. The managed CLAUDE.md imports it.
- Write brain/BRAIN.md as a question index. Link architecture, features,
  the [decision register](references/decisions.md) and glossary. Link every page from the index tree. End each
  architecture and feature leaf with `## Sources` linking real tracked files.
  Mark planned leaves with `(Planned)` in the title and cite their milestone.
  For a versioned cross-project contract, consider OpenSpec and link the
  canonical spec from the brain. Keep behavioural tests authoritative.
- Map important contracts in brain/impact.json, for example
  `{"brain/architecture/api.md": ["src/api/*.rs"]}`. Patterns are repository
  relative. A mapped change needs the affected page updated or a reason in
  the commit body using `Brain-unchanged: brain/architecture/api.md | reason`.
  Renew the reason if mapped files differ at the final revision.
- List the project's automated reviewers in `.repo/reviewers.json` with the
  most files each one accepts, for example `{"ocr": 30, "coderabbit": 149}`.
  Leave out reviewers the project does not use. CodeRabbit counts every changed
  file. OCR counts the files it would review. The hosted runner's own limit is
  30. The gate rejects a branch over either limit. Link the file from AGENTS.md
  instead of repeating the numbers.
- Provide executable `.repo/lint` and `.repo/test` for the stack. The first
  checks formatting, types and lints. The second runs tests and coverage.
  Document prerequisites. Keep platform-only checks in CI.
- Write the project-specific `.claude/skills/release/SKILL.md`. Its release
  commit cites the project's release bump record (see
  [Release commits](references/decisions.md#release-commits)). Link brain
  and release into `.agents/skills/` with relative symlinks.
  Where the host forbids symlinks, use short Markdown entry points that link
  to the canonical skill. Omarchy validates the entire plugin tree.
  Use hosted OCR only where enrolled. Otherwise use one approved local review.
  Limit OCR attempts to two per PR. Continue fixing verified defects,
  including High and Critical findings after the final review. Respect shared slots.
- After initial publication, require a topic branch and ready PR or MR for
  every hosted change. Never deliver by direct default-branch push. Follow
  the shared babysit-pr skill for branch preparation, mirror integration,
  PR delivery and verification of fixes after the review cap.
  Retire the duplicate feature-treatment skill and alias on migration after
  checking for local edits. Keep the project gate and review limits in AGENTS.md.
- Add a project-owned `.repo/scenario.py` for repeatable PR measurements and
  synthetic UI captures. Test both sides of the comparison. See the
  [workload contract](references/review.md). Never invent UI for a library.
- For personal GitHub repositories, follow [PR review artifacts](references/review.md).
  Record whether the private OCR publisher covers the repo. Verify enrollment
  before promising automatic reviews. Keep credentials outside public workflows.
- The bundled checks use Betterleaks, pinned local Semgrep rules, Trivy,
  actionlint and zizmor. Extend rules for the stack as needed. PRs check new
  findings using the proposed scripts and rules. Review changes to CI, scanners
  and policy separately before merging. Independent enforcement requires a
  protected check outside the PR. Full audits include history and a list of contracts to recheck.
  Investigate findings before suppressing any. Keep security jobs unprivileged.
  Review the runner choice for untrusted PRs. Keep repository credentials and
  release secrets out of the scan job.
