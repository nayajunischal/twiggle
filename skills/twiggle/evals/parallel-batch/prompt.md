---
tags: [skill-creator]
max_turns: 15
timeout_seconds: 300
allowed_tools: [Read, Glob, Grep, Skill, Write]
---

Five agents will edit a single-package npm project tomorrow. It has a committed
v3 lockfile, ignored node_modules and no workspaces, install hooks or native
dependencies. We have a few minutes before dispatch and know the starting
commit on main. Two agents need live previews with private SQLite databases,
two need Node tests and one just needs a JS syntax check. My main checkout
contains unfinished notes. Explain the Twiggle commands and order of operations,
including how to finish if one preview is still in use and an old worktree
contains an ignored .env. Write a plan in report.md without executing the commands.
