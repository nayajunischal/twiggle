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

- **Product demo (about 5 minutes, 14 chapters).** A story, told as a sales
  pitch: Sam, mid-feature, gets three bug reports at once. The old way
  (stash, branch, reinstall, test, switch back) works but costs her the
  afternoon. Her friend Jordan points her to Twiggle and answers the obvious
  question, "my agent can already make worktrees", by showing what plain
  worktrees miss: no dependencies, port clashes, folders that pile up, secrets
  that leak along. Sam sets Twiggle up with one message, three agents fix the
  three bugs in their own workspaces (two by shell, one by MCP), and she keeps
  building her badge. One release is refused because an ignored `.env` holds a
  token; the video explains why that matters and shows the fix (a private
  backup). The next request gets a released, already-installed workspace.
- **Launch cut (about 60 seconds).** The same story in eight beats, ending on
  the call to action.

## Rules the videos follow

- Every command and every line of output on screen comes from one recorded
  run (`recording/walkthrough.py`). Where output is shortened, the cut is
  marked with ⋮. Nothing is typed in by hand.
- No metrics, customer counts, quotes or performance claims.
- The voice is a real person (you), recorded per cue. The video is timed to
  the recording.
- One closing line and a call to action; otherwise the screen is the product.
- No benchmarks or timings on screen, even ones the recording printed.
