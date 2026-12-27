# Twiggle

<img src="docs/mascots/sloth-peek.png" alt="Sprig the sloth peeking out of a box" width="112" height="112" align="right">

**Give each coding task its own branch and folder. Keep working in yours.**

You're halfway through a feature when a bug comes in. Ask one agent to fix
it and another to update the docs. With Twiggle, you can keep typing without
stashing your changes, switching branches or setting up two more copies of
the project by hand.

<a href="media/launch-video/twiggle-launch.mp4"><img src="media/launch-video/poster.png" width="880" alt="Watch the one-minute Twiggle video. Sprig the sloth sits beside three furnished folders under a Twiggle sign."></a>

[Watch the one-minute video](media/launch-video/twiggle-launch.mp4), with sound.

[First task tutorial](docs/quickstart.md) · [Ask an agent to set it up](#ask-an-agent-to-set-it-up) · [Install it yourself](#install-it-yourself) · [Use Twiggle](#use-twiggle) · [How it works](#how-it-works)

**Use Twiggle with trusted projects and agents.** Worktrees separate edits
but share your account, Git configuration, filesystem and network. Git hooks,
package managers and MCP tools can run code with your access. For untrusted
work, use a separate account or VM without your credentials. For trusted work
with fewer inherited variables, use `twiggle --restricted-env run` or
`twiggle --restricted-env mcp`. [Security and backups](SECURITY.md) ·
[Environment options](docs/cli.md#child-environment).

## Why not just use `claude --worktree`?

If you only use Claude Code and run a task now and then,
[start with that](https://code.claude.com/docs/en/worktrees). It's built in,
and it also gives each task its own folder and branch.

Twiggle helps when you hand off several small tasks a day and each new folder
means another install:

| | `claude --worktree` | Twiggle |
| --- | --- | --- |
| A new task gets | A new folder without your packages. Opening an old one by name keeps what's installed. | A folder from a shared pool. Once one is set up, later tasks with the same dependency files can skip the install. |
| Your `.env` | Copied in if you list it in `.worktreeinclude`. | Copied in after you approve it once with `twiggle sensitive copy -- .env`. |
| When a task ends | Claude Code removes a clean folder from an unnamed chat and asks about the rest. Ignored files such as `.env` don't count as work, so they can be lost. | The folder goes back to the pool. If it holds an `.env`, Twiggle waits until you approve moving it to a private backup. It deletes a copy it made if the task didn't change it. |
| Works with | Claude Code | Claude Code, Codex CLI, OpenCode, MCP clients and your terminal |

**Twiggle isn't faster for everything.** In a small npm project on one Linux
machine, a new Git worktree with an install and a test took about 1 second. A
prepared Twiggle folder took about 0.3. With nothing to install, Git was
quicker: 12 ms against 112 ms.

[See the timings and similar tools](docs/worktrees-or-twiggle.md), including
treehouse, which also reuses worktrees and supports Windows.

## Ask an agent to set it up

Open **Claude Code, Codex CLI or OpenCode** in the project you want to use.
Paste this into the chat:

```text
Set up Twiggle for this project. Check whether it's already installed.
If needed, install it outside this project using the README at
https://github.com/nayajunischal/twiggle

Connect my coding agents with twiggle setup and verify with twiggle setup --check.
Enable Twiggle only in this local Git clone. Run twiggle doctor and twiggle status.
Leave my project files alone. Tell me if anything needs my attention.
```

Once setup passes, open a **new chat** in the same project and
[give it a task](#use-twiggle). You can skip the manual steps below.

## Install it yourself

You'll need macOS or Linux, Git 2.36+ and Python 3.9+ available as
`python3`. Install `lsof` for listener checks and worktree removal. The demo
uses Python's `venv` module. Twiggle has no third-party Python runtime
dependencies and needs no background service.

### Install the CLI

With [uv](https://docs.astral.sh/uv/getting-started/installation/), install the
beta from [PyPI](https://pypi.org/project/twiggle/):

```sh
uv tool install twiggle
twiggle --version
```

Check that the command prints a version. If your terminal can't find it, run
`uv tool update-shell` and open a new one. To upgrade later, run
`uv tool install twiggle@latest`, then `twiggle setup --check`. The
[latest release notes](docs/releases/0.1.0b4.md) cover what changed, and the
[first beta's notes](docs/releases/0.1.0b1.md) describe the main features.

<details>
<summary>Install from source instead</summary>

Use this to follow `main` or change Twiggle itself. Keep the folder in place:
the command links to it.

```sh
git clone https://github.com/nayajunischal/twiggle.git "$HOME/.local/share/twiggle"
mkdir -p "$HOME/.local/bin"
ln -s "$HOME/.local/share/twiggle/skills/twiggle/scripts/twiggle.py" "$HOME/.local/bin/twiggle"
export PATH="$HOME/.local/bin:$PATH"
twiggle --version
```

If `~/.local/bin` wasn't already on your `PATH`, add the `export PATH` line to
`~/.zshrc` or `~/.bashrc`. Later, follow the
[update instructions](docs/agent-launchers.md#updating-a-linked-installation).

</details>

Use one installation at a time. To move from a source install to PyPI, follow
[Before you switch](docs/releases/0.1.0b4.md#before-you-switch).

**Want to try it first?** Run `twiggle demo`. It uses a temporary Git
repository to show two tasks sharing one setup, then removes the demo.
No agent account or project changes needed.

### Connect your agents

Run once per user:

```sh
twiggle setup
twiggle setup --check
```

This adds the Twiggle skill and a rule to your personal agent instructions.
Every entry should say `Ready`.

Using Claude Code? `twiggle setup --permissions` also approves Twiggle's
read-only and reservation commands, so chats don't stop at each prompt.
Project commands still ask. [Details](docs/agent-launchers.md#claude-code-permissions).

**Prefer tools?** Any MCP client that supports local stdio servers can use
Twiggle directly. Each task gets a receipt that keeps working after a client
restart. For Claude Code, run this in the project where you want the server:

```sh
claude mcp add twiggle -- twiggle --restricted-env mcp
```

See the [MCP tools](docs/cli.md#mcp-server).

### Enable it in a project

Open a terminal in **your project's folder**, not the Twiggle folder.
The project needs at least one Git commit. Run once per clone:

```sh
twiggle enable
twiggle doctor
twiggle status
```

Only this local clone is enabled. No tracked files change. Open a new
agent chat in your usual project folder so it picks up the instructions.

## Use Twiggle

**Start with one task.** Describe the work as usual. You don't need to
mention Twiggle or choose a branch.

```text
Find an edge case our tests miss. Add one test and run it.
Leave the change uncommitted so I can review it.
```

**Want several jobs at once?** Send one task per chat, or ask a single
agent to coordinate independent jobs:

```text
Work on these tasks in parallel, each in its own workspace and branch:
1. Fix the login form accepting blank email addresses.
2. Add a test for an empty shopping cart.
3. Update the local development instructions.

Run the relevant checks for each task. Leave the changes for review.
Report each branch, what changed and which checks passed.
```

Here are three real Claude Code chats in one project. The first two work side
by side. The third gets a folder they've finished with, so it skips the install:

<img src="media/demos/agents.gif" width="880" alt="Two Claude Code chats each add a feature in their own folder, run the tests, commit and release. A third chat reuses one of those folders without installing packages. The developer's unfinished file is unchanged.">

[Watch it with pause and rewind](media/demos/agents.mp4) ·
[How it was recorded](media/demos/README.md)

Twiggle provides the workspaces. Your agent decides how to run the jobs.
[Parallel work in one chat](docs/agent-launchers.md#parallel-tasks-in-one-chat)
requires a client that provides a session ID.

**After review**, tell the same chat which task to finish:

```text
The login fix looks good. Commit just that fix. Don't push or merge.
Leave the other two drafts open.
```

You should see the login workspace become available again. Its commit
stays on the task branch. The other two drafts stay in their own folders.

### Use it from the terminal

You can also reserve folders yourself. Task 1 installs the packages. Task 2
gets the same folder back, ready to test:

<img src="media/demos/cli.gif" width="880" alt="In a terminal, twiggle work reserves a new folder and packages are installed. After twiggle release, a second twiggle work reports a reused workspace with node ready, and the tests pass without an install.">

```sh
twiggle work claude task/add-cortado          # prints a lease
cd "$(twiggle path add-cortado)"
twiggle run --prepare LEASE -- npm ci         # installs and remembers the setup
# Edit, test and commit. Then, from your project folder:
twiggle release LEASE
```

`claude` labels the reservation and doesn't open an agent. To open one in the
new folder, use [`twiggle start`](docs/agent-launchers.md#launch-a-separate-agent).
[Watch it with pause and rewind](media/demos/cli.mp4).

### After pulling dependency changes

Start a new task from the updated `main`. Pulling in your own checkout
leaves existing tasks on their current commits. In the new chat, ask:

```text
Check whether this project's locked setup is supported by twiggle sync.
Preview the plan. If it matches the project's setup, sync the dependencies
and run the guarded tests. Stop if the environment needs review.
```

[`twiggle sync`](docs/cli.md#refresh-a-locked-root-after-a-pull) supports
simple npm, pnpm, Yarn, uv and Poetry projects. It verifies an exact match
before reusing it. Changed inputs normally get a clean locked installation.
[In-place refresh](docs/dependency-refresh.md) requires `--incremental`
and an eligible environment. npm uses exact reuse, a snapshot or `npm ci`.

## How it works

Twiggle uses Git worktrees: separate folders that share one Git repository.
Each task starts from a committed version of your project. Your uncommitted
edits stay in your folder, so agents won't see them on a new branch.

```text
Your project
├── main                Your unfinished feature
├── task/login-fix      Agent fixing the login form
├── task/cart-test      Agent testing the shopping cart
└── task/setup-docs     Agent updating the instructions
```

The [agent skill](skills/twiggle/SKILL.md) tells your agent when to:

- **Read in place** for questions that don't require changes.
- **Reserve a folder** for a new task and use it again for follow-ups.
- **Reuse compatible dependencies** instead of reinstalling them each time.
- **Return a clean, idle folder** after the work is saved. Closing a chat
  alone doesn't release a draft.

You decide what to merge. Separate folders keep edits apart, but two
branches can still conflict at merge time. If you're running multiple
apps, [check database and service isolation](docs/cli.md#application-routing) too.

## See what's running

Run `twiggle` in your project to open the command picker.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/welcome-dark.png">
  <img src="docs/welcome.png" width="660" alt="Twiggle command picker showing the current branch, workspace counts and eight actions">
</picture>

| I want to… | Run |
| --- | --- |
| See which workspaces are in use | `twiggle status` |
| [Jump to a workspace](docs/cli.md#go-to-a-workspace) | `twiggle setup --shell` once, then `twiggle cd` in a new Bash or Zsh session |
| Get a workspace's directory | `twiggle path login-fix` or press **c** in `twiggle ui` |
| Watch agents work | `twiggle ui`, then press **w** |
| Check my installation | `twiggle doctor` |
| Check supported dependency setup options | `twiggle help sync` |
| Understand why a workspace won't release | `twiggle help release` |
| [Give each new task a copy of my `.env`](docs/ignored-files.md#give-each-task-your-env) | `twiggle sensitive copy -- .env` |
| [Keep ignored secrets out of the next task](docs/cli.md#private-backups-of-sensitive-files) | `twiggle help sensitive` |
| [Adjust workspace and live limits](docs/cli.md#capacity) | `twiggle settings` or press **s** in `twiggle ui` |
| Turn off Twiggle for this clone | `twiggle disable` |

## How much time does it save?

In a [15-task comparison](docs/pilot.md#guarded-comparison-and-source-only-control)
on one Mac, Twiggle cut npm installs from **12 to 1** and active time from
**23.62 to 12.15 seconds**. For simple edits without setup or previews,
fresh Git worktrees were faster. Neither test measured AI response time.

<details>
<summary>Benchmark details and eight-hour reliability test</summary>

Five scripted writers used a 417-package app with two previews. The
[comparison](benchmarks/pilot-guarded-five-macos.json) used three pairs of
alternating trials and separate resource measurements. Active time excludes
explicit resource waits, which occurred only on the fresh Git runs.

| Measurement | Fresh Git worktrees | Twiggle |
| --- | ---: | ---: |
| Median active time | 23.62 s | 12.15 s |
| Median child CPU time | 70.97 s | 20.35 s |
| Peak sampled child memory | 682 MiB | 493 MiB |
| Unique APFS dependency allocation | 464 MiB | 116 MiB |
| Source-only control | 0.94 s | 3.22 s |

### Eight hours with six writers

In a [separate eight-hour test](docs/pilot.md#eight-hour-result), six
scripted writers ran every ten minutes for 49 rounds. All 294 commits
survived, all eight workspaces returned to the pool, and three servers
responded after every round.

![Six-writer batches over eight hours. Median reservation took 483 ms and release took 316 ms. Shading marks memory pressure.](docs/performance-day.svg)

</details>

## More help

- [Agent permissions, supported clients and upgrades](docs/agent-launchers.md)
- [Recover a workspace after losing a chat](docs/use-cases.md#lost-chat-receipt)
- [Try two tasks in a sample project](docs/use-cases.md#tutorial-two-tasks-one-prepared-workspace)
- [CLI reference](docs/cli.md) · [Benchmarks](benchmarks/README.md) · [All guides](docs/README.md)
- [Contributing: run `./check` before you push](CONTRIBUTING.md)

## License

Copyright 2026 nayajunischal. Licensed under the [Apache License 2.0](LICENSE).
