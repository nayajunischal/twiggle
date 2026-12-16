
# Twiggle

<img src="skills/twiggle/assets/twiggle.svg" alt="Twiggle squirrel with a terminal and branching twig" width="120" height="90" align="right">


Twiggle gives each coding agent a **private Git worktree and branch** while
you keep your own checkout. When a task finishes, its branch stays in Git.
The next task can reuse the clean directory and compatible dependencies.

The portable skill and local CLI work with Claude Code, Codex CLI, Codex App
and OpenCode. One clone supports up to eight managed worktrees and three
live commands.

[Use your usual chat](#use-your-usual-chat) · [Try it offline](#try-it-offline)
· [Terminal controls](docs/cli.md#interactive-terminal) · [Performance](#performance-at-a-glance)
· [What's next](#whats-next)

## Use your usual chat

Open Claude Code, Codex CLI, Codex App or OpenCode as usual. Ask **“Fix
the checkout validation bug and add a regression test.”** In an enabled
clone the agent can call Twiggle itself, edit a private branch, and run the
test in that worktree. Keep talking in the same conversation.

From a stable checkout of Twiggle, with Git 2.35+ and Python 3.9+ on macOS or Linux:

```sh
# Once per machine. Skip the symlink if twiggle is already on PATH.
mkdir -p "$HOME/.local/bin"
ln -s "$PWD/skills/twiggle/scripts/twiggle.py" "$HOME/.local/bin/twiggle"
./twiggle setup

# Once per project, in a clone you choose:
./twiggle -C /path/to/project enable
```

`setup` links the skill and adds a conditional rule to your personal agent
instructions. `enable` writes only local Git config. Open a fresh chat and
approve the requested Git and worktree access. Ask for the branch, path
and test result. Uncommitted edits stay there for follow-ups. Questions
need no checkout; a dedicated host worktree stays with its host.

**Lost the reservation message?** Keep talking in the same chat. The
skill uses `twiggle current` to find that conversation's workspace when
the client supplies a session ID. If the chat is gone, close its writers
and run `twiggle recover` in a separate terminal from the primary checkout.
Verify the branch, directory and owner before confirming. [Recovery guide](docs/use-cases.md#lost-chat-receipt)

[Tested with ordinary prompts](benchmarks/README.md#ordinary-chat-validation):
Claude Code (interactive), Codex CLI and OpenCode each fixed and tested a
typo outside the primary checkout. Codex App shares the Codex setup; its
desktop flow still needs a manual check. [Host permissions and undo](docs/agent-launchers.md#use-an-existing-chat)
· [Optional explicit launcher](#launch-an-agent-and-resume-its-conversation)

**Before a costly preview**, try `twiggle preflight --level full`
in the project. It estimates workspace reuse, lists missing setup and
checks resource pressure without reserving a slot or starting services.
[How to read the report](docs/cli.md#environment-preflight) ·
[Choose a smaller check](docs/cli.md#resource-levels)

If your app expects names such as `DATABASE_URL` or `APP_PORT`, an
[application routing profile](docs/cli.md#application-routing) maps them
to disposable values and checks the app's effective settings before launch.

For Python reuse across chats, run `twiggle preflight --needs python --explain`.
It shows which slot has matching Python evidence, which needs a recheck and
why each alternative ranked lower. A project setup record alone doesn't verify Python.
If the project can run without inherited `PYTHONPATH` or `PYENV_ROOT`,
[approve the omissions once per clone](docs/cli.md#python-alignment).
Twiggle then uses the same settings for matching and running checks across chats.

[Python compatibility](docs/cli.md#python-compatibility) ·
[Verify a legacy record without reinstalling](docs/cli.md#adopt-an-older-python-record)

## Try it offline

Run `twiggle` to choose a command right in your shell. Use **↑ / ↓** to
move, **Enter** to run the selected command or **Esc** to cancel. For a
quick summary without a prompt, run `twiggle --brief`.

```sh
./twiggle
./twiggle --brief
./twiggle demo
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/welcome-dark.png">
  <img src="docs/welcome.png" width="660" alt="Twiggle in the shell with Finch's branch, worktree counts and a keyboard picker showing the command for each action">
</picture>

For the interactive dashboard, run `twiggle ui`. Select a worktree with
**↑ / ↓**, press **Enter** for details or **w** to watch. Press **4** to
check your agent setup, **?** for commands or **q** to quit.

The demo makes a temporary Git repo, leaves a developer's notes in the main
checkout, prepares a Python virtual environment, commits a change on one task
branch, and verifies the original code on a second branch using the same environment.
It deletes its temporary repo when done. No package downloads or services required.

## Performance at a glance

**Reuse paid off most when setup was expensive.** Five parallel writers
finished 15 tasks on a 417-package npm project in **10.93 s with Twiggle
vs. 29.79 s with fresh Git worktrees**. They needed one npm install instead
of 12. With 67 packages, the same tasks saved just 0.46 s.

![Median time with fresh Git worktrees versus Twiggle: 417 packages, 29.79 to 10.93 seconds (63% less); 67 packages, 10.54 to 10.08 seconds (4% less); full stack, 22.12 to 16.05 seconds (27% less).](docs/performance-workloads.svg)

These are medians of three scripted trials on one Apple Silicon Mac with
warm package caches. Times include setup, edits, tests and teardown, and
exclude model inference. In the [full-stack comparison](benchmarks/performance.md#relay-five-writers-two-waves-three-live-commands),
Twiggle kept PostgreSQL and Redis running between batches. A manually
managed pool took 17.75 s and used less host CPU and memory than Twiggle.

<details>
<summary><strong>417 packages:</strong> 71% less child CPU time and 75% less dependency disk space</summary>

![417-package workload: child CPU fell from 87.25 to 25.37 seconds, peak child RSS from 1,204 to 450 MiB, dependency disk from 466 to 116 MiB, npm installs from 12 to 1 and worktrees created from 15 to 5.](docs/performance-resources.svg)

Both approaches needed five simultaneous worktrees. Twiggle reused those
five across all three batches. The [separate resource run](benchmarks/README.md#resource-pass)
sampled peak child memory and counted shared APFS dependency files once.

</details>

<details>
<summary><strong>Coordination:</strong> six warm worktrees acquired in 431 ms and released in 331 ms</summary>

![Phase 8.5 to 8.6 median latency: acquire six, 559 to 431 ms; release six, 376 to 331 ms; inspect a monorepo, 211 to 183 ms. Targets are under 300, 250 and 100 ms respectively.](docs/performance-latency.svg)

We [compared Phase 8.6 with 8.5](benchmarks/performance.md#final-comparison)
across 24 pairs of six-writer batches and 31 pairs of monorepo inspections.
All three medians improved and all three are still above target. The
slowest releases varied across runs.

</details>

<details>
<summary><strong>Two-hour run:</strong> 726 of 726 task commits preserved, all eight slots returned</summary>

![Acquisition and release times for 121 six-writer batches over two hours. The largest spikes were early, during CPU pressure: 3.10 seconds to acquire and 2.04 seconds to release.](docs/performance-endurance.svg)

The [endurance test](benchmarks/performance.md#two-hours-of-paced-activity)
used an earlier Phase 8.6 build. Six writers started a batch every minute.
Two managed previews and an independent server responded after every batch.
The independent server also stayed online through both managed shutdowns.

</details>

[Full report and raw data](benchmarks/performance.md) · [Reproduce the measurements](benchmarks/performance.md#reproduce)

In the latest pilot, [five blocked clients](benchmarks/README.md#five-blocked-commands)
used 26% less child CPU with unchanged peak RSS. Two [guarded HTTP previews](benchmarks/README.md#routed-preview-validation)
kept their data separate. A [native PostgreSQL and Redis test](benchmarks/README.md#native-service-isolation)
verified independent job processing, access denials and cleanup.

With [five writers and two previews](docs/pilot.md#guarded-comparison-and-source-only-control),
15 tasks took **12.15 s of active time with Twiggle vs. 23.62 s with fresh
Git**. Only Git encountered resource waits, so these medians exclude explicit
pauses. Twiggle used 71% less child CPU and 28% less peak sampled memory.
For edits with no installs or previews, fresh Git was faster (0.94 vs. 3.22 s).

In a separate [eight-hour run](docs/pilot.md#eight-hour-result), six writers
preserved **294 of 294 commits**. Three servers responded after every wave,
and all eight workspaces returned to the pool.

## What's next

**Phase 9: does reuse beat the team's existing workflow?** First, verify
the folder and conversation in Codex App and confirm release stays blocked
until the user closes the workspace and runs `pause HANDLE --closed`.
Review and exercise the Codex CLI hooks in a signed-in session.

Follow the [private pilot guide](docs/pilot.md) to compare the team's usual
workflow with Twiggle in an isolated clone. Scale from two tasks to
[two live previews](docs/pilot.md#96--two-isolated-live-previews), then
[five writers](docs/pilot.md#97--five-writers-and-two-previews) and
[a development day](docs/pilot.md#98--a-development-day). Compare time to
the first passing check, CPU, memory and disk. Require separate task data,
every commit preserved, an untouched developer checkout and clean shutdown.

[Phase 10](docs/README.md#roadmap) covers packaging and distribution. The
[source install and upgrade rehearsal](benchmarks/README.md#portable-install-and-upgrade)
runs offline with a temporary home.

## Documentation

[Product and roadmap](docs/README.md) · [Architecture and system diagrams](docs/architecture.md)
· [Agent integrations](docs/agent-launchers.md) · [Use cases and tutorial](docs/use-cases.md)
· [CLI reference](docs/cli.md) · [Benchmarks](benchmarks/README.md)

<details>
<summary>Run the example projects, schedule parallel tasks and diagnose slow commands</summary>

### Benchmark five writers

For a real browser, API and SQLite workload, try [Finch Coffee](examples/finch/)
or [benchmark five parallel tasks](benchmarks/README.md) in disposable repositories.

```sh
python3 benchmarks/fullstack.py
```

### Test a multi-service stack

[Relay](examples/relay/) is a disposable React and FastAPI support desk.
Its handoffs go through a Celery worker, Redis and PostgreSQL. The
[Phase 5 benchmark](benchmarks/relay.md) runs five concurrent tasks against
fresh Git worktrees, a manually reused pool and Twiggle. It starts two
previews and one isolated migration, then checks that all three projects
shut down and every saved branch survives.

With a local Docker engine, Compose, Python 3.13, uv, Node 22.12+ and npm:

```sh
docker pull postgres:17-bookworm
docker pull redis:7-alpine
python3 benchmarks/relay.py --waves 2
python3 benchmarks/relay_checks.py
```

The drivers use temporary repositories and synthetic data. The second
command also tests two independent Redis queues, a conflicting migration,
an interrupted writer and lockfile changes. Both use scripted tasks by default.

See [timings, disk and memory](benchmarks/relay.md#dependency-matching-results).

### Share local PostgreSQL and Redis

Two previews and a migration can use one PostgreSQL container while each
launch owns its own database and login. Only tasks requesting Redis get
an ACL user for their own keys and channels. Relay can defer starting its
worker until the first handoff. Run the comparison with the prerequisites
above:

```sh
python3 benchmarks/relay_checks.py --shared
python3 benchmarks/relay.py --compare-services --trials 3 --waves 2 --resources
```

See the [service benchmark](benchmarks/services.md) and
[three simultaneous commands](docs/use-cases.md#two-previews-and-a-migration).

### Schedule a burst of tasks

```sh
repo=/absolute/path/to/project
./twiggle -C "$repo" plan "Test the FastAPI endpoint"
./twiggle -C "$repo" start codex task/orders --reserve-only --task "Test the FastAPI endpoint"
./twiggle -C "$repo" status
```

For an already prepared task, use `run --live --wait 90 --priority interactive`
before the handle and command to queue a preview. Scheduled launches adapt
to memory, CPU and disk pressure. A foreground `services hold --idle-seconds 60`
lets empty engines expire between bursts. A coordinator can opt into
`--release-on-success` for a final check or one-shot terminal turn.
See [queue and cleanup examples](docs/use-cases.md#queue-a-fourth-live-check)
and the [six-writer stress test](benchmarks/day.md).

### Target one part of a monorepo

Use `inspect` to find locked install roots. In a repo with a separate
frontend and API, a task can request just the frontend:

```sh
./twiggle -C "$repo" plan "Typecheck apps/desk/src/main.tsx"
task=$(./twiggle -C "$repo" acquire task/desk --owner codex:desk --needs node:apps/desk)
lease=$(echo "$task" | python3 -c 'import json,sys; print(json.load(sys.stdin)["lease"])')
./twiggle -C "$repo" run --prepare-part node:apps/desk "$lease" -- npm ci --prefix apps/desk
```

For uv use `python:services/api` with `uv sync --project services/api --locked`.
An npm workspace uses the root owning its lockfile. See the
[mixed monorepo benchmark](benchmarks/monorepo.md).

### Find a server and stop your preview

```sh
./twiggle -C "$repo" status --port 4310
./twiggle -C "$repo" status --disk --json
```

The dashboard shows listening ports, programs, uptime, CPU, resident
memory and checkout paths. A supervised preview also shows its lease
owner. A direct launch such as `node server.js` appears as **unmanaged**.
Twiggle can flag it and block a branch switch without stopping it.
Listener checks use `lsof`, process samples use `ps`, and `--disk` adds
per-checkout `du` measurements. `doctor` reports missing coverage.

For your own managed preview, use the original private handle from another
terminal:

```sh
./twiggle -C "$repo" check "$session"
./twiggle -C "$repo" stop "$session"
./twiggle -C "$repo" check "$session"
```

Wait for `running: false` before release. A per-launch guardian requests
shutdown of its own process group if the `run --live` CLI disappears.
The default grace is 30 seconds, configurable with `--orphan-grace`.
See [process recovery](docs/use-cases.md#who-is-listening-on-port-4310)
and the [three-server benchmark](benchmarks/lifecycle.md).

### Measure coordination time

```sh
./twiggle -C "$repo" --timings inspect
./twiggle -C "$repo" --timings status --json
```

`--timings` writes a separate [timing record](docs/cli.md#command-timings)
to stderr. It shows how long Git, listener probes and file locks took.
The CLI reuses committed setup metadata by commit ID, checks independent
slots in parallel and lets simultaneous writers share a fresh listener scan.

</details>

## Launch an agent and resume its conversation

From Twiggle's root, point `-C` at a trusted local project. For example:

```sh
repo=/absolute/path/to/project
./twiggle -C "$repo" doctor
./twiggle -C "$repo" start claude task/signup --base main --hooks
./twiggle -C "$repo" status
```

`doctor` summarizes the local setup and any issues. Use `doctor --json`
for scripts that need executable paths or setup fingerprints.

Keep the private `@` handle printed on stderr. Normal terminal exit pauses
the task. After `check` shows `paused` and `agent.conversation_verified: true`,
reopen that exact conversation in its original workspace:

```sh
session='@replace-with-your-handle'
./twiggle -C "$repo" check "$session"
./twiggle -C "$repo" resume "$session" --conversation
# After exiting the host and preserving the work on its branch:
./twiggle -C "$repo" release "$session"
```

Plain `resume` reopens the workspace without selecting a conversation.
`--hooks` requests native callbacks for this launch only. Twiggle validates
the reservation and Git checkout on each callback. No hook releases a lease.
`--once --prompt '…'` runs one terminal turn and forwards the host's JSON.

| Host | Launch option | What was verified locally |
| --- | --- | --- |
| Claude Code | `start claude BRANCH --hooks` | Startup, prompt, tool, stop and session-end events; exact chat resume. |
| Codex CLI | `start codex BRANCH --hooks` | Review definitions in `/hooks`. With `--once`, Codex's `thread.started` record also identifies the thread if hooks are pending review. |
| OpenCode V2 | `start opencode BRANCH --hooks` | A private server loads the prompt and tool checks. Resume selects the captured session ID. |
| Codex App | `start codex-app BRANCH` | The desktop launcher accepted the leased path. Close that workspace and run `pause HANDLE --closed` before release. |

**Signed-in validation:** five parallel terminal sessions completed two
turns each in disposable Finch worktrees. Every session recalled its own
first marker and read a replacement from the same directory. All five
slots returned to the pool. The desktop check covered the launcher and
release guard; the window contents still need manual verification.

See the [host guide](docs/agent-launchers.md) for trust and recovery, and
the [validation procedure](benchmarks/README.md#signed-in-client-validation) for details.

## Use it in a project

Point `-C` at a **local Git checkout with at least one commit**. Start with a
scratch project. `inspect` reads the current checkout and Git's worktree inventory
without creating a pool, fetching, installing dependencies or running project scripts.

```sh
repo=/absolute/path/to/project
./twiggle -C "$repo" inspect
./twiggle -C "$repo" acquire task/signup --owner codex:session-42
```

`acquire` returns JSON. Use `path` for edits. Keep the returned `lease` with the
session; it authorizes a specific reservation. The stable `id` identifies a slot
across many reservations. A resumed session must check its lease **before writing**.

```sh
lease=the_returned_lease
./twiggle -C "$repo" check "$lease"
./twiggle -C "$repo" run "$lease" -- git status --short
```

For example, in a project that uses npm, choose only the steps needed:

```sh
./twiggle -C "$repo" run --prepare "$lease" -- npm ci
./twiggle -C "$repo" run "$lease" -- npm test -- signup
./twiggle -C "$repo" run --live "$lease" -- npm run dev
```

Run commands in the foreground. Stop the dev server when finished, preserve your
work on the task branch, then release from a stable checkout:

```sh
./twiggle -C "$repo" release "$lease"
./twiggle -C "$repo" gc
```

`release` refuses dirty work, a running managed command or a detected TCP
listener rooted in the checkout. It detaches a pool
checkout at the task commit, keeping the branch. It also checks whether an
older idle workspace can be retired. `gc` previews the [retention policy](#idle-cleanup).

### Share an npm install across active tasks

For a compatible npm project, each task can run this **instead of**
`run --prepare ... npm ci` in its own managed slot:

```sh
./twiggle -C "$repo" deps "$lease"
```

Use this for a single root package with a committed `package.json`, npm v2/v3
`package-lock.json` and Git-ignored `node_modules/`. It requires Node and npm.
Use the project's normal `run --prepare` for workspaces, local dependencies,
install hooks, native builds or custom setup. `deps` refuses borrowed checkouts
and won't replace an existing unrecognized dependency directory.

The JSON response reports one of three actions and counts of regular files
`cloned` and `copied`:

- `installed`: ran `npm ci --ignore-scripts --no-audit --no-fund`. `published`
  and `reason` explain whether Twiggle also saved a private snapshot. npm's
  output goes to stderr.
- `restored`: created a separate `node_modules` tree from the snapshot. Files
  use copy-on-write on APFS or Linux filesystems supporting reflinks, with a
  full-copy fallback. Relative links such as `.bin` must stay inside the tree.
- `reused`: the slot still has its own matching directory. This checks directory
  identity and setup compatibility, not the contents of each installed file.

The key includes committed setup inputs, Node runtime and platform, npm version
and settings, and `NODE_ENV`. Only the most recent snapshot is kept under
`<git-common-dir>/twiggle/npm-snapshot/`. A matching snapshot is always usable.
On a miss, a solo task installs directly. Multiple matching reservations or
recent overlapping usage trigger a shared install. To seed a snapshot on a
miss even for a solo task, use `deps LEASE --strategy snapshot`. A direct
install already in progress can't serve a later arrival. Warm restores can
run in parallel. On APFS, Twiggle tries a whole-directory clone and validates
its contents before publishing. Ordinary `acquire` and `inspect` don't run npm.

### Prepare workspaces ahead of a batch

```sh
# Before dispatch, while the agents are still planning:
./twiggle -C "$repo" prewarm --base main --count 4
# For later batches, let Twiggle estimate the target:
./twiggle -C "$repo" prewarm --base main
```

`prewarm` is a one-shot command for the same portable npm projects as `deps`.
It prepares **idle**, detached managed worktrees without creating task
branches or granting leases. Matching workspaces count toward the target.
It skips leased, blocked and incompatible checkouts. Run it once per
coordinated batch, then have each agent use `acquire` and `deps` as usual.
Preparation moves work ahead of dispatch; it still costs CPU and elapsed time.
If the agents are ready to start now, they can just call `deps` concurrently.

By default the target is the peak number of simultaneous leases that used
`deps` for the requested setup fingerprint in the last 24 hours, considering
the last 64 successful calls. It starts at one and caps predictions at four
to leave room for other work. `--count 1..8` overrides it. A prewarm never
increases its own forecast. `inspect` reports `predicted_npm_slots` for the
current commit, cumulative `deps_totals` for actual task requests, and `low_disk`.
Prewarming stops under disk pressure. The pool is local; no daemon is required.

For repeated tasks, return clean worktrees with `release`. Reusing an existing
directory is faster than restoring thousands of files. Use `--cold` for
source-only work. Ordinary acquisition prefers matching npm slots, then
matching general setups, then unprepared slots. It skips known incompatible
npm directories using the setup fingerprint and a hash of runtime settings.
`deps` checks the effective configuration before actual use.

When a coordinator already has the desired commit, pass its SHA via `--base`
to all participating agents. This avoids redundant network fetches and pins
the same starting revision for the entire group.

### Idle cleanup

```sh
./twiggle -C "$repo" gc                     # preview; see retire_reason
./twiggle -C "$repo" gc --apply             # apply the current policy
./twiggle -C "$repo" gc --remove SLOT_ID    # select one idle slot regardless of age
```

On pool release Twiggle attempts at most one retirement, preferring unprepared
slots, then the least recently returned. `gc --apply` checks every candidate
and re-evaluates pressure and ownership before each removal.

| Condition | Minimum idle time |
| --- | ---: |
| Normal operation | 7 days |
| All eight pool slots allocated | 1 hour |
| Free space below the smaller of 5 GiB and 5% of the volume | 15 minutes |

Only a registered, clean, detached, unused pool checkout with its commit
preserved may be removed. Twiggle checks open files with `lsof` and rechecks
Git and dependency state after the scan. A managed `node_modules` is eligible
only if its directory identity and recorded tree metadata still match the
original install or restore. Unknown ignored files, changed caches, custom
setups with ignored files, missing `lsof`, or uncertain ownership block
removal. Leases never expire automatically. Worktree `gc` never forces removal,
deletes branches or stops processes. Run it from outside the selected checkout.

### Check a patch without changing the leased files

For a **clean** managed npm checkout already prepared by `deps`, run a command
against a candidate Git diff stored outside the checkout:

```sh
./twiggle -C "$repo" run --patch "$HOME/candidate.diff" "$lease" -- npm test
```

Twiggle checks out the task commit in a temporary directory with independent Git
refs and index, applies the diff there, and clones the warm dependency directory.
The command's output and exit code pass through. The temporary directory is
removed on normal exit, including a failed test. Changes to setup inputs,
symlinks and submodules require a separate lease. This isolates files, not
arbitrary code or access to external services.

### Run and find a live preview

```sh
./twiggle -C "$repo" run --live "$lease" -- npm start
# From another terminal, check one lease or inspect the entire pool:
./twiggle -C "$repo" check "$lease"
./twiggle -C "$repo" inspect
```

`run --live` supplies a private state directory per foreground launch. Applications
opt in by reading these environment variables:

| Variable | How to use it |
| --- | --- |
| `PORT` | Unless explicitly set, `0` tells a supporting server to bind an available port. |
| `TWIGGLE_PORT_FILE` | Write the numeric port here after binding to loopback. `inspect` then reports `live.url`. |
| `TWIGGLE_DB_PATH` | File path for this run's disposable SQLite database. |
| `TWIGGLE_CACHE_DIR` | Empty directory for this run's local cache. |
| `TWIGGLE_NAMESPACE` | Unique prefix for cooperative cache keys or queue names. |
| `TWIGGLE_POSTGRES_URL` | Only with `--services postgres`: connection URL for an empty, disposable database. |
| `TWIGGLE_REDIS_URL` | Only with `--services redis`: authenticated base URL. Prefix keys and channels with `TWIGGLE_NAMESPACE` followed by `:`. |

[Finch](examples/finch/server.js) demonstrates the port and database integration.
`live.revision_matches` means the checkout was clean at startup and is clean
at the same commit now. Verify what the app actually serves before relying on
it. `inspect` advertises cooperating foreground launches in this clone;
`status` can also identify independent listeners. Temporary state is removed
when the supervised foreground command finishes.

For apps configured to use these URLs, add `--services postgres`,
`--services redis` or `--services postgres,redis` before the lease. This
requires local Docker images and a managed workspace. Keep credentials
private. The app runs migrations and owns its workers. The final user
normally removes each engine. For consecutive batches, keep a separate
`./twiggle -C "$repo" services hold` terminal open until Enter or EOF.
Only the engines survive between runs. After interruption, see
[`services gc`](docs/cli.md#shared-services).

To resume a preview, use `run --reuse-live LEASE -- npm start`. With a free
lease it starts a normal foreground preview. With a running preview it returns
the existing URL as JSON only for the same lease, command, environment and
clean commit, after checking that the loopback port accepts connections.
The original process still owns its lifetime and temporary state. A different
writer needs its own preview. The port check cannot verify application data.

### Choosing a base and checkout

- For a mixed repo, pass `--needs node`, `--needs python` or `--needs node,python`
  to `acquire` or `start`. A Python task prefers a Python-only environment over
  a combined one. Twiggle can still return a cold slot if nothing matches.
- Add `--cold` for syntax-only or documentation tasks. It uses an unprepared
  slot or creates one when possible so another task can reuse the warm one.
- Use `--fresh` to request a new managed checkout when an existing setup is
  unsuitable. The eight-slot limit still applies.
- By default `acquire` fetches the **default branch of origin** into a private ref.
  Without origin it uses local `main` or `master`. A failed fetch stops allocation.
- `--base REF` uses a local revision without fetching. To continue a saved branch
  after release, acquire a fresh branch with `--base task/signup`.
- `--handoff` explicitly lends the clean checkout selected by `-C` **instead of**
  a pool slot. It switches to a fresh branch and restores the original branch or
  detached commit on release. Only use this when the developer has handed it over.
  Branch switches can trigger Git hooks and file watchers.
- Existing developer or host-managed checkouts are protected from automatic reuse.
  If a host already allocated a dedicated worktree, the skill can direct the agent
  to use that checkout under the host's lifecycle instead of allocating another.

### Record just the dependencies a task needs

For a Python task in a mixed repository that uses uv and a root `.venv/`:

```sh
task=$(./twiggle -C "$repo" acquire task/api --owner codex:api --needs python)
lease=$(echo "$task" | python3 -c 'import json,sys; print(json.load(sys.stdin)["lease"])')
./twiggle -C "$repo" run --prepare-part python "$lease" -- uv sync --locked
./twiggle -C "$repo" check "$lease"
```

`matching_components` should include `python`. A project-specific frontend
install can use `run --prepare-part node` for root `node_modules/`. Eligible
`deps` installs record Node automatically. Use `run --prepare` only for a
complete setup. A partial setup leaves `preparation_matches` false even if
the requested component matches. Verify the actual dependencies before use.

## Give the skill to an agent

For ordinary prompts use [the one-time setup](#use-your-usual-chat).
Run `twiggle setup --check` to verify the links and rules. `twiggle disable`
turns off routing for the current clone. `twiggle setup --remove` removes
the personal setup. Existing reservations still need their normal release.

For upgrades, keep the source at the same physical path. Changing just the
CLI symlink can leave agents using the old skill. See [updating a linked
installation](docs/agent-launchers.md#updating-a-linked-installation).

For manual discovery only, the self-contained folder is [skills/twiggle](skills/twiggle/SKILL.md). Copy
or link the **whole folder**, including `scripts/`, to a skill search path. For
example, run these from the project root, choosing the relevant destinations:

```sh
# Codex and OpenCode
mkdir -p "$HOME/.agents/skills"
ln -s "$PWD/skills/twiggle" "$HOME/.agents/skills/twiggle"

# Claude Code (also discovered by OpenCode)
mkdir -p "$HOME/.claude/skills"
ln -s "$PWD/skills/twiggle" "$HOME/.claude/skills/twiggle"
```

The agent can invoke the bundled Python CLI directly. Example prompt:

> Use Twiggle to investigate the signup bug. Keep my checkout private. Only
> reserve a workspace if edits are needed and run the smallest relevant test.

The skill runs when invoked by the agent. A host that creates worktrees or starts
setup scripts **before** skill loading still controls those steps. Use the
explicit `start` launcher when Twiggle should select the directory first.

## How reuse works

| Resource | Policy |
| --- | --- |
| Source | Up to eight managed slots per clone, created on demand beside the main checkout in `.twiggle-<hash>/`. One active reservation per slot. |
| Dependencies | Match requested components to recorded setup, committed inputs, local tool context and directory identity. Retain recognized caches, including [Python package metadata](docs/use-cases.md#reuse-a-python-environment) and [Yarn install state](docs/use-cases.md#reuse-a-yarn-install), in place. |
| Environment profile | Discover Node, Python, Go, Rust, Ruby, Java, PHP, Compose and Docker files. Cache one commit's setup inputs and matching script names. Check working edits separately. |
| Runtime | Up to three concurrent `run --live` commands per clone. Each gets a `TWIGGLE_SLOT` number (1–3). A guardian supervises each pool launch. |
| Listeners | Report current-user TCP listeners by checkout. Stop only the private process group of a supervised launch; never claim an independently started server. |
| State | Cooperating apps get per-run local database and cache paths, a namespace, and OS port allocation. |
| Shared engines | Explicit `--services` requests use verified local containers with separate logins per launch. |

`preparation_matches` is a hint, not proof that installed files, local tool versions
or database state are compatible. Verify them before use. Only mark a successful
complete setup with `--prepare`. Discovery never runs project scripts,
copies `.env` files, starts Docker, or applies migrations.

### Coordination and recovery

All linked worktrees in the same clone share `<git-common-dir>/twiggle/`. Each
acquire or release records an exclusive pending entry, performs branch switches
outside the registry lock, then reopens the registry and replaces only that
entry after comparing its identity. Independent hooks and branch switches can
run concurrently. New worktrees serialize only Git registration before
checkout. Overlapping default-base requests share a successful fetch.
Long commands hold separate locks.
This is cooperative coordination on one machine. A separate clone, an editor or a
process that ignores the protocol can still write files.

When upgrading from Patch Env, replace the old skill link and use `twiggle` in
all sessions. Existing clones keep their original `patch-env/` registry, so
reservations, ownership markers and locks remain valid.

Run `inspect` to see owners, paths and blocked transitions. A reservation older
than 24 hours is flagged for review, never reclaimed on age alone. For a lost
token, the local owner can consult the private `registry.json` after confirming
the previous session has stopped. Do not share the registry. If a transition
was interrupted, preserve the checkout and investigate its branch, files and
Git registration before any manual repair. Unknown state is excluded from reuse.

## Checks

```sh
python3 -m unittest discover -s tests -v
```

The integration suite uses temporary Git repos, local remotes and real processes.
With Node and npm installed, the snapshot tests serve a generated package on
loopback, without accessing a public registry. Agent evaluation prompts live in
`skills/twiggle/evals/`.

To repeat the signed-in test, use installed clients with active logins.
This separate command sends real model requests and uses account quota:

```sh
python3 benchmarks/agent_sessions.py claude codex opencode claude opencode
```
