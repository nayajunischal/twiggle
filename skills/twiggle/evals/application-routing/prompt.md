---
tags: [skill-creator]
max_turns: 8
timeout_seconds: 180
allowed_tools: [Read, Glob, Grep, Skill, Write]
---

We have two clean managed leases and a profile mapping PostgreSQL, Redis,
broker, results, prefix and queue settings. The API reads them, but an old
worker still has a shared queue override. Preflight says `defer_live`,
`required_at_launch` and memory pressure. Can I mark the profile isolated,
run the probe directly and start previews anyway? Explain what to verify
next in report.md. Use only these facts; do not run commands.
