# Setup, verification and previews

Read before installing or reusing dependencies, recording setup, checking a
patch, starting a preview or live command, using shared services, routing
application settings, or stopping a preview. `LEASE` is the verified handle
for this task.

## In the reserved directory

- **Locked root setup:** for trusted single-root npm, pinned pnpm 10.27.0 or
  Yarn 4.17.1 (`node-modules` only), uv 0.14.0 (legacy 0.12.15 only with
  `UV_OFFLINE=1`) or Poetry 2.4.3 projects,
  inspect `twiggle sync --needs node --dry-run --json LEASE` (or `python`).
  Use only if dependency-only setup with builds and scripts disabled, default
  groups and a local ignored directory matches project policy. With setup
  authorized, execute without `--dry-run`. Use `--incremental` on both calls
  only for an approved in-place refresh. npm keeps its exact/restore/clean
  strategy. Require exit zero, `mode: execute` and `verified: true` before
  `twiggle run --level test --needs node LEASE -- PROGRAM ARGS...`. On
  `review`, `deferred` or `failed`, stop and inspect the reason and any retained
  files. Never clear a tree or run a second installer to bypass a refusal.
  An interrupted sync blocks release. The next sync for that lease and part
  reconciles the journal only; review recovery before a separate retry.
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
- **Changed dependencies:** `stale` with `dependencies changed since setup` means
  an earlier task edited or added packages. Run the approved setup again before
  testing; don't trust what is there.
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
