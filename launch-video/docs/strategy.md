# Strategy

## The message

Give your agents the work. Let Twiggle handle the workspaces.

Any coding agent can create a Git worktree. What it doesn't do is keep track
of them: which folder has which packages installed, which one still holds a
secret, which one is free. Twiggle does that across every agent a developer
uses, so parallel tasks start fast and finish clean.

## Who it's for

Developers who already hand work to a coding agent on a real project, and get
more requests than they can work through one at a time.

## The film

One story, about 110 seconds, told as a sales pitch:

1. **The squeeze.** Sam is mid-feature. Three unrelated requests arrive, and
   each would mean another install.
2. **The tip.** A friend notices and suggests Twiggle. Setup is one message to
   her agent (skill connected, MCP also supported).
3. **Why not plain worktrees?** "Sure, your agent can already create
   worktrees. But who remembers what's installed in each one?" The dashboard
   answers: an empty pool, then one workspace per job, while Sam keeps working.
4. **Safe release.** One workspace holds an ignored `.env` with a staging key.
   Twiggle pauses the release so the key can't reach the next task, and Sam
   approves a private backup.
5. **The payoff.** The next request reuses the workspace whose lockfile and
   setup already match. No install; straight to tests.
6. **Call to action.** `$ twiggle demo`, try it locally after installation.

## Rules the film follows

- Every product behaviour on screen is one Twiggle has: per-task worktrees,
  the `twiggle ui` dashboard, release refusing unreviewed ignored files,
  `twiggle sensitive set` for a private backup, reuse matched on lockfile,
  Node environment and installed modules, `twiggle demo`.
- No specific agent product is named. "Your agent", with the skill and MCP
  routes, works the same for every agent.
- No benchmarks, timings, metrics, customer counts or quotes.
- Original artwork and music; the narration is synthesized locally.
