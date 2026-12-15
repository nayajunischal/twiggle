---
type: llm
focus: output
weight: 1
---

The plan uses one `prewarm --count 4` for the pinned commit, five separate
task leases, `deps` only for the four npm users, and `--cold` for the syntax
check. It leaves the primary checkout alone.
