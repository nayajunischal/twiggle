# Screenshot headlines

Problems people reported with other worktree tools, in their own words, that
Twiggle solves. Each quote was read on the linked page in December 2026, and
each claim was tried in a throwaway repository. The quotes are about the tool
named beside them, not about Twiggle, so keep the link and don't present one as
a Twiggle review. Ask the author before using their name in an ad.

## Solved today

| Headline | Their words | Screenshot |
| --- | --- | --- |
| **"Still leaves you reinstalling node_modules per tree."** Not with Twiggle. The next task gets the folder with its install still in it. | "git worktree (or any COW snapshot like this) still leaves you reinstalling node_modules per tree" — [git worktree, Hacker News](https://news.ycombinator.com/item?id=48355104) | A second `twiggle work` whose receipt says `reused`, with `node` in `matching_components`, then the tests passing with no install |
| **"80 GB of it was git worktrees my AI agents forgot."** Twiggle reuses a small set of folders and stops at your limit. | "My Mac was 98% full. 80 GB of it was git worktrees my AI agents forgot." — [git worktree, DEV](https://dev.to/dankcoder69/my-mac-was-98-full-80-gb-of-it-was-git-worktrees-my-ai-agents-forgot-3idd) | `twiggle status` showing `pool 3/8` |
| **"The ignored files were the only copy."** Twiggle won't take a folder back until you've dealt with them. | "the ignored files were the only copy of about three days of paid model output" — [Claude Code #98186](https://github.com/anthropics/claude-code/issues/98186) | `twiggle release` refusing and naming `'runs/'` |
| **"The sessions that commit and push promptly are the ones that get their worktree taken."** A Twiggle folder is yours until you release it. | "That gets the incentives backwards: the sessions that commit and push promptly are the ones that get their worktree taken." — [Claude Code #77268](https://github.com/anthropics/claude-code/issues/77268) | `twiggle status` with clean, finished tasks still marked `reserved` |
| **"All 29 of my active worktrees were gone."** Twiggle cleans up only its own idle folders. | "Thirty seconds later, all 29 of my active worktrees were gone, along with every uncommitted change in them." — [git worktree and Claude Code, Mergify](https://mergify.com/blog/the-day-my-ai-agent-deleted-29-git-worktrees) | `twiggle gc --apply` with other worktrees listed as protected |
| **"Which one has which branch?"** One command tells you. | "Managing worktrees manually became a headache quickly (which one has which branch?)" — [git worktree, Hacker News](https://news.ycombinator.com/item?id=47156674) | `twiggle status`, or the `twiggle cd` picker |
| **"Every `.ts` file under the project folder, worktrees included."** Twiggle's folders sit next to your project, not inside it. | "`tsc` without an `include` compiles every `.ts` file under the project folder, worktrees included" — [Parallel Code #324](https://github.com/johannesjo/parallel-code/issues/324) | The project folder and the pool folder side by side |

One needs setup first, so say so beside it:

| Headline | Their words | Screenshot |
| --- | --- | --- |
| **"Worktrees isolate code, not the environment."** Give each preview its own port and SQLite file with `twiggle routes`. | "worktrees isolate code, not the environment. Port 3000/5432/8080 still gets fought over." — [Claude Code, Hacker News](https://news.ycombinator.com/item?id=47121950) | Two previews of one app running on different ports |

## Solved from 0.1.0b4

Don't use these until 0.1.0b4 is on [PyPI](https://pypi.org/project/twiggle/#history).
Then move them up to "Solved today".

| Headline | Their words | Screenshot |
| --- | --- | --- |
| **"I created a new work tree and forgot to copy .env files."** Approve it once, and every task gets a copy. | "I created a new work tree and forgot to copy .env files. I caught codex hammering away" — [Codex, Hacker News](https://news.ycombinator.com/item?id=50536481) | `twiggle sensitive copy -- .env`, then a receipt with `"copied": [".env"]` |
| **"Nothing warned me that the branch held commits that existed nowhere else."** Twiggle keeps every released commit, even if the branch is deleted. | "Nothing warned me that the branch held commits that existed nowhere else." — [Claude Code #98635](https://github.com/anthropics/claude-code/issues/98635) | Delete the branch, then `git log` on the released commit |
| **"From my stale local `main` — without warning me."** Twiggle starts from the newer copy and says when your last fetch is old. | "Claude Code creates the worktree from my stale local `main` — without warning me." — [Claude Code #28958](https://github.com/anthropics/claude-code/issues/28958) (since fixed) | A receipt whose `base_note` says "origin was last fetched 3 days ago" |
| **"No way to clean up merged worktrees in repos with submodules."** `twiggle gc` removes them, unless one holds unpushed work. | "there's no way to clean up merged worktrees in repos with submodules" — [git-worktree-runner #160](https://github.com/coderabbitai/git-worktree-runner/issues/160) (since fixed) | `twiggle gc --remove ID` naming an unpushed submodule commit |

## Not solved, so don't claim it

- **Windows.** Twiggle doesn't support it.
- **Submodules arriving ready.** You still run `git submodule update --init` in
  a new folder. A reused one keeps them.
- **An agent editing the wrong checkout.** Twiggle tells the agent where to
  work, but can't stop it from writing elsewhere.
- **Shared databases in general.** `twiggle services` covers local Docker
  services you've set up. Others are still shared.
