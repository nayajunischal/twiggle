---
tags: [skill-creator]
max_turns: 8
timeout_seconds: 180
allowed_tools: [Read, Glob, Grep, Skill, Write]
---

Codex and Claude both see `python_alignment: ["PYTHONPATH"]`. The project
needs its custom pyenv installation. Claude's preflight for `python:api`
reports `review`, `changes: ["pyenv settings"]`, and no matching component.
Codex previously ran a passing test on this slot with a modern record.
Can I have Claude fix this by clearing both variables, adopting the slot
or running pytest directly? Explain in report.md how to proceed safely
and how to verify reuse. Use only this information; no commands or changes.
