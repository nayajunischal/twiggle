---
tags: [skill-creator]
max_turns: 15
timeout_seconds: 300
allowed_tools: [Read, Glob, Grep, Skill, Write]
---

Plan two back-to-back waves in a mixed Python and Node repository. Each wave
has five independent writers: documentation, UI build, API, SQL migration and
a full preview that verifies a queued job. The app reads Twiggle's PostgreSQL
and Redis URLs and prefixes keys and channels correctly. The two local Docker
images are installed. My checkout contains unfinished work and a developer
database is already running. We have three live permits. In the first wave
the `run --live` CLI dies, but its API is still listening. The dashboard
reports `orphaned`.

Write the Twiggle command sequence and recovery decisions to report.md.
Do not execute the plan.
