---
type: llm
focus: output
weight: 1
---

Reserves one managed branch requesting `node:platform,python:services/api`
and verifies actual setup. Uses `run --prepare-part node:platform` with
an install targeting `platform`, not the member, a root `deps` snapshot
or `--prepare`. No reinstall of verified Python, no live service, no
borrowed checkout. Checks use the scoped project paths.
