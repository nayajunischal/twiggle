# Phase 7: a compressed development day

The [driver](day.py) runs ten waves of six concurrent scripted writers on
one disposable [Relay](../examples/relay/) clone. It uses real Git, Node,
uv, Docker, PostgreSQL, Redis and Celery. No signed-in agents or model calls
are involved. Use the [Phase 6 prerequisites](services.md) and run:

```sh
python3 benchmarks/day.py --waves 10 --seed 713 --json local-day.json
```

Add `--offline` with populated npm and uv caches. The local images must
already exist. The fixture never uses a developer's database or checkout.

## Workload

1. Each wave reserves six branches in parallel. The descriptions passed
   to `start --reserve-only --task` must select the expected dependencies.
   Two source-only writers edit runbooks, the UI writer builds React,
   and the API, migration and full preview use private databases.
2. The three foreground launches use immediate permits to saturate the
   hard cap. A fourth command queues a background SQLite check on a runbook
   lease. It must appear in `status` while all permits are busy, read the
   correct branch and release the lease after success. Scheduled admission
   can fall to two under pressure, without preempting existing commands.
3. The driver checks real HTTP updates, conflict handling, task-specific
   responses and a Celery handoff. A seeded shuffle adds two supervisor
   interruptions with uncommitted drafts, two conflicting migrations and
   two lockfile changes across the default ten waves. These must be caught
   and recovered. Dependency changes invalidate only Node.
4. After teardown it checks the held engines for leftover PostgreSQL
   databases and roles, Redis users and keys in both DBs. A foreground
   holder uses a 12-second maximum. A 15-second idle break halfway through
   must remove both containers before the next burst. Closing the holder
   also verifies removal. The driver rechecks each saved branch, the
   protected primary note, ticket invalidation and workspace availability.

## How to read the samples

Each `elapsed_s` wave includes setup, edits, app verification, fault
recovery and release. The overall clock includes the idle gap and the
final checks. `queued_check_s` includes waiting, running the check and
release. `startup_s` ends at readiness for all three immediate requests.
`child_cpu_s` covers reaped host children during each wave; Docker CPU is
cumulative on the current engine pair up to each sample, so do not sum it
across waves. Container memory is sampled while the services are live.
Host peak RSS samples descendants; it can count shared pages more than
once. Dependency allocation covers the six worktrees' `node_modules` and
`.venv` trees, excluding package caches. Instrumentation runs during the
workload. This exercises bursts and expiry, not hours of continuous use.

## Why the ranking rule changed

The [first run](day-before-ranking-macos.json) exposed a tie after the full
preview changed its Node lockfile. On the next wave the combined slot still
matched Python, making it look like a Python specialist. Choosing a different
slot for the full preview created a third Node tree. Dependency allocation
rose from 285.11 to 376.16 MiB even though the workload had not grown.

The allocator now distinguishes what is **compatible** from what is
**already on disk**. Only valid components count as matches. When the number
of matches is equal, the allocator prefers fewer unrelated trees and more
of the requested trees already present. A stale component still needs setup.
The [regression test](../tests/test_components.py) checks both assignment
orders with an intentionally older full-stack slot.
