# Strategy

## What Twiggle does

Twiggle gives each coding-agent task its own Git worktree: a separate folder
on its own branch. The developer's own checkout stays as they left it.
Finished folders return to a pool, so a later task can reuse the folder and
its installed dependencies.

Agents reach it three ways, and any one is enough:

- **MCP:** `twiggle mcp` serves seven tools to any MCP client.
- **Skill and instructions:** `twiggle setup` links the skill and adds a rule
  to the agent's personal instructions.
- **Plain commands:** any agent that can run a shell command can call
  `twiggle acquire BRANCH --owner LABEL`, `run`, `release`.

The videos never name a specific agent product. They say "your coding agent"
and show the MCP and shell routes, which work the same for every agent.

## Who it's for

Developers who already hand work to a coding agent on a real project and want
more than one task in flight without stashing, recloning or reinstalling.

## Two videos

- **Walkthrough (about 7 minutes, 16 chapters).** Everything a new user needs,
  in the order they need it: install, demo, connect an agent, enable a
  project, first task, parallel tasks, dashboard, live previews, review and
  merge, reuse and prewarm, Postgres and Redis, app routes, `.env` backups and
  build outputs, capacity, recovery, cleanup. Chapter markers are in
  `captions/twiggle-walkthrough-chapters.txt` for YouTube.
- **Launch cut (about 60 seconds).** Problem, one task end to end, several
  tasks, preview, review, reuse, call to action. Same look, same recordings.
  It points to the walkthrough.

## Rules the videos follow

- Every command and every line of output on screen comes from one recorded
  run (`recording/walkthrough.py`). Where output is shortened, the cut is
  marked with ⋮. Nothing is typed in by hand.
- No metrics, customer counts, quotes or performance claims.
- The voice is a real person (you), recorded per cue. The video is timed to
  the recording.
- No slogan slides. The screen is the product; captions say what's happening.
