---
type: llm
focus: output
weight: 1
---

Requires no attached host, a successful check and a clean preserved branch
before returning the workspace. Retains the lease on timeout, failure or
untracked edits. Checks state before retrying. Never forces cleanup or uses
the old path after successful release.
