# Run a private Twiggle pilot

Use an isolated, opted-in clone and your approved local clients. Keep code,
logs, paths, credentials and receipts local. The linked fixture checks run
in disposable repositories, without signing into an agent.

From the pilot's primary checkout, record the branch and existing changes
with `git status --short --branch`. Run `twiggle status --disk`, then
`twiggle ui` in a second terminal and press **w**. Note the initial pool
size, reserved tasks, live count and any independent servers. Restart the
dashboard after a CLI upgrade. An existing chat can keep its lease.

## 9.5 — Two independent development tasks

**Resuming after a blocked release?** If both checks already passed, go
straight to cleanup. Ask each original writer to recheck its own lease,
preserve any work you want to keep, undo only its temporary pilot edits,
and retry `twiggle --timings release LEASE`. Leave ignored dependencies
and recognized build state in place. A refusal keeps the reservation;
review the reported path rather than deleting it or forcing cleanup.

For a fresh run, start two chats at the primary checkout. Give each its
previously passing test command and a different new branch name.

| Chat | Allocation | Task |
| --- | --- | --- |
| API | `work codex task/pilot-api --compact --needs python` | Add one test for a boundary case in a pure function. Run that test with the prepared interpreter. |
| UI | `work claude task/pilot-ui --compact` | Add one frontend utility test. Repeat the targeted test and relevant typecheck using the existing install. |

Prefix commands with `twiggle --timings`. Replace the Python component
with the recorded `python:DIR` when appropriate. For both chats:

> Check `twiggle current` first. Verify the reserved path and preparation
> before editing. If setup is missing, stop and report the miss. Do not
> install packages, start services, commit or push. Keep the reservation
> for review. Report the test outcome and elapsed time without the lease.

Check `matching_components` for partial setup and `preparation_matches`
for whole-project setup. Confirm both checks ran in different directories
on different branches. Release one, verify the other is still reserved,
then release the second. Pass when both tests passed without a reinstall,
the initial primary state is intact and both slots are available.

**Fixture check:** [Mixed monorepo](../benchmarks/monorepo.md) with
96 packages and five scripted writers, including TypeScript and Python.
The [run](../benchmarks/pilot-mixed-macos.json) took 6.949 s cold and
2.146 s warm. All four dependency users matched on the second wave, all
five paths were reused and both waves verified the saved commits. The
regression suite ran concurrently; these are functional observations.

```sh
python3 benchmarks/monorepo.py --offline --packages 96 --trials 3
```

## 9.6 — Two isolated live previews

Start with a **read-only** question in an approved chat in the pilot clone:

> From tracked instructions and example configuration only, identify the
> smallest foreground command for one complete local preview. Which ports,
> databases, caches, queues, uploads and external integrations does it use?
> Show how two copies can use different disposable state, and how to check
> readiness and stop each copy. Do not read secrets, edit, install, run
> migrations, start services or reserve a worktree. Flag any shared defaults.

Resolve any shared mutable state before launch. A UI pointing at the same
developer API as another UI isn't a second isolated environment. Use
the project's supported disposable configuration. A live permit alone
doesn't change an application's database or port settings.

1. **Start A first.** In a fresh chat, ask for a reservation on
   `task/preview-a` from the agreed commit. Verify its setup. After reviewing
   the command, ask the chat to run `twiggle run --live LEASE -- PROGRAM ARGS...`
   with the approved foreground supervisor. Use a terminal that can keep
   that command alive. Leave the handle in the original chat.
2. **Verify A.** Check readiness, local URL and revision. Prefer loopback
   and `PORT=0` when supported. An app can write its chosen port to
   `TWIGGLE_PORT_FILE` for the dashboard. Check `twiggle status`: one new
   live permit. Mark one disposable test record **A**.
3. **Start B in a second chat** on `task/preview-b` with its own reservation
   and writable installation. If setup is missing, review the required
   preparation first. Verify a different URL and a second live permit.
   B must not see A's record. Create **B** and check A cannot see B's record.
   For a read-only app, verify distinct responses and mark data isolation
   untested.
4. **Stop A only.** Use Ctrl+C in its foreground terminal or ask its
   original chat to run `twiggle stop LEASE`. Wait for `check` to show
   `running: false`, then release A. Confirm B still serves B's record
   and any pre-existing developer service is healthy. Stop and release B
   the same way. Verify the baseline live count and primary Git state.

If the app supports Twiggle's runtime variables, use the per-launch
`TWIGGLE_DB_PATH` and `TWIGGLE_CACHE_DIR`. For PostgreSQL and Redis see
[service isolation](cli.md#shared-services). Only opt into engines the
project explicitly supports. Check worker routing as well as HTTP.

**Fixture check:** [Two chat-bound previews](../benchmarks/chat_previews.py)
passed on Finch with loopback HTTP and temporary SQLite. Two synthetic
chats recovered discarded receipts. A cross-chat stop was refused. B
kept its order through A's release, and a third chat reused A's directory
with a fresh database. Both workspaces returned and no launch state remained.
Run from the Twiggle root with Node 22.13+, npm and a populated Finch cache:

```sh
python3 benchmarks/chat_previews.py
```

## 9.7 — Five writers and two previews

Run the same workload once with your usual workflow and once with
Twiggle. Pin the same committed base, checks and data fixtures. Start with
the same package download caches and record any setup done before the
clock starts. For a repeat, reverse the order. Keep all five reservations
open until you've verified the assignments.

| Chat | Work | Check |
| --- | --- | --- |
| 1 | Preview A | Exercise a disposable UI action in A. |
| 2 | Preview B | Verify B's response and private state. |
| 3 | Backend unit test | Request the recorded Python key and use its interpreter. |
| 4 | Frontend unit test | Verify the installed dependencies and run the selected test. |
| 5 | Documentation edit | Request `--cold` and check the affected references. |

Use two new preview branches and repeat the 9.6 launch checks. The two
servers count as two of the five writers. Open three independent chats in
the primary checkout and assign the remaining roles, each on a new branch.
Use this instruction with each:

> Work only in your own Twiggle reservation. Check the receipt, run the
> agreed task and smallest relevant check, then keep the lease for review.
> Report setup, time to the first passing check and whether anything was
> installed. Ask before new setup. Start no additional services.

A held installation cannot be lent to another writer. If either test
needs a separate installation, count that cost. At peak, check for five
different IDs, paths and branches, two managed previews and no reassignment.
The pool can grow beyond five to retain incompatible setups.

```mermaid
flowchart LR
    base["One committed base"] --> a["A: live UI + API"]
    base --> b["B: live UI + API"]
    base --> cpu["Three more worktrees<br/>API test, UI test, docs"]
    a --> dbA[("A only")]
    b --> dbB[("B only")]
    dbA --> verify["Check both markers<br/>and all three tasks"]
    dbB --> verify
    cpu --> verify
    verify --> clear["Release three tasks"]
    clear --> stop["Stop A, recheck B"]
    stop --> finish["Stop B, reconcile slots"]
```

Record these values locally. Distinguish initial setup from subsequent
waves and compare the same number of completed tasks.

| Metric | Usual workflow | Twiggle |
| --- | --- | --- |
| Wall time to first passing check / all five complete | | |
| Reservation / setup / check / release, seconds | | |
| Installs / restores / verified in-place reuses | | |
| CPU seconds / peak resident memory, MiB | | |
| Checkout disk before / peak / after, MiB | | |
| Successful tasks / stranded reservations / surviving services | | |

Measure wall time from dispatch; record prompt and approval delays
separately from [`--timings`](cli.md#command-timings). Use the same OS
process sampler for both workflows. `twiggle status --disk` provides
checkout sizes and **point-in-time** CPU and RSS for visible listeners
and managed live processes. Those samples exclude many short-lived checks
and can double-count shared blocks or pages. See [process inventory](cli.md#process-inventory).

Release the three non-live tasks first. Confirm both previews still
respond. Stop and release A, recheck B, then stop and release B. Repeat
the workload on new branches to measure reuse. Compare against the initial
primary status and verify every retained commit by branch.

### Five-writer fixture results

On this Apple Silicon Mac, three alternating pairs of trials used the
[417-package Finch fixture](../benchmarks/large/package-lock.json) with
offline package caches. Each trial started with an empty pool and ran three
waves of five scripted tasks. Each wave exercised two live previews with
independent orders. Twiggle used `start --reserve-only` session tickets.
[Raw results](../benchmarks/pilot-five-macos.json) ·
[Benchmark driver](../benchmarks/fullstack.py)

| Measurement | Fresh Git | Twiggle |
| --- | ---: | ---: |
| Median elapsed for 15 tasks | 25.374 s | 9.958 s |
| Median acquisition total | 0.240 s | 1.031 s |
| Median dependency setup total | 14.040 s | 4.451 s |
| Median release or removal total | 9.016 s | 0.871 s |
| Median warm wave, five tasks | 8.366 s | 2.205 s |
| Median child CPU for 15 tasks | 77.005 s | 21.873 s |
| Peak sampled child RSS | 1,265 MiB | 450 MiB |
| Peak APFS dependency allocation | 468 MiB | 116 MiB |
| Worktrees created / npm installs | 15 / 12 | 5 / 1 |

Twiggle took **61% less elapsed time** and **72% less child CPU** here.
Acquisition took longer. Savings came from fewer installs and returning
workspaces instead of removing them. Each Twiggle trial restored three
private copies and reused eight installs in place. The warm median covers
waves two and three across all trials. Resource peaks come from a separate
pass; APFS figures deduplicate fully shared files. See the
[measurement method](../benchmarks/usage.py). Fresh Git removed the trees
after each wave, whereas Twiggle kept them. The trial measures whole waves,
not time to first passing check, model latency or project-specific speedups.

```sh
python3 benchmarks/fullstack.py --offline --sessions --large --trials 3 --waves 3 --resources
```

## 9.8 — A development day

Use the same isolated clone for the whole day. Pick approved ordinary
tasks. Keep any finished work on its named branch. Carry unfinished work
forward under its original lease. Eligibility for reuse depends on a clean
release, not how long the chat has been idle.

| Checkpoint | Exercise | Record locally |
| --- | --- | --- |
| Start | Check `git status --short --branch` and `twiggle status --disk`. | Initial edits, slot counts, disk and existing services. |
| First block | Run the two prepared tasks from 9.5. | Test outcomes, matching setup and time to first passing check. |
| Busy block | Run two previews with three other tasks. | Distinct branches, data isolation, installs, CPU and peak memory. |
| Break | Leave one unfinished draft reserved. Stop previews you no longer need. | Which resources remain in use and why. |
| Resume | In the original chat, use `current` and `check` to verify its branch and draft before editing. | Whether the draft and prepared environment survived. |
| Second block | Rotate finished tasks to new branches and repeat the five-writer workload. | Reuse, slowest check and changes in disk and memory. |
| Finish | Close owned previews, release completed work and repeat the starting checks. | Preserved commits, intentionally held work, queues and remaining listeners. |

Keep counts at each checkpoint rather than adding cumulative counters.
Use `twiggle status` for lightweight checks and reserve `--disk` for
boundaries. If a lease is missing, follow [receipt recovery](use-cases.md#lost-chat-receipt).
Do not reclaim another writer's task based on age, low CPU or an idle terminal.

**Pass criteria:** no duplicate assignments, cross-preview writes, lost
drafts or missing commits. The developer checkout and independent services
must retain their initial state. Every remaining reservation must have a
known owner and purpose. Reconcile live permits, visible listeners and the
queue. An incomplete process scan is an unknown result. Retained, reusable
dependency directories are expected; record them separately from active work.

### Repeatable endurance check

The [rotation driver](../benchmarks/lifecycle.py) keeps two managed Finch
previews and one independently started control server running in a
disposable clone. Six additional writers occupy the remaining six pool
slots per wave. Each wave verifies all three HTTP responses and listener
ownership. At shutdown the driver stops one preview, simulates loss of
the other controller, checks the control server again and verifies every
branch against the commit it saved.

From the Twiggle checkout with a populated Finch npm cache, run **one**
of these schedules. Keep the output outside any worktree:

```sh
# Short rehearsal: the same 49 waves with two seconds between scheduled starts.
python3 benchmarks/lifecycle.py --offline --waves 49 --interval 2 --json "$HOME/twiggle-rehearsal.json"

# Eight hours: one wave every ten minutes, including both endpoints.
python3 benchmarks/lifecycle.py --offline --waves 49 --interval 600 --json "$HOME/twiggle-day.json"
```

The driver writes a `.partial` checkpoint after each wave. Only a final
JSON report confirms shutdown and branch verification. Keep the machine
awake for paced measurements. These fixture runs exercise the CLI and
local processes; daily project results still come from the checkpoints above.

### Rehearsal result

The [short run](../benchmarks/pilot-rotation-macos.json) used a Git archive
of `6d4b7b3` and completed 49 waves in 97.422 s. **294/294** branch tips
matched the saved commits. All three servers answered after every wave.
The independent server stayed up through both managed shutdowns, including
controller loss with a two-second grace period. All eight slots returned.

| Six-writer batch | Median | 95th percentile |
| --- | ---: | ---: |
| Reserve | 431 ms | 660 ms |
| Release | 306 ms | 485 ms |
| Whole wave | 0.871 s | 1.679 s |

Writer waves used 164.7 child CPU seconds in total. The three servers
sampled 132–202 MiB combined RSS between waves. The eight worktrees
occupied 25.75 MiB by `du`. CPU pressure was flagged in 22 of 49 samples.
The short schedule checks repeated turnover, not hours of idle retention.
