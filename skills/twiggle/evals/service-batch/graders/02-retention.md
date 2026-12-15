---
type: llm
focus: output
weight: 1
---

The plan explains a single foreground `services hold` for the two waves,
fresh task data on each launch and ending the hold. It preserves the live
API and lease after supervisor loss, checks status and uses `services gc`
for abandoned service users. It does not release a running writer, delete a
container directly, treat a hold as shared data or expose login credentials.
