# Twiggle CLI reference

Run `./twiggle -C /absolute/path/to/checkout COMMAND` from the Twiggle
repository, or run the bundled [Python entry point](../skills/twiggle/scripts/twiggle.py)
directly. `-C` precedes the command and defaults to the current directory.
Use `twiggle --help` for all commands and `twiggle COMMAND --help` for
individual options. The guide, `demo` and `setup` work outside a Git checkout.
Use Git 2.36+, Python 3.9+, macOS or Linux.

## Child environment

`twiggle --version` prints the CLI version. Put global options before the
command. For example:

```sh
twiggle --restricted-env --pass-env BUILD_TARGET run LEASE -- make test
twiggle --restricted-env --pass-env UV_OFFLINE sync --needs python --dry-run --json LEASE
twiggle --restricted-env mcp
```

By default, project variables such as `APP_TOKEN`, cloud keys, package
registry credentials, SSH agent sockets and `DATABASE_URL` are inherited.
Twiggle captures chat IDs, launcher tickets, attachment data and MCP control
variables internally before Git discovery. It removes `OPENCODE_CONFIG_CONTENT`
and names starting with `CLAUDE_`, `CODEX_`, `OPENCODE_`, `OPENAI_` or
`ANTHROPIC_` containing `TOKEN`, `KEY`, `SECRET`, `AUTH`, `PASSWORD` or
`CREDENTIAL` (case insensitive). In default mode only, an explicitly
launched agent (`start` / `resume`) receives its own host settings for login.
Claude also gets Anthropic settings, Codex gets OpenAI settings and OpenCode
can use both providers.
This name filter cannot identify every secret.

`--restricted-env` limits inheritance for this invocation, including Git
hooks, setup, package managers, launched hosts, MCP commands and previews:

* `HOME PATH USER LOGNAME SHELL TMPDIR TEMP TMP TERM LANG LC_ALL LC_CTYPE LC_MESSAGES TZ NO_COLOR`
* `XDG_CACHE_HOME XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME CLAUDE_CONFIG_DIR CODEX_HOME`
* Existing project variables selected with repeated `--pass-env NAME`.
  Supply names only. Private controls, `TWIGGLE_*` and filtered host
  credentials are reserved. MCP clients cannot change the server's list.

Use the same flags for setup, refresh, verification, tests and preview reuse.
The clone's `align` policy and manager-specific checks still apply. Twiggle
can add settings needed for the requested operation, such as service URLs,
ports, setup policy and new agent tickets. A restricted launch may need a
separate login. Use trusted absolute paths. Programs can still read files,
Git config, credential helpers and shared services, and can print secrets
into logs or MCP responses. See [security policy](../SECURITY.md).

## Interactive terminal

`twiggle` or `twiggle -C "$repo"` shows a command picker in your shell.
Use **↑ / ↓** or **k / j** to move, **Enter** to run the selected command,
or **Esc** or **q** to cancel. Your shell history stays visible. The picker
shows the equivalent CLI commands when there is room. Outside a checkout
you can try the demo or check your agent setup.

![Inline keyboard picker with worktree counts on a light background](welcome.png)

Sprig the sloth sleeps in a pocket beside the project name. The picker uses
the terminal's foreground color for text and artwork. It hides Sprig when
the terminal is short or the project name or counts need the space.
The `›` marks the selection even with `NO_COLOR=1`. [Dark terminal example](welcome-dark.png).

`twiggle --brief` prints the overview and exits immediately. In a project,
the overview shows the current branch, chat routing setting, registered
Git worktrees, Twiggle reservations and held live permits. A busy registry
shows “Summary unavailable” instead of making you wait. Use `twiggle status`
for individual branches, owners and processes.

### Go to a workspace

To change directories in your current terminal, put `twiggle` on `PATH`,
run `twiggle setup --shell` once and open a new Bash or Zsh session.
From anywhere in the clone, try:

```sh
twiggle cd                 # Type to filter, ↑/↓ to select, Enter to go, Esc to cancel
twiggle cd login-fix       # Unique part of a branch name
twiggle cd task/login-fix  # Exact names take priority
twiggle cd main            # Primary checkout, even if its branch is called trunk
twiggle cd -               # Previous directory, like cd -
twiggle path login-fix     # Print just the absolute path
```

The picker searches branches, owners and paths. Press **Ctrl+U** to clear
the search. If a shortcut matches
several branches, use a full branch name. `refs/heads/main` selects a
literal `main` branch checked out elsewhere. `twiggle path` with no
argument prints the current worktree root. From outside the clone,
use `twiggle -C /path/to/project cd` or `twiggle -C /path/to/project ui`.

Navigation never checks out a branch or takes a reservation. Treat another
writer's workspace as read-only. A released directory can be reused at any
time, so Twiggle excludes idle slots and rechecks the selection before
opening it. Visiting a directory doesn't keep it reserved.

If someone switches branches in a reserved workspace, the picker and
dashboard show the checked-out branch and the original reservation.
Search for either name. `twiggle cd` prefers an exact checkout match;
if only the reservation matches exactly, it opens that folder and tells
you which branch is checked out. `twiggle path` and explicit `refs/heads/`
lookups never follow a reservation to a different branch.

The workspace stays in `review` until the reserved branch is restored.
`status --json` keeps `branch` as the reserved name and adds
`checked_out_branch` for this mismatch. Lease checks, managed commands
and release still require the reserved branch.

Without the shell integration, `twiggle cd` and the dashboard's **g**
print the chosen path. For scripts or other shells, check that lookup
succeeded before changing directories:

```sh
dir=$(twiggle path login-fix) && cd -- "$dir"
```

`setup --shell` installs only a marked `twiggle` function in `~/.bashrc`
or `${ZDOTDIR:-$HOME}/.zshrc`, selected by `$SHELL`. You can specify
`twiggle setup --shell bash` or `twiggle setup --shell zsh`. Bash login
shells must load `.bashrc` for the function to be available. Run
`twiggle setup --shell --check` to check the file or
`twiggle setup --shell --remove` to remove the intact block, then open a
new shell. Agent setup is independent.

### Full dashboard

`twiggle ui` or `twiggle -C "$repo" ui` opens the keyboard dashboard in
Worktrees. Outside Git it opens the menu. Use a UTF-8 terminal at least 46
columns by 17 rows with Python's standard `curses` module.

![Worktrees showing two running commands, their branches and owners, with a small Sprig in the header](worktrees.png)

Read the **State** column for each workspace's status, and press **Enter**
to see its details. Sprig stays small in the header and changes only to
celebrate when the dashboard demo succeeds. The artwork uses Unicode
Braille characters and needs no terminal graphics support.

| Key | Action |
| --- | --- |
| ↑ / ↓ or `k` / `j`, Enter | Select a menu item, inspect a workspace or scroll a report. |
| `g` in Worktrees or details | Exit and [go to the selected directory](#go-to-a-workspace). |
| `o` / `v` | Open the selected folder in Finder or the Linux file manager (`xdg-open`) / VS Code (`code` on `PATH`). |
| `c` | Copy the absolute path using `pbcopy` on macOS or `wl-copy`, `xclip` or `xsel` on Linux. |
| `s` | Edit [workspace and live limits](#capacity) for this clone. |
| `1`–`4`, Tab or ← / → | Worktrees, Activity, Doctor, Agents. |
| `5` on the menu | Run the two-task demo in a disposable repository. |
| `r` / `w` | Refresh once / toggle a five-second watch in Worktrees or Activity. Watch ends on switching pages or quitting. |
| `d` in Worktrees | Sample disk allocation once. `du` can take time on large checkouts. |
| `e` in Agents, then `y` | Confirm changing the displayed clone's chat setting. Esc cancels. |
| `?`, Esc, `q` | Command guide, back, quit. |

Views use `status` and `doctor` data. They don't display leases or give
control of another task's processes. `TWIGGLE_PLAIN=1`, CI, pipes,
redirected input or output and unsupported terminals get a static guide
and exit. For scripts use `status --json` or `doctor --json`.

## MCP server

`twiggle mcp` (or `twiggle -C "$repo" mcp`) serves one project to any
[Model Context Protocol](https://modelcontextprotocol.io) client over stdio.
Start it in the clone's primary checkout, after `twiggle enable`, and
register it once per client:

```sh
claude mcp add twiggle -- twiggle --restricted-env mcp
codex mcp add twiggle -- twiggle --restricted-env mcp
```

| Tool | Behavior |
| --- | --- |
| `twiggle_acquire` | Reserve a workspace on a new task branch (`branch`, optional `task`, `needs`, `cold`, `base`) through the same path as `work`, with the same [starting commit](#starting-commit). Returns a `receipt`, plus `branch`, `path`, `id`, `base`, `base_ref` and, when they apply, `base_note`, `copied` and `not_copied`. |
| `twiggle_check` | Verify a reservation by `receipt`. |
| `twiggle_run` | Run arbitrary code in the workspace. The command is an argv array and can itself invoke a shell. The server sets the [child environment](#child-environment). Returns `exit_code`, `timed_out` and the last 20,000 characters of `stdout` and `stderr`; `prepare` records successful setup; `timeout` defaults to 600 s, after which the command's process group gets `SIGTERM`, then `SIGKILL` 10 s later. If the server is gone by then, the command stops itself within another 20 s. Cancelling the request stops it at once in the same way. If a process it started is still running afterwards, for example one that left the group, the result has `output_incomplete` and a `warning`, and the workspace stays busy until that process exits (see below). |
| `twiggle_release` | Return a clean, idle workspace by `receipt`. Refusals leave it reserved. |
| `twiggle_list` | MCP reservations in this clone, without receipts, plus pool and live capacity. |
| `twiggle_status` / `twiggle_preflight` | Read-only reports, as `status --json` and `preflight --json`. |

Every call runs the regular CLI. Acquisition follows the chat rules of
`work`: the clone must be enabled, the server must run in the primary
checkout, and it refuses inside a Twiggle-launched session. Calls on an
existing receipt (check, run, release) keep working after `twiggle
disable` and from any checkout of the same clone, so started work can be
finished and released; disabling only stops new reservations. Arguments
are checked against each tool's schema before anything runs, and a
request without an ID is never acted on, since its reply could not be
delivered.

Reservations are bound to a private per-clone key the way a chat's are
bound to its session ID. The key lives outside the project and its `.git`
folder, in `$XDG_STATE_HOME/twiggle/mcp-keys/` (by default
`~/.local/state`), in owner-only folders that Twiggle refuses if they are
shared or linked. The first acquisition creates it; a key left in
`.git/twiggle-mcp.key` by an older version is moved there once, so its
receipts keep working. Once the private key exists it is the only one
used: an old copy that is damaged or differs is left alone and never
blocks the server, and removing the moved copy is retried at each start
until it succeeds. The receipt is an HMAC of the reservation's sealed
lease under that key, so the server keeps no state: after a restart or
crash the same receipt still works, and once the reservation is released
or its slot reused, it no longer does. A branch name never grants access.
Keep receipts out of reports and commits. The key is removed from the
environment before any project command, Git hook or setup script runs.
It keeps receipts from being derived by an agent that can only read its
checkout or the shared Git folder. It is not a boundary against code that
runs as the same user: `twiggle_run` itself runs any command as you.

If a control command (reserve, check, release) takes longer than five
minutes, the tool reports that its result is unknown and leaves it
running rather than interrupt a transition. The server chooses each
lease itself, so a reservation that completes late still has a receipt:
the timeout message names it. Check with that receipt before retrying.
Replies from control commands are returned whole, never truncated.
Bytes that aren't valid UTF-8 appear as `�`. If
the chat that held a receipt is gone, close its writers and run
`twiggle recover BRANCH` in a terminal.

Each task command is held, from before it starts until it is confirmed
gone, by files in the registry's `holds/ID/` folder (`.git/twiggle/`, or
`.git/patch-env/` in older clones). A small relay reads the command's
output, keeps only the end of it on disk, and holds a lock until no
process can still write to that output, including a background process
that started its own session. The command's process group is recorded
until every member has exited, which covers members that closed their
output. While either applies, the workspace reads as running: `check`
reports it, and release, reuse, removal and any other command refuse,
also across server restarts. The command itself waits until its group is
recorded, so if recording fails it is stopped before running anything.
The relay confirms in a `done` file that both output streams ended, and
records whether each stream's output could be saved; a stream it could
not save is reported in `output_lost`. The final saves and that file
share a deadline of a few seconds after the output ends. The tool call
waits a few seconds longer than that after the command exits, so
`output_lost` is reported whenever finishing fits in that window; if a
process keeps the output open past it, the call returns with
`output_incomplete` instead. Once the command has exited or timed out,
its exit code is always returned. Trouble removing these files never
replaces it: every file that could not be removed is named in
`cleanup_warning`, whether or not the command is confirmed finished, and
a later `check` or `status` removes it once nothing is running. A saved
stream that cannot be read, or that the relay confirmed saving but is
missing or damaged, is returned empty and named in `output_unavailable`,
with the other stream intact. If the `done` file
cannot be read, or is not exactly one `saved`/`lost` record per stream,
completion is unconfirmed: the call still returns the exit code and the
readable output, reports `output_incomplete`, and keeps the files for a
later `check` or `status`.
If the relay cannot write the file by
then, it exits without it. If it stops without
that confirmation, Twiggle cannot rule out a surviving writer, and the workspace stays busy until a person confirms with
`twiggle recover BRANCH` in a terminal. Cleanup touches only Twiggle's
own file names, never output another call has yet to read, and still
honors locked output files left by an earlier revision. Twiggle never
signals such a process; the hold clears once it exits. A command that leaves background processes
in its group therefore keeps its workspace busy until they stop. A
process that leaves the group and closes all of its inherited output
cannot be tracked this way.

## Chat setup

| Command | Behavior |
| --- | --- |
| `setup` | Link this skill and install a marked, conditional block in [personal instructions](agent-launchers.md#use-an-existing-chat). Updates an intact earlier rule in place. Refuses edited blocks. Safe to repeat. Leaves out the Codex instructions, and says so, when it finds no `codex` command, `~/.codex` folder or `CODEX_HOME`. Run it again after installing Codex. |
| `setup --check` | Read-only. Prints `Ready`, `Update` (older rule) or `Absent` per destination; exits 1 if incomplete, outdated or conflicting. |
| `setup --remove` | Unlink matching skill symlinks and remove intact rule blocks. Conflicting links or edited blocks require manual review. Also removes the Claude Code allow rules Twiggle added, keeping any you wrote yourself. |
| `setup --permissions` | Opt in to [Claude Code allow rules](agent-launchers.md#claude-code-permissions) for the read-only check and lease commands, so a chat doesn't stop at each prompt. Other settings are kept, and the rules it added are recorded under `~/.local/state/twiggle`. Never allows `run`, `recover`, `gc`, `setup` or `enable`. |
| `enable` / `disable` | Set `twiggle.enabled` in local Git config for this clone and its worktrees. Returns `enabled`, `scope` and `root`. Existing reservations survive. |
| `align show` / `align set NAME...` / `align remove` | Inspect, replace or remove the clone's [Python alignment](#python-alignment). Independent of chat routing. |
| `work HOST BRANCH [--parallel] [--compact] [--explain] [--base REF] [--task TEXT] [--cold \| --needs PARTS \| --fresh]` | Reserve from an enabled, unleased primary checkout, at the [default branch](#starting-commit) unless you pass `--base`. `--parallel` permits independent tasks in one identified chat and implies `--compact`. No host launch, fetch or dependency install. |
| `current [BRANCH \| --all]` | Read-only lookup in the original chat. Returns a private chat handle in `lease`, plus `id`, `path`, `branch`, `base` and `running`. `--all` returns `session_available` and a `reservations` list. |
| `recover [BRANCH \| ID]` | Operator-only fallback to release a clean, abandoned chat workspace, or to free one left behind by an [interrupted command](#interrupted-commands). Requires a separate interactive terminal, `lsof` and confirmation of the displayed owner. Specify the exact branch or ID if several reservations exist. |

`work` is for an already open conversation. It generates an owner label
and refuses linked worktrees and inherited `TWIGGLE_SESSION` values. A
short `--task` hint guides setup selection; `--cold` or `--needs` overrides
inference. `--fresh` bypasses existing slots. `check`, `run` and `release`
use the returned lease. Unlike `start`, there is no host ticket, automatic
pause or `resume --conversation` binding. Resume in the same chat and check
the lease before the next edit.

### Chat receipts

Use `work --compact` inside a chat. Its JSON contains `lease`, `id`,
`branch`, `path`, `base` and `action`. With a supported session ID the lease is an
`@chat-…` handle. Both forms of `work` record the binding, so `current`
can replace even a completely discarded response. A `work` for a second
branch in the same identified chat and clone requires `--parallel`. The full
`work` response still contains the original random token for compatibility.

It's safe to repeat `work` for the same branch in the same chat. Twiggle
verifies the reservation again and returns it with `"action": "existing"`,
its `@chat-…` handle, the original `base` and `running`. Nothing is reserved,
reset or set up again, and other options such as `--fresh` are ignored. If
`--base` now names a different commit, `base_note` says it wasn't applied.
This also works from inside the task's workspace. It needs a usable session
ID, and never applies to MCP, whose clients share one identity: there, a
repeated branch is refused.

The registry never stores a lease: it keeps only `sha256:` and the
lease's digest, so reading `.git/twiggle/registry.json` gives another chat
nothing it can release, check or run with. A reservation made by an
older version, whose raw lease is still stored, keeps working until it is
released.

Nor does the registry hold a chat handle. For each chat reservation it
stores a `v2:` verifier, and the handle is a separate HMAC: both are keyed
by the chat's private identity and the sealed lease, in different domains,
so the stored value says nothing about the handle. This matters most for
MCP, where every client of a clone shares one identity and only the receipt
tells reservations apart. A reservation made before `v2:` verifiers stored
the handle's own digest; it keeps its handle until it is released.

For [parallel tasks](agent-launchers.md#parallel-tasks-in-one-chat), use
`current --all` to reconcile the batch. Plain `current` returns `lease: null`
and `session_available` for no match and refuses to choose among multiple
reservations. `current BRANCH` requires an exact, verified match in this
chat. A missing branch is an error, not permission to replace a draft.
`--parallel` requires a valid session ID for the requested host. Normal
pool limits and branch uniqueness still apply.

If the shell lacks a usable session ID, `--compact` includes a private
random token instead. Keep it for later turns. `current` cannot infer
ownership from an owner label, branch, directory, or there being only
one reservation. `session_available: false` indicates missing, invalid
or ambiguous session context. Disabling new chat routing still allows
an existing reservation to be checked or released.

`recover` releases through the normal checks and **never prints the lease**.
It only works from the primary checkout, outside agent sessions, with
interactive input and stderr. Enter cancels. It refuses borrowed checkouts,
launcher sessions, busy commands and newly recorded manual acquisitions,
unless the workspace was [interrupted](#interrupted-commands). Legacy reservations have no command marker; only the
old `HOST:xxxxxxxx` owner format is eligible. Verify ownership yourself.
See [lost chat receipt](use-cases.md#lost-chat-receipt).

### Starting commit

`work` and the MCP server start a task from the default branch, even if the
primary checkout is on another branch. That keeps your unfinished commits out
of an unrelated task. To build on them, pass `--base HEAD`.

They only read local refs and never fetch. The default branch is the one
`origin/HEAD` names, else `main`, else `master`. If your local copy is behind
the last fetched `origin` copy, the task starts from the `origin` copy. If your
local copy has commits of its own, it starts from the local one. If none of
these branches exists, `work` refuses and asks for `--base`. It also refuses a
new branch name that a remote already has, such as `origin/feature/x`. Add
`--base origin/feature/x` to build on those commits.

| Receipt field | Meaning |
| --- | --- |
| `base` | The full commit ID the task starts from. |
| `base_ref` | Where that commit came from: `main`, `origin/main`, or what you passed to `--base`. |
| `base_note` | What the task doesn't include, if anything: commits on your checkout when the default was used, uncommitted changes, and possibly newer commits when `origin` was last fetched a day or more ago. |
| `copied`, `not_copied` | Files brought in with [`sensitive copy`](#private-backups-of-sensitive-files), and why any weren't. |

`plan` and `preflight` use the same commit. `acquire`, `start` and `prewarm`
[fetch first](#workspace-lifecycle).

### Interrupted commands

If a `post-checkout` hook fails, or you stop a command with Ctrl-C, `work`,
`acquire`, `release`, `prewarm` and `gc` put things back as they were. `SIGTERM`
and `SIGHUP` do the same. A new folder and its unused branch are deleted, a
reused folder returns to its previous commit, and a reservation being released
stays valid, so you can try again. Twiggle deletes only files that Git wrote
from a commit. If a hook created or changed a file, the folder stays as it is.

That folder can't be used until you free it. The same applies if the command
was killed with `SIGKILL`, which it can't react to. `twiggle status` shows the
workspace as `review`, and `twiggle doctor` names the command to run in a
separate terminal at the primary checkout:

```sh
twiggle recover task/example
```

It first refuses if a process still uses the folder, except for an interrupted
`--handoff`: that folder is your own checkout, and nothing in it changes. Then `workspace` in its
result says what happened:

| `workspace` | Meaning |
| --- | --- |
| `available` | The folder is back in the pool. |
| `removed` | The folder is gone, and so is its unused branch. If you deleted the folder of a reserved task yourself, its branch is kept. |
| `reserved` | An interrupted release was undone. The holder can continue, or release it again. A reservation made by `work` is released right away. |
| `kept` | The folder holds something Twiggle can't account for. It stays where it is, with its branch, as an ordinary Git worktree outside the pool. Save what you need, then use `git worktree remove`. |

An interrupted `sync` has its own recovery: run the same `twiggle sync` again.

## Identifiers and output

| Name | Meaning |
| --- | --- |
| `BRANCH` | A new literal Git branch name, unique in the clone. The branch survives release. |
| `REF` | A local revision that resolves to a commit. A full commit ID pins a batch to the same code. |
| `ID` | A public slot identifier. Stable across uses of that directory. Only `gc --remove` selects by ID. |
| `LEASE` | The private 32-hex token from `work` or `acquire`, a chat-bound `@chat-…` handle, or a local `@` launcher ticket from `start`. One reservation only. |
| `HOST` | `claude`, `codex`, `codex-app` or `opencode`. |
| `OWNER` | A label for `inspect` and `status`, typically `tool:session`: 1–1024 printable characters, no control characters. A label cannot authorize a command. |

Commands produce JSON on stdout unless noted. `work`, `release`, `recover`,
`enable` and `disable` print a short summary instead when stdout is a terminal
and no agent chat is detected; `--json` keeps the JSON there too, and pipes
always get it. A mistyped command names the closest ones. Keep `lease`, `session` and
private stderr out of reports. Refusals print `twiggle: ...` to stderr and
exit 1, with an [error code](#error-codes) for programs. Argument errors exit 2. A successful report can still contain
`issues`, `review` or `skipped` entries. A host or test can exit nonzero
while its reservation remains valid.

Anyone who can write in the shared Git folder, agents included, can change
what Twiggle reads there, so Twiggle treats it with care:

- Plain-text `status` and `doctor` output shows control and format
  characters (terminal escapes, tabs, newlines, carriage returns,
  bidirectional overrides) in owners, branches, paths and process names as
  `\x1b`-style escapes.
- Every Git command Twiggle runs turns off `core.fsmonitor`, so a monitor
  set in the repository's config never runs, even for `status`.
- A registry larger than 16 MiB, or one whose workspace IDs are not 16 hex
  digits, is refused before any ID names a file. This holds for every
  read, including the second one a listener scan makes during a switch.
- MCP task files under `.git/twiggle/holds/` are created, written, read
  and removed only by name inside folders opened without following links
  and owned by the user. `twiggle_run` keeps those folders open for the
  whole task and hands the slot folder's descriptor to the output relay,
  so exchanging a folder for a link while a command runs changes nothing
  the task writes or reports. A link planted beforehand makes `check`,
  `run` and `release` refuse; nothing it points to is read or removed.

### Error codes

When a command fails with exit code 1 and an agent or a program is reading,
the last line Twiggle prints to stderr is JSON:

```text
twiggle: this chat already has a reservation; run twiggle current --all. Only for a new independent task, use work HOST BRANCH --parallel
twiggle-error: {"code": "chat_has_reservation", "next": "twiggle current --all"}
```

- `code` is stable. The message above it can change between versions.
- `next` is a command an agent can run itself. It's there only when one
  command is a safe next step for everyone, so many codes don't have it.
  MCP clients don't get it: they have tools instead.
- `ask_user` is a command only a person should run. An agent should show it
  and wait.

If `run` exits 1 without this line, Twiggle ran the program and the program
failed. A person at a terminal sees only the message. Argument errors (exit 2)
and interrupted commands have no code.

| Code | Meaning |
| --- | --- |
| `agent_attached` | A launched agent still holds the workspace. Close it first. |
| `branch_changed` | The workspace is no longer on its task branch. |
| `branch_exists` | Git already has that branch, here or on a remote. Choose another name, or add `--base` to build on it. |
| `branch_reserved` | Another chat or tool holds that branch. |
| `chat_has_reservation` | This chat already holds a different task. |
| `error` | Something failed unexpectedly, for example reading a file. |
| `git_in_progress` | A merge, rebase or similar is unfinished in the workspace, or a stopped Git left a lock file there. The message names it. |
| `ignored_files` | Release found ignored files that need a decision. The message names them. |
| `interrupted_sync` | A `sync` was cut short. Run the same `sync` again. |
| `invalid_branch` | Not a usable new branch name. |
| `launched_session` | Twiggle started this agent, so it already has a workspace. |
| `live_slots_full` | No live command slot is free. |
| `needs_recovery` | A change was cut short or a folder is gone. Only a person can free it. |
| `no_chat_identity` | `--parallel` needs a chat session ID that isn't available. |
| `no_default_branch` | Twiggle can't tell where to start. Pass `--base`. |
| `no_reservation` | This chat doesn't hold that branch. |
| `not_enabled` | Twiggle is off for this clone. |
| `not_primary` | `work` for a new task must start in the primary checkout. |
| `outdated_git` | Git is older than Twiggle supports. |
| `pool_full` | Every workspace is taken or blocked. |
| `primary_leased` | The primary checkout itself is lent to a task. |
| `refused` | Any other refusal. Read the message. |
| `setup_needed` | Dependencies for this check aren't set up and verified yet. |
| `several_reservations` | This chat holds several tasks. Name the branch. |
| `uncommitted_changes` | The workspace has changes that would be lost. |
| `unknown_lease` | The lease expired, or belongs to another chat. |
| `unpushed_submodule` | Removing the workspace would delete the only copy of commits or a stash in one of its submodules. Push them first. |
| `workspace_busy` | A command or process is using the workspace. Try again later. |

### Command timings

Add `--timings` **before** the command to emit one `twiggle-timing: ` line
followed by JSON on stderr when the CLI exits normally. For example:

```sh
./twiggle -C "$repo" --timings inspect
./twiggle -C "$repo" --timings check "$session"
```

The record has `action`, `elapsed_ms` and `events`. Each event is
`[label, start_ms, duration_ms]`, relative to the end of argument parsing.
Labels cover direct children (`git.status`, `lsof`, `npm`, `program`, etc.),
`flock` calls and `fsync`. Overlapping durations do not add up to elapsed
time. A managed live launch also emits a `guardian` record with its own clock.
Each process keeps at most the last 4,096 events. If a long queue wait or
service hold exceeds that limit, `dropped_events` counts omitted samples.
Use an external timer to include interpreter startup, parsing and exit.

Timing records omit arguments, file paths, credentials, child output and
prompt text. Ordinary stderr can still contain a session handle, messages
from the host or output from the task. Keep it private. The option does
not change stdout, launch a daemon or save reports in the registry.
See [the measurement guide](../benchmarks/performance.md).

### Capacity

Each clone defaults to **8 managed workspaces** and **3 simultaneous live
commands**. Open `twiggle settings` or press **s** in `twiggle ui`. Use
**↑ / ↓** to choose a limit and **← / →** to adjust it. **Enter** saves
and **Esc** cancels.

![Workspace settings with Sprig the sloth beside the workspace and live command limits](settings.png)

You can also start from a preset and fine-tune it:

| Key | Preset | Workspace slots | Live commands |
| --- | --- | ---: | ---: |
| `1` | `light` | 4 | 2 |
| `2` | `standard` | 8 | 3 |
| `3` | `power` | 12 | 4 |
| `4` | `heavy` | 16 | 6 |

For scripts or a quick change, use:

```sh
twiggle settings --json                # read the current limits without opening the editor
twiggle settings --slots 12            # 1–32; keep the current live limit
twiggle settings --live 4              # 1–8; keep the current workspace limit
twiggle settings --slots 10 --live 2   # save both together
twiggle settings --preset power        # 12 workspaces and 4 live commands
twiggle settings --reset               # set this clone to 8 and 3
```

Settings use the existing `twiggle.poolLimit` and `twiggle.liveLimit`
keys in local Git config, shared by the clone's worktrees. Raising the
workspace limit creates nothing immediately. Lowering it leaves existing
workspaces and reservations in place. Twiggle can reuse idle workspaces
and only creates a new workspace when it fits under the limit.

If the pool is full and no suitable workspace is available, Twiggle
automatically frees just enough slots for the new task. Only **previously
released** workspaces with a verified missing directory and a commit still
on a local branch qualify. If you switched back to the task branch after
release, it can have newer commits as long as it still contains the released
commit. Twiggle replaces the registry entries and uses
a new directory. It leaves Git worktree metadata, branches and commits alone.
Reservations, interrupted operations and uncertain cases stay protected.

`twiggle status` labels eligible entries `reclaimable`. They still count
toward the pool until a request needs the space.
`twiggle preflight --json` previews the IDs in `workspace.reclaim` without
changing the pool. `twiggle work ... --explain` reports the IDs actually
replaced in `selection.reclaim`. Neither field appears when no recovery is needed.

`settings --json` and `status --json` report `pool_limit` and `live_limit`.
Piping `twiggle settings` prints the limits without prompting. Invalid
values are refused. Queued live commands reread the live limit
before each admission, so lowering it takes effect without a restart;
running work is never stopped. Pressure signals still lower the scheduled
live limit to two, and `prewarm --count` is capped by the pool limit.

## Discovery

| Command | Result |
| --- | --- |
| `demo` | Human-readable, offline tutorial. Creates and disposes of a temporary Git repo and Python environment. |
| `inspect` | Worktrees, current checkout's setup profile, predicted npm slots and actual `deps` request counts, plus disk pressure. |
| `plan TEXT [--base REF]` | Preview the `tier`, `cold` preference and `needs` list for a local commit ([default branch](#starting-commit) unless given). |
| `preflight [TEXT] [--base REF \| --lease LEASE] [--level LEVEL] [--needs PARTS \| --cold \| --fresh] [--live] [--services LIST] [--shared LIST] [--isolated] [--routes NAME] [--explain] [--json]` | Estimate setup, workspace selection and live blockers. See [environment preflight](#environment-preflight). |
| `status [--json] [--port PORT] [--disk]` | Owners, worktrees, processes, listeners, usage, permits, queue, pressure, service reservations and reuse counters. |
| `doctor [--json]` | Readable prerequisite summary, detected project types, scoped installs and issues. `--json` returns the full profile, registry and executable paths; missing executables are `null`. `bytecode_cache` is the private folder holding Twiggle's compiled modules, or `null` when it is unusable (writable by others, or not writable and searchable by its owner) and each command compiles afresh. |

Scripts that previously parsed `doctor` should use `doctor --json`. The
summary can show a lower limit for queued live commands under resource
pressure even when all prerequisite checks pass.

The reports after `demo` read local state without creating a pool, fetching,
installing dependencies or starting a host. `doctor` finds executables on
`PATH`; it cannot check sign-in, desktop installation, project trust or
filesystem permissions inside a host sandbox. `codex-app` uses the `codex`
executable. A Git discovery or registry error can stop the report itself.

`profile` includes `fingerprint`, committed `inputs`, `detected` ecosystems,
selected `scripts` by name, and `modified_inputs`. A matching
`preparation_matches` describes recorded setup, not runtime health.
The last acquired or prewarmed commit can supply cached input metadata.
`inspect`, `check` and `plan` do not populate this cache. Git still resolves
the revision for each request; edits are checked separately from the cache.

`status --json` distinguishes the hard `live_limit` from
`resources.scheduled_limit`. `resources.pressure` flags disk, CPU and memory
pressure; `null` means unknown. `activity` counts completed acquisitions by
action, releases, requested components and matches at acquisition since the
upgrade. Matches are hints, not a count of skipped installs. `deps_totals`
counts actual `deps` results. `queue` uses public slot IDs.
`usage.managed` and `usage.unmanaged` give separate process counts, CPU
percentages and RSS in KiB. With `--disk`, `usage.pool_allocated_kib` sums
the managed checkout allocations or returns `null` for incomplete coverage.
Cloned files may share physical blocks. These totals do not measure the
entire host. Check `usage.scan` before interpreting them.

### Resource levels

`preflight --level LEVEL --json` estimates the smallest useful step.
`provisioning.requested` and `recommended` show the requested and affordable
levels. `matched` lists usable keys in the selected slot. `prepare` lists
missing keys to consider when there is headroom, never an install order.
If `headroom` is false, defer new setup and live launches. An explicit
`--level test` with missing setup reports `defer_setup` under pressure.

| Level | Use | Execution |
| --- | --- | --- |
| L0 `read` | Questions and reviews | Read in place. Skip allocation and dependency checks. |
| L1 `edit` | Source-only change | `work HOST BRANCH --cold` for a new task. |
| L2 `test` | Targeted verification | `run --level test --needs PARTS` checks those keys on the held lease. No live permit. |
| L3 `preview` | One foreground preview | `run --level preview --needs PARTS` checks only its required components. |
| L4 `full` | Combined application | `run --level full` requires every recognized root. |

```sh
twiggle preflight --level test --needs python --lease "$lease" --json
twiggle run --level test --prepare-part python "$lease" -- uv sync --locked
twiggle run --level test --needs python "$lease" -- .venv/bin/python -m pytest tests/test_orders.py
twiggle preflight --level preview --needs node --services none --lease "$lease"
twiggle run --level preview --needs node --services none "$lease" -- npm run dev
```

Use the setup line **only for approved, missing setup**. A match returns
`action: reused` without running the command. Stale or existing unrecorded
trees require review. Preparation and new live commands defer on pressure
or unknown signals. An already prepared targeted test may proceed. Without
`--needs`, guarded tests and previews use the lease's requested keys or
every recognized root. Use the same keys in preflight and execution.

Guarded previews and full launches require either `--services none` for
a service-free application or explicit engines, e.g. `--services postgres,redis
--isolated`. The latter is **your declaration** that the application
consumes the isolated routes, not proof from Twiggle. Preflight labels
this `declared_isolated`. A Redis queue needs a complete
[application profile](#application-routing). Shared endpoints remain
blockers. `--wait` retains normal queue limits and rechecks readiness after
admission. Commands without `--level` retain their existing behavior.

### Environment preflight

```sh
twiggle preflight "full stack preview" --services postgres,redis --shared queue --explain
twiggle preflight --needs python:services/api --json
twiggle preflight --lease "$session" --live
```

The first two commands estimate a **new** reservation at the
[commit `work` would use](#starting-commit). Match the task hint or selectors you will use for `work`.
The third checks the **actual** reserved branch, including changed setup
inputs. Use the original chat for a chat-bound receipt. No fetch, install,
reservation, Docker query or registry update is needed. Other writers may
change availability between this snapshot and allocation.

- `workspace.action`: `none` for `--level read`, otherwise `create`, `reuse`, `current` or `blocked`. Only a
  public slot ID appears. `reuse` alone says nothing about dependencies.
  `--explain` lists the candidates for a new reservation in the terminal.
  JSON always includes these [ranking details](#why-this-workspace) under
  `workspace.candidates`. A held lease has no competing candidates.
- `components` describes the requested keys. Without a hint it lists
  recognized roots; `--cold` skips this estimate. `matched` checks recorded
  inputs, context and directory identity. `stale` (changed inputs or tree)
  and `missing` (no evidence) appear in `setup_required`.
- `review_required` separates `unrecorded` (directory or project stamp,
  no component record) and `revalidation_required` (existing record needs
  a compatibility check) from missing setup. Neither is a hit. Check the
  exact key in `matching_components`, even if `preparation_matches` is true.
- `--live`, a `preview` or `live` hint, `--services` or `--shared` requests
  a live assessment. Declare required services with `--services postgres,redis,queue`
  or known shared mutable endpoints with `--shared queue`. Here `queue`
  means application jobs, separate from Twiggle's launch queue.
  PostgreSQL and Redis routing stays `unverified` unless explicitly declared
  with `--isolated`; `queue` in a routed profile uses the requested Redis
  engine. Omitted services leave application isolation unverified. Use
  `--services none` only for a known service-free preview. The report doesn't
  read `.env` or prove that application code consumes injected settings.
- `decision`: `blocked` means no usable slot. `defer_live` flags unresolved
  setup, shared or unverified services, unavailable capacity, resource
  pressure or missing signals. Prefer a targeted local check. For non-live
  tasks, `review` indicates uncertainty and `setup_required` lists missing
  work. `defer_setup` holds off on new setup for a guarded test under
  pressure. `ready` means the requested checks found no blocker, not that a
  launch is authorized. The report is advisory; `run` keeps its normal guards.

All successful reports exit zero. Scripts should read `decision` from
`--json`. Invalid arguments, failed Git checks and invalid leases exit nonzero.

### Process inventory

```sh
./twiggle -C "$repo" status --port 4310
./twiggle -C "$repo" status --disk --json
```

`status` adds a point-in-time host sample to the registry report. `inspect`
and `check` read launch metadata without running a host process scan.

| JSON field | Meaning |
| --- | --- |
| `usage.processes` | Current user's supervised live groups and other TCP listeners with a working directory under a checkout of this clone. One row per PID, even with multiple sockets. |
| `managed`, `owner`, `slot`, `branch`, `path`, `cwd` | Supervised group membership and lease label, public workspace ID, branch and checkout. An independent listener has `owner: null` even in a reserved directory. `cwd` is reported only for a listener inside its checkout. |
| `pid`, `ppid`, `pgid`, `program`, `elapsed`, `listeners` | OS identifiers, executable name, elapsed time and a list of `{host, port}` bindings. No command arguments, service credentials or environment values are requested. |
| `cpu_pct`, `rss_kib` | `ps` CPU percentage and resident memory per process. Totals under `usage` sum displayed rows. CPU averaging depends on the OS and totals can exceed 100%. RSS can count shared pages repeatedly. |
| `usage.disk_used_kib`, `usage.disk_free_kib` | Used and free space on the checkout's volume. These include unrelated projects. |
| `worktrees[].allocated_kib` | With `--disk`, `du -skx` per checkout, including ignored files and any local `.git` directory. May count shared blocks multiple times. `null` if skipped or unavailable. |
| `usage.port.listening` | With `--port 1..65535`, `true` if a listener is visible on that TCP port, including outside this clone, `false` if none seen, `null` if unknown. Outside process details stay private. |

`usage.scan` is `ok` or an explanation of an incomplete sample. The scan
uses `lsof` and `ps`; check `doctor` for prerequisites. It can miss another
user's process, a daemon running elsewhere, or a listener that changes during
the scan. It does not reserve ports. Prefer `PORT=0` where supported.
Use `--disk` only when needed: it walks each checkout and can be slow.

## Agent lifecycle

```text
start HOST BRANCH [--base REF] [--fresh] [--cold | --npm | --needs PARTS | --task TEXT] [--reserve-only [--explain] | --hooks] [--once] [--prompt TEXT] [--release-on-success]
resume LEASE [--npm] [--hooks] [--conversation] [--once] [--prompt TEXT] [--release-on-success]
pause LEASE --closed
```

- **`start`** acquires a private managed slot. When launching a host, it prints
  the branch, path and private `@` handle on stderr before setup. The host
  inherits the terminal. `--npm` requests `deps` before launch. `--cold` prefers a
  source-only slot. `--needs` selects compatible components as for `acquire`.
  `--fresh` bypasses reuse. No flag lends the primary checkout.
- **`--reserve-only`** skips host execution and the executable check. It
  returns the acquisition JSON with `host` and `session` instead of a raw
  lease. With `--npm`, it also performs setup and includes `deps`. The
  `preparation_matches` field describes the slot at acquisition; use `check`
  for its current state. On setup failure the handle goes to stderr so you
  can recover the reservation. `--prompt`, `--once` and `--hooks` require a
  terminal launch. Codex App also rejects `--conversation`.
- **`resume`** validates a paused lease, then opens the recorded host in the
  same worktree. It keeps uncommitted edits. Specify `--npm` again if required.
  By default, this reopens only the workspace. `start` and `resume` forward
  host output and exit code when launching.
- **`--hooks`** requests launch-scoped native callbacks. `check` and
  `status --json` report `agent.events` counts and `agent.conversation_verified`.
  An empty map means no callbacks were observed. Check host trust settings.
- **`resume --conversation`** requires a verified conversation ID recorded on
  the last launch for this lease. It enables hooks again. A plain launch starts
  a new association; Twiggle never uses a host's most recent chat as a fallback.
- **`--once`** requires a nonempty `--prompt`. It runs `claude --print`
  (JSON), `codex exec --sandbox read-only` (JSONL) or `opencode run --archived
  --standalone` (JSONL) with stdin closed. With hooks enabled, a successful
  Codex `thread.started` header is also recorded as `agent.thread_started: true`.
  Host output can contain IDs and tool results. Keep it private.
- **`--release-on-success`** with `--once` attempts normal release only after
  the terminal client exits successfully and the host lock closes. Otherwise
  the normal pause or interruption rules apply. A refused release exits
  nonzero. Keep the receipt until completion is confirmed.
- **`pause --closed`** records that the external app or interrupted session
  has actually stopped writing. It refuses a held host lock. It neither kills
  a process nor releases a lease. Use `release` when finished.

See [host commands, limitations and recovery](agent-launchers.md).

## Workspace lifecycle

```text
acquire BRANCH --owner OWNER [--base REF] [--explain] [--cold | --needs PARTS | --task TEXT | --fresh | --handoff]
check LEASE
adopt PART LEASE -- PYTHON_CHECK [ARG ...]
release LEASE
```

`acquire`, `start` and `prewarm` fetch `origin` HEAD into `refs/twiggle/base`
by default, without pulling into a local branch. Without `origin` they use
local `main`, then `master`. A failed fetch stops the operation. `--base`
skips the fetch. `prewarm` also needs a ref preserving that commit.

`--task TEXT` gives `acquire` or `start` a short allocation hint. `start`
uses the prompt as a fallback when there is no explicit setup preference.
The local word matcher distinguishes documentation (`source`), targeted
dependencies, backend and full-stack work. Unclear descriptions use
`unspecified`. Plans intersect requested ecosystems with committed inputs;
they never run installers, reserve live permits or enable services. Only
`--prompt` is sent to the host. Use `--needs` or `--cold` for exact choices.

`--needs node`, `--needs python` or `--needs node,python` ranks candidates
by matching components. Ties favor an existing requested setup to recheck,
then fewer unrequested components.
The selected revision must contain recognized inputs for each request.
This is a preference, not a guarantee or an install command. If the pool
has no exact match, a partial or cold checkout can still be assigned.

For a monorepo, use install directories listed in
`profile.component_fingerprints`, for example
`--needs node:apps/desk,python:services/api`. A nested Node root needs
committed `package.json` and `package-lock.json` files; Python needs
`pyproject.toml` and `uv.lock`. The selector uses the exact relative
directory with no leading `./`, traversal, comma, colon or backslash.
Choose the directory containing the shared lock for workspace members.
Bare `node` and `python` still refer to root dependency directories.
`plan` and `--task` match simple relative paths to their closest locked
ancestor. For example, `npm test platform/packages/widget` can select
`node:platform`. When several projects could fit, check the `needs` array.
For paths with spaces, cross-directory dependencies or ambiguous requests,
pass explicit `--needs` keys.

#### Recognized setup files

A change to one of these committed files means the setup has to run again:

| For | Files |
| --- | --- |
| Node | `package.json`, `.npmrc`, `.yarnrc.yml`, `.pnpmfile.cjs`, `pnpm-workspace.yaml`, `.nvmrc`, `.node-version`, npm, pnpm, Yarn and Bun lockfiles, and package patches in `patches/` or `.yarn/patches/` |
| Python | `pyproject.toml`, `setup.py`, `setup.cfg`, `uv.toml`, `poetry.toml`, `Pipfile`, `.python-version`, uv, Poetry, PDM, Pipenv and `pylock.toml` lockfiles, requirements and constraints files such as `requirements-dev.txt`, and `.txt` or `.in` files in a `requirements/` folder |
| Both | `.tool-versions`, `mise.toml`, `.mise.toml` |

Files in a `requirements/` or patches folder count for the project that holds the
folder.

### Why this workspace?

Use `twiggle preflight --explain` for a read-only prediction. Add
`--explain` to `work`, `acquire` or `start --reserve-only` to include
`selection` in the receipt. These commands **reserve** a real workspace.
`work --compact --explain` keeps the private handle and adds the explanation.

- `selection.reason` describes the tie-break against the runner-up or
  explains why only one directory qualified or a new one was needed.
- `selection.candidates` lists managed IDs and reasons. For example,
  `reserved` is unavailable. Each ranked alternative names the winning
  ID and the first criterion that differed in `comparison.winner` and
  `comparison.criterion`, including recency or an ID tie-break. Each
  ranked, non-cold row has its own `components` and `invalidated` reasons.
  During acquisition the winner goes through final Git and listener
  validation; a refusal triggers a retry.
- `selection.unmatched_components` lists requested keys without a match
  **in the chosen slot**. `selection.unavailable_components` lists those
  with no match **in any eligible slot**. A split setup can leave the
  first list nonempty and the second empty. Neither combines two slots.
  Without requested keys both lists are empty, even on a new workspace.

With `--needs`, a project record never substitutes for a requested key
or wins a tie. With equal matches, prefer rechecking an existing requested
tree before creating another copy. Without a selector, a matching
whole-project setup takes precedence, then
compatible partial setups win over empty directories. A stale component
voids the whole-project match, not independent matches. `--cold` preserves
warm slots where possible. `--fresh` bypasses every existing directory.

### Python compatibility

`preflight --needs python --json` reports `python_checks` on the chosen
slot and each ranked alternative. `check` uses the same rules. Substitute
the scoped key for nested installations. If the inputs or directory changed
first, see `invalidated` instead.

| Status | Meaning |
| --- | --- |
| `exact` | Context and recorded environment metadata match. |
| `revalidated` | Only allowlisted shell settings changed. The isolated environment's metadata still matches. |
| `legacy_exact` | An older context digest matches and basic structure is intact. No historical interpreter stamp is available. |
| `review` | No reuse credit. `changes` names the setting groups to check, or indicates that an older record cannot explain the change. |
| `stale` | The recorded environment is incomplete or its configuration, interpreter or package directory changed. |

These checks never launch the environment or verify every installed package.
Use the [cross-chat procedure](use-cases.md#reuse-a-python-environment)
for a targeted test. Preflight does not refresh the stored baseline.

### Python alignment

By default, Twiggle inherits the client's settings. `twiggle align show`
returns `{"scope": "clone", "unset": []}` without creating a registry.
Only approve an omission when every affected project command works without
that setting. `PYTHONPATH` can supply required imports. `PYENV_ROOT` can
select a specific pyenv installation.

From the primary checkout with all reservations returned, **if both
omissions are approved**:

```sh
twiggle align set PYTHONPATH PYENV_ROOT
twiggle align show
twiggle preflight --level test --needs python --explain
```

`set` replaces the list. To omit only the import path, use `twiggle align
set PYTHONPATH`. Only these two names are accepted, without values or
duplicates. To restore inheritance, run `twiggle align remove` while idle.
Changes are refused during reservations or transitions. No tracked file,
shell profile or global host setting changes. Linked worktrees see the
same policy; independent clones do not. Use the updated CLI in every chat.

`python_alignment` in preflight, full allocation and `check` JSON lists
approved omissions, whether or not the caller had those variables. The
text report shows `Python unset` when active. `--compact` stays short.
The policy applies to all Python keys, including nested roots. It also
applies to **every** `run` child (including setup, tests and live commands),
`adopt` and hosts launched with `start` or `resume`. Routed applications
still use their stricter environment filter. Direct commands in an existing
chat bypass Twiggle; use `twiggle run` and the component's own interpreter.

This does not select an interpreter, add imports or change a stored record.
`PATH`, activation, `PYENV_VERSION`, pip and uv settings still matter. A
record made with an omitted value can require review. If preflight still
reports `review`, compare the approved setup locally. Only a legacy record
can use the explicit verification below.

### Adopt an older Python record

On an existing **managed** lease, after reviewing the interpreter, locked
dependencies and a trusted check, explicitly verify a legacy record:

```sh
twiggle adopt python "$lease" -- -m pytest tests/test_orders.py
twiggle adopt python:services/api "$lease" -- services/api/verify_environment.py
```

Choose one check that verifies the installed packages for that component.
`adopt` runs the environment's interpreter, checks its prefix and package
directory, then runs the supplied checkout script, `-m pytest` or
`-m unittest`. Check output goes to stderr. This executes trusted code:
never use a no-op or an installer as a verifier.

Only success with unchanged lease, branch, revision, component inputs,
directory identity, interpreter, configuration, environment contents and
tool context upgrades the old mark, and records its contents for the check
before reuse. This also applies to records made before that check existed. Failure leaves it intact. No other component or project
stamp is created. Preflight alone never adopts anything.

### Checking a reservation

`acquire`, `start --reserve-only` and `check` report `requested_components`
and `matching_components` as lists. Match results describe recorded setup
at the time of the check. Run `check` again after preparation. `status --json`
and `inspect` show historical `recorded_components` per slot and requests
on active leases. The inventory alone does not verify compatibility.

`acquire` returns `action` (`created`, `reused` or `handoff`), `id`, `path`,
`lease`, `branch`, `base`, `profile` and `preparation_matches`. `--handoff`
switches the current clean checkout only with the developer's explicit
permission. A borrowed checkout never becomes a pool slot.

`check` returns the current `id`, `branch`, `path`, `profile`,
`preparation_matches`, `agent`, `running` and `live`. `running` refers to a
managed command. An attached agent can be present even when it is false.

`release` rejects a busy or dirty checkout and a host that has not paused.
A visible TCP listener rooted in the target checkout also blocks release,
handoff and reuse, including prewarm. Linux reads listeners from `/proc`;
macOS uses `lsof` (set `TWIGGLE_LISTENER_SCAN=lsof` to force it on Linux).
A failed or incomplete scan, including a live listener whose working
directory can't be read, blocks that switch. Without either, Git and lock checks still
apply, but runtime detection is incomplete. `gc` also needs `lsof` to remove
slots on macOS, and on Linux when `/proc` can't answer.
A successful release detaches the pool worktree at the saved task commit or restores a borrowed
checkout's original branch or detached commit. It returns the `id`, `branch`,
`commit`, `action` and any opportunistic cleanup result. The handle expires.

For ignored artifacts, `release` keeps recognized cache directories,
regular `.yarn/install-state.gz` and `tsconfig.tsbuildinfo` files,
and standard setuptools `*.egg-info/` directories in place, including
in nested projects. A refusal names the
first blocking ignored path on stderr with special characters escaped. For
tracked or untracked changes it names the first three and counts the rest.
The lease stays valid. Shared inventory reports omit that path. See
[Python reuse](use-cases.md#reuse-a-python-environment) and
[Yarn reuse](use-cases.md#reuse-a-yarn-install) or
[TypeScript checks](use-cases.md#release-after-a-typescript-check).

<a id="private-environment-file-backups"></a>

### Private backups of sensitive files

When release finds new ignored files, Twiggle groups likely credentials
into one suggested command and lists other files separately for review.
It checks filenames without opening the files. Suggestions include `.env`
variants, `client_secret.json`, `service-account.json`, `secrets.yaml`,
`.netrc`, `.npmrc`, common SSH private keys and `.pem` or `.key` files.
Recognition never grants permission to move a file.

You can approve **any individually Git-ignored regular file** by exact
relative path, including custom names and files without an extension.
Review the paths and approve them together from the primary checkout:

```sh
twiggle sensitive show
twiggle sensitive add -- backend/example/api/client_secret.json company-auth.dat
```

Retry `twiggle release LEASE` on the same reservation. Twiggle automatically
moves approved files to **owner-only plaintext storage** on this and future
releases in this clone. `add` keeps previous approvals. `set` replaces them
all, for example `twiggle sensitive set .env app/.env.local`. Use up to 64
paths without wildcards. A different name or location needs separate approval.

To also give every new task its own copy, use `copy` instead of `add`:

```sh
twiggle sensitive copy -- .env app/.env.local
```

`work`, `acquire` and `start` then copy each file from the primary checkout
into the reserved folder, readable only by you. The receipt lists them in
`copied`. `not_copied` says why one wasn't: the task's commit doesn't ignore
it, the folder already has it, or the original is missing or a link. The task
starts either way. Release deletes a copy that still has the same contents as
the original, and backs up one that doesn't. A `--handoff` task runs in your
own checkout, so nothing is copied.

`sensitive show` lists these files under `copies`. A copied path is always
approved for backup too. `set` stops copying any path you leave out. To stop all
copying but keep the backups, run `disable`, then `add` the paths again.

A file can be absent from the primary checkout. If present there, it must
also be individually ignored and untracked. Twiggle checks the task workspace again at
release. Use the paths from `git status --short --ignored=matching`. If Git
reports a whole ignored directory, Twiggle won't extract files from it.

The approved list lives outside the project and its `.git` folder, where
agents can write, in `$XDG_STATE_HOME/twiggle/sensitive-policies/` (by
default `~/.local/state`), in owner-only folders that Twiggle refuses if they
are shared or linked. A list an older version kept in
`.git/twiggle/sensitive.json` approves nothing: `sensitive show` reports it
as `previous_paths` for review, and the next `add`, `set` or `disable` replaces it
and keeps listing the backups it made.

The release receipt includes `sensitive_backups`, one ID per file.
A separate backup is made even if two tasks share a commit.
Each backup also records, privately beside it, the branch and workspace ID
it came from, so `sensitive list` tells same-commit backups apart without
opening them. Automatic releases (`run --release-on-success`, `start
--once --release-on-success`) return no receipt, so they print the branch
and backup IDs on stderr and leave the child's stdout untouched. If such a
release fails, the message says the command itself succeeded: retry only
`twiggle release LEASE`, never the command.

| From the primary checkout | Effect |
| --- | --- |
| `twiggle sensitive list` | Show IDs, relative paths, originating branch and workspace, timestamps, file bytes and allocated bytes. IDs start with the task commit prefix. Check `review` for incomplete or changed entries excluded from totals. |
| `twiggle sensitive restore ID` | Move one backup into a new private recovery folder and print its location. Never overwrite or populate a checkout. |
| `twiggle sensitive export ID --recipient FINGERPRINT` | Have GnuPG encrypt a copy in a new owner-only `.gpg` file. Requires an independently verified full fingerprint of an encryption key already on your local keyring. |
| `twiggle sensitive disable` | Stop future moves and copies, and retain existing backups. |
| `twiggle sensitive delete ID --confirm ID` | Permanently delete **one** reviewed backup. Repeat the same full ID. |
| `twiggle sensitive prune --older-than DAYS [--apply]` | Preview, then with `--apply` permanently delete, backups released more than DAYS (1–36500) days ago. Uses the release time recorded beside each backup: backups without one (made by older versions) and backups in `review` are never pruned. Each is checked again just before deletion, release time included; `skipped` names any that changed. `--apply` runs from the primary checkout. |

Twiggle renames files under `~/.twiggle-backups/` into owner-only storage
outside the project's worktrees. Release uses file metadata only.
The files are owner-only and **plaintext**. Use encrypted storage and
exclude the folder from shared sync. Review the 30-day prune preview
regularly. Only `export` passes the payload to GnuPG. It ignores `gpg.conf`,
trusts the exact fingerprint supplied and retains the plaintext backup.
Verify decryption in a private location before deleting any original. A lost
private key can make encrypted exports unrecoverable. Manage exports yourself:
they remain outside the inventory, including after `prune` or `disable`. `gc`
doesn't remove backups; only `delete` and `prune --apply` do. Restored files leave the managed inventory.
`delete` checks `--confirm` before it changes anything. Once a `restore`
or `delete` has moved or removed the file, it reports that outcome,
including the recovery path. If Twiggle then cannot remove the backup's
empty folders or its label, the result also names them in
`cleanup_warning`, and `sensitive list` shows them under `leftovers` until
the next `restore` or `delete` removes them. Only folders proven empty and
labels exactly as Twiggle writes them count as leftovers. A label must be a
single-link, owner-only file holding exactly `branch` (a name that
`git check-ref-format --branch` accepts unchanged, as `acquire` requires),
`workspace` (a 16-hex workspace ID) and `released` (a non-negative integer)
with no duplicate keys. Anything else stays under `review`: a folder Twiggle
cannot read, a link, or any other file, including a label it did not write.
Such a file is never removed automatically, and a label in it is never used
to attribute a backup or a restore to a branch.

If a release fails after it moved approved files or archived build
outputs, its error starts with `Already done:` and names them. If Twiggle
then cannot clear the release in progress (for example, the disk stays
full), the error names that failure too. If Git may already have switched
the checkout, or the release record could not be cleared, the error says not
to retry yet: the workspace stays marked as in transition until a person
inspects it and runs [`twiggle recover`](#interrupted-commands).

Only individually Git-ignored regular files at approved paths are
eligible. Links, foreign-owned files and cross-filesystem moves are
refused. The policy doesn't scan dependency
caches or grant permission to clean borrowed or idle worktrees.
Build archives reject nested `.env` files, recognized credential names
and files at approved custom paths. If one appears during the move, the
release receipt warns you to review the archive. Twiggle makes approved
files owner-only in place before moving any of them. Moves are per
file: if one fails, the release keeps the reservation, and its error says
how many files already moved and names their backup IDs. Nothing the
failed attempt created stays behind empty. Check `twiggle sensitive list`,
fix the cause, and retry; the retry moves only what is still there.

### Released commits

Every release keeps its commit under a private Git ref,
`refs/twiggle/kept/COMMIT`. You can squash-merge a task and delete its branch:
the workspace stays reusable, and the commit isn't lost. An ordinary clone,
fetch or push doesn't copy these refs, but `git push --mirror` does, and
`git log --all` shows them.

List them, or bring a commit back on a new branch:

```sh
git for-each-ref refs/twiggle/kept
```

```sh
git branch NAME COMMIT
```

Twiggle never deletes these refs, so Git keeps the commits until you do. To let
one go, for example after rewriting history to remove a secret, run:

```sh
git update-ref -d refs/twiggle/kept/COMMIT
```

An idle workspace may then need another branch that contains its commit before
Twiggle uses or removes it. A workspace released by 0.1.0b3 or earlier has no
such ref until its next release.

### Build outputs on release

Run `twiggle help release` (or `twiggle release --help`) for the offline
troubleshooting guide. It works outside a repository without a lease.

For managed worktrees, `release` moves whole Git-ignored directories named
`build`, `.build`, `dist`, `target`, `out` or `coverage` at any depth
into a new private directory under the clone's Twiggle registry. Git must
report the directory itself as ignored. A rule ignoring only its contents
may require review. This is preservation, not proof the files are disposable.
The next task starts without those outputs. Borrowed checkouts are untouched.

For a different output directory, confirm its purpose once and register
its **exact** path from the repository root (no glob or trailing slash):

```sh
git config --local --add twiggle.outputDirectory 'packages/web/generated assets'
git config --local --get-all twiggle.outputDirectory
```

To revoke just that path for future releases:

```sh
git config --local --fixed-value --unset-all twiggle.outputDirectory 'packages/web/generated assets'
```

Retry release in the original chat. This setting doesn't override Git's
ignore rules. Links, special files, nested `.git` entries, unrelated
unknown ignored files and dirty checkouts still block release.

`output_archive` gives the local recovery directory; files retain their
relative paths. The CLI also reports it on stderr for implicit release.
Moves are same-filesystem renames, one tree at a time. Each tree is
reached from the checkout without following links, so a folder swapped for
a link after release checked it is refused, never archived from outside the
checkout. The moved trees are checked again in the archive. If something
added after the first check (a link, nested `.git` or special file) moved
with them, or the check cannot finish (for example, a folder it cannot read),
the release still succeeds and `output_archive_warning` says so. Only a
failed move fails the release; its error names the partial archive.
Review such an archive before using it, and never run Git inside it. If interrupted,
inspect both the checkout and `outputs-<commit-prefix>-*` in the registry.
Archives are outside the pool's disk totals and **not pruned by `gc`**.
Review them locally, then remove the ones you no longer need by age:

```sh
twiggle outputs list
twiggle outputs prune --older-than 30
twiggle outputs prune --older-than 30 --apply
```

`list` shows each archive's ID, path, `archived` time (when its folder last
changed) and allocated bytes. Only folders named exactly as release names
them (`outputs-` plus 12 commit hex digits and a random suffix) count;
anything else is never listed or removed. `prune` previews archives older than DAYS
(1–36500) and removes them only with `--apply`. An archive whose size cannot
be read, that is itself a mount point or that has a file system (Linux bind
mounts included) mounted inside is listed with a `review` reason and never
pruned or walked into. Removal works through the archive folder it
inspected, judged by that folder's own age and owner: one replaced or
changed since the scan is left alone, and links are never followed out of
it. Anything it could not remove is in `skipped`.

## Setup and verification

```text
sync --needs node|python [--dry-run] [--incremental] [--json] LEASE
deps LEASE [--strategy auto|snapshot]
prewarm [--base REF] [--count N]
run [--level test|preview|full] [--needs PARTS] [--prepare | --prepare-part PART | --live | --reuse-live | --patch FILE] [--services LIST] [--isolated] [--routes NAME --route-check FILE] [--wait SECONDS] [--priority LEVEL] [--orphan-grace SECONDS] [--release-on-success] LEASE -- PROGRAM [ARG ...]
stop LEASE
```

### Refresh a locked root after a pull

Use `sync` in a trusted managed workspace when the project's approved setup
matches the table below. It operates on the **current task commit**. It never
pulls, switches branches or advances a reservation to the new `main`. After
a pull, reserve a new task from the updated base as usual.

```sh
twiggle check "$lease"
twiggle sync --needs node --dry-run --json "$lease"
twiggle sync --needs node --json "$lease"
twiggle run --level test --needs node "$lease" -- node --test
```

Run each step only after the preceding one succeeds. Substitute `python`
and your project's `.venv/bin/python` test command for Python. Run sync
once per root ecosystem. It needs committed setup inputs, one supported
lockfile, an ignored root `node_modules/` or `.venv/`, and installed tools.
Use absolute `PATH` entries so the calling shell and reserved checkout
resolve the same package manager.
Setup can download locked packages. Review unfamiliar projects first.

| Lockfile | Supported setup |
| --- | --- |
| `package-lock.json` | The portable npm projects described below. Exact reuse, compatible snapshot restore or script-free `npm ci`. Never incremental. |
| `pnpm-lock.yaml` | `packageManager` pinned to pnpm 10.27.0. Frozen install, isolated virtual store, no hoisting or scripts. Checks package links, versions and edges. |
| `yarn.lock` | `packageManager` pinned to Yarn 4.17.1, `.yarnrc.yml` containing only `nodeLinker: node-modules`. Immutable install without builds. The install state lives inside `node_modules` for rollback. Existing external `.yarn/install-state.gz` requires review. |
| `uv.lock` | uv 0.14.0, locked default groups, wheels only, project itself excluded. Checks `uv sync --check`, `uv pip check` and the selected graph against installed distributions. Legacy 0.12.15 requires `UV_OFFLINE=1` or `true` due to [a TLS advisory](https://github.com/astral-sh/uv/security/advisories/GHSA-hq85-5cpj-mr62). |
| `poetry.lock` | Poetry 2.4.3, project-local environment, default groups, binary packages, no project install or plugins. Checks the lock, installed versions and an empty second sync plan. |

Packages installed under another name with an `npm:` alias are supported.

Workspaces, nested roots, custom installation locations, pnpm/Yarn peer
or optional dependencies, and unknown existing trees require project-specific
review. For other layouts, follow the project's approved `run --prepare-part`
route below. That command's success alone doesn't grant `sync` ownership.
Never remove an unfamiliar tree to make a check pass.

* `--dry-run` reports `mode: preview`, `predicted_action`, `reason`,
  `deferred_checks` and `verified: false`. It runs no manager and records no
  setup. Even a `reuse` prediction needs verification.
* Execution checks the old directory, toolchain and settings before choosing
  a path. By default a changed trusted setup gets a clean locked install.
  `--incremental` opts into a private backup followed by an in-place update
  for eligible changed inputs. Use the same flag on the preview. A changed
  toolchain or settings can still require a clean install. The CLI doesn't
  select a strategy by package count or size; [benchmarks](../benchmarks/README.md#can-the-dependency-graph-predict-the-faster-setup)
  found that similar-sized changes can favor different strategies.
* Only `mode: execute` with exit zero and `verified: true` authorizes testing.
  `action` is `reused`, `restored`, `refreshed` or `installed`. The package
  count is the verified inventory, not a download count. `review`, `deferred`
  and `failed` exit nonzero. A failed installation is never retried automatically.
* Once locked, sync invalidates overlapping setup evidence. A failed refresh
  restores the previous environment and leaves tests blocked until setup
  succeeds. Review any `warning` for retained files. Recovery uses private
  `$XDG_STATE_HOME/twiggle/sync/` (default `~/.local/state/twiggle/sync/`)
  on the same filesystem as the workspace. After interruption, invoke sync
  again for the same reservation and component. That invocation only recovers
  and exits nonzero. Retry explicitly after reviewing the result. If recovery
  cannot establish ownership, release and reuse stay blocked for inspection.

### npm snapshots and other setup commands

`deps` supports a single committed root npm package with a v2/v3 lockfile,
ignored `node_modules`, no lifecycle hooks, workspaces or linked/local
dependencies. On a miss, `auto` shares an install when matching leases or
recent overlapping demand suggest it will help. `snapshot` forces publication
on a miss. Neither overwrites an unrecognized directory. A successful result
reports `installed`, `restored` or `reused`, and `cloned`/`copied` regular
file counts. Installs also report `published` and `reason`, and a `warning` if
the shared snapshot couldn't be saved. The install itself still counts. npm logs
go to stderr. The request counters exclude prewarming.

The shared snapshot lives outside the project and its `.git` folder, in
`$XDG_STATE_HOME/twiggle/npm-snapshots/` (by default `~/.local/state`), in
owner-only folders that Twiggle refuses if they are links or others can open
them. Agents can write to the shared Git folder, so a copy there is never
restored from: a snapshot left in `.git/twiggle/npm-snapshot` by an older
version can be deleted. Restores copy or clone from the snapshot, so keep the
state folder on the same file system as the pool for copy-on-write clones.

Before an idle workspace with a `node_modules` that `deps` installed is
handed to another task, Twiggle checks that nothing in it changed since the
install: names, inodes, sizes and change times, which cannot be set back.
Only the build tools' own caches directly in it (`.cache`, `.vite`) may
change. A workspace whose dependencies changed during a lease is skipped as
`checkout needs review`; delete its `node_modules` and run
`twiggle gc --remove ID` to retire it. Node installations recorded by
`sync` also get an integrity check on reuse and before guarded tests.

A `.venv` recorded by `run --prepare-part python` is checked the same way
before reuse: every name, link target, inode, size and change time in it.
Only Python's own bytecode caches (`__pycache__`) may change, since any run
writes them. Files hard-linked from uv's shared cache are compared by size and
modification time, because another project's install can move their change time. A workspace whose environment changed is skipped as
`checkout needs review`; delete its `.venv` to make it reusable, then set it
up again. An environment recorded by an older version has no such record:
it never counts as prepared until it is set up again or verified with
`adopt` (below), which records one.

A `node_modules` recorded by `run --prepare` or `run --prepare-part node` is
compared too, but a difference doesn't take the workspace out of use, because
adding a package is ordinary work. Twiggle picks another matching workspace if
there is one. Otherwise it hands this one over with the component `stale` and
the reason `dependencies changed since setup`; the files stay as they were, so
run setup again before relying on them. `.cache`, `.vite`, `.vite-temp` and
`.tmp` directly in the folder may change. Files hard-linked from a pnpm or Bun
store are compared by size and modification time, not change time, which another
project's install can move. Links that leave the folder, such as npm workspaces,
are compared by their target path only. Records from older versions have no
contents to compare and need setup once more.

`prewarm` targets **idle** slots. The default is the last day's peak overlap
for the setup fingerprint among the last 64 successful `deps` requests,
clamped to 1–4. `--count` accepts 1–8. The result reports `base`, `target`,
`source` and per-worktree outcomes. Successfully prepared slots stay ready
if later setup fails. No task branch or lease is issued.

`run` executes the argument vector directly in the reserved directory.
It forwards stdout, stderr and the command's exit status, or 128 plus the
signal number if a signal ended the command. One managed command
can run per lease. Choose one mode; the two live modes also accept `--services`.

| Mode | Behavior |
| --- | --- |
| Default | Run the requested command without recording preparation. |
| `--prepare` | Clear the old setup marks. Record successful complete setup and identifiable Node and Python directories only if recognized committed inputs remain unchanged. |
| `--prepare-part node` or `--prepare-part python` | Clear the selected mark and whole-project success before running. Record that component on success. Requires a real root `node_modules/` or `.venv/` with `pyvenv.cfg`, executable `bin/python` and versioned `site-packages`, respectively. |
| `--prepare-part node:DIR` or `--prepare-part python:DIR` | Track the install under `DIR`. The command still starts at the checkout root. Use `npm ci --prefix DIR` or `uv sync --project DIR --locked` as appropriate. |
| `--patch FILE` | Apply a source-only Git diff to a temporary clone of a clean managed task with matching `deps`. Copy private dependencies. Reject setup changes, links and submodules. Resolve `FILE` from the caller's directory. |
| `--live` | Hold one of the clone's [live permits](#capacity) (three by default) and provide the [runtime environment](architecture.md#live-runtime). |
| `--reuse-live` | Start when idle. If busy, return `{"action":"reused","live":...}` only for a compatible, reachable preview on this lease. |

Use `--prepare-part` only for commands that set up that component alone.
Its inputs, including ancestor toolchain pins, must be committed. Preexisting
edits to an independent app's inputs can stay in place. A change to the
set of dirty inputs or committed setup fingerprint during setup prevents
recording success. `--prepare` requires all recognized inputs clean.
Two successful partial setups do not certify a complete environment. A
Node-specific custom setup also clears Twiggle's managed npm ownership
metadata; use `deps` directly for compatible npm snapshots.

Both live modes support `--wait SECONDS` (1–86400) for admission. This
deadline covers waiting for a permit, not startup or program execution.
`--priority interactive|normal|background` requires `--wait`; default
`normal`. Without `--wait`, a full pool or pending queue fails immediately.
The queue holds the workspace command lock while waiting. A timeout leaves
the lease reserved. Scheduled capacity falls to two on pressure or an
unknown signal; current users keep running. Guarded `--level preview` and
`--level full` require headroom both before queueing and after a wait.
See [admission rules](architecture.md#scheduled-admission).

For a final plain or `--live` check, `--release-on-success` attempts normal
release after exit 0 and teardown. It requires a managed lease with no
attached host. Failures, edits or another active command keep the reservation.
The child owns stdout; inspect `status` for the released slot.

### Stop a live command

`stop LEASE` requests shutdown of the current **managed pool** live launch.
Use the same private token or `@` handle as `run`. The JSON response
`{"action":"stop_requested","id":"…","slot":1}` acknowledges the request;
`slot` here is the live permit number. Wait for `check LEASE` to report
`running: false` before release. A cancelled launch returns nonzero even if
the application handles the signal and exits cleanly.

`run --live` and a new `--reuse-live` launch on a pool lease use a
per-command guardian. `--orphan-grace SECONDS` sets how long it waits
after losing the controlling CLI (1–3600, default 30). The clock does not
run while the controller is connected. An explicit stop or a foreground
interrupt asks for immediate shutdown. The guardian sends `SIGTERM` to the
private process group it created and waits for the foreground application.
It does not escalate to a forced kill. Programs must stay in the foreground.

`check` and `status --json` expose `live.state` (`starting`, `running`,
`orphaned`, `stopping` or `unattended`) and, while supervised, `pid`,
`guardian_pid` and `grace_s`. A supervised preview must be `running` for reuse.
An `unattended` launch has lost the guardian: check the original terminal
and owner. An inherited lock can still protect the checkout and services.
`stop` cannot target a PID, port, unrelated server, borrowed checkout,
ordinary `run`, host session or queued command. It never releases a lease.
See [process recovery](use-cases.md#who-is-listening-on-port-4310).

## Application routing

When the app reads its own variable names, save a mapping once in the
clone's common Git metadata. Profiles contain **names and roles only**.
No tracked files, `.env` edits, URLs, passwords, templates or commands.
`set` replaces the named profile. `show` reads it. `remove` affects
future launches. All worktrees of this clone see the same profiles.

```sh
twiggle routes set local APP_HOST=host APP_PORT=port APP_PORT_FILE=port_file \
  APP_DB=sqlite APP_CACHE_DIR=cache JOBS_NAMESPACE=namespace
twiggle routes show local
twiggle preflight --level preview --services none --routes local --lease "$lease" --json
twiggle run --level preview --services none --routes local --route-check ./app.py \
  "$lease" -- ./app.py serve
twiggle routes remove local
```

These names match the [offline fixture](../benchmarks/routed_app.py).
`--routes` requires `--level preview` or `full` and an exact service list.
Use `none` for a local app with no infrastructure engines. For an app
using both engines and a Redis-backed queue, the setup might be:

```sh
twiggle routes set jobs WEB_PORT=port DATABASE_URL=postgres REDIS_URL=redis \
  CACHE_PREFIX=prefix CELERY_BROKER_URL=broker CELERY_RESULT_BACKEND=results \
  BROKER_PREFIX=prefix RESULT_PREFIX=prefix WORKER_QUEUE=queue
twiggle preflight --level full --routes jobs --services postgres,redis,queue --json
```

The last command leaves routing unverified. Add `--isolated` only after
reviewing the app, worker, and the probe. For an approved launch use the
same flags with `run` and an explicit `--route-check FILE`. `queue` uses
the Redis login: it neither starts a worker nor requests another engine.
The app must configure its transport and result backend to prefix every
key and channel. Setting a queue name alone is insufficient.

| Role | Accepted name or suffix | Assigned at launch |
| --- | --- | --- |
| `port`, `host`, `port_file` | `PORT`, `HOST`, `PORT_FILE` respectively | `0` for atomic bind, loopback, file for publishing the chosen port |
| `sqlite`, `cache` | `DB`, `DB_PATH`, `DATABASE_PATH`; `CACHE_DIR`, `CACHE_PATH` | Private SQLite path and cache directory |
| `postgres` | `DATABASE_URL`, `DB_URL`, `POSTGRES_URL`, `DSN` | PostgreSQL URL with a per-launch login and database |
| `redis` | `REDIS_URL`, `CACHE_URL` | Redis URL with a per-launch ACL login, no DB suffix |
| `namespace`, `prefix` | `NAMESPACE`, `PREFIX` | Launch identifier; same identifier followed by `:` |
| `broker`, `results`, `queue` | `BROKER_URL`; `RESULT_BACKEND`, `RESULT_URL`; `QUEUE`, `QUEUE_NAME` | Redis `/0`, Redis `/1`, launch identifier |

Use upper-case names, optionally with an app prefix and underscore. A
port is required. Redis needs a `prefix`. Job profiles require `broker`,
`results` and `queue` together. Different names may share a role.

**Probe contract.** Use a trusted executable file, either absolute or
inside the reserved checkout. Twiggle invokes it without arguments from
the worktree, after assigning any requested logins but **before** starting
the application. Both children receive the same minimal environment:
basic shell paths, user and locale, Twiggle runtime settings, `PORT=0`
and the mappings. Inherited service settings and arbitrary shell secrets
are not forwarded. A probe must use the real app and worker configuration
loaders without starting services, applying migrations or making connections.
Report the effective values as **one JSON object of strings**, keyed by
exactly the mapped names. Do not echo the input environment as a check.

Its output can contain credentials. Only run the probe through Twiggle's
private pipe. Twiggle discards stderr and rejects mismatches, nonzero
exit, malformed or duplicate keys, over 16 KiB or over ten seconds.
Failure tears down launch resources and retains the lease. Preflight
shows roles and `required_at_launch`; it never runs the probe. `check`
shows `live.routing: checked` after successful launch. This verifies the
settings the probe loaded. Test data isolation separately, especially
for jobs, late `.env` overrides or worker-specific configuration.

## Shared services

```text
run --live --services postgres LEASE -- PROGRAM [ARG ...]
run --reuse-live --services postgres,redis LEASE -- PROGRAM [ARG ...]
services hold [--idle-seconds N]
services gc
```

`--services` takes `postgres`, `redis` or both separated by a comma. It
requires a managed pool lease, a running local Docker engine on a Unix
socket and the corresponding local images `postgres:17-bookworm` and
`redis:7-alpine`. The CLI never pulls an image. Missing prerequisites or
incompatible active pools stop the launch. Discovery alone starts nothing.

| Request | What the foreground program gets |
| --- | --- |
| `postgres` | `TWIGGLE_POSTGRES_URL` for an empty database owned by the launch's non-superuser login. The application applies migrations. |
| `redis` | `TWIGGLE_REDIS_URL` with a login and no DB suffix. Use `/0` or `/1`. Prefix **every** key and channel with `TWIGGLE_NAMESPACE` followed by `:`. |

The URLs include passwords. Keep them in process memory. An explicit
[route profile](#application-routing) can set `DATABASE_URL` for the launched
process. Plain live commands supply only the Twiggle service variables.
New launches clear inherited Twiggle service URLs.
`--reuse-live` checks the service list as well as command, environment,
lease, clean commit and port. `check` includes `live.services` when requested.

The last user of each engine normally removes it. For several waves, run
`services hold` in a separate foreground terminal. It prints `{"held": true}`,
starts nothing and takes no live permit. It retains requested engines, never
task data, between commands. Enter, EOF or Ctrl+C ends the hold. Existing
users finish normally. Only one holder is allowed per clone.

With `--idle-seconds N` (1–86400), each idle engine has an expiry target:
one quarter of N (at least one second) after one launch, N after repeated
use. Under pressure or unknown signals the target is at most five seconds,
even during a predicted burst. With normal headroom, two recent managed
leases requesting dependencies extend a shorter window to 15 seconds,
bounded by N.
The holder checks roughly once per second. It stays open for the next
burst. Without the flag engines remain warm for the whole hold.

`status --json` reports `services.held` and `services.pools` (image tag,
recorded users, successful launches on that engine, idle time and pending
creation). This reads the journal without
contacting Docker. After a crash, `services gc` rechecks command locks,
reclaims abandoned logins and removes unused, unheld containers. It returns
the updated service report. This is separate from worktree `gc`. For a
changed Docker context, switch back to the original local engine. See
[service ownership and recovery](architecture.md#shared-postgresql-and-redis).

## Cleanup

```text
gc [--apply | --remove ID]
```

Without flags this is a preview. `retire_reason` marks policy candidates;
the actual removal also checks for [open files](architecture.md#open-files-before-removal). `--apply` rechecks
each candidate and reports `removed` and `skipped`. `--remove ID` selects
one slot regardless of age, with the same ownership and safety checks.

The preview also lists `leftovers`: files that a stopped `twiggle mcp`
server or a killed `run --live` command left in the clone's Twiggle folder
(task file drafts under `holds/`, and launch folders with their `stop`
requests, cache and database). Only entries older than ten minutes that no
lock or live permit still holds are named, and a launch folder only if it
carries the marker Twiggle writes when it creates one. A `run-*` folder
without it is listed under `review` and never removed: delete it yourself if
it is not yours. `--apply` finishes its scan before changing anything, rechecks
each entry, and removes a launch folder only if it is still the folder it
inspected, without following links or entering a file system mounted inside
it, a Linux bind mount included (such a folder is left for review, and so is
one whose mount Twiggle cannot identify). It reports `removed_leftovers`;
anything it could not remove, and a scan that failed, are in `skipped`.
Run from outside that slot. See [retention rules](architecture.md#retention-and-recovery)
and [recovery examples](use-cases.md).
