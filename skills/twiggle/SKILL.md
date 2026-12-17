---
name: twiggle
description: In Git clones with twiggle.enabled=true, manage workspaces for independent parallel tasks in one chat, ordinary edits, tests, previews and follow-ups like "commit it" or "we're done", even when Twiggle is not mentioned. Also use for explicit Twiggle worktree, preflight, setup, preview and cleanup requests. Skip allocation for read-only questions.
---

# Twiggle

Treat the task branch, working directory and running services as separate resources.
The bundled CLI coordinates cooperating sessions of the same Git clone.

Requires macOS or Linux, Git 2.35+ and Python 3.9+. Listener checks and
slot removal use `lsof`; resource samples use `ps` and `du`. Shared
services require a local Docker engine.

Use the installed `twiggle` CLI or `python3 -EBS "/absolute/path/to/this/skill/scripts/twiggle.py"`.
For a personal setup the latter also works at `"$HOME/.agents/skills/twiggle/scripts/twiggle.py"`.
Resolve the CLI before switching workspaces.
Pass `-C "/absolute/path/to/repo"` **before** the command. Use `status --json`
for a machine-readable summary and `doctor --json` for prerequisite checks
with tool paths. Plain `doctor` prints a short human-readable report. `run`
forwards program output or returns JSON when reusing an existing live preview.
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
   batch use the first job's recorded `base`; for a new batch pin
   `git rev-parse HEAD` once. Never infer ownership from the path.
2. For each **new** job use `twiggle work HOST task/unique-name --parallel --base SHA`
   from the primary (or use `twiggle -C PRIMARY ...`). Include the same setup
   hints and preflight checks as for ordinary work. This works even when
   the first job used plain `work`. Verify distinct paths, branches and
   handles. On partial failure reconcile with `current --all` before retrying.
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
3. Before reserving, run `twiggle current` in this conversation. If it
   returns a `lease`, verify the branch and path belong to this task and
   use it instead of allocating again. If it belongs to a different task,
   stop and clarify. For costly setup or a live preview, use the read-only
   preflight below **before** reserving. A request only to assess readiness
   ends with that report. For a **new** task with no reservation, run
   `twiggle work HOST task/checkout-validation --compact --task "checkout validation tests"`
   from the primary checkout. Keep the complete short receipt; never pipe
   it through `head`, `grep` or a field filter that drops `lease`.
   Replace `HOST` with `claude`, `codex`, `codex-app` or `opencode`. Choose a
   unique, short branch and a non-sensitive hint. This uses local `HEAD`;
   uncommitted files stay in the original checkout. Use `--cold` for plain
   source edits or `--needs PARTS` for known dependency roots. It already reserves the
   workspace, so skip `acquire` and `start`. Do not repeat the reservation.
   For a reuse investigation add `--explain` to that same `work` command.
   Read `selection.reason`, `selection.candidates` and `selection.unmatched_components`.
   These describe pre-switch ranking, not a verified install.
   Keep the entire receipt private and recheck dependencies in the chosen slot.
4. Keep the returned `lease` private in this chat. From the original clone,
   run `twiggle check LEASE` and verify `path` and `branch`. Use absolute
   paths under that checkout for file tools. Read the file there before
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
an existing task, stop. Never guess from a slot ID, repeat `work`, read
the private registry, set host identity variables, or use `gc` to recover.
For an abandoned task only, tell the user to close its writers and run
`twiggle recover BRANCH` themselves in a separate terminal at the primary
checkout. Never answer that confirmation for them.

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

For an explicitly requested new host, `twiggle start HOST BRANCH` launches
`claude`, `codex`, `codex-app` or `opencode` in a leased workspace. Use
`--reserve-only` to create the session without launching. For a terminal
client, `--hooks` requests native callbacks for one launch. Check
`agent.events` for actual callbacks. Codex can identify a thread from its
JSON stream without invoking hooks. Plain `resume LEASE` reopens the
workspace. Use `resume LEASE --conversation` to continue a specific chat
only when `check` reports `agent.conversation_verified` and a paused host.
Never guess the latest chat. `--once --prompt TEXT` sends a real model
request and returns host JSON. Keep handles and host output private.

## Decide before allocating

Use the smallest level: read in place, edit with `--cold`, test selected
components, preview one app or run the full stack. For explicit checks use
`preflight --level test|preview|full` with the same keys and services as the
eventual `run --level` command. Use `--level test --prepare-part PART` only
for authorized missing setup. A matching record skips the command. When
`provisioning.headroom` is false, defer setup and new live commands. A
prepared targeted test can still run. For `preview` or `full`, declare
`--services none` only for service-free apps. Use `--isolated` with named
engines only after verifying the app's routing. Never bypass a deferral.

Before costly setup, run `twiggle preflight --json` with the relevant task
hint or `--needs` keys. For previews add `--live`, for example
`twiggle preflight "full stack preview" --live --json`. For a new reservation, review
`workspace.candidates` for competing slots. For an existing lease, add `--lease LEASE`.
Declare required services with `--services postgres,redis` and known shared mutable
endpoints with e.g. `--shared queue`. Use `--services none` only for a known
service-free preview. Read `decision`, `issues`, `setup_required` and
`review_required`. Check each requested key in `matching_components`:
`preparation_matches` describes the project record only. `unrecorded` and
`revalidation_required` mean check before considering an install. Explain
each ranked alternative from its own `components` and `comparison`. On
`defer_live`, prefer a targeted check without services. Resolve isolation and
resource issues before launch. The report does not verify application routing,
reserve the predicted slot or authorize an install. Never infer a dependency hit
from workspace reuse alone.

1. Run `twiggle inspect`. Read the relevant project instructions, code and test setup.
   For investigation or review, stop at read-only work. No allocation, installs or services.
2. If the host already created a dedicated checkout for this task, use it within the
   host's ownership rules. Do not nest a second worktree, recycle the host's directory,
   or claim an arbitrary clean checkout. Another session can be actively using clean files.
3. On a resumed managed task run `twiggle check LEASE` before writing. Check the
   returned branch and path against the task. If the lease is invalid, stop using that
   path immediately, even if it exists. Recover from the preserved task branch.
4. Only for an explicit manual or scripted allocation outside ordinary chat routing,
   use `twiggle acquire task/short-name --owner tool:session-id`. In an opted-in chat
   use `work` above instead; never run both.
   Preview a local allocation with `plan "short description" --base REF`.
   `--task TEXT` applies that hint to `acquire` or `start`. A terminal
   `start` without explicit preferences uses its prompt. Check the inferred
   components, and choose explicit flags when you know the required checks.
   For a mixed project, choose `--needs node` for frontend tasks, `--needs python`
   for backend tasks or `--needs node,python` for both. These preferences also
   work with `start`. Use `--cold` for source-only work. Base the choice on
   the checks you will run, not on which agent is writing.
   For independently locked npm or uv subprojects, use exact keys from
   `profile.component_fingerprints`, e.g. `--needs node:apps/web,python:services/api`.
   Choose the lockfile owner for a workspace, not each linked member.
   Include repository-relative paths in `plan` or `--task` to infer those
   roots. Verify that sibling imports and shared build inputs are covered.
   Choose a fresh branch and a unique session label. The default base is the fetched
   default branch of origin, or local main/master for repositories without origin.
   Use `--base REF` for an explicitly selected local commit, stacked work, or offline use.
   Never silently fall back to a stale base after a fetch failure.

When coordinating a batch of npm tasks with time before dispatch, run
`twiggle prewarm --base REF` **once** for the batch. It estimates idle slots
from recent concurrent `deps` usage (one to four); use `--count N` for a known
batch size. Check `low_disk` and `predicted_npm_slots` in `inspect` first.
Prewarm only compatible projects that need dependencies. It does not assign
leases. For immediate tasks skip this step and use `acquire` and `deps`.

Only add `--handoff` when the user explicitly lends this checkout for the task. This
switches its branch and may trigger file watchers. A dirty or busy checkout is a reason
to use a separate slot, not to stash, reset, clean, or patch someone else's work.

## Work in the reserved directory

Keep `lease` in session context. It is different from the stable slot `id`. Use the
returned `path` for every edit, Git operation and test. Move the session if the host
supports it, or set the working directory explicitly. If access is unavailable, release
the unused checkout and report the blocker. Revalidate findings against the acquired base.
Give each independent writer its own lease. Read-only helpers can inspect an agreed snapshot.

- **Cold:** pass `--cold` to `acquire` for documentation or syntax-only tasks
  so dependency-heavy tasks can use the prepared directories.
- **Warm:** inspect `profile.inputs`, `scripts` and `modified_inputs`. A matching
  `preparation_matches` means a prior setup succeeded with matching committed inputs.
  Check the actual interpreter, package versions, paths and relevant artifacts before
  relying on it. For required setup use `twiggle run --prepare LEASE -- PROGRAM ARGS...`.
   Only mark complete setup with `--prepare`. Use `run --prepare-part node` for
   setup limited to root `node_modules/`, or `run --prepare-part python` for
   root `.venv/`. For nested roots, use e.g. `run --prepare-part node:apps/web
   LEASE -- npm ci --prefix apps/web` or `run --prepare-part python:services/api
   LEASE -- uv sync --project services/api --locked`. The command runs from
   the checkout root. For other partial layouts use plain `run`. Compare `check`'s
   `matching_components` with `requested_components`. Revalidate even on a hit.
  Use the project's locked install and package cache; never link writable dependency
  directories between agents. A changed lockfile or toolchain requires revalidation.
- **Python reuse:** After `run --prepare-part`, note the component key, slot
  ID and exact test command. Release before testing sequential reuse. Request
  the same key with `--needs` and verify it in `matching_components` even if
  `preparation_matches` is false. Use the environment's own interpreter.
  `python_checks` distinguishes exact, revalidated and older exact matches.
  A revalidated match tolerates only known shell differences. On `review`,
  check the named setting groups locally before considering a reinstall.
  For an older record only, with a managed lease and permission to run a
  trusted dependency check, use `twiggle adopt python LEASE -- verify_environment.py`
  or `twiggle adopt python:services/api LEASE -- -m pytest services/api/tests`.
  Check the exact key again. Never adopt on a read-only request.
  Never print environment values or manufacture a setup mark with a no-op.
   Preserve ignored setuptools `*.egg-info/` metadata. If release refuses,
   keep the reservation for review rather than deleting or hiding files.
- **Different Python settings across chats:** `twiggle align show` and
  `preflight`'s `python_alignment` list the approved names omitted by
  Twiggle. Empty means inherit. Use `twiggle run` with the component's
  interpreter so the policy reaches the test. Never strip variables yourself
  or infer approval from `review`. Only on an explicit user request for
  project-approved names, from the idle primary checkout, use `twiggle align
  set PYTHONPATH PYENV_ROOT` (or just the approved name). This replaces the
  list for all worktrees. `twiggle align remove` restores inheritance.
  Repeat read-only preflight before reserving. Stop on unexplained changes.
- **Yarn reuse:** For a prior whole-project `run --prepare`, omit `--task` and
  `--needs` to prefer that setup. Check the installed artifacts before testing.
  Keep ignored `node_modules/`, `.yarn/install-state.gz` and TypeScript's
  `tsconfig.tsbuildinfo` in place on release. Recheck types as needed on reuse.
  If release names a blocking path, retain the lease and review that path.
  Never clear ignored files just to release.
- **Parallel npm tasks:** if the project has a single portable root package, committed
  npm v2/v3 lockfile and ignored `node_modules/`, use `twiggle deps LEASE` for
  required setup in a pool slot. It checks Node, npm and the setup fingerprint, then
  reuses the slot, restores an independent snapshot, or runs `npm ci --ignore-scripts`
  on a miss. A solo install normally skips snapshot creation. Use
  `deps LEASE --strategy snapshot` to seed a known upcoming burst on a miss.
  Use normal `run --prepare` for workspaces, local dependencies, install
  hooks or custom builds. If an existing directory blocks setup, inspect it first.
  Do not delete it to force a restore. For a new task `acquire --fresh` can
  bypass an incompatible pool directory.
- **Candidate patches:** for a clean pool slot prepared by `deps`, run
  `twiggle run --patch /absolute/candidate.diff LEASE -- PROGRAM ARGS...` to
  check a source-only change in a disposable copy of the task commit and npm
  dependencies. Keep the patch outside the checkout. Use a separate lease for
  setup changes, links or submodules.
- **Verify:** prefer `twiggle run LEASE -- PROGRAM ARGS...` with the smallest meaningful
  test. For a new preview prefer `twiggle run --level preview --services none LEASE -- PROGRAM ARGS...`
  for a service-free app, or the approved service flags below. Three live permits are
  shared across this clone. Use `--wait 90` to queue with a resource-aware
  limit of two or three. Use `--priority background` for deferrable work or
  `--priority interactive` for a user waiting on a preview. A queued check
  keeps its workspace command lock. `status --json` shows the queue and
  pressure. Timeout keeps the lease. `TWIGGLE_SLOT` is a permit
  number, not a free port. Check `inspect` for a running preview on your lease,
  its `live.url` and `live.revision_matches`. Verify the served revision. Apps can
  bind `PORT=0` and write the chosen port to `TWIGGLE_PORT_FILE`.
  On resume, `run --reuse-live LEASE -- PROGRAM ARGS...` returns the ready
  preview for the same lease, command, environment and clean commit, or starts
  a foreground preview when idle. Never share another writer's live state.
  One command at a time per lease; use the project's foreground supervisor for a stack.
  Keep previews under Twiggle's live supervision so their lifetime is tied to the CLI.
  Use `--orphan-grace SECONDS` (default 30) only when a different grace
  period is needed after losing the live controller.
- **Stateful changes:** `run --live` supplies temporary `TWIGGLE_DB_PATH`,
  `TWIGGLE_CACHE_DIR` and `TWIGGLE_NAMESPACE`. Confirm the app uses them.
  Run migrations only against a confirmed task-specific disposable database.
  Never apply a test patch to a developer's running checkout.
- **Application routing:** If the app reads its own variable names, use an approved
  clone-local mapping. Inspect `twiggle routes show NAME`. With permission, store
  names only, e.g. `twiggle routes set local APP_PORT=port APP_DB=sqlite`.
  Use `--routes NAME` on both `preflight --level preview|full` and the guarded
  `run`, with the exact `--services` list. Never infer isolation from a mapping.
  `required_at_launch` means `run` also needs `--route-check FILE`: a trusted
  executable using the real settings loader. It must emit exactly the mapped
  effective settings as JSON strings to Twiggle's private pipe. Never execute
  the probe separately, echo raw environment values, or create a pass-through
  check. A Redis queue requires `--services redis,queue` (plus `postgres` if
  needed), `broker`, `results`, `queue` and `prefix` routes. Verify worker and
  channel prefixes before declaring `--isolated`. If routing is unknown, a probe
  fails or resources are constrained, defer the preview. Check `live.routing`
  and test independent data and jobs after launch. Use different markers
  with the same logical cache key in both previews. Verify each worker's
  result, recheck the peer after one stops, and require empty replacement
  state. Mark any unobserved worker behavior untested.
- **Shared infrastructure:** only for cooperating apps on managed leases with
  the required local Docker images. Use `run --live --services postgres LEASE -- …`
  for database-only checks (`postgres:17-bookworm`), `--services redis` for
  queues (`redis:7-alpine`) or `--services postgres,redis` for both. Verify
  the app uses `TWIGGLE_POSTGRES_URL` and/or `TWIGGLE_REDIS_URL` directly.
  Keep those credentials private. Redis keys and channels must start with
  `TWIGGLE_NAMESPACE` plus `:` in DB 0 or 1. Keep workers local to their
  worktree and start them only when a job or readiness check requires one.
  Use dedicated services for incompatible settings or administrative changes.
  If isolation cannot be established, report the unverified behavior.
  Include the same `--services` list with `--reuse-live`.
- **Repeated waves:** overlapping service users share engines automatically.
  For a known batch the coordinator can keep `twiggle services hold` open in
  one foreground terminal until Enter or EOF. Add `--idle-seconds 60` to
  expire unused engines during breaks. Under pressure or unknown signals
  timed holds target at most five idle seconds. Each launch still gets empty
  data. End the hold when done; the last user then removes each engine.
  After interruption check `status --json` and use `services gc` to collect
  abandoned service reservations. Never stop a container by name or port.

## Identify and stop a preview

Use `twiggle status --json` for process ownership, elapsed time, CPU,
RSS and TCP bindings. Add `--port 4310` for a specific local port or
`--disk` when you need allocation per checkout. Read `usage.scan`; an
incomplete sample or no visible listener does not guarantee a free port.
Compare `usage.managed` and `usage.unmanaged` before attributing pressure.
`usage.pool_allocated_kib` can count shared blocks more than once. Prefer
verified targeted tests while any pressure signal is true or unknown.
Prefer OS-assigned ports. Never print credentials or private handles.

Match the branch, checkout and owner with `check LEASE`. A direct launch
can show `managed: false` in a leased directory. Report that listener
to its owner; do not kill it or take over the directory. A matching PID,
port, path, low CPU or long uptime alone never authorizes shutdown.

When your supervised preview is finished, use Ctrl+C in its terminal or
`twiggle stop LEASE`. Acknowledgment is asynchronous. Wait for `check`
to show `running: false` before release. `orphaned` means the guardian
lost the CLI and is waiting for its grace period. If shutdown stalls or
the launch is `unattended`, retain the lease and investigate the original
launch. `stop` does not close agent hosts or reclaim unrelated processes.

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

For an ignored `.env` file, never read, print, source or delete it. Check
`twiggle sensitive show` in the primary checkout. With explicit approval
for future releases in this clone, use `twiggle sensitive set .env` for
the root file, including any other approved paths in the same command
because `set` replaces the list. Never add globs or use build output rules.
Retry release on each original verified lease. Confirm `sensitive_backups`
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
