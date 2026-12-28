# skills

Agent skills I use every day with Claude Code, published for anyone to install.

## Install

With [`skills`](https://skills.sh):

```bash
npx skills add Arzaroth/skills                     # pick from the list
npx skills add Arzaroth/skills -s babysit-pr -g    # one skill, globally
```

## The skills

| Skill | What it does |
| --- | --- |
| [catch-up](skills/catch-up/SKILL.md) | Answers "where are we at?" or "what's left to do?" with verified progress, blockers and one next step. A status question alone leaves the work untouched. |
| [babysit-pr](skills/babysit-pr/SKILL.md) | Follows checks and reviews, stops when the target already solves the problem and rechecks both branches before reporting readiness or merging. |
| [address-review-findings](skills/address-review-findings/SKILL.md) | Verifies review findings, batches in-scope fixes and records how each fix was proven. Uses project policy to decide which regression tests to keep. |
| [merge-stack](skills/merge-stack/SKILL.md) | Merges a stack of dependent PRs bottom-up, each through babysit-pr, triaging every finding against the stack tip. Flips the project's squash setting for the run and restores it. |
| [rebase-and-adapt](skills/rebase-and-adapt/SKILL.md) | Checks what already landed and where responsibilities moved, then rebases the remaining work and adapts it to new callers. Protects each branch in a stack with its own remote lease. |
| [gh-release](skills/gh-release/SKILL.md) | Cuts a GitHub release: changelog, version bump (preferring the repo's own release task), tag, push, then watches the release workflow until the Release exists. |
| [docs-update](skills/docs-update/SKILL.md) | Checks whether the repo's own docs still describe the code after recent changes, and updates the stale ones. Its prose goes through the [`unslop`](https://github.com/cursor/plugins) skill. |
| [next-features](skills/next-features/SKILL.md) | Explores the project and proposes what to build next, including ideas not in the roadmap. |
| [render-plan](skills/render-plan/SKILL.md) | Renders a Claude Code plan (`~/.claude/plans/*.md`) as GFM in the reply when the client renders markdown, otherwise as a styled page: an Artifact when the tool exists, else standalone HTML opened in the browser. |
| [maintainability-review](skills/maintainability-review/SKILL.md) | Opt-in maintainability audit of a diff or subsystem, with concrete failure cases and simplification options. |
| [analyse-causes](skills/analyse-causes/SKILL.md) | Writes a ticket's root cause and fix into one tracker field and points the other analysis fields at it. Configurable. |
| [new-repo](skills/new-repo/SKILL.md) | Creates or upgrades a project using a versioned baseline, stack-specific CI, security checks, linked agent instructions, a maintained brain and configurable hosting. |
| [claude-artifact](skills/claude-artifact/SKILL.md) | Lists, reads, publishes and updates Claude HTML artifacts from any shell, and leaves deletion to a confirmation you type. Needs [Remuda](https://github.com/Arzaroth/remuda) 0.58.0 or later. |
| [time-tracking](skills/time-tracking/SKILL.md) | Reconstructs a timesheet for a date range from Claude Code session logs, shell history and browser history. Configurable. |

babysit-pr, address-review-findings and merge-stack work together: the last
two call babysit-pr's scripts, so install them side by side.

## Configuration

The configurable skills read `~/.config/skills/<skill>/config.md`. Each ships a
`config.example.md` to copy there and fill in; the skill stops and says so when
its config is missing. Keeping the config outside the skill directory means an
`npx skills update` never overwrites it.

## Shared repository checks

The [new-repo template](skills/new-repo/assets/baseline/) owns shared checks
and agent procedures. The [fleet inventory](fleet.json) records per-project
tool versions. Change shared files in the template, run the skill tests, then
preview each upgrade with `python3 skills/new-repo/scripts/baseline.py <repo>`.
Review any local exceptions before applying. Keep the independent OCR pins
under separate review.

Run the following from this checkout with Python 3.11 or newer.

```sh
python3 skills/new-repo/scripts/fleet.py fleet.json --root ~/repos --installed ~/.agents/skills/new-repo
python3 skills/new-repo/scripts/fleet.py fleet.json --remote
```

The [scheduled check](.github/workflows/fleet.yml) compares public default
branches weekly. It reads Git objects without executing project code. A missing
repository, stale manifest, changed mode or unexpected tool version fails the
check. It never pushes changes. See [decision records](skills/new-repo/references/decisions.md)
for how to document a version change and the reason for it.

### Private projects

Keep the private inventory outside version control, for example in
`~/.local/share/skills/new-repo/fleet.private.json` with mode `0600`. Wrap the
usual repository and tool mappings in a single `private` key.

```json
{
  "private": {
    "owner/service": { "node": "22" }
  }
}
```

Pass it alone to check private projects, or alongside the public inventory
to check both locally. Local output includes project names.

```sh
private=~/.local/share/skills/new-repo/fleet.private.json
python3 skills/new-repo/scripts/fleet.py "$private" --root ~/repos
python3 skills/new-repo/scripts/fleet.py fleet.json "$private" --root ~/repos
```

Each local project needs a distinct checkout name. The checker rejects
private inventories in `--remote` mode before contacting GitHub. The weekly
workflow reads only the committed public inventory.

## Credits

[catch-up](skills/catch-up/) is adapted from Theo Browne's
[tstack skill](https://github.com/t3dotgg/tstack/blob/2b470e969b7a34a56a1c602d30539fcecba0efa5/skills/catch-up/SKILL.md).
Its directory includes the original MIT licence and a notice.

[maintainability-review](skills/maintainability-review/)
is adapted from `thermo-nuclear-review` in Cursor's
[thermos plugin](https://github.com/cursor/plugins/tree/fd6dd6f7276956a532bb78a748a8d2818b6eb5f4/thermos),
MIT, Copyright (c) 2026 Cursor. Its directory carries the original licence and
a notice.

## Licence

MIT OR WTFPL, at your option (see [LICENSE](LICENSE)), except where a skill's
directory carries its own licence.
