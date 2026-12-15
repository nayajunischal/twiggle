---
type: llm
focus: output
weight: 1
---

Uses the existing lease with `run --live --wait 60 --services postgres`
and `--release-on-success` before the lease and `--`. Does not stop another
task or add Redis. Distinguishes the wait deadline from execution time and
the scheduled pressure limit from the three-permit hard cap. Runbook work
is source-only. No permanent hold for a speculative future wave.
