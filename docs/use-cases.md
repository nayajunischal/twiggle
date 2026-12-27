# How to use Twiggle for parallel development

Start with the smallest resource that can answer the question. A code review
can need zero slots. Two live previews can serve two independent tasks while
three other writers run focused checks.

## Ask two agents to build features

After [personal setup](agent-launchers.md#use-an-existing-chat), run
`twiggle enable` once inside a chosen clone. Open your usual clients there:

1. In Claude Code: “Fix the checkout validation and add a test.”
2. In Codex or OpenCode: “Add an order history filter and test it.”
3. In a third chat: “Explain how the receipt total is calculated.”

The first two agents should report different branches and paths. The
third should read the code without allocating. Run `twiggle ui` and press
**w** to watch. **Enter** opens the selected workspace's path, owner and
preview details. **2** shows process CPU, memory, listeners and the queue.
Use **d** on Worktrees for a one-time disk measurement.

For a follow-up, ask the original agent to adjust its change. It should
check the existing lease and edit that same directory. If the work needs
your uncommitted changes, agree on a committed starting point first.
When ready, ask it to save the work on its branch, run the relevant checks
and release the clean workspace. Review or merge the saved branch as usual.

## Tutorial: two tasks, one prepared workspace

Use a clone of Twiggle with Git 2.36+, Python 3.9+, Node.js 22.13+ and npm.
Run the shell blocks in this section in order from the Twiggle root. The
first npm install may download packages. No agent account is needed.
For a fully offline Python example, run `./twiggle demo` instead.

### Step 1: make a disposable project

```sh
lab=$(mktemp -d)
repo="$lab/finch"
git init -q -b main "$repo"
git archive HEAD:examples/finch | tar -x -C "$repo"
git -C "$repo" add .
git -C "$repo" -c user.name=Demo -c user.email=demo@example.org commit -qm "Start Finch"
echo 'private notes' > "$repo/notes.txt"
./twiggle -C "$repo" status
```

The primary checkout should be `protected`, with no pool slots in use.
`git archive` exports committed source only, without your local database or
installed dependencies.

### Step 2: prepare a task, test and return it

```sh
first=$(./twiggle -C "$repo" start claude task/one --base main --reserve-only --npm)
session=$(echo "$first" | python3 -c 'import json,sys; print(json.load(sys.stdin)["session"])')
./twiggle -C "$repo" run "$session" -- npm test
./twiggle -C "$repo" release "$session"
```

`--reserve-only` exercises the host lifecycle without opening a client. All
three Finch tests should pass. The released branch stays in Git. A failed
install prints a retained handle on stderr; inspect that reservation before
trying another.

### Step 3: reuse the setup with another host

```sh
second=$(./twiggle -C "$repo" start opencode task/two --base main --reserve-only --npm)
echo "$second" | python3 -c 'import json,sys; r=json.load(sys.stdin); print(r["action"], r["deps"]["action"])'
session=$(echo "$second" | python3 -c 'import json,sys; print(json.load(sys.stdin)["session"])')
./twiggle -C "$repo" run "$session" -- node --check public/app.js
./twiggle -C "$repo" release "$session"
./twiggle -C "$repo" status
git -C "$repo" branch --list
cat "$repo/notes.txt"
```

Expect `reused reused`, one available slot, both task branches and `private
notes`. The directory printed by `echo "$lab"` contains this disposable
repository **and its sibling pool**. Keep it for the examples below or
discard the lab after closing all work there.

## Can I afford a preview?

From the primary checkout, run `twiggle preflight --level full
--services postgres,redis --shared queue`. A `reuse` prediction with a
missing Python root means the directory is reusable but that setup still
needs attention. `defer_live` means keep the preview stopped. If only a
frontend check is needed, use `twiggle preflight --level test --needs node` instead.
For a held workspace ask its original chat to add `--lease` with its
private receipt. See [preflight decisions](cli.md#environment-preflight).

If `node` matches on that lease, use `twiggle run --level test --needs node
"$lease" -- npm test` for a known service-free test. Even under pressure
that check can use the existing install. A missing component and
`defer_setup` mean wait before preparing it. A different slot's Python
match does not make this slot ready for a full launch.

## My app ignores Twiggle's runtime variables

Use a [clone-local route profile](cli.md#application-routing) to map
the names the app already reads. For example, `APP_PORT=port` asks
the app to bind a free port and `APP_DB=sqlite` points at private
storage. `twiggle routes show local` lets a second agent inspect the
same mapping. Agents opt in with `--routes local` on each guarded
preview; the values are fresh even when a directory is reused.

If configuration files override those names, have the trusted probe
report the final settings. A mismatch must stop the launch. Keep using
targeted tests if there is no trustworthy way to check the app or worker.
Try `python3 benchmarks/routed_previews.py` from Twiggle to see how two
disposable chat reservations share one mapping without sharing data.

## Two apps in the same repository

Suppose `apps/desk` and `apps/coffee` have separate npm locks, and
`services/api` has a uv lock. To test an API change with the desk client,
request `--needs node:apps/desk,python:services/api`. Check the receipt's
`matching_components` before installing either part. When both miss:

```sh
./twiggle -C "$repo" run --prepare-part node:apps/desk "$session" -- npm ci --prefix apps/desk
./twiggle -C "$repo" run --prepare-part python:services/api "$session" -- uv sync --project services/api --locked
./twiggle -C "$repo" run "$session" -- npm --prefix apps/desk run check
```

A change to `apps/coffee/package-lock.json` leaves both matches usable.
Changing a shared `.tool-versions` invalidates both. In a linked npm
workspace with one lock under `platform`, use `node:platform`, even for
work on one member. Run workspace installs locally in each checkout.

## Queue a fourth live check

Use `twiggle status --disk --json` to compare `usage.managed` with
`usage.unmanaged` and the pool's allocation. When another server is using
memory, contact its owner. Returning a Git lease or deleting an idle
directory does not stop that process. For a batch with expensive engines,
use a timed hold: pressure caps idle retention at five seconds. A queued
request waits without acquiring a service login.

When two previews and a migration are active, keep editing on the remaining
leases. A fourth live check can wait for capacity without allocating services.
For a prepared Relay checkout with its changes already committed, the
coordinator can make a migration check the last step:

```sh
./twiggle -C "$repo" plan "Test the Postgres migration"
./twiggle -C "$repo" run --live --wait 90 --priority background \
  --services postgres --release-on-success "$session" -- .venv/bin/python dev.py migrate
./twiggle -C "$repo" status
```

If the deadline expires or a migration fails, use `check` on the same
handle. A successful check returns a clean workspace and expires the
handle. For bursts, keep `services hold --idle-seconds 60` open in another
terminal. The holder retires empty engines during breaks and starts nothing
by itself. See the [six-writer exercise](../benchmarks/day.md).

## Five writers, two live applications

| Task | Host example | Preparation | Verification |
| --- | --- | --- | --- |
| Order form | Claude Code | `deps` | Private live preview, check form submission |
| API conflict handling | Codex CLI | `deps` | Second live preview, check HTTP 409 |
| Ticket validation | OpenCode | `deps` | `node --test test/orders.test.js` |
| Persistence | Codex App | `deps` | SQLite restart test |
| Browser syntax | Claude Code | `--cold` | `node --check public/app.js` |

First check `twiggle preflight --level preview --needs node --services none`.
Defer new setup or launches under pressure. With headroom and setup
approval, if dispatch is several seconds away, pin the same commit and prepare the
four npm slots. If work is ready now, skip prewarming and let tasks request
setup in parallel.

```sh
base=$(git -C "$repo" rev-parse main)
./twiggle -C "$repo" prewarm --base "$base" --count 4
```

Start each writer in its own terminal using [the host guide](agent-launchers.md).
Use the same `--base` SHA, five distinct branches and one handle per writer.
In each live task use the corresponding handle:

```sh
./twiggle -C "$repo" preflight --lease "$session" --level preview --needs node --services none
./twiggle -C "$repo" run --level preview --needs node --services none "$session" -- node server.js
```

Leave each server in the foreground. In a separate terminal use `status`
and `check` to confirm two different ports and the expected revisions. With
Finch, leave `FINCH_DB` and `PORT` unset so the app uses the supplied private
database path and OS-assigned port. Create a different ticket in each app.
Neither should see the other task's order. Stop each server with Ctrl+C.

To run this shape automatically in temporary repositories without launching
any models, from the Twiggle root:

```sh
python3 benchmarks/fullstack.py --offline --sessions --trials 1 --waves 2
```

The driver checks branch contents, SQLite isolation, primary notes, ticket
retirement and slot availability. On a busy machine, add `--setup-jobs 2`
to prepare two worktrees at a time and `--wait-headroom 60` to let brief
CPU or memory warnings clear. If the driver defers, keep the
result marked incomplete. To measure five concurrent edits without
installs or live applications, add `--source-only`. See
[benchmark methodology](../benchmarks/README.md#workload) and the
[completed comparison](pilot.md#guarded-comparison-and-source-only-control).
For source-only edits, the control favored plain Git. Reuse paid off
when four of the five writers needed the same large install.

## Who is listening on port 4310?

Suppose a terminal closed yesterday and a `node` process is still running.
From a stable checkout, inspect the clone and the port:

```sh
./twiggle -C "$repo" status --port 4310
./twiggle -C "$repo" doctor
```

Look at **CONTROL**, the directory, owner and TCP bindings. The process
table includes CPU, resident memory and elapsed time. Add `--disk` to
measure the checkouts. A port can be occupied with no matching row if
the listener is outside the clone.

- **Unmanaged:** a direct `node server.js` under `examples/finch` belongs
  to whoever launched it. Check with that person or use the original
  terminal if it's yours. A matching directory, old age or low CPU does
  not establish ownership. A listener in a pool directory can explain a
  refused release or a slot marked `review`.
- **Managed by another task:** contact its owner. Use a different
  OS-assigned port for your own preview.
- **Your managed preview:** verify the handle and branch, then request
  shutdown from another terminal when the preview is no longer needed:

```sh
./twiggle -C "$repo" check "$session"
./twiggle -C "$repo" stop "$session"
./twiggle -C "$repo" check "$session"
```

`stop_requested` is asynchronous. Wait for `running: false`, preserve
your work, close any attached host and then release the lease. Losing
the `run` CLI starts a 30-second grace period by default. A preview marked
`orphaned` is awaiting shutdown. If it stays `stopping` or the guardian
is gone (`unattended`), investigate the original launch before switching
or releasing. Neither `pause --closed` nor `gc` stops an app.

The [lifecycle benchmark](../benchmarks/lifecycle.md) reproduces this
with two managed Finch servers and one independent preview.

## Why did a batch take so long?

Time a read-only request first, then instrument the next operation you
actually need. For example, when an owner is ready to return a clean slot:

```sh
time ./twiggle -C "$repo" --timings inspect
time ./twiggle -C "$repo" --timings release "$session"
```

Compare the shell's wall time with `elapsed_ms`. A large difference
includes startup and exit. Long `flock` events indicate time in a lock
call; `git.status` and `git.switch` include Git's own work. A peer may
have done the `lsof` scan for this switch. Compare overlapping events by
their start and end times. Check `status --json` for pressure, and keep
the original stderr private. See [paired measurements](../benchmarks/performance.md).

`git.for-each-ref` can be a short check for replacement refs before a
cache read. During reuse it can also mean the original branch no longer
points to the released commit. Twiggle checks whether another branch or a
later commit still preserves it. If that check fails, inspect the worktree
and save the work on a branch before attempting cleanup. See the
[branch-count experiment](../benchmarks/performance.md#long-lived-clones).

## Two previews and a migration

Suppose three agents have independent prepared Relay leases in the same
disposable clone. Run one foreground command per terminal:

```sh
./twiggle -C "$repo" run --live --services postgres "$api" -- .venv/bin/python dev.py api
./twiggle -C "$repo" run --live --services postgres,redis "$ui" -- .venv/bin/python dev.py preview
./twiggle -C "$repo" run --live --services postgres "$migration" -- .venv/bin/python dev.py migrate
```

The migration runs on a separate database and returns its permit when
finished. The preview can serve tickets without a worker. Its first handoff
starts one Celery worker in that worktree. Use `full` instead of `preview`
when worker readiness is part of the check. A fourth live task must wait
while all three commands are running.

For back-to-back batches, start `./twiggle -C "$repo" services hold` in a
coordinator terminal first. Press Enter when the batch is done. Check
`status --json` for remaining users. After an interrupted supervisor,
`services gc` can retire abandoned service data while preserving active
commands. A new launch starts with empty state even on the same lease.

To run the [isolation checks](../benchmarks/relay_checks.py) without manual
setup of three leases, use `python3 benchmarks/relay_checks.py --shared`
with [Relay's prerequisites](../examples/relay/README.md#run-locally).

## Review, documentation or a small fix

For read-only review, run `inspect` and read the requested revision. No
checkout or package installation is required. For a documentation edit,
acquire a source-only slot and use only the relevant checks:

```sh
./twiggle -C "$repo" acquire task/docs --base main --cold --owner editor:docs
```

Save the JSON `lease` privately. Do not mark a partial check as completed setup.
Return the clean checkout with `release` when the change is preserved.

## Verify a proposed diff without disturbing a task

Use a clean, managed npm task already prepared by `deps`. Save the Git diff
outside the worktree. Substitute that task's current handle and patch path.

```sh
./twiggle -C "$repo" run --patch "$HOME/candidate.diff" "$session" -- npm test
```

Twiggle applies the diff in a disposable clone, runs tests with private
dependencies and removes the temporary directory on normal exit. Use a
separate task for lockfile changes, symlinks or submodules.

## Projects with other package managers

Use the project's existing locked setup. For example, for a Python project
with a committed `uv.lock` and ignored `.venv/`:

```sh
./twiggle -C "$repo" run --prepare "$session" -- uv sync --frozen
./twiggle -C "$repo" run "$session" -- .venv/bin/python -m pytest tests/test_orders.py
```

Use actual project test paths. `--prepare` records the setup for reuse
in place, and Twiggle checks that its contents are unchanged before the next
task relies on it. It does not clone virtual environments or promise compatibility
after a toolchain change. Use the same pattern with project-approved pnpm,
Yarn or Poetry commands. Do not copy mutable dependencies between writers.

### Why did my chat get an empty directory?

Before reserving, run `twiggle preflight --needs python --explain` to
compare the available slots for a Python task. For the next independent
task, ask the agent to include `--explain` on its
single `work` call. If the task needs Python, request the recorded Python
key. Compare the old slot ID with `selection.candidates`. A reserved slot
stays exclusive. A changed tool context or directory invalidates its setup.
`action: reused` describes the directory, not the interpreter. Verify the
requested key with `check`; never take a second lease just to diagnose the
first. See [selection details](cli.md#why-this-workspace).

### Reuse a Python environment

For a successful `run --prepare-part python` in a root `.venv`, check
that `matching_components` includes `python`. The whole-project flag
`preparation_matches` can still be false. For a recognized nested root,
use the same scoped key (for example `python:services/api`) throughout.

Before reserving, compare `twiggle preflight --needs python --json` in
each chat. In [Python compatibility](cli.md#python-compatibility), a
`revalidated` result means only shell settings changed. For `review`,
check the named setting groups locally. Do not print their values. If
an old record lacks detail, try the original tool context first. A trusted
[adoption check](cli.md#adopt-an-older-python-record) in a reserved slot can
upgrade its evidence without reinstalling.
Never use a no-op to stamp an unverified installation.

1. Note the public slot ID, component key and exact passing test command.
   Keep the lease private. Run `release` **before** the next chat requests
   a workspace. A concurrent writer can receive a different, cold slot.
2. From the primary checkout, the next chat runs
   `work HOST task/verify-python --compact --needs python` with that key.
   Compare the slot ID and verify the component with `check LEASE`.
3. Verify the interpreter and packages in the reserved directory. Repeat
   the test using the same virtual environment, for example
   `run LEASE -- .venv/bin/python -m pytest tests/test_orders.py`. A passing
   test in the same slot without another setup demonstrates reuse.

Keep standard Git-ignored setuptools `*.egg-info/` metadata alongside
the environment. If release reports untracked changes or unfamiliar
metadata, keep the lease for review and preserve the files.

### Codex sees a match but Claude reports Python or pyenv changes

Run `twiggle align show` and `twiggle preflight --level test --needs python --explain`
in both chats before reserving. The setting categories alone cannot tell you
which variable changed. If the project needs a custom import path or pyenv
installation, keep it and use the project's matching launch context.

When the project explicitly supports running without either setting,
the operator can [approve both omissions](cli.md#python-alignment) once
while the pool is idle. Do that **before** preparing or verifying a legacy
environment. Recheck both chats using the exact component key. Run the
same service-free test through `twiggle run` on successive reservations.
The [signed-in comparison](../benchmarks/README.md#automatic-python-alignment)
shows the expected change from `review` to an `exact` handoff. An existing
modern record still has to match; never rewrite its evidence to force reuse.

### Reuse a Yarn install

For a Yarn project using the `node-modules` linker, keep the ignored
`node_modules/` directories and `.yarn/install-state.gz` together. If an
older CLI refused release for that file, retry `check` and `release` with
the same lease after upgrading. There is no need to rerun the install.

When the first writer recorded a complete setup with `run --prepare`,
reserve with `work HOST task/verify-yarn --compact` from the primary
checkout. Omit component hints so Twiggle ranks the whole-project setup.
Check the slot ID against the prior release, run `check LEASE`, and verify
the tool versions and installed dependencies before repeating the test.
A passing test in the same slot without another install demonstrates
reuse. The npm snapshot counters do not measure Yarn installs.

If Git reports the whole `.yarn/` directory as ignored, Twiggle cannot
verify which files it contains from that entry. Keep the lease for review.

### Release after a TypeScript check

Leave Git-ignored `tsconfig.tsbuildinfo` in place, including in nested
packages. If a previous CLI blocked release on this file, retry `check`
and `release` with the existing lease. The next writer should run the
relevant typecheck again. The build info lets TypeScript reuse prior work;
it does not certify the new branch.

## Lost chat receipt

If a tool filtered the response or a conversation lost context, ask the
**same chat**: “Run `twiggle current`, verify the branch and path, and
continue using that reservation.” The returned `lease` works with `check`,
`run` and `release`. The full token is not needed. If no matching receipt
is available, don't reserve another branch to get back to the old one.

If the original chat is no longer usable:

1. Preserve any edits and close the chat and other writers using the task.
2. In a separate terminal at the primary checkout, run `twiggle status`.
3. Run `twiggle recover` for one reservation, or `twiggle recover task/example`
   to select the exact branch when there are several.
4. Check the directory, branch and owner. Type the displayed owner to
   confirm the task is closed, or press Enter to cancel.
5. Verify `twiggle status` shows the clean workspace as `available`.

Recovery never discards edits, stops a process or attaches a new writer. It
also frees a workspace whose `work` or `release` was
[interrupted](cli.md#interrupted-commands). If a check fails, review
the original reservation. `gc` is for idle slots; it cannot release one.
For a task created with `start`, use the [launcher guide](agent-launchers.md#recovery-and-troubleshooting).

## Interrupted work or a reused path

Run `check` before editing. If a lease is still valid, follow the [host
state guide](agent-launchers.md#3-pause-or-resume). If the token has expired and the
work was committed to `task/one`, start a new branch from it:

```sh
./twiggle -C "$repo" acquire task/continued --base task/one --owner editor:continued
```

Never switch, reset or clean the old path. It may now be assigned to a
different writer. If the previous work was not committed, preserve the
checkout and investigate before attempting any repair.

## Reclaim idle space

```sh
./twiggle -C "$repo" gc
./twiggle -C "$repo" gc --apply
```

Read `retire_reason` before applying the policy. `skipped` can indicate a
running process, changed dependencies, hidden files, unpushed work in a
submodule, missing `lsof` or a change in demand. An ignored `.env` deserves inspection, not deletion.
Review the [retention rules](architecture.md#retention-and-recovery) and
[full command reference](cli.md) before selecting an individual slot.
