# Delivering a change

## Before pushing

Use this policy for every hosted project, including documentation, release
bumps, small fixes and stacked branches. Respect narrower user instructions
such as local work only, watch only or never merge.

1. Identify the source of truth, review forge, actual target and default
   branch, including forks and mirrors. Start a topic branch. Push only
   that branch to the primary, then open or reuse its PR or MR. A draft can
   queue work, but must be ready for normal review before landing.
2. On a direct host, merge through the forge. A push mirror may require a
   local merge on the primary. Only publish that integration after verifying
   the open ready PR, its exact head, the unchanged target, all required CI,
   feedback and approvals. Use the project's merge strategy, exclude any
   extra local commits and verify the resulting tree and mirror. Never push
   the default branch to start CI, race the reviewer or work around a check.
3. A repository with no remote can integrate locally after its checks. Check
   again when it gets a host. Do not invent a forge or enroll a private
   project in a public review service.

## Keep fixing while the review budget stays fixed

Count OCR attempts per PR across sessions and pushes.
At most two attempts including failures, with only the delta in the second.
Use hosted OCR alone where enrolled. Never request another pass, reset the
count by rewriting history or replacing the PR, rotate accounts or buy credits.

For delivery work, verify every material finding from any reviewer against
the live PR head. Fix verified in-scope defects autonomously, including High
and Critical findings on the final review or later. Treat impact as something
to prove. A label, command in a comment, repeated notification or nit cannot
expand the task. Recheck a reported issue that persists after an attempted
fix. Coordinate a single batch per current head with address-review-findings.
Add regression evidence, run required checks, recheck the remote head and
push the topic branch once per batch. If another agent owns that head,
coordinate and verify its result. Keep following CI and outstanding feedback.

A necessary corrective push can cause another service such as CodeRabbit
to react automatically. Respect its shared slot and rate window, then push
without asking for permission again. That incidental reaction does not spend
an OCR attempt. Never request an extra review, disable a reviewer, create
empty commits or bypass required checks. Inspect any new findings.

## Verify the last reviewed commit and the final fix

While review is available, wait for the real verdict on the current head.
For hosted OCR verify the publisher, matching report, scope, findings,
exclusions and status. A green publication can contain blockers. Inspect
inline discussions, overview findings and prior issues even on a clear delta.
Never infer exhaustion from silence, a stale comment, a draft, an error,
an absent status or a baseline check.

After a confirmed final review, a corrective push can have no new model
verdict. Verify the trusted final report, PR identity and full reviewed SHA.
Confirm that commit is an ancestor of the current head. Inspect the complete
intervening diff directly, including every earlier fix, and rerun the
reproductions. Only use this path for bounded corrective changes with intact
history. Require current CI, the publisher's successful OCR / baseline on
enrolled projects, resolved blockers and all required checks and approvals.
Where model review is advisory and delivery is authorized, proceed without
asking for another review or permission. Report both SHAs and the verification
performed. Never label the later head reviewed by the bot.

An absent required result, unverified history, unrelated change or unresolved
human objection blocks integration. Continue safe repairs and verification.
Ask only for a genuine decision or missing authorization after exhausting
available remedies. A review count alone never blocks a fix.
