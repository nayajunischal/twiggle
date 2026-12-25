# Phase 8.5: process ownership under sustained rotation

The [driver](lifecycle.py) keeps three real [Finch](../examples/finch/)
servers online in a disposable clone. One starts directly in the protected
primary checkout. Two start on separate pool leases. The current driver
checks pressure at startup and uses `run --level preview --services none`;
the historical driver used `run --live`.
Six additional writers repeatedly fill the rest of the eight-slot pool.
For the later comparison with command traces and high-percentile timings,
see [Phase 8.6](performance.md). The historical control below lacks
`--timings`, so run it without `--profile`.

## Results on Apple Silicon

The [offline run](lifecycle-macos.json) preserved **120 of 120 writer
branches** and every primary note across 20 waves. All three servers
answered HTTP requests after every wave. `status` correctly attributed
the two managed listeners and left the primary listener unowned.

| Per-wave median, six writers | Serial checks (`cbacab6`) | Overlapping checks |
| --- | ---: | ---: |
| Acquire all six | 1,133 ms | 846 ms |
| Release all six | 545 ms | 646 ms |
| Full wave, including edits and commits | 1.919 s | 1.806 s |
| Host child CPU | 4.934 s | 5.000 s |

Both versions check for listeners. The comparison isolates the cost
of running that scan after Git validation versus overlapping the two.
Acquisition was faster in nine of ten pairs, with a **25% lower median**.
Release was slower at the median. The slowest release took 8.03 s in
the overlapping run, versus 2.50 s in the serial run. The 500 ms warm
acquisition target was missed. CPU and memory pressure were present at
all 20 observations. These ten alternating pairs on one busy machine
do not establish a general speedup or a CPU saving.

The three Node processes together sampled **108–167 MiB RSS** (125 MiB
median). `ps` showed 0.0% CPU at the idle sample points. This excludes the
CLI, guardians, other tools and workers; it is not peak memory or CPU during
the requests. The eight pool directories occupied **25.75 MiB** according
to `du`, counting any shared blocks in each checkout. The primary checkout,
registry and package cache are outside that total.

## Shutdown checks

1. Request `stop` for the first managed preview. The CLI must return a
   cancellation status even though Finch handles `SIGTERM` gracefully.
2. Terminate only the second preview's controlling CLI. Keep the input
   pipe open so EOF cannot stop the app. After a two-second grace period,
   the app and guardian closed their output in **2.19 s**. Both leases
   remained available for explicit release.
3. Verify the independent server still answers HTTP. The harness closes
   its own input pipe only after the managed checks finish. Assert all
   eight slots are available, every saved commit is reachable, and no
   launch directories, private tickets, visible listeners or live permits
   remain in the clone.

The exercise exposed two failures during development. Concurrent Git
registration could encounter a partially written `commondir` after branch
creation. New worktrees now serialize registration and populate files
outside that lock. Finch's `--until-eof` mode also kept stdin active after
`SIGTERM` and could close SQLite twice. Its shutdown handler now pauses
stdin and closes a listening server once.

See the [process tests](../tests/test_processes.py) for wrapper processes,
mixed ownership within one directory, scanner failures, borrowed checkouts
and loss of the guardian itself. The [Relay recovery probe](services.md#isolation-and-recovery)
also checks automatic cleanup of PostgreSQL and Redis data.

## Reproduce

Use Git 2.36+, Python 3.9+, Node 22.13+, npm, `lsof`, `ps` and `du`.
From the Twiggle root:

```sh
python3 benchmarks/lifecycle.py --waves 10 --json local-lifecycle.json
```

Add `--offline` when npm's cache is populated. To stress an existing
branch namespace, `--extra-branches 2048` seeds 2,048 additional local
branches on the fixture commit and disables automatic Git maintenance
in the disposable clone. The driver checks that the seeded refs are
still loose files and verifies all of their names and commit IDs
separately from the measured writer branches.

For the eight-hour schedule and the separate guarded five-writer
comparison, see the [macOS launcher and evidence checks](../docs/pilot.md#repeatable-endurance-check).
The [completed eight-hour run](../docs/pilot.md#eight-hour-result) used
the frozen `aac7a5d` driver. The diagram shows the current launcher.

```mermaid
flowchart TD
    archive["Freeze one Git revision"] --> gate{"Initial headroom?"}
    gate -->|No| wait{"Within start window?"}
    wait -->|Yes| gate
    wait -->|No| defer["Deferred"]
    gate -->|Yes| run["One offline fixture"]
    run -->|Pressure at setup or launch| defer
    run -->|Paced waves| checkpoint["Atomic checkpoint: commit map and samples"]
    checkpoint -->|More waves| run
    checkpoint -->|Final wave| verify["Check both shutdown paths, branch tips and pool"]
    run -->|Five writers| compare["Three paired trials and two resource passes"]
    verify --> final["Validate final report and record completion"]
    compare --> final
    final --> read["Read state and final JSON against frozen schedule"]
    read -->|Day only| day["49 waves, 600 s apart, at least 8 h, 294 branches, 8 free slots"]
```

To repeat the paired run, extract the serial version into an empty
temporary directory:

```sh
baseline=$(mktemp -d)
git archive cbacab6 twiggle skills/twiggle/scripts | tar -x -C "$baseline"
python3 benchmarks/lifecycle.py --offline --waves 10 \
  --baseline-cli "$baseline/twiggle" --json local-paired.json
```

The current CLI prepares the pool and supervises the previews throughout.
Each client runs ten timed waves, alternating which version goes first.
Every wave reserves six distinct warm paths with `start --reserve-only`,
commits one note per writer and releases all six. The dashboard sample,
HTTP checks, initial npm and Git setup, final shutdown, and disk walk are
outside those timings. `child_cpu_s` counts reaped child processes in each
wave. This is a repeated burst test with scripted sessions, not an
overnight run or a model-inference benchmark.
