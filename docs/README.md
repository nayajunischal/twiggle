# What we're building

Twiggle lets several coding agents work on one Git clone while the developer
keeps their own checkout. A task gets a branch and an exclusive reservation.
When the task is finished, Git keeps the branch and Twiggle can give the
clean directory and compatible dependencies to the next writer.

The target workload is **five or more independent writers, two or three live
applications, and zero changes to the developer's own files**. A reviewer
reading a commit needs no slot. A syntax check needs no package install.
A full-stack change can need a private database and a running application.
Allocating those resources separately is the main design decision.

## Start here

| Question | Read |
| --- | --- |
| How do I install Twiggle and try my first task? | [Keep an unfinished edit while an agent works](quickstart.md) |
| What's new in the beta? | [0.1.0b4 changes and upgrade steps](releases/0.1.0b4.md), and the [first beta's features](releases/0.1.0b1.md) |
| Can I see two independent tasks reuse a directory? | [Finch Coffee tutorial](use-cases.md#tutorial-two-tasks-one-prepared-workspace) or `twiggle demo` |
| How do I use my usual coding chat? | [Enable a project](agent-launchers.md#use-an-existing-chat), [ask two agents](use-cases.md#ask-two-agents-to-build-features) and [watch the terminal](cli.md#interactive-terminal) |
| How does a task get my `.env`, and what happens to ignored files afterwards? | [Copy it in, back it up and find it again](ignored-files.md) |
| What if the chat lost its lease? | [Find the original receipt or recover a closed workspace](use-cases.md#lost-chat-receipt) |
| Why do two chats disagree about Python reuse? | [Compare the environments](use-cases.md#codex-sees-a-match-but-claude-reports-python-or-pyenv-changes) and [review clone-local alignment](cli.md#python-alignment) |
| How do I refresh dependencies after pulling `main`? | [Walkthrough and recovery](dependency-refresh.md), [supported setups](cli.md#refresh-a-locked-root-after-a-pull) and [offline comparison](../benchmarks/README.md#locked-dependency-refresh) |
| How do I run a private project pilot? | [Concurrent tasks, isolated previews, five writers and a full day](pilot.md) |
| How do I start a new client in a chosen worktree? | [Launch, pause, resume and release](agent-launchers.md#launch-a-separate-agent) |
| How do the components fit together? | [System diagram](architecture.md#system-diagram), [allocation sequence](architecture.md#allocation-and-release) and [state machine](architecture.md#workspace-and-host-states) |
| Which commands and flags are available? | [CLI reference](cli.md) |
| What happens during a parallel batch, patch check or interrupted session? | [Use cases and recovery](use-cases.md) |
| What should the coding agent do? | [Portable agent skill](../skills/twiggle/SKILL.md) |
| How much work does it save? | [Benchmark setup, historical results and raw measurements](../benchmarks/README.md) |
| Can I test a multi-service stack in isolation? | [Relay application](../examples/relay/) and [three-way benchmark](../benchmarks/relay.md) |
| Can concurrent previews share PostgreSQL and Redis? | [Two previews and a migration](use-cases.md#two-previews-and-a-migration), [service lifecycle](architecture.md#shared-postgresql-and-redis) and [measurements](../benchmarks/services.md) |
| What is using a port and can I stop it? | [Identify a listener](use-cases.md#who-is-listening-on-port-4310), [read the process sample](cli.md#process-inventory) and [stop a managed launch](cli.md#stop-a-live-command) |
| Where did the time go? | [Trace a command](cli.md#command-timings), [diagnose a slow batch](use-cases.md#why-did-a-batch-take-so-long) and [compare latency distributions](../benchmarks/performance.md) |

## Why a pool of ordinary Git worktrees?

Consider two agents editing the same source file. Sharing one checkout lets
one writer undo or test the other's changes. Creating a fresh worktree for
every request separates the files but repeats setup and cleanup. A reused
directory alone is also unsafe: a paused agent can wake up on a path another
writer now owns.

Twiggle gives each writer a new lease, checks Git's actual registration and
branch, and retains clean worktrees between tasks. It keeps ordinary Git
commands useful for inspection and recovery. Copy-on-write dependency trees
can share physical blocks while remaining separate writable directories.
The developer can still use Git independently, so coordination depends on
every participating writer following the lease protocol.

### Decisions and trade-offs

| Decision | Benefit | Cost or limit |
| --- | --- | --- |
| Skill plus a standard-library Python CLI | One workflow across local hosts, no resident Twiggle service | Each invocation pays process startup and discovery costs. |
| Per-clone registry with short locks | Concurrent transitions on different slots | Separate clones and other machines have independent capacity. |
| Branches survive directory reuse | Work stays recoverable in Git | Old branch cleanup is the developer's responsibility. |
| Personal skill and clone-local setting | A normal prompt can reserve a checkout without starting another client | Host instructions and access must be available. Use `start` for pre-launch selection. |
| Script-free npm snapshots | Concurrent tasks can share install work | Unsupported setup needs project-specific commands. Changed caches can block cleanup. |
| Cooperative per-launch runtime state | Live previews can have distinct URLs and databases | Apps must honor the variables. External services need their own isolation. |
| One guardian per live pool command | Loss of the CLI can retire its own process group while leaving the lease intact | One extra Python process per launch. Standalone servers remain under their original owner's control. |
| Explicit local Docker pools | Several previews use one PostgreSQL and one Redis engine | Apps must accept task URLs and prefix Redis keys and channels. Server-wide changes require separate engines. |
| Pause on terminal exit | Preserves unfinished work and prevents silent reassignment | Release explicitly or opt in to a clean release after a successful one-shot turn. |

## Roadmap

| Phase | State | Scope |
| --- | --- | --- |
| 1. Workspace ownership | Implemented | Discovery, protected primary and external checkouts, explicit handoff, exclusive leases, detached reuse, command locks and conservative removal. |
| 2. Dependency and runtime isolation | Implemented | npm snapshots, parallel Git transitions, live permits, port discovery, local SQLite/cache paths, scratch patch checks and the Finch benchmark. |
| 3. Adaptive pool | Implemented | Demand-based installs, prewarming, disk-aware retention, whole-directory APFS clones, preview reuse on the same lease and usage counters. |
| 4. Agent integration | Terminal clients validated | Four launchers, private handles, optional native callbacks, conversation resume, desktop closure confirmation, `status`, `doctor` and five concurrent [signed-in sessions](../benchmarks/README.md#signed-in-client-validation). |
| 5. Multi-service validation | Dependency matching validated | [Relay](../examples/relay/) exercises React, FastAPI, PostgreSQL, Redis, Celery and migrations. Five signed-in sessions and the isolation checks passed. |
| 6. Service reuse | Implemented and measured | Local PostgreSQL and Redis pools, private databases and ACLs, optional batch retention, on-demand Relay workers and [isolation checks](../benchmarks/services.md). |
| 7. Orchestration | Implemented | Task hints, pressure-aware live queue, timed service holds, opt-in completion, dashboard counters and [six-writer stress test](../benchmarks/day.md). |
| 8. Monorepo compatibility | Implemented for npm and uv | Locked nested roots, workspace member invalidation, path-aware hints, batched discovery and [mixed-repository benchmark](../benchmarks/monorepo.md). |
| 8.5. Process lifecycle | Implemented | Listener and resource inventory, checkout guards, lease-scoped shutdown, orphan grace and [sustained rotation](../benchmarks/lifecycle.md). |
| 8.6. Performance engineering | Implemented and measured | Redacted timings, pinned setup metadata, concurrent inspection, shared listener scans, targeted ref lookups, [paired results](../benchmarks/performance.md#final-comparison) and [two-hour validation](../benchmarks/performance.md#two-hours-of-paced-activity). |
| 8.7. Existing chats and terminal UI | Implemented; three terminal clients verified | Personal setup, per-clone routing, `work` for ordinary prompts, [signed-in results](../benchmarks/README.md#ordinary-chat-validation), [inline command picker and optional dashboard](cli.md#interactive-terminal). |
| 9. Controlled project pilot | Automated fixtures passed; manual checks open | [Pilot steps](pilot.md) and [remaining validation](#remaining-validation). Compare the project's actual workflow against its own baseline locally. |
| 9.1. Chat lease recovery | Implemented and tested offline | [Compact receipts and conversation lookup](cli.md#chat-receipts), guarded terminal recovery, [concurrency and stale-handle tests](../tests/test_chat_recovery.py) and [two five-writer waves](../benchmarks/README.md#lost-receipt-validation). |
| 9.3. Yarn install-state retention | Verified offline | [Release and reuse](use-cases.md#reuse-a-yarn-install) with nested dependency directories. A [Yarn 4 test](../benchmarks/README.md#yarn-install-state-validation) passed twice with one install. |
| 9.4. Python package metadata | Verified offline | [Python environment reuse](use-cases.md#reuse-a-python-environment) with ignored setuptools metadata. [Two synthetic chats](../benchmarks/README.md#python-install-metadata-validation) ran the same pytest test with one setup. |
| 9.5. Concurrent development | Verified offline | [Mixed workspaces](pilot.md#95--two-independent-development-tasks) reused all four prepared environments. [TypeScript build info](../benchmarks/README.md#typescript-build-info-validation) survived release. |
| 9.6. Live preview isolation | Verified on Finch | [Two live chats](pilot.md#96--two-isolated-live-previews) kept independent data and recycled one slot while its peer remained online. |
| 9.6.1. Environment preflight | Implemented offline | [Check before provisioning](cli.md#environment-preflight). [Disposable tests](../tests/test_preflight.py) cover held slots, setup, pressure and service declarations. |
| 9.6.2. Workspace selection | Implemented offline | [Explain the selection](cli.md#why-this-workspace). [Regression cases](../tests/test_selection.py) cover partial reuse, stale setup, competing writers and rejected candidates. |
| 9.6.2.1. Selection diagnostics | Verified offline | [Per-component evidence](cli.md#environment-preflight), explicit comparisons and a three-slot case with zero requested matches. |
| 9.6.2.2. Python revalidation | Verified offline | [Python compatibility](cli.md#python-compatibility), [cross-chat checks](../tests/test_python_env.py) and a [measured three-slot comparison](../benchmarks/README.md#cross-agent-python-revalidation). |
| 9.6.2.3. Legacy adoption | Verified in a disposable clone | [Signed-in Codex and Claude](../benchmarks/README.md#signed-in-codex-to-claude-handoff) used [selective verification](cli.md#adopt-an-older-python-record) and reused the same environment after aligning shell settings. |
| 9.6.2.4. Python alignment | Verified in two disposable clones | [Names-only clone approval](cli.md#python-alignment), [regression cases](../tests/test_alignment.py) and [signed-in handoff](../benchmarks/README.md#automatic-python-alignment) with unmodified client environments. |
| 9.6.3. Resource-aware provisioning | Verified offline | [Five resource levels](cli.md#resource-levels) and [guarded setup, reuse and launch tests](../tests/test_provisioning.py). |
| 9.6.4. Application routing | Guarded HTTP fixture passed | [Clone-local mappings and settings check](cli.md#application-routing), [offline tests](../tests/test_routing.py) and [two simultaneous previews plus a replacement](../benchmarks/README.md#routed-preview-validation). |
| 9.6.5. Resource optimization | Measured offline | [Five blocked commands](../benchmarks/README.md#five-blocked-commands): 26% less child CPU, flat RSS. [Queue backoff and idle retention](architecture.md#scheduled-admission) protect existing work. |
| 9.6.6. Service isolation | Passed on native disposable engines | [PostgreSQL, Redis and two concurrent workers](../benchmarks/README.md#native-service-isolation): four jobs, 16 cross-access denials, independent revocation and fresh replacement. |
| 9.7. Five-writer comparison | Passed on `2d81657` | [Guarded trial and control](pilot.md#guarded-comparison-and-source-only-control): 23.620 s active with fresh Git, 12.146 s with Twiggle. Git won the source-only comparison. [Raw trials](../benchmarks/pilot-guarded-five-macos.json). |
| 9.8. Development day | Passed on `aac7a5d` | [Eight hours](pilot.md#eight-hour-result): 49 waves, 294/294 branch tips verified, eight slots returned. [Final samples](../benchmarks/pilot-day-macos.json) and [acceptance criteria](pilot.md#repeatable-endurance-check). |
| Locked dependency refresh | Implemented and tested | [Root sync](dependency-refresh.md) for npm, pnpm, Yarn, uv and Poetry. [Public lockfile replays](../benchmarks/README.md#replay-public-lockfile-updates) cover uv and npm. |
| 10. Distribution | Beta published | [0.1.0b1](https://pypi.org/project/twiggle/0.1.0b1/) went to PyPI on 25 December 2026 through the [release workflow](releasing.md). [Earlier local checks](releases/0.1.0b1-audit.md) covered packaging, installation and rollback. |

### Remaining validation

- [Resume the private pilot](pilot.md#resume-a-paused-pilot) with read-only
  ownership and readiness checks. Verify
  cross-client reuse and independent shutdown in the approved local workflow.
- Confirm effective PostgreSQL, Redis and worker routing in a separately
  approved live pilot. A successful settings check alone cannot prove data separation.
- Run the [interactive Codex checks](agent-launchers.md#interactive-codex-checks).
  Verify ordinary prompts in a Codex App local chat, plus the separate
  launcher flow's folder choice, chat activity and window closure. The
  launcher returned successfully and the lease stayed protected.
- Exercise Codex command hooks in a signed-in interactive session after
  reviewing their definitions. The signed-in CLI probe used `thread.started`;
  the command hooks were tested separately with a local model fixture.
- Measure pnpm, Yarn and Poetry on upstream dependency changes and repeat
  the uv comparison on Linux. Keep `--incremental` opt-in: neither
  [selection rule](../benchmarks/README.md#can-the-dependency-graph-predict-the-faster-setup)
  reliably chose the faster setup.
- The [Phase 8.6 targets](../benchmarks/performance.md) are median
  six-writer acquisition below 300 ms, release below 250 ms and mixed
  repository inspection below 100 ms. Investigate interpreter startup,
  Git toolchain resolution and checkout latency on different machines.
  Keep tracking high percentiles under memory pressure before considering
  a persistent daemon.

### Phase 5 validation

The [Relay benchmark](../benchmarks/relay.md) uses disposable Git repos,
synthetic tickets and a separate Compose project per database. Only the
full application starts Redis and Celery. An additional isolation pass
starts two full applications and checks that neither can retrieve the
other's queued result. It also checks interruptions, conflicting migrations
and invalidation after a lockfile change.

The adoption criteria are zero leaked writes, no changes to protected
checkouts, no duplicate writer assignments, clean service teardown and
recovery of every saved branch. Compare elapsed time, CPU, memory, disk
and dependency work against both baselines before trying an existing project.

### Phase 6 validation

The [service comparison](../benchmarks/services.md) keeps the same five
leases and dependency requests across three strategies. It compares one
Compose project per live command, shared containers during overlapping
commands, and the same shared containers held across two waves. Separate
checks exercise database and Redis permissions, deferred and eager workers,
lost supervisors and last-user teardown in a disposable repository.

## Evidence so far

In the [Phase 3 comparison](../benchmarks/README.md#phase-3-results-on-apple-silicon),
15 scripted tasks with 417 npm packages took 7.68 s versus 21.32 s using
fresh Git worktrees. The 67-package fixture took 5.39 s versus 5.11 s.
Those are macOS/APFS measurements with a populated npm cache. They exclude
model inference and do not predict all projects or filesystems.

The [Phase 5 Relay rerun](../benchmarks/relay.md#dependency-matching-results)
matched Node and Python dependencies separately. Every second wave avoided
reinstalling npm packages or creating Python environments. For ten tasks
Twiggle took 18.46 s, fresh Git 22.59 s and manual reuse 15.45 s. Peak host
memory remained higher than either baseline.

In the [Phase 6 comparison](../benchmarks/services.md#results-on-apple-silicon),
the same five writers completed two waves in 19.57 s with per-launch
Compose projects, 16.65 s with automatic sharing and 16.02 s with a batch
hold. The shared variants halved concurrent containers from four to two.

The [Phase 7 exercise](../benchmarks/day.md) returned every lease and
preserved 60 branches through ten six-writer waves. Median acquisition
after the first wave took 746 ms under host pressure. The [Phase 8 run](../benchmarks/monorepo.md)
inspected 259 npm manifests in 209 ms versus 3.50 s in Phase 6. Five warm
writers reclaimed their worktrees in 494 ms, with all four requested setup
matches. These use distinct workloads and concurrency levels.

In [Phase 8.5](../benchmarks/lifecycle.md), six writers rotated through
20 waves alongside three servers. All 120 branches survived. Overlapping
listener checks with Git validation reduced median acquisition from
1,133 to 846 ms under pressure. Median release increased from 545 to
646 ms. The independent preview remained responsive during both managed
shutdowns.

In the [final Phase 8.6 comparison](../benchmarks/performance.md#final-comparison),
six writers preserved 288/288 branches across 24 pairs of waves. With
tracing off, median acquisition fell from 559 to 431 ms and release from
376 to 331 ms against Phase 8.5. Child CPU fell 30%. The two versions
alternated in one clone. The [two-hour run](../benchmarks/performance.md#two-hours-of-paced-activity)
on the earlier 8.6 build preserved 726/726 branches; all three previews
answered after every wave.

The [Phase 8.6 full-stack reruns](../benchmarks/performance.md#does-the-coordination-cost-pay-off)
took 10.93 s versus 29.79 s for fresh Git on the large npm fixture.
The small fixture was close at 10.08 s versus 10.54 s. Held Relay engines
finished ten tasks in 16.05 s, compared with 17.75 s for manual pooling and
22.12 s for fresh Git. The manual pool still used less host CPU and memory.

The [tests](../tests/) cover repository protection, leases, concurrency,
failed transitions, interrupted launches, isolated dependency copies and
runtime limits. [Skill evaluation prompts](../skills/twiggle/evals/) cover
decisions that command tests cannot establish, such as
[interpreting a project record and a Python mismatch](../skills/twiggle/evals/python-preflight/prompt.md).
