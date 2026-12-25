# Phase 5: multi-service validation

The [Relay support desk](../examples/relay/) exercises real TypeScript,
FastAPI, PostgreSQL, Redis and Celery processes. This benchmark asks what
worktree reuse saves **when the services themselves are disposable**.

## Dependency matching results

The [updated run](relay-components-macos.json) repeated the same three
trials, two waves and separate resource pass with the same tool versions
and Docker image IDs as the [original run](relay-phase5-macos.json).
Twiggle now requests the dependencies each role needs and records partial
setup. No paths are assigned by role in the Twiggle pool.

| Strategy | First wave | Second wave | Ten tasks | Child CPU | Paths | npm installs | New venvs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Fresh Git | 11.44 s | 10.69 s | 22.59 s | 33.43 s | 10 | 4 | 6 |
| Manual pool | 9.53 s | 5.61 s | 15.45 s | 21.56 s | 5 | 2 | 3 |
| Twiggle | 11.34 s | 7.08 s | 18.46 s | 29.21 s | 5 | 2 | 3 |

**All three Twiggle second waves needed zero npm installs and zero new
virtual environments.** The five independent paths were reused in every
trial. Median ten-task elapsed time was 18% lower than fresh Git in this
run. The manual pool still finished about three seconds sooner. Each
column is an independent median. The first-wave times varied between runs,
so compare each strategy with the others measured alongside it.

| Second-wave resource sample | Peak host child RSS | Container memory at check | Container CPU to check | Dependency allocation (APFS) |
| --- | ---: | ---: | ---: | ---: |
| Fresh Git | 594 MiB | 203 MiB | 1.93 s | 285 MiB |
| Manual pool | 514 MiB | 239 MiB | 2.03 s | 285 MiB |
| Twiggle | 631 MiB | 204 MiB | 1.87 s | 290 MiB |

Compared with the original Twiggle sample, second-wave dependency allocation
fell from 440 to 290 MiB. Peak host RSS remained above both baselines. Each
strategy still ran four containers per wave. In the warm Twiggle wave,
startup and teardown took median times of 3.36 s and 1.79 s. The
[Phase 6 experiment](services.md) measures service reuse with private data.

## First results on Apple Silicon

**Reusing directories alone did not produce a clear speedup.** The
[raw run](relay-phase5-macos.json) covers three trials of two five-task
waves per strategy. These are medians on one Mac with a local Docker engine
and populated package caches. Each column is calculated independently.

| Strategy | First wave | Second wave | Ten tasks | Child CPU | Paths | npm installs | New venvs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Fresh Git | 10.21 s | 10.07 s | 20.48 s | 31.86 s | 10 | 4 | 6 |
| Manual pool | 9.93 s | 5.60 s | 15.42 s | 20.22 s | 5 | 2 | 3 |
| Twiggle | 10.51 s | 9.74 s | 20.25 s | 32.57 s | 5 | 4 | 4 |

The 0.23 s difference between Twiggle and fresh Git is small relative to
trial variation. Twiggle ranged from 20.09 to 23.78 s. The manual pool
finished in 15.30 to 15.86 s. Every strategy used four containers per wave.
For Twiggle, median service startup and teardown across both waves consumed
10.23 s and 3.67 s respectively. Startup overlaps the frontend build.

In the separate **second-wave resource sample**:

| Strategy | Peak host child RSS | Container memory at check | Container CPU to check | Dependency allocation (APFS) |
| --- | ---: | ---: | ---: | ---: |
| Fresh Git | 551 MiB | 203 MiB | 2.17 s | 285 MiB |
| Manual pool | 524 MiB | 204 MiB | 2.09 s | 285 MiB |
| Twiggle | 655 MiB | 203 MiB | 2.25 s | 440 MiB |

Twiggle reused all five directories, but a matching **repository** fingerprint
does not say whether the next writer needs npm, Python or both. The second
waves still needed one or two npm installs and one or two new Python
environments. The manual pool needed none. Retained dependencies also raised
disk usage when a directory switched roles. These measurements do not
support a RAM or disk savings claim for Relay.

This is the historical baseline before [dependency matching](#dependency-matching-results).

## Reproduce

Use Git 2.36+, Python 3.13, uv, Node 22.12+, npm and a local Docker engine
with Compose. `--resources` also requires Linux cgroup v2 inside Docker.
From the Twiggle root:

```sh
docker pull postgres:17-bookworm
docker pull redis:7-alpine
python3 benchmarks/relay.py --trials 3 --waves 2 --resources --json relay-local.json
python3 benchmarks/relay_checks.py
```

The timed driver primes the npm and uv caches once in a throwaway checkout
and requires offline package installs during measurement. Add `--offline`
to require populated caches from the outset. It requires the two local
images, records their IDs and disables uv's automatic Python downloads.
`--waves 1` is a cold-only smoke test. Use at least two waves for reuse.
Use `--compare-all` to run all five strategies, including the two
[shared engine lifetimes](services.md), in one rotation. The [Phase 8.6
comparison](performance.md) uses this mode.

The drivers copy an allowlist of Relay source files into temporary Git
repositories. They create no worktrees in the Twiggle clone. Each trial
starts with a fresh repository per strategy. Trial order rotates to balance
the first-run cost. Every writer starts from the same local `main` revision
in its repository and commits a distinct change.

## Five simultaneous assignments

| Role | Session | Change and check | Runtime |
| --- | --- | --- | --- |
| UI | Claude Code | Edit the page title, type-check, build and verify the emitted HTML | Node only |
| API | Codex CLI | Add and call a branch-specific endpoint, test invalid input and stale writes | FastAPI + PostgreSQL |
| Docs | OpenCode | Write a runbook and check its tracked API target | Git only |
| Migration | Claude Code | Add and apply an index migration; verify schema version two | PostgreSQL only |
| Full | Codex CLI | Serve the revised page, write and reopen a ticket through the Vite proxy, verify its worker-generated report | Vite, API, PostgreSQL, Redis and Celery |

Two application URLs and a migration use all three live permits. Each
project gets its own database, credentials, network and loopback bindings.
Only the full app starts a cache and a worker. The script writes to both
APIs before checking either queue, so a shared database would fail the test.
After shutdown it checks project-labelled containers, networks and volumes,
the primary checkout, saved commits, and any outstanding leases or tickets.

## Comparing like with like

| Strategy | Working directories | Dependencies |
| --- | --- | --- |
| Fresh Git | Add five worktrees per wave and remove them after verification | Install on every new path |
| Manual pool | Keep one path per role; detach on completion and switch from `main` for the next task | Keep dependencies on that role's path |
| Twiggle | `start --reserve-only --needs …`, `run`, `run --live` and `release`; `--cold` for docs | Prefer a matching Node, Python or combined setup |

Every strategy runs the same [role-specific preparation](../examples/relay/prepare.py)
and starts only required services. The manual pool is an optimistic baseline:
the operator already knows which five roles will repeat. It has no lease
registry or recovery checks. Twiggle uses `run --prepare-part node` for the
UI, `run --prepare-part python` for API and migration, and `run --prepare`
for the full role. The two Python tasks can exchange directories. Every
task still runs its setup check, including on a warm match.

Vite's optional `fsevents` declares an install hook. Twiggle's generic `deps`
refuses that lockfile, so there is no npm snapshot in this trial. The fixture
checks its own install stamp and runs `npm ci --ignore-scripts` on misses.
uv checks the locked environment on each Python task, with `UV_LINK_MODE=copy`
so one writable environment cannot modify another through a shared hard link.

## Reading the numbers

- `total_s` runs from acquisition through release. `startup_s` starts after
  commit and ends when all three service projects report readiness. It
  overlaps the UI build and docs check. The full app must complete a real
  worker job. `teardown_s` stops the environments; `release_s` returns or
  removes the paths. Post-release integrity checks and removal of the
  temporary trial directory are outside the timer.
- `child_cpu_s` covers reaped host descendants, including Docker CLI clients.
  It excludes the benchmark driver, Docker engine and VM. The resource pass
  samples descendant RSS roughly every 50 ms. RSS can double-count shared
  pages. Container CPU and current memory are read from each container's
  cgroup after the HTTP checks, before teardown. They are not peak VM usage.
- `containers` is the observed simultaneous count per wave; summing waves
  gives the total number of disposable container instances. Disk counts cover
  files under worktree `.venv` and `node_modules` directories. APFS clone
  IDs deduplicate fully shared files when available. Images, global package
  caches, Git and tmpfs data are excluded. `--resources` uses separate waves
  so disk scans and RSS sampling do not affect the reported timings.
- Timed activity uses scripted writers with real processes and, in Twiggle's
  case, real session tickets. Model inference and browser rendering are
  outside the timings. The benchmark does not start every service for every
  writer or assume a dedicated machine.

## Untimed isolation and recovery

[relay_checks.py](relay_checks.py) promotes the API task to a second full
stack. It submits two jobs and verifies that neither stack can read the
other's Redis result. It checks preview discovery, refusal of a fourth
live permit, and refusal to release a running stack. It interrupts a writer's
supervisor, checks that the surviving process still owns its lock, preserves
the unfinished draft, rejects a conflicting SQL migration and changes a
locked npm input to force fresh preparation.

The interrupted writer runs an ordinary foreground command. Managed
`--live` commands now also have a guardian that can stop its private
process group after losing the CLI. See the [shared-engine probe](services.md#isolation-and-recovery)
and [standalone listener comparison](lifecycle.md). Historical Phase 5
timings exclude the guardian and pre-switch scans.

To add real signed-in terminal clients, run:

```sh
python3 benchmarks/relay_checks.py --signed-in
```

This optional step uses account quota. With both stacks and the migration
running, five concurrent clients read different random files and resume the
same conversations after the files change. It uses the [Phase 4 session
probe](agent_sessions.py). Clients check workspace routing and chat
continuity; scripted operations still perform the edits and service checks.

**Local result:** `python3 benchmarks/relay_checks.py --offline --signed-in`
passed on the same Mac. Two Claude Code sessions, two Codex CLI sessions
and one OpenCode session each read their own marker and recalled it after
resume. Claude and OpenCode emitted prompt and tool callbacks. Both Codex
clients used `thread.started` with no hook callbacks. The recovery checks
passed, all five tickets expired and no containers, networks or volumes
labelled for the test projects remained. Here `--offline` applies only to
dependency installation; signed-in turns still contact model providers.
