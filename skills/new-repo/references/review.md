# GitHub review artifacts

For the configured personal GitHub account, check the private OCR controller's
repository allowlist and publisher token selection. The controller reads public
Git objects. Keep private projects and other owners out of this deployment.
For an authorized addition, extend both the deployed allowlist and the token's
selected repositories. Grant only pull requests and commit statuses read/write
plus mandatory metadata. Never register the private runner against a public repo.

Verify the next eligible non-draft PR has a single overview
comment, an `ocr-review` artifact for the exact head, an OCR completion status
and inline discussions for actionable added lines. A new head invalidates
approval. Owners, members and collaborators qualify automatically. For other
authors a maintainer can approve one commit with a standalone comment containing
`/open-code-review <full head SHA>`. Keep the overview useful without the preview.

The two-attempt cap spans all pushes and dispatches. One initial review may
be followed by one delta from the prior reviewed SHA. Approval cannot reset
the cap. Rewritten or missing history stops automation. Later commits receive
the independent baseline check and may carry a separate Git-only
`ocr-evidence` artifact. Do not infer review from a baseline pass.

Use the artifact for a code tour, behavioral impact, contract changes, checks
and findings over time. Add stack-specific evidence when measured and useful,
such as stable, tracked PNG snapshots or comparable measurements in
`.github/ocr/benchmarks.json` with labels like `startup (ms)`. The worker
compares supplied data without running the application. Inferred dependency
diagrams and matching CI job times are separate from application benchmarks. Label missing
evidence. Tie every report to the reviewed SHA and update a stable artifact name.
Treat model output and PR text as untrusted data. Keep actions and fixes under
maintainer control. Recheck the head before posting or acting on a review.

## Scanner evidence

In December 2026 the maintainer requested follow-up on the CI findings.
The scanner prints Semgrep rule IDs and positions only. Matched lines and
stderr can disclose credentials even when Betterleaks redacts its own report.
Zizmor locations belong in the report, separate from comparison keys. Test
workflow edits against explicit IDs, multiline steps and job reindentation.

Only default-branch audits populate the tool cache. PRs may restore it.
Keep the install arguments aligned with the scan wrapper. The pinned mise
action saves its tool cache only when installation is enabled.
