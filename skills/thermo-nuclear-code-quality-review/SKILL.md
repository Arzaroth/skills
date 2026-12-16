---
name: thermo-nuclear-code-quality-review
description: Opt-in maintainability audit of a specified feature, diff or subsystem. Use only for an explicitly requested deep structural review.
disable-model-invocation: true
---

# Maintainability audit

Start with the change's purpose and the contracts it must preserve. Look for
scattered policy, duplicated behaviour, impossible states, dependencies that
cross ownership boundaries and abstractions that conceal the important case.

For each material finding, give the location, a concrete change or failure
that becomes harder, and the smallest design that removes that cost. Explain
what it would delete and which tests protect the behaviour. Separate regressions
from optional redesigns. File length alone is insufficient evidence.

Report only defensible findings, ordered by impact. If none survive inspection,
say so. Keep implementation changes separate unless requested.
