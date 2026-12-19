# Marketing strategy

## What Twiggle does

Twiggle gives each coding-agent task its own Git worktree, branch and folder,
so the developer's own checkout stays untouched. Finished folders return to a
pool and are reused, so a later task can keep dependencies already installed.
It works with Claude Code, Codex CLI and OpenCode, as a skill, CLI or MCP server.

## Ideal customer

A developer who already uses Claude Code, Codex CLI or OpenCode on a real
project and wants more than one agent working at once.

## The one problem the video sells

The README's first line: *you're halfway through a feature when a bug comes
in.* To hand the bug to an agent today, they stash or commit half-done work,
switch branches, or clone the project again and reinstall everything, then
hope two agents don't edit the same folder.

## Why Twiggle matters to them

- **You keep typing.** Uncommitted edits stay in your folder; `main` shows as
  `protected` in the dashboard.
- **Each agent gets its own branch and folder** without being asked.
- **Setup is reused.** A released folder can be reserved again with its
  dependencies (`"action": "reused"`).
- **You decide what is committed and merged.**

## The value moment

The real `twiggle ui` dashboard: three agents on three `task/*` branches,
while your half-written feature sits on `main`, marked `protected`.

## Call to action

Paste one prompt into Claude Code, Codex or OpenCode (the README's setup
prompt); your agent sets Twiggle up. End card shows
`github.com/nayajunischal/twiggle`, a single editable value in
`src/data.ts` (`story.repoUrl`).

## Chosen direction

Concept 1, problem and solution ("A bug just came in"), with the dashboard
payoff from the product-led concept. No performance numbers: the value is
"you keep typing", which the product guarantees, not a speed claim that
needs footnotes.

## Accuracy rules followed

- Every Twiggle screen, receipt, diff, test result, commit hash and dashboard
  state comes from a real run (`recording/record.sh`), drawn from
  `src/recordings.json`.
- Excerpts are marked: elided test output shows `⋮`.
- Agent chats are generic panels that name the client in plain text, with no
  third-party logos. The agent's replies only restate what the run did.
- The project (Finch Coffee), the teammate (Priya), the developer (Sam) and
  the bug are fictional demo data. The bug is planted in a disposable copy
  of `examples/finch`.
