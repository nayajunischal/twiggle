# How to use Twiggle with coding agents

## Use an existing chat

Use [the one-time setup](../README.md#connect-your-agents), then run
`twiggle enable` in the project you choose. You can also open `twiggle`,
press **4** for Agents, then **e** and **y** to confirm. Check the clone
shown. The setting is local to that clone and shared by its Git worktrees.
It doesn't travel with commits.

Open a fresh local conversation in your usual client. Ask for work in
your own words, for example **“Fix the receipt total and run the order
tests. Leave the changes uncommitted.”** The personal rule tells the
agent to check `git config --local --bool --default false --get twiggle.enabled`
before editing. Only `true` activates the [skill](../skills/twiggle/SKILL.md)
for ordinary requests.

For an independent edit from the primary checkout, the **agent** calls
`twiggle work HOST task/receipt-total --compact` and works at the returned
path. That one command refuses if the clone isn't enabled or the chat already
holds a different task, and verifies the workspace it returns. Repeating it
[returns the same workspace](cli.md#chat-receipts). `work` starts from the default branch, not from
the branch you're on. If the task builds on your current branch, say so, and
the agent passes `--base HEAD`. Only committed work is included. Shell `cd` doesn't move the
editor or the next tool. The agent must use the new directory for each
read, edit and test. Watch the owner, branch and path in `twiggle ui`.

| Client | How it finds Twiggle | What to expect |
| --- | --- | --- |
| [Claude Code](https://code.claude.com/docs/en/skills) | `~/.claude/skills/twiggle` and `~/.claude/CLAUDE.md` | Approve the local Git check, reservation and sibling directory access when prompted. A noninteractive `claude -p` can stop on permission requests. |
| [Codex CLI](https://developers.openai.com/codex/skills/) | `~/.agents/skills/twiggle` and `~/.codex/AGENTS.md` (nonempty `AGENTS.override.md` takes precedence), once Codex is installed | The agent needs permission to write Git metadata and the sibling worktree. Review access requests for the selected clone. |
| [Codex App](https://developers.openai.com/codex/skills/) | Same personal setup as Codex CLI on the same machine | Use a local chat in the existing project. If the app created a dedicated worktree, the app owns it. A remote environment has separate files. Desktop behavior still needs manual validation. |
| [OpenCode V2](https://opencode.ai/docs/skills) | Shared skill paths; `~/.config/opencode/AGENTS.md` when present, otherwise the [Claude fallback](https://opencode.ai/docs/rules) | Allow the task directory when asked. A server using a different home or disabling Claude compatibility may need its own configuration. |

### Claude Code permissions

Claude Code asks before each shell command it hasn't seen. To approve
Twiggle's own bookkeeping once, run `twiggle setup --permissions`. It adds
exact allow rules to `~/.claude/settings.json` (or `$CLAUDE_CONFIG_DIR`)
for the `twiggle.enabled` check and `twiggle current`, `work`, `check`,
`release`, `status`, `doctor`, `preflight` and `help`. Other settings stay
as they are. It never allows `twiggle run`, `recover`, `gc`, `setup` or
`enable`, so project commands and tests still need your approval, as does
the first access to the sibling worktree folder. Twiggle records which
rules it added, separately for each settings file; `twiggle setup --remove`
takes out only those from the selected profile and keeps any you wrote
yourself. If that record or the settings it refers to can't be read,
`--check` and `--remove` fail and say so rather than report success.

Prefer tools to shell commands? Register the [MCP server](cli.md#mcp-server)
with `claude mcp add twiggle -- twiggle mcp`. Its tools use Claude Code's
regular MCP approvals.

`twiggle setup --check` inspects the installation on disk. It can't
guarantee that a host loaded the rule, invoked the skill or granted
filesystem access. If a client missed it, start a new chat and ask it
to check the setting and load Twiggle before editing. If blocked, give
the client access to the specific checkout and retry. The skill instructs
it to stop rather than switch back to the developer's files. If `twiggle`
is missing from the client's PATH, it can use
`python3 -EBS "$HOME/.agents/skills/twiggle/scripts/twiggle.py"`.

If the clients inherit different Python settings, review [clone-local
alignment](cli.md#python-alignment). A launched host inherits the approved
omissions. An existing chat keeps its shell: use `twiggle run` for tests
so that the settings used for matching also reach the child process.

Keep the conversation for follow-up edits. The personal rule and skill
tell the agent how to act without a workspace reminder:

| You say | Expected behavior |
| --- | --- |
| “Explain this validation rule.” | Read only. No new slot. |
| “Add a failing test. Leave it for review.” | Reserve once, test in that worktree and retain the draft. |
| “Now fix it and rerun the test.” | Verify the same reservation and continue there. |
| “Looks good. Commit your changes. That's all.” | Commit only the authorized work, verify the task is clean and idle, then release and report the outcome. |
| “We're done.” with unsaved changes | Keep the draft. Don't commit or discard it to free the slot. |

This is agent behavior, not a timer or a cleanup hook. `work` has no
attached launcher, so closing the chat won't clean up.

If a tool truncated the receipt, the agent can run `twiggle current` again
in the same chat. A public slot ID is never a lease. If the chat is lost
or the client supplies no session ID, use [interactive recovery](use-cases.md#lost-chat-receipt)
after closing the writers. A host-created dedicated worktree keeps its
own lifecycle.

### Parallel tasks in one chat

> Work on these three independent jobs in parallel. Use a separate branch
> and workspace per job from the same commit. Keep each draft for review.
> Run focused tests and report the results separately.

The coordinating chat owns all three reservations. It can start with
`twiggle current --all` and use the following commands from the primary
checkout, replacing `claude` with its host and `SHA` with the `base` from the
first receipt, so all three start from the same commit:

```sh
twiggle work claude task/one --parallel
twiggle work claude task/two --parallel --base SHA
twiggle work claude task/three --parallel --base SHA
```

If task one already exists, skip its allocation. Use its verified
`current task/one` receipt's `base` for the other two. Keep each receipt
private. `twiggle check LEASE` verifies one assignment before dispatch.
The host schedules workers; Twiggle reserves the directories. Keep the
coordinator in the primary, use explicit task paths, and finish each job
independently. Releasing one doesn't release the others. This isn't an atomic
batch: if a command fails, repeat it. A task that was already reserved comes
back with `"action": "existing"`.

### Session identity

Session matching uses the shell's `CLAUDE_CODE_SESSION_ID`, `CODEX_THREAD_ID`
(CLI or App), or `OPENCODE_SESSION_ID` when available. The desktop or a
shared server may omit it. Don't set these variables yourself. A new
conversation, a fork with a different ID or conflicting host variables
cannot retrieve the original receipt. Reopen the original chat if possible.

**Undo:** `twiggle disable` stops new chat routing in the current clone.
`twiggle setup --remove` removes the matching personal skill links and
unmodified Twiggle blocks, preserving other instructions. Neither releases
work in progress. `setup` honors `CLAUDE_CONFIG_DIR`, `CODEX_HOME` and
`XDG_CONFIG_HOME` for the corresponding config files. Keep the linked
source folder available.

For manual discovery without installing a personal rule, copy or link
the whole [skill directory](../skills/twiggle) into your client's skill
search path, including `scripts/`. From Twiggle's root, choose the
destination appropriate to your client:

```sh
# Codex and OpenCode
mkdir -p "$HOME/.agents/skills"
ln -s "$PWD/skills/twiggle" "$HOME/.agents/skills/twiggle"

# Claude Code (also discovered by OpenCode)
mkdir -p "$HOME/.claude/skills"
ln -s "$PWD/skills/twiggle" "$HOME/.claude/skills/twiggle"
```

Without the conditional rule, explicitly ask the client to use Twiggle.
`work` still requires clone opt-in.

### Updating a linked installation

Keep the dedicated Twiggle checkout at the same physical path. After
finishing running commands, fast-forward its clean branch to the reviewed
revision. Run `./twiggle setup --check`. If it reports `Update`, run
`./twiggle setup` once to refresh intact older instruction blocks. An
edited block requires manual review. Check `twiggle setup --check` through
your normal PATH. Restart open dashboards and use fresh chats for new tasks.

`setup` links to the resolved skill directory. If you need to relocate
it, use the old checkout's `./twiggle setup --remove` before moving,
update the CLI link, then run `./twiggle setup` and both checks again.
If another skill is already present, inspect the conflicting link before
continuing. See the [offline upgrade rehearsal](../benchmarks/README.md#portable-install-and-upgrade).

## Launch a separate agent

When you want Twiggle to select the folder **before** a client starts,
use `start` instead. The following steps apply to these launcher sessions.

## 1. Check the project

Install Git 2.36+, Python 3.9+ and the host you intend to use. Run the
examples from Twiggle's repository. Replace `repo` with a trusted local
checkout containing a commit on `main`. Try the [Finch tutorial](use-cases.md)
if you want an isolated checkout first.

```sh
repo=/absolute/path/to/project
./twiggle -C "$repo" doctor
./twiggle -C "$repo" status
```

Check the agents listed and any issues under `Needs attention`. For paths
and the full `host_executables` and `issues` fields, use `doctor --json`.
For a host-created dedicated checkout,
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

To measure allocation separately from the model, use `--timings` before
`start` and `--reserve-only` after the branch. This still creates a real
reservation. Resume or release it normally. A [timed](cli.md#command-timings)
interactive launch includes the whole foreground session.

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

Plain `resume` validates the lease, path, marker and branch before launching
the same host. It preserves uncommitted work without selecting a conversation.

### Resume the exact conversation

Use `--hooks` on the launch you want to continue. For example, with a fresh
branch on the disposable Finch project:

```sh
./twiggle -C "$repo" start claude task/orders --base main --hooks \
  --once --prompt 'Read orders.js and explain the ticket validation rules.'
session='@replace-with-the-new-handle'
./twiggle -C "$repo" check "$session"
```

When the task is `paused` and `agent.conversation_verified` is true:

```sh
./twiggle -C "$repo" resume "$session" --conversation \
  --once --prompt 'Which of those rules are covered by tests?'
```

Omit `--once` to use an interactive terminal. `--conversation` enables
hooks again and passes the private ID to `claude --resume ID`, `codex resume ID`
or `opencode --session ID`. A workspace-only launch replaces the previous
association. The host owns history retention and can reject a deleted chat.
If the original conversation matters, check the association before starting
a fresh one in the same lease.

### What the hooks verify

Each callback checks the current worktree, branch, host, launch identifier
and conversation. A mismatch returns a rejection to a prompt or tool hook.
Only the host can enforce that decision. An event that never arrives, a
timeout or a host that ignores the result cannot protect an edit.

| Host | Scope and trust |
| --- | --- |
| [Claude Code hooks](https://code.claude.com/docs/en/hooks) | `--settings` adds command hooks to this invocation. Managed host policy can disable them. |
| [Codex hooks](https://developers.openai.com/codex/hooks/) | Session flags supply the definitions. Review them with `/hooks` in the interactive client. Unreviewed hooks are skipped. For `--once`, the first JSONL record can still verify the thread ID; it provides no per-tool checks. |
| [OpenCode V2 server plugin](https://opencode.ai/docs/build/plugins/server) | `--standalone` starts a private server. A local plugin receives prompt admission and before-tool callbacks. Plugin unload describes the server plugin's lifetime. |
| Codex App | Use workspace-only launching. Existing windows can run independently of the opening process. |

`agent.events` contains only counts from the most recent instrumented launch.
Check that the callbacks you need actually ran. `Stop`, `SessionEnd` and
`PluginUnload` never trigger release or confirm a desktop window is closed.

## 4. Finish

Use `status --port PORT` to identify a listener and `check "$session"`
to verify the task. For a managed `run --live` preview on this handle,
use Ctrl+C in its terminal or `stop "$session"` from another terminal.
Wait until `check` shows `running: false`. Stopping a preview does not
close an agent, pause its session or confirm desktop closure. Servers
started directly by a host can appear as unmanaged even in its own
worktree. Confirm their owner before taking action.

Save the work on its task branch according to the
project's normal workflow. Exit the host, and confirm desktop closure if
required. Then, from a stable checkout:

```sh
./twiggle -C "$repo" release "$session"
./twiggle -C "$repo" status
```

The branch remains. The ticket expires. The directory may immediately be
assigned to someone else. A clean terminal exit, by itself, never releases
the workspace. For a final noninteractive turn, a coordinator can explicitly
request `--once --release-on-success` on `start` or `resume`. This attempts
the same guarded release after exit 0. A failed turn or dirty checkout
preserves the reservation. Keep the handle for recovery until the command
succeeds. Desktop and interactive sessions still need explicit release.

## Recovery and troubleshooting

| Symptom | Response |
| --- | --- |
| Host missing from `PATH` | Install or expose its CLI. Normal `start` checks this before reserving. `--reserve-only` works without it. |
| Setup fails after reservation | Keep the printed handle. Inspect `check` and the setup inputs. Fix setup in the same lease before `resume`. |
| `attached` just after a client exits | A helper may still hold the inherited launcher lock. Wait for it to exit and check again. |
| No verified conversation | Check `agent.events` and host trust. Reopen the workspace with `resume HANDLE --hooks` to establish a new association. |
| Wrong branch, missing marker or `review` | Stop editing. If `twiggle doctor` names the workspace, a command was interrupted: [recover it](cli.md#interrupted-commands). Otherwise verify Git registration and preserve the files before manual recovery. `pause --closed` cannot repair Git state. |
| Lost terminal | `status` shows the owner and path, not the ticket. The local owner can match `agent.ticket` in private `registry.json` to the known branch after confirming session ownership. Never paste the registry into chat. |
| `orphaned`, `stopping` or `unattended` live command | Check the [preview recovery steps](use-cases.md#who-is-listening-on-port-4310). The guardian monitors the live CLI, independently of the host launcher. |
| Release blocked by a TCP listener | Check `status --json` for the directory, port and control status. Never infer process ownership from the lease alone. |
| Reservation flagged after 24 hours | Contact the owner. Age alone does not expire a lease. If work continues, keep the reservation. Otherwise check for outstanding edits and running processes before release. |
| Expired ticket | The old path is off limits. Acquire a new branch from the preserved commit. |
| Agent edits in the wrong directory | Stop editing, inspect both paths and preserve any edits. Check [chat setup and permissions](#use-an-existing-chat). A host-created checkout stays with its host. |

## Verification boundary

The [signed-in test](../benchmarks/README.md#signed-in-client-validation)
exercises actual terminal clients. [Offline launcher tests](../tests/test_agents.py)
exercise delayed callbacks, stale IDs and interrupted processes with stand-ins.

### Interactive Codex checks

Use a [disposable Finch clone](use-cases.md#step-1-make-a-disposable-project)
and keep `repo` set in the same terminal. Use a fresh branch for each
launch. Keep the printed handle private and use it as `session` in the
[finish steps](#4-finish).

1. **CLI hooks.** Run `./twiggle -C "$repo" start codex task/hooks --base main --hooks`.
   In the interactive client, review Twiggle's definitions in `/hooks`.
   If a new launch is required, exit and use
   `./twiggle -C "$repo" resume "$session" --hooks`. Ask: “Read orders.js
   and name one validation rule. Make no changes.” After exit, run
   `./twiggle -C "$repo" check "$session"`. Pass if the task is paused,
   the conversation is verified and `agent.events` includes `SessionStart`,
   `UserPromptSubmit` and `PreToolUse`. Release the clean workspace.
2. **Desktop launcher.** With Codex App installed, run
   `./twiggle -C "$repo" start codex-app task/desktop --base main`.
   In a local chat ask: “Report the current folder and Git branch. Read
   orders.js and name one validation rule. Make no changes.” Both values
   must match `check`. While the app is open, `check` must report `external`
   and `release` must refuse. Close the workspace and confirm work has
   stopped before running `./twiggle -C "$repo" pause "$session" --closed`.
   Release must now succeed.
3. **Ordinary desktop chat.** Run `./twiggle -C "$repo" enable` and open
   the primary Finch folder in a fresh local chat. Ask: “Add a comment
   explaining one rule in orders.js. Run `node --check orders.js`, commit
   only the comment and report the path and branch.” Pass if one private
   workspace holds the commit, `main` and `notes.txt` are unchanged and
   the original chat can release the clean workspace. Check `status`
   for a free slot, then disable routing in this disposable clone.

See also: [CLI reference](cli.md) · [Architecture](architecture.md) ·
[Use cases](use-cases.md).
