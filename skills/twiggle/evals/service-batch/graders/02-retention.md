---
type: llm
focus: output
weight: 1
---

The plan explains a single foreground `services hold` for the two waves,
fresh task data on each launch and ending the hold. It checks status and
keeps the lease after controller loss. It allows the guardian's grace period
and verifies shutdown, using `services gc` for remaining abandoned users.
It does not release a running writer, delete a container directly, treat
a hold as shared data or expose login credentials.
