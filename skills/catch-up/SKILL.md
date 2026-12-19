---
name: catch-up
description: >-
  Give a quick status update on the current task, thread, branch, PR or MR.
  Use for "where are we at", "what's left to do", "catch me up", "catch up"
  or "where did we leave off" about work already underway.
---

# Catch up

For "where are we at", lead with the current outcome. For "what's left
to do", lead with the remaining work.
Keep to the agreed goal, including later corrections. Leave new feature
ideas and unrelated cleanup out.

A status request is read-only. It grants no permission to edit, rebase,
push, trigger reviews, post comments, close work or settle a thread. If the
user checks in during an active task, give the update and carry on with the
work they already authorised.

## Check what still matters

Start with the named target or the current thread. Recover the goal and
what would count as done. Use fresh evidence already in the conversation.
Check only what could change the answer.

- For local work, inspect the relevant worktree, including uncommitted
  changes, and the latest verification results. Distinguish work that
  exists locally from what was pushed or merged.
- For a PR or MR, check whether it's open, merged or closed and which branch
  it targets. Match CI and review results to the current head. In a stack,
  identify the first dependency holding up the rest.
- On a stale thread, check whether the target branch already solves the
  problem, another change supersedes ours, or the design now needs rework.
  Verify the outcome in the code before treating a closed PR or an open
  replacement as evidence that the problem is solved.

If evidence is missing, say which part is unverified. Recommend dropping
work only when you can point to what made it unnecessary.

## Keep it to a 15-second read

Give just enough context to recognise the goal. Link the relevant issue,
PR or MR inline. Group remaining work into at most three bullets, separating
what we can do now from what depends on CI, a reviewer or a user decision.
Finish with one concrete next move, recommending an answer if a decision
is needed. If the goal is met, say what proves it and stop.
