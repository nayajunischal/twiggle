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

## Reproduce

Run from the Twiggle root with populated npm and uv caches. See the
[Finch requirements](lifecycle.md#reproduce) and [Relay requirements](../examples/relay/README.md#run-locally).
Use empty directories for the controls and separate output paths:

```sh
control=$(mktemp -d)
git archive c95c79b twiggle skills/twiggle/scripts | tar -x -C "$control"
python3 benchmarks/lifecycle.py --offline --profile --waves 24 \
  --baseline-cli "$control/twiggle" --json local-rotation.json
python3 benchmarks/commands.py --offline --json local-commands.json

phase85=$(mktemp -d)
git archive a99e290 twiggle skills/twiggle/scripts | tar -x -C "$phase85"
python3 benchmarks/monorepo.py --offline --packages 256 --trials 21 \
  --baseline-cli "$phase85/twiggle" --json local-monorepo.json
python3 benchmarks/fullstack.py --offline --trials 3 --resources --json local-finch.json
python3 benchmarks/fullstack.py --offline --trials 3 --resources --large --json local-large.json
python3 benchmarks/relay.py --offline --trials 3 --compare-all --resources --json local-relay.json
python3 benchmarks/day.py --offline --waves 10 --json local-day.json
```

For a two-hour run on one clone, schedule 121 batches one minute apart:

```sh
python3 benchmarks/lifecycle.py --offline --profile --waves 121 \
  --interval 60 --json local-soak.json
```

The interval is between scheduled starts, not an extra delay after each
wave. Three previews stay up between batches. The `.partial` checkpoint
contains completed waves only. The final JSON is written after shutdown,
branch preservation and cleanup succeed. This is paced activity rather
than continuous CPU saturation. The powered-on Mac also ran other work,
including this paced workload during parts of the shorter comparisons.
