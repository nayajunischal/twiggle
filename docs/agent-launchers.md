# How to launch and resume coding agents

Use Twiggle when you want to start an independent writer on a new task
branch. Use the [portable skill](../skills/twiggle/SKILL.md) inside an
existing chat to decide whether a workspace is needed. The launcher and
skill use the same registry and work with the same Git clone.

## 1. Check the project

Install Git 2.35+, Python 3.9+ and the host you intend to use. Run the
examples from Twiggle's repository. Replace `repo` with a trusted local
checkout containing a commit on `main`. Try the [Finch tutorial](use-cases.md)
if you want an isolated checkout first.

```sh
repo=/absolute/path/to/project
./twiggle -C "$repo" doctor
./twiggle -C "$repo" status
```

Check `host_executables` and `issues`. For a host-created dedicated checkout,
continue to use that host's lifecycle. For read-only review, use the agreed
revision without allocating. For independent edits, proceed below.

## 2. Start one writer

Choose one example per task. The branch must be new. `--base main` selects
the local branch; omit it for the fetched default of `origin`.

```sh
./twiggle -C "$repo" start claude task/validation --base main --prompt 'Check order validation'
./twiggle -C "$repo" start codex task/receipt --base main --npm --prompt 'Test the receipt total'
./twiggle -C "$repo" start codex-app task/layout --base main
./twiggle -C "$repo" start opencode task/help --base main --cold --prompt 'Update the help text'
```

Only request `--npm` for [eligible projects](cli.md#setup-and-verification).
Before launching, Twiggle prints the selected branch, path and a private
`@` handle to stderr. Keep the handle for the next step. The host inherits
the terminal, current directory and its existing permission model.

| Host | Invocation inside the leased directory | Lifecycle boundary |
| --- | --- | --- |
| Claude Code | `claude` with optional `-- PROMPT` | Opens in the process working directory. No additional `--worktree`. |
| Codex CLI | `codex --cd PATH` with optional `-- PROMPT` | Sets the workspace root explicitly. No additional `--worktree`. |
| Codex App | `codex app PATH` | Opens the selected folder. Use local mode and verify the displayed path. The CLI may offer installation if the app is missing. Enter the prompt in the app. |
| OpenCode | `opencode PATH` with optional `--prompt PROMPT` | Opens the directory in the TUI. A shared OpenCode service can outlive the terminal. |

The launcher passes an argument list directly, without constructing a shell
command. It does not enable unattended approval or change global settings.
Prompts may be visible in process listings and host history. Keep secrets out
of prompts. Do not ask the host to create a second worktree.

### What the launched agent can use

The direct child receives `TWIGGLE_CLI` (absolute Python entry point) and
`TWIGGLE_SESSION` (the private handle). When those variables are present,
an agent can verify the workspace and run a command without another lease:

```sh
python3 "$TWIGGLE_CLI" check "$TWIGGLE_SESSION"
python3 "$TWIGGLE_CLI" run "$TWIGGLE_SESSION" -- git status --short
```

Compare `path` and `branch` with the actual task before editing. A desktop
window, existing background server or sandbox may not inherit the variables
or may lack access to Git's common directory. In that case, run the checks
from the original terminal. Never infer ownership from a directory name.

## 3. Pause or resume

Set `session` to the handle printed at launch, including `@`. Keep the
original checkout available so it can be used as the `-C` entry point.

```sh
session='@replace-with-your-handle'
./twiggle -C "$repo" check "$session"
./twiggle -C "$repo" status --json
```

| `agent.state` | What to do |
| --- | --- |
| `attached` | The launcher or a child holds the host lock. Use that session. A second launch, pause or release is blocked. |
| `paused` | The host exited normally or the session was reserved without launch. The lease and edits are retained. Verify any background work has stopped before resuming or releasing. |
| `external` | The desktop launcher returned. Close the workspace in the app, verify no background task is writing, then confirm closure. |
| `interrupted` | A signal or lost supervisor left an attachment record but the host lock is free. Check the host for surviving work before confirming closure. |

For `external` or `interrupted` **only after confirming the writer stopped**:

```sh
./twiggle -C "$repo" pause "$session" --closed
```

To reopen a paused task:

```sh
./twiggle -C "$repo" resume "$session"
```

Resume validates the lease, path, marker and branch before launching the
same host. It preserves uncommitted work. It does not select a previous
conversation or assume that the host's latest chat belongs to this branch.
If needed, use the host's conversation picker after checking the workspace.

## 4. Finish

Stop the task's previews. Save the work on its task branch according to the
project's normal workflow. Exit the host, and confirm desktop closure if
required. Then, from a stable checkout:

```sh
./twiggle -C "$repo" release "$session"
./twiggle -C "$repo" status
```

The branch remains. The ticket expires. The directory may immediately be
assigned to someone else. A clean terminal exit, by itself, never releases
the workspace.

## Recovery and troubleshooting

| Symptom | Response |
| --- | --- |
| Host missing from `PATH` | Install or expose its CLI. Normal `start` checks this before reserving. `--reserve-only` works without it. |
| Setup fails after reservation | Keep the printed handle. Inspect `check` and the setup inputs. Fix setup in the same lease before `resume`. |
| Wrong branch, missing marker or `review` | Stop editing. Verify Git registration and preserve the files before manual recovery. `pause --closed` cannot repair Git state. |
| Lost terminal | `status` shows the owner and path, not the ticket. The local owner can match `agent.ticket` in private `registry.json` to the known branch after confirming session ownership. Never paste the registry into chat. |
| Reservation flagged after 24 hours | Contact the owner. Age alone does not expire a lease. If work continues, keep the reservation. Otherwise check for outstanding edits and running processes before release. |
| Expired ticket | The old path is off limits. Acquire a new branch from the preserved commit. |
| Need automatic startup in an existing host | This version is an explicit launcher. A host that creates a worktree before the skill loads controls that worktree. |

## Verification boundary

The command forms were checked against local help for Claude Code 2.1.346,
Codex CLI 0.175.0 (including `codex app --help`) and OpenCode 2.4.5. See
[OpenCode's directory argument](https://opencode.ai/docs/cli/),
[Claude Code CLI](https://code.claude.com/docs/en/cli-reference) and
[Codex CLI](https://developers.openai.com/codex/cli/reference/).
[Launcher tests](../tests/test_agents.py) use real subprocesses with host
stand-ins. The [Finch session benchmark](../benchmarks/README.md) uses real
worktrees and applications, with host launches disabled. Neither is a test
of signed-in model sessions or GUI behavior.

See also: [CLI reference](cli.md) · [Architecture](architecture.md) ·
[Use cases](use-cases.md).
