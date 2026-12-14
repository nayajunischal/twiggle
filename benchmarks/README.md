# Full-stack benchmark

How much work does Twiggle save when five agents share a clone and two need live
previews? This runs real Git, npm, Node.js and SQLite processes against
[Finch Coffee](../examples/finch/). The agents are concurrent scripted tasks;
model inference and browser rendering are outside the measurement.

## Result on Apple silicon

**Twiggle avoided 11 of 12 installs but took 2.36× as long end to end.**
These are median totals for 15 tasks per approach, over three paired trials on
macOS arm64 with Apple Git 2.54, Python 3.14.7, Node 26.14 and npm 11.21.
[Raw results for all 90 task executions](finch-macos.json).

| Per 15 tasks | Fresh Git | Twiggle |
| --- | ---: | ---: |
| Distinct worktrees created | 15 | 5 |
| npm installs | 12 | 1 |
| Dependency preparation CPU | 13.80 s | 7.09 s |
| Total child-process CPU | 20.37 s | 18.63 s |
| Acquire worktrees, elapsed | 0.24 s | 4.17 s |
| Prepare dependencies, elapsed | 3.14 s | 4.35 s |
| Commit and verify, elapsed | 1.36 s | 2.38 s |
| Release or remove, elapsed | 1.15 s | 2.93 s |
| **Total elapsed** | **5.90 s** | **13.90 s** |

The first wave paid for a snapshot and three restores. By wave three, median
dependency preparation took 0.54 s with Twiggle versus 1.03 s with fresh Git.
Across all waves, dependency CPU fell 49% and overall child CPU fell 9%.
Every trial used copy-on-write with zero regular-file copy fallbacks.

Acquisition and release explain most of the time difference. Twiggle currently
serializes checkout transitions for independent worktrees under a single registry
lock. The next experiment should time a shorter reservation step with independent
per-slot Git operations, preserving the ownership and crash-recovery checks.
The small, cached install here cannot predict the break-even point for larger apps.

## Reproduce

From the repository root, with Git 2.35+, Python 3.9+, Node.js 22.13+ and npm:

```sh
python3 benchmarks/fullstack.py --json "$TMPDIR/finch-results.json"
```

The first `npm ci` primes the local package cache outside the timer. All timed
commands run with npm offline. Pass `--offline` to prohibit downloads during
priming as well. For a shorter run use `--trials 1 --waves 2`.

## Workload

Each trial starts a separate, disposable Git repository for each approach.
The default runs three paired trials, alternating which approach runs first.
Each repository handles three waves of five simultaneous reservations:

1. Create five branches from the same local `main`, leaving uncommitted notes
   in the primary checkout. Require five distinct worktree paths.
2. Prepare dependencies for four tasks in parallel. The fifth needs only Node.
3. Each task changes the title of the frontend and commits it on its own branch.
4. Two live previews bind OS-assigned loopback ports with separate SQLite files.
   Check the served title, create and complete a ticket over HTTP in each app,
   then verify neither can see the other's ticket. Two other tasks run the
   validation and database tests; the last checks the browser script's syntax.
5. Close the previews, then remove the fresh worktrees or return the Twiggle
   leases. Verify that each task branch kept its commit and the primary notes
   survived. Each trial cleans up its own temporary directory.

**Fresh Git** runs `git worktree add`, `npm ci --ignore-scripts --no-audit
--no-fund` where needed, the checks directly, and `git worktree remove`.
**Twiggle** uses `acquire --base main`, `deps`, `run` or `run --live`, and
`release`. Both use the same lockfile and npm cache. This is a comparison with
fresh worktrees, not a manually maintained pool.

## Reading the numbers

- `total_s` measures elapsed time from dispatch through release/removal, including
  coordination, commits, tests and server shutdown. It excludes trial setup,
  post-release assertions and final disposal of the temporary repository.
- `child_cpu_s` is user plus system CPU reported by `getrusage(RUSAGE_CHILDREN)`,
  excluding the benchmark driver. Parallel CPU time can exceed elapsed time.
- `deps_s` and `deps_cpu_s` cover only dependency preparation, including cache
  probes and snapshot creation. `cloned` and `copied` count regular files,
  including publication of the snapshot. `reused` counts in-place npm reuses.
  A frontend-only task can reserve an already prepared directory.
- `worktrees` counts distinct paths created across waves. Both approaches need
  five at peak. Twiggle retains its pool and one npm snapshot between waves;
  fresh Git removes each checkout. File clone counts do not measure physical
  disk savings, and this benchmark does not measure peak memory.
- The summary is the median of each metric's per-trial totals. Stage medians
  need not add up to the median end-to-end time.
