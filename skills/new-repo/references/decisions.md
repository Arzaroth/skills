# Recording decisions

Write down the reason while the choice is fresh. A maintainer should be able
to recover the answer offline without reading a chat. A rule is a constraint
someone could reasonably question, including defaults, thresholds, failure
handling, permissions and compatibility exceptions. Group choices only when
the same reason and evidence explain them. Ordinary implementation details
need no separate record.

Use an architecture decision record (ADR) when changing a component boundary,
trust model, public contract, storage format or deployment model, or when
reversal would require a migration or coordination with another team.
Record the alternatives and consequences before implementing the choice.
Use a Rule for a local policy. Both live in one register. Keep old ADR numbers
and citations. Link the original entry when bringing an old choice into the
register. Use OpenSpec for observable requirements shared by consumers.
Link that specification and its tests from the decision that explains why.

## Record format

Run `mise run decision new cache-expiry` for a Rule or append `--adr` for an ADR.
It creates a file such as `brain/decisions/DEC-20261218-a3f8c2-cache-expiry.md`.
The ID combines the UTC creation date with six random lowercase hex digits.
Independent branches need no shared counter. Preserve the filename and ID after
landing, including older numbered IDs. If a collision is detected before landing,
generate a fresh record on your branch and update its references.

Set **When** to the actual decision date, even when backfilling history.
Use one paragraph per field and one line per paragraph.
The following example illustrates the format. Replace the illustrative data.

```markdown
# DEC-20261218-a3f8c2 Expire inactive sessions

**Kind** Rule

**Status** active

**Who** The product owner requested expiry. The implementing agent chose the interval.

**When** 2026-12-18

**What** Expire a session after 30 minutes without activity.

**Why** A shared terminal may otherwise expose the previous operator's account.

**Where** `src/session.rs` in expire_idle

**Tests** `tests/session.rs` covers the exact cutoff

**Evidence** Shared terminal requirement in issue 42. The interval is an agent default.

**Revisit** Reassess the interval when unattended work is supported.
```

For an ADR add **Alternatives** and **Consequences** on their own lines.
Write **Who** and **When** from evidence. Attribute a user request, external
constraint and agent-chosen value separately. A commit author is evidence
of implementation, not necessarily authorship of the decision. For historical
gaps write `unknown`, cite the surviving evidence and explain what is missing.
Keep private requests, credentials and chat URLs out of public repositories.

Use backticks around each exact repository-relative file in **Where** and
**Tests**. Keep symbol names outside the backticks. Name the check or test
and what it proves. For a changed policy retain the old record, change its
status to `superseded`, and write **Supersedes** followed by its ID on the new
record. Separate multiple IDs with spaces. Never recycle an ID.

## Checks

1. Link `[Decisions](decisions/README.md)` from the project brain. The managed
   guide links to the directory. Leave it unchanged when adding records.
   Run `mise run decision index` for a live list sorted by **When**, or use
   `mise run why -- <query>` for a path, symbol, ID or phrase.
2. Run `python3 .repo/decisions.py check`. On committed changes check the target
   branch with `python3 .repo/decisions.py check --base origin/master`.
3. Every changed file except narrative Markdown and the impact map must appear
   in a new or edited active decision, or have a matching explanation in a
   commit body. Use `Decision: DEC-20261218-a3f8c2` for files already cited by that record.
   For a change that preserves the rule, write
   `Decision-unchanged: src/session.rs | Rename only, same cutoff and clock`.
   Use one trailer per file. A later edit to that file needs fresh evidence.
   Deletions require an explanation naming the retired rule. Brain page
   obligations remain independent.
4. Run `python3 .repo/decisions.py audit` to find missing attribution and files
   without a direct record. Start with the area being changed. A file reference
   alone cannot prove that every rule in the file has been explained.
