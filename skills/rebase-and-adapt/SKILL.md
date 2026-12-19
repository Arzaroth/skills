---
name: rebase-and-adapt
description: "Bring an old branch or PR/MR up to date with its base without losing the point of it: first check whether the same work already landed (cherry-picked, reimplemented, superseded by another PR), then rebase what is still needed, then extend the branch's change to the code the base gained in the meantime - new call sites, new enum cases, new files following the old pattern. A clean rebase only proves git found no conflicting lines. Works on local branches, stacks, and GitHub (gh) / GitLab (glab) PRs. Use when asked to 'rebase this branch', 'rebase and adapt', 'bring this PR up to date', 'refresh this old MR', 'is this still needed', 'modernize this PR', or '/rebase-and-adapt'."
---

# rebase-and-adapt

A branch is a change applied to a snapshot of the codebase. While it waited,
the base moved: someone may have done the same work, done it differently, or
added code the branch would have changed had it existed then. `git rebase`
answers none of that. It replays lines; it does not replay intent.

This skill does three things, in order, and stops at the first one that says
"stop":

1. **Already landed?** Find what part of the work the base already has.
2. **Rebase** what is still needed onto the current base.
3. **Adapt** the change to everything the base gained since the branch forked.

## Guardrails

- Fetch first. The remote base, the branch's remote head, and any branch it
  stacks on or under. A stale local `main` makes every step below lie.
- Uncommitted changes in the current worktree belong to the user. If the tree is
  dirty or another session works there, do the job in a separate worktree (the
  repo's worktree tool if it has one, e.g. `wt switch`).
- Record both tips before rebasing. The original local tip anchors
  `range-diff` and recovery. The fetched remote tip guards the push.
- This skill authorises rebasing, adapting, and updating the branch. It does
  not authorise merging, closing the PR, retargeting its base, or posting
  comments. Ask for those.
- Never use bare `--force` or refresh a lease just to make a push succeed.
- Follow the repo's commit conventions (subject format, layering, sign-off) for
  any commit this skill creates.

## 0. Establish the intent

Resolve the target: a branch name, a PR/MR number or URL, or the current
branch. For a PR/MR, read it with `gh pr view` / `glab mr view`: title, body,
linked issue, base, head, review threads, checks. For a bare branch, read the
commit messages and any ticket ID in the branch name.

Set `BRANCH` to the local branch and `BASE_REF` to the actual target's
remote-tracking ref. For a stack, record each branch before moving any
of them. Stop on any failed fetch or lookup.

```bash
git fetch --all --prune
BASE=$(git rev-parse --verify "$BASE_REF^{commit}")
LOCAL_SHA=$(git rev-parse --verify "refs/heads/$BRANCH")
MB=$(git merge-base "$BASE" "$LOCAL_SHA")
git log --oneline "$MB..$LOCAL_SHA"
git log --oneline "$MB..$BASE" | wc -l
git diff --stat "$MB..$LOCAL_SHA"
```

For a published branch, set `HEAD_REMOTE` and `HEAD_BRANCH` to the source
repository and branch on the forge. A fork can have a different remote
from the target, and the local branch can have a different name.

```bash
HEAD_REF="refs/heads/$HEAD_BRANCH"
git fetch "$HEAD_REMOTE" "$HEAD_REF"
REMOTE_SHA=$(git rev-parse --verify 'FETCH_HEAD^{commit}')
git merge-base --is-ancestor "$REMOTE_SHA" "$LOCAL_SHA"
```

If the ancestry check fails, stop and account for the remote-only commits
before restarting. A lease alone would allow overwriting them. For a
local-only branch, skip the remote head check and leave it unpublished.

Write down, in one or two sentences, **what the branch is for** - the smallest
coherent goal, not a list of files. Every later judgment is against that goal.

Also list the branch's **change primitives**, the things step 3 will hunt for:

- symbols renamed, removed, or re-signatured (functions, methods, props,
  columns, config keys, routes, env vars, translation keys)
- conventions introduced or retired (a new helper replacing an inline pattern,
  a wrapper every call must go through, a new required field)
- closed sets extended (enum cases, union members, permission names,
  feature-flag lists, switch/match arms, registry entries)
- cross-cutting edits (every X now does Y: logging, auth check, tenancy filter,
  i18n, error handling)

If the branch is part of a stack, map the stack now (which branches sit on top
of it) so step 2 can carry them along.

## 1. Has the work already landed?

Check from cheapest to most expensive. Classify **each commit** of the branch,
not just the branch as a whole.

**Patch-identical.** Cherry-picks and re-applied patches:

```bash
git cherry -v $BASE <branch>     # "-" = an equivalent patch is already upstream
```

Rebase drops these silently anyway, which is exactly why you list them: the
report should say they were already there.

**Same goal, different patch.** The expensive and important case. For each
commit or primitive:

- `git log $MB..$BASE --oneline -- <paths the branch touches>` and read those
  commits' diffs, not their subjects.
- `git log $MB..$BASE -S'<symbol>'` / `-G'<regex>'` for the symbols the branch
  adds or removes. If the base already removed the thing the branch removes,
  or added the thing the branch adds, it landed.
- Search for the ticket ID and key phrases in base commit messages:
  `git log $MB..$BASE --grep='<ticket>' -i`.
- Search merged and open PRs/MRs on the forge for the same files, ticket, or
  problem: `gh pr list --state all --search '<terms>'`,
  `glab mr list --all --search '<terms>'`. An open competitor matters as much
  as a merged one.

**The behaviour, not the code.** Ask the questions a line diff cannot:

- Is the user-facing problem already solved, by any means?
- Was the code the branch edits deleted, moved, or deliberately simplified?
- Would landing the branch now restore an old behaviour, or create a second way
  to do the same thing?
- Did an API, schema, type, or dependency the branch relies on change shape?
- Did responsibility move to another layer or service? Trace who enforces
  the rule now. If replaying the branch would give two components authority
  over it, trim the duplicate or choose **REWORK**.
- Is the benefit still worth its maintenance cost?

Classify each commit as **landed** (drop it), **partially landed** (keep only
the remainder), **superseded** (the base solved it differently - drop it, or
rework onto the base's approach), or **still needed**.

### Pick a disposition before rebasing

- **ADAPT** - the goal still matters and the branch's approach still fits.
  Proceed to steps 2 and 3.
- **TRIM** - some commits landed or were superseded. Proceed with only the rest,
  and say which commits go and why (cite the base commit or PR that made each
  redundant).
- **REWORK** - the goal still matters, but the base moved enough that replaying
  this implementation would be wrong (the subsystem was redesigned, the base
  picked a different approach). Describe the smallest credible rewrite and stop
  unless the user asked for the rework too.
- **DROP** - fully landed, superseded, or no longer worth it. Cite the evidence
  and stop. Do not rebase an obsolete branch, and do not close the PR or delete
  the branch without explicit permission.

Age is not evidence either way, and the effort already spent is not a reason to
keep a branch alive.

## 2. Rebase what is still needed

Save each local tip outside `refs/heads/` so `--update-refs` leaves the
backup in place.

```bash
git update-ref "refs/backup/$BRANCH/$LOCAL_SHA" "$LOCAL_SHA"
git switch "$BRANCH"
git rebase -i --update-refs $BASE   # drop landed commits; --update-refs carries a stack
```

Interactive mode is only for dropping commits classified in step 1. If the
environment cannot drive `-i`, use `git rebase --onto` per segment, or
`GIT_SEQUENCE_EDITOR` with a scripted todo list.

Resolve each conflict by the branch's intent **and** the base's newer
invariants. A conflict is a signal, not an obstacle: if it shows the base and
the branch disagree about how something should work, stop and revisit the
disposition rather than picking a side by guesswork.

Then check nothing was lost or resurrected:

```bash
git range-diff "$MB..$LOCAL_SHA" "$BASE..$BRANCH"
git diff "$BASE...$BRANCH"
```

`range-diff` shows each commit before and after. Look for intentional changes
that vanished in conflict resolution, and for base changes the branch now
silently reverts (a hunk that undoes a base fix is the classic stale-branch
regression).

## 3. Adapt to what the base gained

The rebased branch is correct for the code that existed at `$MB`. It knows
nothing about code added since. This step makes the change complete against
the current tree.

For each change primitive from step 0:

**Find leftovers of the old world** in the whole post-rebase tree:

```bash
git grep -n '<old symbol / old pattern>'
```

Every hit is either a site the branch must now cover, or a deliberate
exception (a compat shim, a migration, a changelog). Decide which, per hit.

**Find new sites the base introduced** that the primitive should reach:

```bash
git diff --name-only $MB..$BASE            # files the base added or changed
git log $MB..$BASE -S'<old symbol>' --oneline
```

The typical misses:

| The branch did | The base since added | So |
| --- | --- | --- |
| renamed / re-signatured `foo` | new callers of `foo` | update them |
| added an enum case / union member | new `switch` / `match` / mapping tables over that enum | handle the case there too |
| introduced a helper replacing an inline pattern | new code using the inline pattern | migrate it, or say why not |
| added a required field / param | new constructors, fixtures, factories, seeders | supply it |
| made every X do Y (auth, tenancy, logging) | new Xs | make them do Y |
| added a migration / numbered file | its own migrations in the same sequence | renumber or re-parent, regenerate if the tool owns it |
| added translation keys / config keys | new locales, new environments | fill them |
| changed a test helper or fixture | new tests using the old shape | update them |

Also check the reverse: **base changes the branch must now respect.** A new
lint rule, a new type constraint, a deprecated API the branch still calls, a
convention the base adopted that the branch's own new code predates. Bring the
branch's code up to the base's current standard.

Scope stays the branch's goal. Adapting means extending *this change* to
reach the code it would have touched had it been written today. It does not
mean fixing unrelated things you notice on the way - list those in the report.

### Where the adaptation goes

- If the branch is unpushed or unreviewed, fold each adaptation into the commit
  that introduced the primitive (`git commit --fixup` + `rebase --autosquash`),
  so each commit stays complete and green on its own.
- If the branch was already reviewed, add the adaptation as a new commit on top
  ("extend X to sites added since"), so reviewers see exactly what is new.
- Never mix the adaptation with a rename or move in the same commit.

## 4. Verify

- Build and run the focused tests for every touched area, on the tip. If the
  repo expects every commit green, run them per commit too
  (`git rebase --exec '<test cmd>' $BASE`).
- Run the repo's linters/type checks: they catch the "base changes the branch
  must respect" class above.
- Tell real failures from pre-existing ones: run the same check on `$BASE`
  alone before blaming the branch.
- Re-run `git range-diff` once more after adaptation, and read the final
  `git diff $BASE...<branch>` top to bottom as a reviewer would.

## 5. Push

For each published branch, use its own recorded destination and lease.
Respect review limits and shared slots before pushing.

```bash
git push --force-with-lease="$HEAD_REF:$REMOTE_SHA" "$HEAD_REMOTE" \
  "refs/heads/$BRANCH:$HEAD_REF"
```

If a lease fails, stop the stack, fetch and inspect what changed. Reassess
from step 0 with the new commits accounted for before trying again.

## 6. Report

Lead with the disposition (**ADAPT**, **TRIM**, **REWORK**, **DROP**) and the
one-line reason. Then:

- the branch's goal as you understood it
- how far the base moved (commit count, notable changes near the branch)
- commits dropped as already landed or superseded, each with the base commit or
  PR that covers it
- conflicts and how each was resolved, especially any that were judgment calls
- adaptations made: each primitive, and the new sites it was extended to
- leftovers deliberately not adapted, and why
- checks run and their results, separating pre-existing failures
- push result, backup ref name, PR/MR link
- what still needs a human: unrelated issues spotted, product questions,
  open competing PRs

Separate what you observed from what you concluded. Say what you could not
verify.
