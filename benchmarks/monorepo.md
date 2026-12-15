# Phase 8: mixed monorepo

The [driver](monorepo.py) builds a temporary Git repository from local
fixtures, with one protected checkout and four independent install roots:

| Root | Inputs | Verification |
| --- | --- | --- |
| `apps/coffee` | Finch Coffee, [417-package lockfile](large/package-lock.json) | Node SQLite and HTTP tests |
| `apps/desk` | Relay React client and TypeScript | Type-check the client |
| `services/api` | Relay FastAPI models and `uv.lock` | Validate a ticket using the local interpreter |
| `platform` | One npm workspace with 96 generated packages, each importing ten rule modules | Resolve linked members by package name and check every result |

A fifth writer edits the runbook and verifies its API reference without
dependencies. All five reserve distinct branches using `start --reserve-only`.
See [Phase 8.6](performance.md#command-coverage-and-monorepo) for the
comparison with parallel inspection and buffered manifest reads. The
read-only trials start without a cache.
The first wave runs scoped setup with explicit selectors. The second submits
the roles in reverse order using `--task` descriptions with file paths.
It requires the right inferred components and the same physical paths
before running the checks again. Both waves verify commits, the primary note, released
worktrees and expired tickets. No models or live databases are needed.

## Run it

Use Node 22.13+, npm, Python 3.13 and uv. Run from the Twiggle checkout:

```sh
python3 benchmarks/monorepo.py --packages 96 --trials 5 --json local-monorepo.json
```

Add `--offline` when both installers' caches are populated. For a comparison
pass a trusted Phase 6 executable, e.g. `--baseline-cli ../phase-6/twiggle`. This
uses the older CLI only for read-only inspection. Trial order alternates,
and script names must agree across both versions. `--trials` repeats
inspection, not the two writer waves.

## Results on Apple Silicon

The [integrated run](monorepo-integrated-macos.json) combined the Phase 7
scheduler and task classifier with Phase 8 discovery. It increased the
workspace to 256 linked packages, with **3,101 tracked files and 259 npm
manifests**. Compared with Phase 6 on the same fixture, median read-only
inspection fell from **3.50 s to 209 ms** across three samples per CLI.
Both found the same script names. The comparison measures discovery only;
the older CLI does not support scoped preparation.

| Five concurrent writers | Acquire all five | Whole wave | Matching dependency users |
| --- | ---: | ---: | ---: |
| Cold, explicit selectors | 2.018 s | 9.795 s | 0 of 4 |
| Warm, inferred paths | 0.494 s | 2.152 s | 4 of 4 |

The warm wave ran all checks without repeating setup. It acquired five
worktrees just under 500 ms in this sample. One pair of waves cannot
establish a latency guarantee. Reproduce with `--packages 256 --trials 3`
and the baseline flag above. Both runs used populated offline caches.
These Phase 8 acquisition samples predate the TCP listener check. The
[process lifecycle comparison](lifecycle.md) measures that check during
repeated rotation on a different fixture. Read-only `inspect` does not
sample host processes.

The [first Apple Silicon run](monorepo-macos.json) used explicit selectors
in both waves and compared `702fffd` with batched Git reads. Across five
samples each on 1,181 tracked files and 99 npm manifests, median `inspect`
fell from **1,353 ms to 197 ms**.
The five cold writers finished in 7.20 s. The warm wave took 1.68 s,
including 438 ms to acquire the five worktrees. All four dependency users
matched their previous setup. These are one cold and one warm wave on a
single machine, not a general speedup estimate. Package sources are
synthetic except for the two apps. The local workspace links stay inside
each checkout; no npm workspace snapshot is published.

## Compatibility boundary

These fixtures cover npm workspaces with one lock and separately locked
npm and uv subprojects. `--prepare-part` records a successful local setup;
it does not perform an install itself. Install hooks, hoisted directories,
cross-root path dependencies and other workspace managers need project
checks. Twiggle's generic `deps` snapshots remain for eligible single-root
npm projects. The [monorepo tests](../tests/test_monorepo.py) cover sibling
and ancestor invalidation, partial failures, symlink refusal, malformed
manifests and selectors that would escape the checkout.
