# Phase 6: sharing PostgreSQL and Redis

The [Phase 5 comparison](relay.md#dependency-matching-results) eliminated
repeated installs but spent most of the warm wave starting and stopping
services. This experiment keeps the worktree allocator fixed and changes
how [Relay](../examples/relay/) obtains its databases and queues.
For the five-strategy run with live supervision and checkout guards,
see [Phase 8.6](performance.md).

## Results on Apple Silicon

**Sharing during overlapping commands reduced median time for ten tasks
by 15%. Holding the engines for both waves reduced it by 18%.** These are
relative to the Compose control measured alongside them, using the same
Twiggle checkout and Docker images. The [raw run](relay-services-macos.json)
includes three trials of two five-task waves and one separate resource pass
per strategy on macOS arm64, Docker 29.8.2 and Compose 5.5.0.

| Engine lifetime | First wave | Second wave | Ten tasks | Startup | Teardown | Host child CPU | Container starts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Separate Compose projects | 12.37 s | 8.02 s | 19.57 s | 9.41 s | 3.60 s | 30.84 s | 8 |
| Share while in use | 9.44 s | 7.24 s | 16.65 s | 7.53 s | 3.86 s | 27.54 s | 4 |
| Hold across the batch | 10.16 s | 5.86 s | 16.02 s | 6.61 s | 3.62 s | 28.66 s | 2 |

Each column is an independent median. Startup, teardown, CPU and starts
cover both waves. Every strategy reused five worktrees with **zero npm
installs and zero new virtual environments** in every second wave.
Held engines cut median second-wave startup from 3.65 s to 1.88 s. Teardown
did not improve: the worker and servers still need to exit and each launch
must retire its private data.

| Second-wave resource sample | Peak host child RSS | Container memory at check | Container CPU to check | Dependency allocation (APFS) |
| --- | ---: | ---: | ---: | ---: |
| Separate Compose projects | 651 MiB | 207 MiB | 2.43 s | 290 MiB |
| Share while in use | 586 MiB | 136 MiB | 0.90 s | 290 MiB |
| Hold across the batch | 542 MiB | 116 MiB | 0.51 s | 285 MiB |

The held pair used 44% less container memory at the second check. This
is one sample per strategy. The hold also keeps two containers resident
between waves. Ten-task times ranged from 18.99–23.30 s for Compose,
16.36–20.07 s for overlapping use and 14.75–18.82 s for a hold. The
0.63 s median advantage of holding over sharing on overlap is smaller
than the trial variation. Use automatic last-user removal for sporadic
work and consider a hold for a known sequence of runs.

## Reproduce

Use the [Relay prerequisites](relay.md#reproduce) and a Docker Unix socket
on the same machine. From the Twiggle root:

```sh
docker pull postgres:17-bookworm
docker pull redis:7-alpine
python3 benchmarks/relay_checks.py --shared
python3 benchmarks/relay.py --compare-services --trials 3 --waves 2 --resources --json services-local.json
```

Add `--offline` to both Python commands to require populated npm and uv
caches even during setup. Docker images must be local. No model calls are
needed. The drivers create disposable clones with synthetic tickets.

## What is held constant?

The [driver](relay.py) rotates three strategies across trials. Each starts
with a fresh repository, then repeats [the same five assignments](relay.md#five-simultaneous-assignments)
in the second wave. Every strategy uses Twiggle's real `start --reserve-only`,
component-aware preparation, three live permits, two HTTP previews and
`release`. The UI build and docs check overlap service startup. The
full-stack timing always includes a real Celery readiness job. A migration
adds a second SQL file in just one branch. The other two databases must
still report schema one and independent ticket updates.

| Mode in JSON | Engine lifetime | Data lifetime |
| --- | --- | --- |
| `twiggle` | Phase 5 control: three Compose projects, each with PostgreSQL. One also has Redis. | One launch |
| `shared` | `--services postgres` for API and migration, `--services postgres,redis` for full. Remove each engine on last exit. | One launch |
| `held` | Same shared requests under a foreground `services hold`. Keep empty engines between waves and verify the same container IDs. | One launch |

`total_s` covers acquisition through release. The held variant charges
holder launch to the first wave and final shutdown to the last, including
the holder's reaped CPU time. `containers` counts concurrent instances;
`containers_started` counts newly seen IDs. Integrity checks after release
are outside the timer. The drivers check the primary branch and private
note, every task commit, outstanding leases, live permits, service journals
and container removal.

The separate resource pass follows the [Phase 5 measurement rules](relay.md#reading-the-numbers).
Container memory is a cgroup reading after verification, not peak machine
RAM. In the held case the second CPU sample subtracts the first, so it
includes work between samples. Host child RSS is sampled independently.
Do not add host RSS and cgroup memory or treat them as equivalent.

## Isolation and recovery

The [untimed checks](relay_checks.py) use two applications with Redis and
a migration simultaneously. One preview defers its worker until it receives
a handoff. The other waits for the worker at startup. Both must return
the correct branch's result and neither can retrieve the other's result.
Changing the requested services blocks preview reuse. A fourth live
command and release of a running stack are refused.

A separate probe kills the `run --live` CLI while the application still
owns the command lock. In Phase 8.5 its guardian starts the default
30-second grace period. Collection must leave that child running while
it holds the lock. The peer tries
to connect to its database, read and overwrite its key, publish on its
channel and clear the Redis database. All must be denied. After the
surviving child exits, collection must leave no task roles, databases, ACL
users or keys in the held engines. A second loss leaves stdin open beyond
a two-second grace period. The guardian must reclaim all task data and
release the command lock without a `services gc` call, keeping both held
engine IDs. Ending the hold must remove both containers. The suite also
checks a conflicting migration, an interrupted
writer, a changed npm lockfile and preserved commits. The Phase 6 timings
predate guardians. [Phase 8.5](lifecycle.md) measures shutdown when the
application stays alive past its grace period.

**Local result:** both `python3 benchmarks/relay_checks.py --offline` and
`python3 benchmarks/relay_checks.py --offline --shared` passed. No test
service containers remained. The phase used scripted tasks; the earlier
[signed-in validation](relay.md#untimed-isolation-and-recovery) covered
the separate Compose setup.

This tests cooperating applications with the specified local images and
configuration. It does not establish isolation from a Docker administrator
or predict the cost of production-sized datasets, migrations or long-running
workers.
