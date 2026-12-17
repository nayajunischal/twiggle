# Twiggle

<img src="skills/twiggle/assets/twiggle.svg" alt="Twiggle squirrel with a terminal and branching twig" width="120" height="90" align="right">

**Run coding agents side by side without giving up your checkout.**

Ask Claude Code to fix a bug while Codex adds a feature. Each gets its own
branch and directory. You can keep editing, even with uncommitted changes.
When a task finishes, its branch stays in Git and the next agent can reuse
the clean directory and compatible dependencies.

[Quick start](#quick-start) · [How agents use Twiggle](#how-agents-use-twiggle) · [Terminal controls](#terminal-controls) · [Benchmarks](#performance-at-a-glance) · [Guides](#documentation)

## How it works

Twiggle combines a [coding agent skill](skills/twiggle/SKILL.md) with a
local command-line tool. The skill tells an agent when to ask for a
workspace. The CLI uses ordinary Git worktrees to keep edits separate.

```text
One Git clone
├── Your checkout       main                Your edits stay here
├── Claude Code         task/order-notes    Editing and testing
├── Codex CLI           task/order-status   Editing and testing
└── OpenCode            Read-only review    No extra worktree
```

An agent reserves a worktree for as long as it needs it. That reservation
is called a **lease**. Only its holder should write there. On release,
Twiggle checks for unfinished work and running processes before returning
the directory to the pool. You decide which branches to merge.

One clone can have **eight managed worktrees** and **three live commands**.
For example, five agents can edit at once while only two run previews.
There is no background daemon.

## Quick start

You'll need macOS or Linux, Git 2.35+ and Python 3.9+. Install `lsof` for
listener checks and worktree removal. The CLI uses the Python standard library.

### Try it offline

Clone Twiggle into a directory you can keep. If you already have a copy,
run the last command from its root.

```sh
git clone https://github.com/nayajunischal/twiggle.git
cd twiggle
./twiggle demo
```

The demo runs two tasks in a temporary repository. It prepares one Python
environment, saves the first task's commit, then reuses the environment
on a different branch. It checks that the developer's notes survived and
removes the temporary repository.

Look for `Done: two tasks, one workspace, one setup.` No agent account,
package download or running service is needed.

### Connect your agents

Run this once from the Twiggle directory. Skip the `ln` command if you
already have `twiggle` on your `PATH`.

```sh
mkdir -p "$HOME/.local/bin"
ln -s "$PWD/skills/twiggle/scripts/twiggle.py" "$HOME/.local/bin/twiggle"
export PATH="$HOME/.local/bin:$PATH"
twiggle setup
twiggle setup --check
```

`setup` links the skill and adds a conditional rule to your personal agent
instructions. Each destination should say `Ready`. Keep this checkout at
the same path and add the `export` line to your shell profile if needed.

### Use your usual chat

In the **project you want to work on**, choose a local clone with at
least one commit:

```sh
cd /path/to/your/project
twiggle enable
twiggle doctor
```

`enable` writes only to this clone's local Git configuration. It doesn't
change tracked files or opt in other clones. Open a **fresh local chat**
in the primary checkout and ask for a change in your own words.

## How agents use Twiggle

### Give two agents independent tasks

Open both chats in the same enabled clone. These examples use the
[Finch Coffee sample app](examples/finch/). To follow along, [create a
disposable Finch repository](docs/use-cases.md#step-1-make-a-disposable-project)
and run `twiggle -C "$repo" enable` before opening the chats there.

**Claude Code**

> Add a test that accepts an 80-character order note and rejects 81
> characters. Run the order tests. Ask before installing anything. Leave
> the change uncommitted and report the branch, directory and test result.

**Codex CLI or OpenCode**

> Add a test that rejects an unknown order status. Run the order tests.
> Ask before installing anything. Leave the change uncommitted and report
> the branch, directory and test result.

**What you should see:** Run `twiggle status` in a third terminal. The two
chats should have different branches and paths. Your original files should
look exactly as they did before. Both agents can even edit the same test
file independently. You may still need to resolve conflicts when merging.

**Follow up in the original chat**

> Show me the diff and rerun the test.

**After review**, send this to each chat when you're ready to save its work:

> Looks good. Commit just your changes. That's all for this task.
> Don't merge or push.

The agent should return its clean workspace without a separate reminder.
Check `twiggle status` after each chat finishes: the other chat's draft
should stay reserved. If the agent keeps a workspace, it should say why.
This depends on the client following the skill. Closing the chat alone
doesn't signal that the task is finished.

### Run independent jobs in one chat

Ask your agent to work on a list of independent tasks in parallel, one
workspace and branch per task. An identified chat can use `work --parallel`
for each new job and `current --all` to recover its assignments. The host
controls concurrent execution. [Three-task example](docs/agent-launchers.md#parallel-tasks-in-one-chat)

### What the agent does behind the scenes

The [skill](skills/twiggle/SKILL.md#a-normal-request-in-an-open-chat)
handles this sequence in your existing conversation. You don't have to
type the commands or launch a second agent.

1. **Check first.** For an edit, the agent checks the clone's opt-in
   and runs `twiggle current`. If this chat already has a lease, it
   verifies that lease instead of requesting a second workspace.
2. **Reserve once.** For a new task, Claude Code might run
   `twiggle work claude task/order-notes --compact`. The new branch starts
   at your local committed `HEAD`. Uncommitted changes stay in your checkout.
3. **Work in the assigned directory.** The agent uses `twiggle check LEASE`
   to confirm the path and branch. With your approval, `twiggle deps LEASE`
   can install, restore or reuse Finch's npm dependencies. The agent runs
   `twiggle run LEASE -- node --test test/orders.test.js`.
4. **Return the workspace.** Uncommitted drafts stay reserved. After the
   work is saved, the agent runs `twiggle release LEASE` from the primary
   checkout. The branch and commits remain available for review.

`LEASE` stands for the private handle in the agent's receipt. A public
slot ID can't replace it. If the agent requests filesystem access, check
that the path matches its assigned worktree. If the client already created
a dedicated worktree, the agent uses it directly.

### Supported clients

| Client | `work` host | What has been verified |
| --- | --- | --- |
| Claude Code | `claude` | Ordinary interactive prompts, local permissions and exact conversation resume. |
| Codex CLI | `codex` | Ordinary prompts and resume using `thread.started`. Interactive command hooks still need `/hooks` review. |
| OpenCode | `opencode` | Ordinary prompts, workspace selection and exact conversation resume. |
| Codex App | `codex-app` | Launcher handoff and release protection. In-app folder selection, chat and closure still need manual verification. |

### Launch a client from the terminal

To reserve a workspace **before** opening a client, run this from your
project with a new branch name:

```sh
twiggle start claude task/receipt-total --base HEAD --hooks
```

Keep the printed `@` handle private. Normal terminal exit pauses the reservation.
See [launch, resume and release](docs/agent-launchers.md#launch-a-separate-agent)
for private handles and desktop sessions.

## Terminal controls

Run `twiggle` to open the command picker in your shell. Use **↑ / ↓** to
move, **Enter** to select and **Esc** to cancel.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/welcome-dark.png">
  <img src="docs/welcome.png" width="660" alt="Twiggle command picker showing the current branch, workspace counts and six actions">
</picture>

| I want to… | Command |
| --- | --- |
| Print a summary and exit | `twiggle --brief` |
| See reserved worktrees and live previews | `twiggle status` |
| Watch changes in the dashboard | `twiggle ui`, then **w** |
| Check reuse and resource pressure before starting anything | `twiggle preflight --level full --explain` |
| Find the process listening on a port | `twiggle status --port 4310` |
| See which idle worktrees could be removed | `twiggle gc` |
| Troubleshoot a blocked release or ignored build files | `twiggle help release` |

### Before starting a preview

`preflight` is read-only. It predicts which workspace can reuse the
requested dependencies and flags resource pressure. A worktree separates
files, but two servers can still talk to the same database or queue.
Check [application routing](docs/cli.md#application-routing) before
[running two previews](docs/use-cases.md#two-apps-in-the-same-repository).

### If a chat loses its workspace

Return to the original conversation and ask it to run `twiggle current`
and verify the result. If the chat is gone, first confirm its writers have
stopped. From a separate terminal in the primary checkout, run
`twiggle recover` and check the owner, path and branch before confirming.
[Recovery guide](docs/use-cases.md#lost-chat-receipt)

### Turn it off

Run `twiggle disable` in a project to stop new chat reservations there.
Run `twiggle setup --remove` to remove the personal links and instruction
blocks. Existing reservations still need to be released by their owners.

## Performance at a glance

**Reuse helps most when setup is expensive.** In a [five-writer comparison](docs/pilot.md#guarded-comparison-and-source-only-control),
15 scripted tasks ran against a 417-package app with two simultaneous
previews. Twiggle installed once, restored three private copies and
reused eight installations in place.

| Measurement | Fresh Git worktrees | Twiggle |
| --- | ---: | ---: |
| Median active time for 15 tasks | 23.62 s | **12.15 s** |
| Median child CPU time | 70.97 s | **20.35 s** |
| Peak sampled child memory | 682 MiB | **493 MiB** |
| Unique APFS dependency allocation | 464 MiB | **116 MiB** |
| npm installs | 12 | **1** |

These are three alternating trial pairs on one Apple Silicon Mac, with
separate resource measurements. Only Git encountered explicit resource
waits. Excluding those waits, Twiggle took **49% less active time**.
For source-only edits with no installs or previews, **fresh Git was faster**
(0.94 s vs. 3.22 s). Neither comparison measures model response time.

### Eight hours with six writers

Six scripted writers ran every ten minutes for **49 rounds**. All **294
commits** survived, all eight workspaces returned to the pool, and two
managed previews plus an independent server responded after every round.
The independent server stayed online through both managed shutdowns.

![Six-writer batches over eight hours. Median reservation took 483 ms and release took 316 ms. The slowest reservation took 3.48 s.](docs/performance-day.svg)

The shaded bands mark memory pressure at 38 of 49 sample points. Median
time to reserve all six worktrees was 483 ms. The slowest round took
3.48 s to reserve them.

The [eight-hour report](docs/pilot.md#eight-hour-result) covers frozen
revision `aac7a5d`. The [five-writer comparison](benchmarks/pilot-guarded-five-macos.json)
tested the later guarded preview path on `2d81657`.

## Documentation

| Goal | Guide |
| --- | --- |
| Connect, update or troubleshoot agents | [Agent setup and permissions](docs/agent-launchers.md) |
| Reuse an install or run two previews | [Step-by-step examples](docs/use-cases.md) |
| Diagnose a Python or Yarn setup | [Dependency reuse across chats](docs/use-cases.md#projects-with-other-package-managers) |
| Reserve a worktree from a script | [Workspace lifecycle](docs/cli.md#workspace-lifecycle) |
| Check a command, flag or return value | [CLI reference](docs/cli.md) |
| Understand worktree ownership and service isolation | [Architecture and diagrams](docs/architecture.md) |
| Evaluate Twiggle on your own workflow | [Start or resume a private pilot](docs/pilot.md) |
| Reproduce a measurement | [Benchmarks and raw results](benchmarks/README.md) |
| Check what's ready and what's next | [Project roadmap](docs/README.md#roadmap) |

## Checks

From the Twiggle source directory, run the regression suite and the
isolated installation rehearsal:

```sh
python3 -EBS -m unittest discover -s tests
python3 -EBS benchmarks/install.py
```

The tests use temporary repositories. Node and npm enable the snapshot
tests. The separate [signed-in client tests](benchmarks/README.md#signed-in-client-validation)
use real model requests and account quota.
