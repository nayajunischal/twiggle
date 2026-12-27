---
name: twiggle
description: In Git clones with twiggle.enabled=true, manage workspaces for independent parallel tasks in one chat, ordinary edits, tests, previews and follow-ups like "commit it" or "we're done", even when Twiggle is not mentioned. Also use for explicit Twiggle worktree, preflight, setup, preview and cleanup requests. Skip allocation for read-only questions.
---

# Twiggle

Treat the task branch, working directory and running services as separate resources.
The bundled CLI coordinates cooperating sessions of the same Git clone.

Use only with trusted projects, managers and agents. Worktrees share your
account, files and Git configuration. For a limited inherited environment,
put `--restricted-env` before the command and repeat `--pass-env NAME` only
for approved variables. Keep this consistent across setup, tests and previews.
Never pass secrets in arguments, print the environment or assume this limits
filesystem, credential helper, network or Docker access.

Requires macOS or Linux, Git 2.36+ and Python 3.9+. Listener checks and
slot removal use `lsof` on macOS, and on Linux when `/proc` can't answer. Resource
samples use `ps` and `du`. Shared services require a local Docker engine.

Use the installed `twiggle` CLI or `python3 -EBS "/absolute/path/to/this/skill/scripts/twiggle.py"`.
For a personal setup the latter also works at `"$HOME/.agents/skills/twiggle/scripts/twiggle.py"`.
Resolve the CLI before switching workspaces.
Pass `-C "/absolute/path/to/repo"` **before** the command. Use `status --json`
for a machine-readable summary and `doctor --json` for prerequisite checks
with tool paths. A refusal ends with `twiggle-error: {"code": ...}` on
stderr: you may run its `next` command, but show `ask_user` to the user and
never run it yourself. No such line after `run` means the program itself failed.
Plain `doctor` prints a short human-readable report. `run`
forwards program output or returns JSON when reusing an existing live preview.
If `twiggle_*` MCP tools are available, they cover `work`, `check`, `run`
and `release`. Keep each task's receipt private, like a lease; the same
rules apply.
To diagnose latency, put `--timings` before the command. Compare the
`twiggle-timing:` JSON on stderr with wall time. Child events can overlap.
Keep the full stderr private; it may include a handle or host output.

## A normal request in an open chat

Decide from the user's goal. Handle workspace bookkeeping yourself, without
asking the user to repeat commands. These rules apply to your own `work`
reservation, not another agent's workspace or a launcher session.

| Intent | Action |
| --- | --- |
| Explain, inspect, review | Read only. For a draft, verify the existing receipt first. Don't allocate or release. |
| Fix, build, test or preview | Verify an existing lease or reserve once for a new task. Use the smallest check. Don't start services for a unit test. |
| Separate independent jobs in one chat | Follow **Parallel tasks** below. Keep one branch and receipt per job. |
| Adjust it, rerun, commit it | Verify the same task, branch and path. Never allocate a replacement for a missing draft. Commit only when authorized. |
| Leave it for review, keep it running, continue later | Retain the lease. Report the reason. |
| Task finished, including a final authorized commit or a completed test-only task | Follow **Finish or resume** before answering. Release when saved, clean and idle unless the user needs the workspace. |

Ending a turn isn't evidence of completion. “We're done” doesn't authorize
a commit, discarding changes or closing a needed preview. A commit halfway
through a larger request isn't the end of that request.

### Parallel tasks

When the user requests independent workspaces or parallel jobs, coordinate
from the enabled primary checkout. A fix and its tests are one task.

1. Run `twiggle current --all` in the coordinating chat. Require
   `session_available: true`. Match existing jobs by exact branch, verify
   each with `twiggle check LEASE` and keep their drafts. For a resumed
   batch use the first job's recorded `base`; for a new batch let the first
   `work` choose, then use its receipt's `base`. Never infer ownership from the path.
2. For each **new** job use `twiggle work HOST task/unique-name --parallel`, with
   `--base SHA` for every job after the first, from the primary (or use `twiggle -C PRIMARY ...`). Include the same setup
   hints and preflight checks as for ordinary work. This works even when
   the first job used plain `work`. Verify distinct paths, branches and
   handles. After a partial failure, repeat the same command for each missing
   job: one that already exists is returned with `"action": "existing"`.
3. Keep the coordinator in the primary. Use explicit task paths. If the
   user requested delegation and the host supports it, assign one worker
   per verified path. Tell each worker to verify its assigned branch and
   directory, edit only there, and leave reservations to the coordinator.
   Never pass private handles, nest worktrees or have workers reserve again.
   The coordinator runs lease-bound commands. If parallel execution isn't
   available, report that limitation; never combine jobs in one checkout.
4. For follow-ups use `twiggle current BRANCH` and verify the receipt.
   If plain `current` reports multiple reservations, use `current --all`;
   clarify an ambiguous target. Wait for each writer to finish before
   applying **Finish or resume** to that task alone. Report results per job.

### Single task

Stay in this conversation. Do not launch another agent for an ordinary
request like “Fix checkout validation and add a test”:

1. If Twiggle launched you, follow the session instructions below. If this
   chat already has a private lease, `check` it and continue at that path.
   A dedicated host-created worktree stays under its host's control. Never
   assume a directory belongs to this chat just because it is clean.
2. For a new independent edit, `git config --local --bool --default false --get twiggle.enabled`
   must print `true`. Otherwise follow the project's usual workflow, unless
   the user specifically requests Twiggle. Do not enable it yourself.
3. For costly setup or a live preview, use the read-only
   preflight in [references/allocation.md](references/allocation.md) **before** reserving. A request only to assess readiness
   ends with that report. For a **new** task, one command checks this chat's
   reservations, reserves and verifies the workspace. Run
   `twiggle work HOST task/checkout-validation --compact --task "checkout validation tests"`
   from the primary checkout. Keep the complete short receipt; never pipe
   it through `head`, `grep` or a field filter that drops `lease`.
   Replace `HOST` with `claude`, `codex`, `codex-app` or `opencode`. Choose a
   unique, short branch and a non-sensitive hint. This starts from the default
   branch. If the user wants to build on the branch they're on, add `--base HEAD`.
   If the receipt has a `base_note`, tell the user what was left out.
   If it has `not_copied`, tell the user which file is missing and why.
   If the task needs an ignored file such as `.env` that isn't there, ask the user
   to run `twiggle sensitive copy -- PATH` for the next task. Never copy it yourself.
   Uncommitted files stay in the original checkout. Use `--cold` for plain
   source edits or `--needs PARTS` for known dependency roots. It already reserves the
   workspace, so skip `current`, `check`, `acquire` and `start`. Repeating it
   for the same branch in this chat returns the same workspace with
   `"action": "existing"`. On `chat_has_reservation` run its `next` command:
   continue there if it's this task, otherwise stop and clarify.
   If the pool is full, let `work` handle `reclaimable` slots automatically.
   Never ask for cleanup first, edit the registry, prune Git worktrees or
   raise limits to bypass a refusal.
   For a reuse investigation add `--explain` to that same `work` command.
   Read `selection.reason`, `selection.candidates` and `selection.unmatched_components`.
   These describe pre-switch ranking, not a verified install.
   Keep the entire receipt private and recheck dependencies in the chosen slot.
4. Keep the returned `lease` private in this chat. Use absolute
   paths under the returned `path` for file tools. Read the file there before
   editing, even if you read the original. Set the task working directory for
   every command. A `cd` in one shell call does not move the next tool.
   If the sandbox blocks the sibling directory, release an unused clean
   lease and ask for access. Never fall back to editing the primary.
5. Follow **Work in the reserved directory** and **Finish or resume**.
   Report the branch, path and checks. Keep unfinished edits for follow-ups;
   when finished and preserved, release from the original checkout. A
   `work` lease has no launcher. The chat owns its cleanup.

**If the receipt is lost or truncated:** run `twiggle current` again in
the original chat. Use its private `lease` (including the `@chat-` prefix)
for `check`, `run`, `stop` and `release` after verifying the task. No need
to ask the user for a token. If the lease is null or the check fails for
an existing task, stop. Never guess from a slot ID, use `work` with a new
branch to replace a draft, read the private registry, set host identity variables, or use `gc` to recover.
For an abandoned task only, tell the user to close its writers and run
`twiggle recover BRANCH` themselves in a separate terminal at the primary
checkout. Do the same when an error says `run twiggle recover`: a command was
interrupted and only the user can free that workspace. Never answer that
confirmation for them.

If the user asks about setup, `twiggle setup --check` verifies the personal
skill links and rules. `twiggle setup` installs them; `twiggle enable` and
`twiggle disable` change local Git config for this clone. Only make these
changes on request. In a terminal, `twiggle` shows an inline command picker.
`twiggle --brief` prints an overview and exits. `twiggle ui` opens the full
dashboard. For the agent's own tools use the scriptable commands.

## If Twiggle launched this session

When `TWIGGLE_SESSION` and `TWIGGLE_CLI` are present, run
`python3 -EBS "$TWIGGLE_CLI" check "$TWIGGLE_SESSION"` before editing. Match the
returned branch and path to the current task. Use the private `@` handle
in place of `LEASE` below. Do not request a second slot. If the check fails
or the host cannot access the registry, stop and report the mismatch.
Desktop and shared-server clients may not inherit the environment. Confirm
the reservation with the coordinator before relying on an existing directory.

For an explicitly requested new host (`twiggle start`, `resume`, `pause`),
read [references/launchers.md](references/launchers.md) first.

## Decide before allocating

Use the smallest level: read in place, edit with `--cold`, test selected
components, preview one app or run the full stack. Don't start services
for a unit test. Never infer a dependency hit from workspace reuse alone.

Before costly setup, a live preview, shared services, an explicit
`acquire`, a batch of npm tasks or lending this checkout with `--handoff`,
read [references/allocation.md](references/allocation.md) and follow it.

## Work in the reserved directory

Keep `lease` in session context. It is different from the stable slot `id`. Use the
returned `path` for every edit, Git operation and test. Move the session if the host
supports it, or set the working directory explicitly. If access is unavailable, release
the unused checkout and report the blocker. Revalidate findings against the acquired base.
Give each independent writer its own lease. Read-only helpers can inspect an agreed snapshot.

- **Cold:** pass `--cold` to `acquire` for documentation or syntax-only tasks
  so dependency-heavy tasks can use the prepared directories.
- **Verify:** prefer `twiggle run LEASE -- PROGRAM ARGS...` with the smallest
  meaningful test. One command at a time per lease.
- **Locked setup:** for a supported, approved project root, see
  [setup and previews](references/setup-and-previews.md) before `twiggle sync`.
  Require verified execution before guarded tests. A preview never records setup.
- **Everything else:** before installing or reusing dependencies (npm, Yarn,
  Python, `--prepare`), checking a patch, starting a preview or live command,
  using PostgreSQL or Redis, routing application settings or stopping a
  preview, read [references/setup-and-previews.md](references/setup-and-previews.md)
  and follow it.

## Finish or resume

Stop only services owned by the task. If edits remain uncommitted or a preview is still
needed, keep the lease. Never commit, push or discard changes just to make release succeed.
For a task attached through `start` or `resume`, let the coordinator release it
after host exit. Only the person who has confirmed an external or interrupted
writer has stopped should use `pause LEASE --closed`. This does not kill a process.
For a finished chat task, recheck ownership, the branch, worktree status and
running commands. If uncertain, keep the reservation and report the blocker.
When work is safely preserved and no host is attached, run `twiggle release LEASE`
from the primary checkout without waiting for a separate cleanup prompt.
Report release only on success. It leaves a named branch
and returns the clean pool directory, or restores the explicitly borrowed checkout.
After release, do not write to that path, even from a resumed session.

On managed release Twiggle moves eligible ignored build directories into
a private archive. If `output_archive` is returned, tell the user outputs
were preserved and where to find them locally. Archives consume disk until
reviewed. Never delete them or set `twiggle.outputDirectory` without approval.
If blocked, read `twiggle release --help` yourself. In the verified task
worktree, inspect the ignored names and matching rule without reading file
contents. Distinguish a whole ignored output directory from individual
files or unsafe entries. For a confirmed custom output, propose the exact
clone-local setting and ask once for approval. Retry the same lease after
the blocker is resolved. Don't broadly whitelist ignored files.

Never read, print, source or delete ignored secrets. Release automatically
backs up previously approved paths, and deletes a copy from `sensitive copy`
that the task didn't change. If blocked, check `twiggle sensitive show`
and the reported paths. Common credential names are suggestions only.
Any individually ignored regular file can be sensitive. Ask once for the
new paths that need a decision, explaining that future releases in this clone
will move them to owner-only plaintext storage. Skip the question for paths
the user has already approved. From the primary checkout, run
`twiggle sensitive add -- PATH ...` with only those exact paths as separate
arguments. Never execute suggested output as shell code. `set` replaces
all approvals. Never add globs or use build output rules for secrets.
Retry only release on each original verified lease. Confirm `sensitive_backups`
against `twiggle sensitive list` locally and report the backup count. Keep
IDs private. Never restore backups into another task or delete backups
without an explicit request for that backup. On refusal retain the lease.

When the coordinator knows a check or one-shot terminal turn is the last
step, `run --release-on-success LEASE -- PROGRAM ARGS...` or
`resume LEASE --once --prompt TEXT --release-on-success` attempts a normal
release after exit 0. Never use this inside an attached session or while
another writer still needs the checkout. On refusal, inspect the reservation.

Release may retire one older eligible idle pool slot. For wider cleanup run
`twiggle gc` first and read `retire_reason`. `twiggle gc --apply` applies the
age and disk policy. Only use `twiggle gc --remove ID` for an explicitly selected,
unused managed slot. A stale reservation,
missing owner, ignored files, a merged PR or a quiet terminal alone cannot prove safety.
If the CLI refuses a transition, inspect and explain the blocker rather than forcing it.

Report the branch, workspace path, verification performed, and whether the workspace was
released or retained and why. Keep reservation tokens out of commits and shared reports.
