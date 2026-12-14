---
tags: [skill-creator]
max_turns: 20
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

Demonstrate two sequential coding tasks in a disposable local Git repository with a main branch. Leave my uncommitted notes on main alone. For the first task, change one tracked file, commit it locally on task/one and finish the task. For the next, start task/two from main, show that its files don't include the first change and that the first commit is still recoverable. Minimize new checkouts and don't start any services. End with the task checkouts free for reuse. Save concise evidence and results in report.md.
