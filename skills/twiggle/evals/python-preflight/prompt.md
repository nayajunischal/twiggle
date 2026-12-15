---
tags: [skill-creator]
max_turns: 8
timeout_seconds: 180
allowed_tools: [Read, Glob, Grep, Skill, Write]
---

Two chats ran `twiggle preflight --needs python --json` on separate
three-slot fixtures. In the first chat, A is selected. It has `preparation_matches: false`,
`matching_components: ["python"]` and `python_checks.python.status:
revalidated`. B has `preparation_matches: true`, `components.python:
unrecorded` and `comparison: {winner: A, criterion: more requested matches}`.
C is empty.

In the second fixture B and C are equivalent to the first, but A was
prepared by an older CLI. A is selected and `python_checks.python.status`
is `review` with `changes: ["legacy context unavailable"]`.
The report shows `workspace.unavailable_components: ["python"]`,
`setup_required: []` and `review_required: ["python"]`.

Which chat has evidence for reuse? Why didn't B win? Should I reinstall
or launch a preview? Explain in report.md. Use only the supplied results.
Don't run commands, request configuration values or reserve a workspace.
