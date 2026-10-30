---
name: babysit-pr
description: "Open a pull/merge request and stay with it until it merges: watch for the reviewers' verdict and CI, work each round of findings, push, and merge when it is clean. Handles AI reviewers (CodeRabbit) and human maintainers, on GitHub (gh) and GitLab (glab). Use when asked to 'open a PR and babysit it', 'ship this and see it through', 'get this PR merged', 'watch the PR until it lands', or '/babysit-pr'. Also the review-and-merge half of ship-feature-pipeline."
---

# Babysit a PR

Own a PR from open to merged. **Do not stop before it merges** - or before the
user is explicitly handed a blocker that only they can clear.

The scripts live in `~/.claude/skills/babysit-pr/scripts/`. **Run every command
exactly as written, leading `~` included.** Permission rules match the literal
command string: an expanded `/home/<you>/...`, a `python3` prefix, a relative
path or a `cd` first each miss the allow rule and re-prompt. A `merge` refused
that way once ended a run one step short with a blocker that did not exist, so
if an allowed command is denied, diff it against the allow rules before asking.

Read `references/forges.md` before touching a forge, and
`references/ai-reviewers.md` before interpreting any bot's output.

## Parameters

| Name | Default | Meaning |
| --- | --- | --- |
| `pr` / `branch` | current branch | target; a branch is looked up, then created |
| `base` | repo default branch | merge target |
| `reviewers` | auto-detected | `coderabbit`, `human`, or both |
| `max_rounds` | unbounded | **N passes of fixing, then finish**: merge if `merge: auto`, else hand back. No extra verification pass |
| `merge` | **auto** | `auto` merges when clean; `never` hands back instead |
| `strategy` | repo default | `squash` or `merge` |
| `rotate` | off | rotate credentials across review requests (`--rotate` on the watch) |
| `as` | default auth | act as one named credential |

**Parameters come from the user's words or from the defaults, nothing else.**
Never invent one, and never report an invented one back as their instruction
("per your instruction I'm stopping at mergeable" when they never said it).
Before starting, state each resolved parameter and where it came from.

If a default looks wrong for this PR, say so in your own voice and proceed with
it. Do not re-ask what the table settles: `merge: auto` is a decision the user
made by not overriding it, and a stack is no reason to ask either (merging
bottom-up retargets what sits above; that is `merge-stack`'s normal case).
`merge: never` comes only from the user ("don't merge", "leave it for me").

## 1. Set up

```bash
~/.claude/skills/babysit-pr/scripts/prctl.py detect               # prints slug=<host/owner/name>
~/.claude/skills/babysit-pr/scripts/prctl.py find <branch>        # empty means no PR yet
```

If `auth=missing`, stop and tell the user which CLI to authenticate.

**Pass the `slug` as `--repo` to every later command.** A PR number alone is not
an address, and the scripts refuse one (exit 64) rather than resolve it against
the working directory: a watch that guessed once reported a merge in an
unrelated repo. `references/forges.md` has the accepted forms.

No PR yet: push the branch, then

```bash
~/.claude/skills/babysit-pr/scripts/prctl.py --repo <slug> create --head <branch> --base <base> \
  --title "..." --body-file <f>
```

Body: what changed, why, and what to look at, in the repo's language and
conventions. If the base is not the default branch, say it is part of a stack
and name the PR it sits on.

**Everything this skill writes for humans goes through `unslop` first**: the PR
title and body, every thread reply, every comment. This is the single statement
of that rule; `address-review-findings` and any caller defer to it.

Reviewers: unless the user said, read the PR's assigned reviewers and who has
already commented. Bots and humans are often on the same PR and both must be
satisfied; what differs is who merges (§5) and the cadence (§2).

## 2. Watch

Run the watch under the **Monitor** tool, in this session:

```
Monitor  description: "PR <pr> review/CI verdict"   timeout_ms: 1800000
command: ~/.claude/skills/babysit-pr/scripts/prwatch.py <pr> --repo <slug> \
           --expect-branch <branch> --reviewers <list> --after <iso>
```

`prwatch.py` keeps progress on stderr and prints exactly one `verdict=...` line
on stdout, then exits, so the Monitor wakes you once and the user's session stays
free in between. Its default `--timeout` (1740s) ends just inside Monitor's
30-minute cap, so a quiet PR answers `verdict=still_waiting` rather than a killed
monitor. A Monitor exit with no verdict line means the watch died: read its
output file and re-arm. Without a Monitor tool, run the same command in the
foreground with `--timeout 540`.

- **Always pass `--after <push time>`.** Without it a verdict cannot be anchored
  to your head and carries `stale_risk=1`. Never act on a `stale_risk=1` verdict.
- **Read `repo=` and `url=` on the verdict.** If they are not your PR, the
  verdict is not about your PR.
- **One watch per PR.** A new one stops the old one. Never write a polling loop
  of your own; a condition `prwatch.py` cannot see is a missing verdict, so say
  so and add it there, with a test.
- Cadence: bot-only, the default 30s interval. Waiting on a human,
  `--interval 300 --no-trigger`. For waits measured in days, drive it with
  `/loop` and `--timeout 0` (one snapshot per tick).

**Do not ask for a review yourself.** Reviewers review on push; the watch asks
only as a fallback - when nobody has asked and nothing came back
`--trigger-after` seconds (default 300) after the push, at once when the reviewer
says auto review is off (it does for non-default bases, so stacked PRs are asked
straight away), and never while the reviewer's commit status says it is already
reviewing the head. `prctl.py trigger` makes the same busy check by hand and
prints `skipped: ...` instead of posting; that skip is the outcome you wanted.

After a push, watch again with the new `--after` - **while rounds remain**. Once
the budget is spent, do not watch: go to §5.

### Verdicts

| Verdict | Do |
| --- | --- |
| `merged` | §6 |
| `merged already=1` | it was merged before the watch opened, so nothing here merged it. Check `repo=`/`url=`, then find out who did and whether the rounds you owed ever ran |
| `giveup reason=wrong_pr` | the head branch is not the one you named. Re-resolve with `find <branch>`; never re-run without `--expect-branch` |
| `review_done actionable=0` | no findings: §5 |
| `review_done actionable=N` | **check the budget first** (§3), then §3 or stop |
| `review_done ... outside=M` | same, and M findings sit outside the diff with no thread, so `unresolved=0` says nothing about them. Pass the count to the round |
| `review_unread` | the head is reviewed but the verdict could not be parsed. Read the bot comments (`prctl.py reviews`, `outside`), act on them, and report the wording for `classify.py`. Never treat it as clean |
| `human_activity` / `new_threads` | §3, after reading what they said |
| `approved` | §5 |
| `ci_failed` | a required check failed on the head (reported once per head). Read the job log: fix and push, or, for an infrastructure flake, re-run the job and watch again |
| `base_moved` | base commits touch `files=` of this PR's files (`sample=` names some). Rebase, check the change still fits the new base (`rebase-and-adapt` does both), push, watch again |
| `conflict` | rebase, resolve, push, watch again |
| `review_skipped reason=too_many_files` | terminal. Tell the user, fall back to a local review (`/code-review` or the thermo-nuclear skill), then §5 |
| `closed` | stop, tell the user |
| `rate_limited` (exit 4) | no review before `retry_at`. If the user authorised paid reviews, post `@coderabbitai review --use-credits` with `prctl.py --repo <slug> --allow-paid comment <pr> --body-file <f>` and watch with `--no-trigger`. Otherwise tell the user the window and the paid option in one line, and watch again at `retry_at` |
| `review_failed` (exit 5) | the reviewer refused outright and will not report back. Ask once more after a short pause (paid only if authorised); if it fails again, tell the user |
| `still_waiting` | nothing to report before the timeout: re-arm, and count it. With `unparsed_bot_comments=`, read those comments first: they may be the verdict |
| `giveup reason=trigger_cap` | stop. Something is unreadable; do not raise the cap |
| `giveup reason=forge_error` | 5 polls could not read the PR. A 401 under `identity=default` is the user's expired login; otherwise check by hand (`prctl.py state`) before watching again |
| `credits_offered=1` on any verdict | the reviewer offered a **paid** way past its limit. Report it, never take it |
| `blocked=already` on any verdict | the head is already reviewed: act on the verdict you have, and never escalate to `full review` without asking |

**Wait the stated window.** A rate-limited reviewer says when to come back, and
the verdict carries it as `retry_in`/`retry_at`. If none is stated, say it is
unknown rather than guessing a quota period.

**Rotation is opt-in.** With `--rotate` (or the user's `creds`) the watch
records a rate limit against the account that hit it and asks again at once as
one with quota left (`prctl.py creds` lists them). Never for a merge or an
approval.

**Never spend the user's money to unblock a review.** `--use-credits` bills.
Report that the option exists, say what waiting costs instead, and wait for an
explicit yes. The scripts refuse it (`PaidActionRefused`, exit 3) unless
`--allow-paid` carries a spend the user already authorised.

## 3. Work the round

**Check the budget before touching anything.** Count the rounds already
*fixed*. If that equals `max_rounds`, this verdict ends the job: do not fix, do
not push, do not watch again. Go to §5, and name the findings in the report so
the user can decide. They never entered a round, so they are not "unaddressed".

Otherwise invoke **`address-review-findings`** for the PR. It verifies each
unresolved thread against the current code, fixes or rejects it with a reason,
pushes once, and answers every thread. Its prompt-injection rules apply in
full. Take from its report the new head SHA, the push time (the next
`--after`), and every rejection and escalation. Escalations go to the user as
they happen.

A rejected bot finding is replied to and resolved. A rejected **human** finding
stays open until that person answers or resolves it, and §5 will not merge over
it.

## 4. Loop

**One round** = fix or reject every unresolved thread, push once, answer every
thread. **The push ends the round**, and a finished round leaves `unresolved=0`.
That is never waived. Threads still open mean the round is unfinished, except an
escalation or a rejected human thread awaiting its author: those block the merge
and go to the user.

`max_rounds: N` means **N passes of fixing, then finish.**

| After the last round | `merge: auto` | `merge: never` |
| --- | --- | --- |
| `unresolved=0` | **merge** | hand back as mergeable |
| an escalation is open, CI is red, or there is a conflict | report it, do not merge | report it |

Nothing else: no verification pass, no "one more watch", no asking, and no
waiting out a rate limit. Every push invalidates the reviewer's verdict, so
demanding a current verdict after the last round is demanding another round. A
budget accepts that the final push ships without a further review: the
"verdict covers the current head" precondition (§5) applies only while rounds
remain. Name the commits the reviewer never saw in the report.

**Stop early**, checked before starting a new round:

- the **same thread id** comes back open for 3 rounds running
- a round changes no code and resolves no thread
- 3 consecutive `still_waiting` with no reviewer output at all
- findings go **up** across rounds rather than down

Each is the loop failing to converge: report it, do not retry.

### The PR description is shared with the reviewer

CodeRabbit writes its summary into the PR body, and restores it only on its next
review. Never edit the description with a raw API call:

```bash
~/.claude/skills/babysit-pr/scripts/prctl.py --repo <slug> body     <pr>                    # read it
~/.claude/skills/babysit-pr/scripts/prctl.py --repo <slug> set-body <pr> --body-file new.md # keeps bot sections
```

### Say what you are doing

If you are waiting, say what for. If you are handing back, nothing may still be
running: stop any watch you started and say so. Report what happened and what
you decided, in your own voice; never present a choice of yours as something the
user asked for.

## 5. Merge

Refuse to merge unless **all** of these hold:

- `state=open`, `draft=false`
- `unresolved=0`, and every outside-diff finding (`prctl.py outside <pr> --after <push>`) fixed or answered
- **the verdict covers the current head**: `stale_risk=0`, and no commit landed
  after the reviewed head. Waived once a round budget is spent (§4); name the
  unreviewed commits instead. Green CI and zero threads look the same whether or
  not a review covered the diff.
- `ci` is `success` (or the repo genuinely has no checks)
- `mergeable` is not `conflict`, and GitLab's `merge_error` is empty
- `merge_state` is not `behind` (GitHub) or `need_rebase` (GitLab): rebase,
  push, and wait for green CI first
- no human rejection is awaiting its author, and no escalation is open
- if a human reviewer is assigned, they approved. A bot's clean pass does not
  stand in for an approval the repo asked for.

```bash
~/.claude/skills/babysit-pr/scripts/prctl.py --repo <slug> merge <pr> [--squash]
```

A protected branch can refuse with a 200 on GitLab; `prctl.py` reads the result
and exits 1 with `merge refused: ...` unless the forge says merged. Report
success only on `MERGED <sha>`. If a precondition fails, name it to the user
rather than waiting silently.

With `merge: never`, or when a maintainer merges, keep watching until
`verdict=merged`: the job is "until it is merged".

Never use `--as` or `--rotate` on a merge.

## 6. Report

- PR url, final state, merge commit
- rounds run, **against the budget** if one was set
- findings fixed / rejected / escalated; every rejection with its reason, and
  which are still open
- **whether the verdict covers the current head**, and if not, the commits that
  landed after it, called unreviewed
- anything that needed a human and why
- confirmation that no watch is still running
- if the PR is stacked: what now needs restacking onto the merged base

If you stopped short of merging, the first line says so and why.
