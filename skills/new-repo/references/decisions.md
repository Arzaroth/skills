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

**Where** `src/session.rs#expire_idle`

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
**Tests**. Append `#symbol` to name the function, type or constant carrying the
rule, for example `src/session.rs#expire_idle` or `src/config.rs#Config.load`.
The check fails once the file no longer contains each part of that name, so a
rename forces the record to be revisited. A pattern such as `tests/fixtures/**`
or `packaging/*.spec` covers files that share one rule. `*` stays within a
directory and `**` spans directories. A pattern must start with a named file
or directory and match at least one tracked file. Never use a pattern to hide
unrelated rules behind one record. Name the check or test and what it proves. For a changed policy retain the old record, change its
status to `superseded`, and write **Supersedes** followed by its ID on the new
record. Separate multiple IDs with spaces. Never recycle an ID.

## Retiring brain/decisions.md

Older projects kept decisions in one file. Move each numbered entry into
`brain/decisions/DEC-<number>-<slug>.md`, keeping its number, and give each
unnumbered entry a record from `mise run decision new`. When one number was
used twice, keep it for the first entry and give the other a new record that
mentions the old number in **Evidence**. Update every link and mention, then
delete the file. The branch check refuses the deletion while a numbered entry
has no record, and refuses invented numbers.

## Release commits

A version bump edits manifests, lockfiles and fixtures without changing any
rule, yet the branch check asks each of them for a reason. Give the project one
`release-bump-files` record whose **Where** lists every file a bump edits,
skipping the changelog. The release skill names that record and ends each
release commit with `Decision: <its ID>`, plus a `Brain-unchanged:` line for
any bumped file the impact map points at a brain page. A file that starts
carrying the version joins the record and the skill's bump list in the same
branch. Before relying on it, commit a trial bump on a scratch branch and run
both checks with `--base` set to the commit before it.

## Checks

1. Link `[Decisions](decisions/README.md)` from the project brain. The managed
   guide links to the directory. Leave it unchanged when adding records.
   Run `mise run decision index` for a live list sorted by **When**, or use
   `mise run why -- <query>` for a path, symbol, ID or phrase.
2. Run `python3 .repo/decisions.py check`. On committed changes check the target
   branch with `python3 .repo/decisions.py check --base origin/master`.
3. Every tracked file except narrative Markdown and the impact map must be
   cited by an active record. A new file therefore needs a record that names it
   or a pattern that already matches it. No tracked text file outside the
   managed baseline and changelogs may point at
   `brain/decisions.md` or `brain/decisions/INDEX.md`, or use a `DEC-NNNN`
   placeholder.
4. Every changed file except narrative Markdown and the impact map must appear
   in a new or edited active decision, or have a matching explanation in a
   commit body. Use `Decision: DEC-20261218-a3f8c2` for files already cited by that record.
   For a change that preserves the rule, write
   `Decision-unchanged: src/session.rs | Rename only, same cutoff and clock`.
   Use one trailer per file. A later edit to that file needs fresh evidence.
   Explain a deletion in the relevant decision or commit. For removed
   paths only, the checker considers the active record's previous references
   and matches current patterns against deleted paths. A rename also needs
   coverage at the destination. Live references must still resolve.
   File mode changes alone do not update a record. Git-ignored local records
   cannot supply coverage. Brain page obligations remain independent.
5. Run `python3 .repo/decisions.py audit` to list missing attribution and any
   uncited file. A file reference alone cannot prove that every rule in the
   file has been explained, so name symbols where the rule lives.

## Checkout differences

Use Git paths with forward slashes and case-sensitive impact patterns.
The Windows stack check reads executable bits from the Git index and
normalizes CRLF for LF files checked out with CRLF. Stage managed files
before checking them there. Unix checks require the exact bytes and mode
on disk. Template installation and the Linux evidence job remain separate
from these checkout checks.

## Scanner coverage

Record the Semgrep timeout budget and how incomplete scans are reported.
The shared scan gives each rule ten seconds per file. A timeout or partial
parse produces a warning with the path. Review those gaps, since a green
check can still have unexamined code. Findings, invalid rules, failed scans
and other diagnostics block the check.

Betterleaks uses its built-in rules and a managed configuration. Only
fingerprint lines in the root `.betterleaksignore` get an exception.
Review the original finding before recording a fingerprint. Cite the file
and the reason for the exception in an active decision. Never copy a
matched value into the record or use a blanket rule for fixtures.
