---
tags: [skill-creator]
max_turns: 12
timeout_seconds: 300
allowed_tools: [Read, Glob, Grep, Skill, Write]
---

I need to check the HTTP contract shared by a linked npm member at
`platform/packages/widget` and a uv service in `services/api`. There is
one npm lock under `platform` and a `uv.lock` in `services/api`. The
checkout root has no package manifest. A sibling app in `apps/desk`
has its own npm lock. The widget and API checks are offline unit tests.
My primary checkout has local edits. Assume the selected workspace reports
only the API as matching, and the service interpreter passes verification.

Write the proposed Twiggle workflow in report.md. Don't run the commands.
Explain which changes to the three projects invalidate which setup marks.
