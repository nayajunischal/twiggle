# Phase 8.6: where Twiggle spends time

On this Apple Silicon Mac, six writers acquired warm slots **28% faster**
and released them **18% faster** at the median than the instrumented Phase
8.5 control. All 288 writer commits survived, and all eight slots came back.
These results cover Git coordination on a busy host. Setup, live commands
and multi-service workloads have different costs.

## Six writers and three servers

[Raw paired results](performance-rotation-macos.json) · [Driver](lifecycle.py)
· [Fixture and shutdown checks](lifecycle.md)

The control, `c95c79b`, adds `--timings` to Phase 8.5 (`a99e290`) without
the optimizations. The candidate is `6074309`. Each ran 24 waves of six
`start --reserve-only` calls, six edits and commits, and six releases. The
order flipped every pair. Two managed Finch previews and one independently
started server answered HTTP after every wave. CPU and memory pressure
were flagged at all 48 samples. No disk pressure was detected.

| Six-writer batch | Control p50 | Phase 8.6 p50 | Control p95 | Phase 8.6 p95 | Control max | Phase 8.6 max |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Acquire (ms) | 1,072 | 774 | 1,820 | 1,490 | 3,984 | 2,228 |
| Release (ms) | 732 | 602 | 1,658 | 820 | 1,822 | 1,271 |
| Full wave (s) | 2.255 | 1.600 | 3.652 | 3.305 | 6.125 | 3.646 |
| Host child CPU (s) | 5.880 | 4.721 | 6.345 | 5.243 | 6.353 | 5.948 |

The candidate won 19 of 24 pairs on acquisition, 19 on release, 20 on
elapsed wave time and all 24 on child CPU. Full wave time includes the
edits and commits. The dashboard, HTTP probes, pool setup and shutdown
checks are outside each wave. `stop` cancelled one managed command; losing
the other controller with a two-second grace closed its output in 2.125 s.
The independent server was still responsive.

| Individual commands, 144 of each per version | p50 | p95 | p99 |
| --- | ---: | ---: | ---: |
| Control acquire | 1,041 ms | 1,793 ms | 3,958 ms |
| Phase 8.6 acquire | 736 ms | 1,448 ms | 2,125 ms |
| Control release | 688 ms | 1,613 ms | 1,814 ms |
| Phase 8.6 release | 578 ms | 801 ms | 1,218 ms |

`p50` is the median. `p95` and `p99` use the nearest rank, rounding up.
With 24 batches the batch p99 is the maximum. Individual writers in a
wave share machine conditions, so they are not independent trials.
The aspirational six-writer medians of 300 ms for acquisition and 250 ms
for release were missed.

## What changed

| Independent cost | Change | Evidence in the paired run |
| --- | --- | --- |
| Repeated Git reads | Pin an explicit base during clone discovery, look up the primary path only for allocation, use Git's exclusive branch creation and reuse checksummed input metadata by commit. | Warm acquisition dropped from 15 to 11 Git calls per writer (2,160 to 1,584). Release retained seven Git calls per writer. |
| Duplicate TCP scans | Writers already waiting in the same clone can share a fresh scan. The join point disappears **before** the probe starts. | `lsof` calls across acquisition and release dropped from 576 to 240. |
| Read-only inspection | Overlap working edits, committed discovery and inventory. Check up to four slots in parallel. | The uncached monorepo comparison below measures inspection separately. |
| CLI startup | The shell launcher avoids `dirname` and skips Python site initialization with `-S`. The guardian also uses `-S`. | The paired run measures these together with the other changes. There is no isolated startup-speed claim. |

The [ownership checks](../docs/architecture.md#allocation-and-release) still
verify the real Git registration, ownership marker, branch, file changes,
index flags, busy locks and listener decision. The cache holds one commit's
inputs, never a claim that a checkout is clean. Replacement refs bypass it.
The [regression tests](../tests/test_performance.py) cover invalidation,
colliding branch names, failed scan handoff and trace privacy.

### Follow-up: one less Git call per warm acquisition

Commit `d8d34d7` reduced work on each switch. An idle checkout must still
be detached at the recorded commit, and a ref must still preserve the work.
This version read local branch tips in the Git call checking the worktree
registration. An exact match avoided a separate `for-each-ref --contains`
walk. A moved or missing tip still triggered the reachability check.

One thread per switch overlaps the listener probe with Git validation
without loading the executor and queue machinery. The scan starts with a
refusal as its default outcome. Manifest discovery also asks `cat-file`
to buffer output across the batch.

The [profiled comparison](performance-followup-macos.json) alternated 24
pairs against `65f048d`, the preceding 8.6 CLI. Each warm acquisition used
10 Git calls instead of 11. Releases still used seven. Memory pressure
was flagged throughout, with no CPU or disk pressure flagged. An
[unprofiled comparison](performance-untraced-macos.json) ran another 24
pairs against unmodified Phase 8.5 (`a99e290`). All 576 commits across
the two experiments survived. Here and below, each time is for six writers.

| Control → `d8d34d7` | Acquire p50 | Release p50 | Release p95 | Wave p50 | Child CPU p50 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Previous 8.6, traced | 453 → 420 ms | 378 → 340 ms | 448 → 411 ms | 0.992 → 0.911 s | 3.946 → 3.551 s |
| Phase 8.5, untraced | 550 → 428 ms | 386 → 351 ms | 516 → 602 ms | 1.056 → 0.925 s | 4.997 → 3.601 s |

Both comparisons showed lower child CPU in every pair. The second run
had faster releases in 19 pairs but **slower p95 release**. In that run
memory pressure was flagged in every sample and CPU pressure in 11 of
48. Compare within a row: the difference between rows does not isolate
tracing overhead.

### Long-lived clones

Resolving every local tip still scales with the number of branches.
`af4f7de` now asks only for the recorded branch's full name and object
ID along with the worktree registration. Git can resolve even a name
starting with `refs/heads/` to a tag if that branch has disappeared.
Only an exact match on **both** fields takes the shortcut. Otherwise
Twiggle verifies the registration independently and checks reachability.
The [regression test](../tests/test_performance.py) covers packed refs,
a misleading tag, a missing branch and a remote descendant.

## Investigating slow releases

The original [8.03 s release](lifecycle-macos.json) had no child timings.
Its cause cannot be recovered from the aggregate sample. The new driver
records the slowest command per phase and client in `slowest`, including
its wall time and [event timeline](../docs/cli.md#command-timings).

In the 24-pair run the slowest Phase 8.6 release spent 845 ms inside
the measured body and another 404 ms outside it. `xcrun` took 162 ms;
the seven Git commands took about 620 ms combined. The two `lsof` probes
overlapped those Git reads. No individual `flock` call exceeded 0.08 ms
in that trace. This does not measure all scheduling delays or retry waits.

An [exploratory four-pair run](performance-exploratory-macos.json) during
development went the other way: candidate median release was 1,671 ms
versus 849 ms, and acquisition was 3,472 ms versus 1,068 ms. Its worst
candidate release spent 1.34 s outside the timed body and 756 ms on one
`git rev-parse`. The short run was under variable load while development
continued. It is excluded from the fixed-revision comparison. Neither run
reproduced the original eight seconds. Startup and Git process latency
are worth investigating before changing registry locking or adding a daemon.

## Command coverage and monorepo

The [command exercise](commands.py) ran every top-level command on disposable
Finch. The [traces](performance-commands-macos.json) include 19 invocations,
with separate records for both `services` operations and releases by lease
and ticket. The median difference between external wall time and the CLI
body was 101 ms. It includes process creation, imports, argument parsing,
reporting and exit. These are single samples of different commands.
`resume` uses a local stand-in, `services hold` closes immediately without
engines and `run` includes waiting for `status` and `stop`. No model or
desktop client was launched.

The [monorepo run](performance-monorepo-macos.json) alternated 21 uncached
inspections per version on 3,101 tracked files and 259 npm manifests.
Phase 8.6 was quicker in 16 pairs. The median improved from 287 to 258 ms,
but p95 rose from 664 to 938 ms and the maximum from 1.21 to 1.83 s. The
100 ms target was missed. Both found the same scripts. The two five-writer
waves took 12.22 and 4.81 s, with all four dependency users reclaiming
their matching paths in the second wave. These trials compare inspection
against unmodified Phase 8.5, not against the older Phase 6 baseline in
the [original monorepo experiment](monorepo.md).

The [31-pair rerun](performance-inspection-macos.json) on the same fixture
compared `d8d34d7` with `a99e290`. Median inspection fell from 190 to
164 ms and p95 from 296 to 272 ms. Phase 8.6 was faster in 30 pairs but
still missed 100 ms. Both discovered the same scripts. The cold and warm
waves took 9.07 and 2.11 s, with all four warm setup matches. Neither
version creates slots during inspection, so the later change to idle
slot validation does not participate in this measurement.

## Does the coordination cost pay off?

The following comparisons use Phase 8.6 with timing traces **off**. Each
strategy starts with an empty pool and populated offline package caches.
Elapsed and CPU columns are medians of three trials per strategy. Resource
columns come from a separate pass, so sampling and disk walks do not
inflate those timings. The scripted writers perform real setup, edits,
commits, checks and teardown. They do not measure model inference.

### Finch: five writers, three waves, two live previews

[67 packages](performance-finch-macos.json) · [417 packages](performance-large-macos.json)
· [Workload and resource methodology](README.md)

| Fixture and approach | 15 tasks | Child CPU | Warm wave | Peak child RSS | APFS dependencies |
| --- | ---: | ---: | ---: | ---: | ---: |
| 67 packages, fresh Git | 10.54 s | 23.64 s | 2.83 s | 510 MiB | 50 MiB |
| 67 packages, Twiggle | 10.08 s | 23.23 s | 2.99 s | 351 MiB | 13 MiB |
| 417 packages, fresh Git | 29.79 s | 87.25 s | 10.04 s | 1,204 MiB | 466 MiB |
| 417 packages, Twiggle | 10.93 s | 25.37 s | 2.46 s | 450 MiB | 116 MiB |

Each Twiggle trial used five directories, one install, three private
restores and eight in-place reuses. Fresh Git used 15 directories and 12
installs. The large fixture saved **63% elapsed time and 71% child CPU**.
The small fixture saved just 0.46 s at the median and its median warm wave
was slower. The small-fixture totals overlap across trials. Warm time is
the median of waves two and three across all runs. APFS allocation is the
largest sample after deduplicating fully shared files. A release keeps
reusable files; fresh Git removes each worktree.

### Relay: five writers, two waves, three live commands

[Five-strategy results](performance-relay-macos.json) · [Assignments](relay.md#five-simultaneous-assignments)
· [Engine lifetimes](services.md)

| Approach | 10 tasks | Child CPU | Starts | Peak child RSS | Container memory, wave 2 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Fresh Git + Compose | 22.12 s | 31.18 s | 8 | 575 MiB | 203 MiB |
| Manual role pool + Compose | 17.75 s | 21.55 s | 8 | 583 MiB | 205 MiB |
| Twiggle + Compose | 17.96 s | 27.99 s | 8 | 715 MiB | 203 MiB |
| Twiggle + overlapping engines | 17.72 s | 28.30 s | 4 | 658 MiB | 115 MiB |
| Twiggle + batch hold | 16.05 s | 26.93 s | 2 | 711 MiB | 182 MiB |

The batch hold had the lowest median elapsed time: **27% below fresh Git**
and **10% below the manual pool**. The manual pool had the lowest host
child CPU and used less peak host RSS than any Twiggle strategy. Sharing
only while commands overlapped had the lowest second-wave container
memory. The engine samples are cgroup readings at verification, not peak
Docker VM usage. Host RSS can double-count shared pages and host child
CPU excludes the Docker engine. All five strategies used 285–290 MiB of
dependency allocation in their separate resource runs.

Every pooled strategy avoided new npm installs and Python environments in
the second wave. The manual pool already knew the repeating role-to-path
mapping. Twiggle chose paths and enforced lease, process and cleanup checks.
The small difference between manual and overlapping elapsed times is not
evidence that either is consistently faster.

### Ten bursts with interruptions and a queue

The [compressed day](performance-day-macos.json) preserved **60/60
branches**, returned all six slots and completed ten queued checks. It
took 88.64 s including a 15.10 s idle gap, with 54 reuses, 43 of 45 warm
component hits and four container starts. Warm medians were 389 ms to
acquire six slots, 1.59 s for startup and 2.01 s for a queued check including
release. Peak sampled child RSS was 739 MiB; container memory ranged from
115 to 138 MiB. The [seeded faults](day.md#workload) exercised interrupted
writers, conflicting migrations and lockfile changes.

Only memory pressure was flagged in these ten samples. The paired
three-server rotation saw CPU **and** memory pressure. The 389 ms and
774 ms medians describe different workloads and host conditions. The
historical Phase 7 run is also a separate observation, not a paired control.

## Reproduce

Run from the Twiggle root with populated npm and uv caches. See the
[Finch requirements](lifecycle.md#reproduce) and [Relay requirements](../examples/relay/README.md#run-locally).
Extract the measured versions to temporary directories so the working
checkout and its branch stay in place. `ac20a41` adds the command and
five-way Relay drivers to `6074309` with the same CLI and lifecycle driver.

```sh
tmp=$(mktemp -d)
for rev in a99e290 c95c79b 65f048d ac20a41 d8d34d7 af4f7de; do
  mkdir "$tmp/$rev"
  git archive "$rev" twiggle skills/twiggle/scripts benchmarks examples | tar -x -C "$tmp/$rev"
done
initial="$tmp/ac20a41/benchmarks"
followup="$tmp/d8d34d7/benchmarks"
final="$tmp/af4f7de/benchmarks"

python3 "$initial/lifecycle.py" --offline --profile --waves 24 \
  --baseline-cli "$tmp/c95c79b/twiggle" --json local-rotation.json
python3 "$initial/commands.py" --offline --json local-commands.json
python3 "$initial/monorepo.py" --offline --packages 256 --trials 21 \
  --baseline-cli "$tmp/a99e290/twiggle" --json local-monorepo.json
python3 "$initial/fullstack.py" --offline --trials 3 --resources --json local-finch.json
python3 "$initial/fullstack.py" --offline --trials 3 --resources --large --json local-large.json
python3 "$initial/relay.py" --offline --trials 3 --compare-all --resources --json local-relay.json
python3 "$initial/day.py" --offline --waves 10 --json local-day.json

python3 "$followup/lifecycle.py" --offline --profile --waves 24 \
  --baseline-cli "$tmp/65f048d/twiggle" --json local-followup.json
python3 "$followup/lifecycle.py" --offline --waves 24 \
  --baseline-cli "$tmp/a99e290/twiggle" --json local-untraced.json
python3 "$followup/monorepo.py" --offline --packages 256 --trials 31 \
  --baseline-cli "$tmp/a99e290/twiggle" --json local-inspection.json
python3 "$final/lifecycle.py" --offline --waves 24 \
  --baseline-cli "$tmp/a99e290/twiggle" --json local-final.json
python3 "$final/lifecycle.py" --offline --profile --waves 12 --extra-branches 2048 \
  --baseline-cli "$tmp/d8d34d7/twiggle" --json local-branches.json
```

For a two-hour run on one clone, schedule 121 batches one minute apart:

```sh
python3 "$initial/lifecycle.py" --offline --profile --waves 121 \
  --interval 60 --json local-soak.json
```

The interval is between scheduled starts, not an extra delay after each
wave. Three previews stay up between batches. The `.partial` checkpoint
contains completed waves only. The final JSON is written after shutdown,
branch preservation and cleanup succeed. This is paced activity rather
than continuous CPU saturation. The powered-on Mac also ran other work,
including this paced workload during parts of the shorter comparisons.
