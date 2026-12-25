# Full-stack benchmark

For React, FastAPI, PostgreSQL, Redis, Celery and Docker Compose, see
[Phase 5: multi-service validation](relay.md). It adds a manually reused
pool to the comparison and measures service startup and teardown separately.
[Phase 6: shared service engines](services.md) holds workspace allocation
constant and measures how much a shared PostgreSQL and Redis pair saves.
[Phase 7: compressed development day](day.md) adds six concurrent writers,
queued live checks, seeded interruptions, idle expiry and recovery.
[Phase 8: mixed monorepo](monorepo.md) measures inspection and targeted
setup across independently locked npm, npm workspace and uv projects.
[Phase 8.5: process lifecycle](lifecycle.md) rotates six writers while
two managed previews and one independent Finch server stay online. It
times listener checks, tests controller loss and verifies shutdown scope.
[Phase 8.6: performance engineering](performance.md) compares batch and
per-writer percentiles, counts child processes, checks [large branch
namespaces](performance.md#long-lived-clones), measures [two hours of
activity](performance.md#two-hours-of-paced-activity) and revisits the earlier
workloads with process safeguards enabled. The [reproduction commands](performance.md#reproduce)
use Git archives so the checkout stays on its current branch.
[Phase 8.7](#ordinary-chat-validation) tests a different question: can a
normal coding prompt use the pool from a chat that started on `main`?
[Phase 9](../docs/pilot.md) covers mixed setup, chat-bound previews and a
[five-writer comparison](../docs/pilot.md#guarded-comparison-and-source-only-control)
using the large Finch fixture with session tickets. The
[endurance check](../docs/pilot.md#repeatable-endurance-check) runs
the same 49 waves on a compressed or eight-hour schedule. Use
`python3 benchmarks/endurance.py --report DIRECTORY` to check a
macOS launcher run without starting a new job. `--five` schedules the
[guarded five-writer comparison](../docs/pilot.md#guarded-comparison-and-source-only-control)
instead of an endurance run.

How much work does Twiggle save when five agents share a clone and two need live
previews? This runs real Git, npm, Node.js and SQLite processes against
[Finch Coffee](../examples/finch/). The agents are concurrent scripted tasks;
model inference and browser rendering are outside the timing measurements.

The [guarded run at `2d81657`](pilot-guarded-five-macos.json) completed
18 timed waves and six resource waves, preparing up to two worktrees
at once. Median time for 15 tasks fell from 43.353 s to 12.146 s including
waits, or from 23.620 s to 12.146 s after subtracting each trial's explicit
pauses. All waits fell on Git. See the [comparison and reproduction command](../docs/pilot.md#guarded-comparison-and-source-only-control)
for CPU, RAM, disk and the source-only case where Git was faster.

The [eight-hour report at `aac7a5d`](pilot-day-macos.json) covers 49 waves
of six writers, two managed previews and one independent server. All 294
commits survived and all eight slots returned. See [measured latency,
pressure and shutdown](../docs/pilot.md#eight-hour-result).

## Locked dependency refresh

Run `python3 -EBS benchmarks/sync.py pnpm uv yarn poetry` with the
[supported tools](../docs/cli.md#refresh-a-locked-root-after-a-pull).
The benchmark warms two disposable worktrees, then alternates the order
of a clean locked installation and `sync --incremental` for the same change.
Each worktree has 53 packages. One is added, one removed and one changes
version. Both paths check the installed inventory and Git status.

Median wall time on macOS over three pairs, including the private backup,
manager and verification steps, using only local tarballs and wheels:

| Tool | Clean | Incremental | Median changed file bytes, clean / incremental |
| --- | ---: | ---: | ---: |
| pnpm 10.27.0 | 1.567 s | 1.526 s | 6,578,889 / 23,099 |
| uv 0.12.15 | 0.800 s | 0.788 s | 6,653,160 / 2,182 |
| Yarn 4.17.1 | 1.318 s | 1.321 s | 6,599,926 / 44,150 |
| Poetry 2.4.3 | 6.309 s | 5.245 s | 12,844,905 / 3,659,045 |

The byte counts sum regular files with a new path, inode, size or change
time in the resulting installation. Each path also held the old environment
for recovery (6.6–16.5 MB logical size). Copy-on-write, caches and compression
affect physical disk writes. The benchmark doesn't measure those or network
traffic. These small synthetic projects showed little consistent time savings
outside Poetry. In-place refresh remains opt-in.

### Replay public lockfile updates

* `flask`: [Pallets Flask dependency update](https://github.com/pallets/flask/commit/ff6fa22f4d961a28567db11430208b964620f511).
  The lock changes version selections for 31 names across all platforms and groups.
* `fastapi`: [Astral's uv Docker example](https://github.com/astral-sh/uv-docker-example/commit/694c26ad90e4cee1d42f4575dc850a4ae056828b).
  The smaller lock change adds three names and updates FastAPI, Starlette and
  python-dotenv. FastAPI's own repository needs a source build for `jieba`,
  which the wheel-only policy excludes.
* `commander`: [Commander.js dependency update](https://github.com/tj/commander.js/commit/84effd133d1b08b9d5af36545d7a0175ddb37f25).
  npm must skip both stale slots and install into fresh worktrees even with
  `--incremental`. This case checks the fallback and exact reuse.

Use **uv 0.14.0** for this replay. The cache warm-up needs network access.
The historical results below used uv 0.12.15. Keep that version offline
because of a [TLS advisory](https://github.com/astral-sh/uv/security/advisories/GHSA-hq85-5cpj-mr62).

You'll also need Python 3.11+ for the runner, a local Python 3.13 interpreter
for the uv environments, Git, curl, Node and npm. Choose an unused output path:

```sh
python3 -EBS benchmarks/sync_replay.py flask fastapi commander --rounds 3 --report /path/to/results.json
```

The script downloads the root manifest and lockfile for each commit and its
parent, verifies their pinned digests, and warms a temporary package cache.
It disables install scripts and source builds. All measured commands use the
package managers' offline modes.

Each round prepares two disposable worktrees at the parent revision, releases
them, commits the updated inputs to the fixture's `main`, then requests two
new tasks. The candidate uses `--incremental`; its independent reference uses
the default locked setup. Their order alternates. Both must verify, leave Git
clean and pass the guarded command check. An immediate repeat must report
`reused` without rewriting dependency files. The timer covers the complete
sync invocation, including backup, verification and cleanup. Acquisition,
release and independent file comparisons are outside it.

The comparison hashes `node_modules` or Python `site-packages` and compares
link targets. Python bytecode, `RECORD` and `uv_cache.json` are excluded because
installation paths and metadata can differ. The fixture runs no upstream
application code or test suites. It exercises the root dependency inputs
in isolation; a full checkout may also have nested projects or custom settings.

**[macOS results](sync-replay-macos.json)** — three pairs per update, uv
0.12.15 with Python 3.13 and npm 11.21.3. All nine comparisons passed.
Numbers are medians. The last column shows sampled disk writes in MiB.

| Project | Installed packages | Clean | With `--incremental` | Exact reuse | Writes: clean / candidate |
| --- | ---: | ---: | ---: | ---: | ---: |
| Flask | 46 | 7.882 s | 9.251 s | 0.829 s | 197.18 / 187.84 |
| Astral FastAPI example | 42 | 1.376 s | 0.976 s | 0.560 s | 63.40 / 2.05 |
| Commander.js | 215 | 2.408 s | 2.409 s (clean fallback) | 1.480 s | 103.51 / 103.39 |

The smaller uv update changed 1.58 MiB of installed files and saved 29% of
elapsed time. Flask's update changed 166.41 MiB out of 174.08 MiB and took
17% longer than a clean setup. Both uv paths kept the old tree for recovery:
58.53 MiB for the example and 195.58 MiB for Flask, measured as logical file
sizes. APFS can share physical storage. The macOS sampler reads descendant
process I/O counters every 10 ms. It can miss short processes and final
writes, so these are estimates. Package downloads were disabled during
timing; network traffic was not independently metered.

Exact reuse changed zero dependency files in every round. Keep in-place
refresh opt-in: the two uv updates favored different strategies, and npm
only exercised the fallback. These results don't establish a threshold for
automatic selection or measure pnpm, Yarn or Poetry on upstream projects.

### Can the dependency graph predict the faster setup?

**Keep `--incremental` opt-in.** The same cutoff missed two Werkzeug
updates by more than three seconds each. Flask favored clean setup at 47%
changed packages, while Werkzeug favored refresh at 51%. Moving the cutoff
alone cannot separate those cases.

The benchmark's `--predict` option scores two independent rules for uv.
Both choose refresh at or below one third and clean above it. Before either
install, the runner asks `uv sync --locked --dry-run` for the active changes
on the parent environment, using the new inputs and the usual wheel-only
flags. This is separate from `twiggle sync --dry-run`, which runs no manager.

* **Package count:** unique added, removed or replaced names divided by the
  union of old and new names. An upgrade counts once. This includes transitive
  packages selected for the interpreter and default groups.
* **Installed bytes:** share of the old distributions' recorded file sizes
  belonging to removed or replaced packages. New packages have no old size.
  This uses wheel `RECORD` sizes, without opening the files they name.

Three offline pairs per update on macOS arm64, uv 0.12.15 and Python 3.13.
The last two columns show median sync time in seconds before planning.
Every pair matched the independent clean installation. Jinja changed its
inputs without changing any selected packages.

| Update | Changed names | Old bytes affected | Clean | Refresh |
| --- | ---: | ---: | ---: | ---: |
| [Jinja](https://github.com/pallets/jinja/commit/9508c57faa) | 0/34 | 0% | 6.709 | 2.144 |
| [Astral example: Pygments](https://github.com/astral-sh/uv-docker-example/commit/ba08cd65bf) | 1/39 | 7.3% | 1.359 | 1.212 |
| [MarkupSafe](https://github.com/pallets/markupsafe/commit/4e111271b1) | 9/33 | 81.5% | 7.781 | 4.236 |
| [Werkzeug](https://github.com/pallets/werkzeug/commit/009eb52426) | 13/39 | 38.8% | 8.003 | 2.777 |
| [Werkzeug: watchdog](https://github.com/pallets/werkzeug/commit/143dae88a4) | 17/39 | 74.3% | 7.912 | 4.364 |
| [Flask: dev](https://github.com/pallets/flask/commit/954f5684e4) | 21/45 | 95.3% | 7.666 | 9.030 |
| [Werkzeug: dev](https://github.com/pallets/werkzeug/commit/4179e9ec57) | 20/39 | 83.2% | 8.756 | 4.680 |
| [MarkupSafe: broad update](https://github.com/pallets/markupsafe/commit/f02a96e52e) | 31/34 | 99.9% | 7.681 | 9.113 |

The package rule chose the faster path for 6/8 updates (18/24 pairs);
the byte rule for 4/8 (12/24). Median planning costs were 26 ms and 35 ms.
Adding each prediction's cost to the selected run, then summing the eight
per-update medians, gives **42.59 s by count** and **51.43 s by bytes**.
The same sum was **37.56 s always refreshing** and **55.87 s always clean**.
These estimates reuse the measured paths. The CLI never selects by threshold.
The sample is small, uses warm caches and includes several related projects.
It doesn't justify a default for other projects, platforms or managers.

Reproduce the [first five updates](sync-selection-macos.json) and the
[three follow-ups](sync-selection-midrange-macos.json) chosen to cover the gap
between 33% and 91% changed names. Both runs used the same cutoff:

```sh
python3 -EBS benchmarks/sync_replay.py --predict jinja pygments markupsafe werkzeug markupsafe-wide --report first.json
python3 -EBS benchmarks/sync_replay.py --predict werkzeug-watchdog flask-dev werkzeug-dev --report midrange.json
```

## Linux source-only control

The first Linux reports ran the [source-only control](../docs/pilot.md#guarded-comparison-and-source-only-control)
(`fullstack.py --source-only --sessions --large`, three alternating trial
pairs, 15 tasks per trial) in a 4-core x86_64 cloud container with Git 2.43
and Python 3.13. [Before](source-five-linux-before.json) is `c00d569`;
[after](source-five-linux.json) adds the private bytecode cache and the
`/proc` listener scan with its completeness checks.

| Median per trial | Fresh Git | Twiggle before | Twiggle after |
| --- | ---: | ---: | ---: |
| Elapsed, 15 tasks | 0.306 s | 2.014 s | 1.653 s |
| Child CPU | 0.730 s | 6.270 s | 4.992 s |
| Acquire total | 0.065 s | 0.683 s | 0.561 s |
| Release total | 0.043 s | 0.646 s | 0.535 s |
| First passing check per wave | 0.068 s | 0.397 s | 0.326 s |

Fresh Git figures are from the after run. Twiggle used 18% less time and
20% less CPU. This container runs as root next to an init process whose
descriptors cannot be read and a listener with no visible owner, so every
scan fell back to `lsof`: the gain here comes mostly from the bytecode
cache. An earlier build without the completeness checks always used
`/proc` and measured 1.486 s. On a typical Linux host, where another
account owns PID 1, the `/proc` scan applies. Plain edits with no setup
still favor fresh Git worktrees by a wide margin. Setup-heavy Linux
workloads have not been measured yet.

## Portable install and upgrade

Run from a Twiggle Git checkout. The [offline rehearsal](install.py)
uses only the committed `skills/twiggle` directory, including its assets,
Python modules and OpenCode plugin. It uses a temporary home and sample
repository, without changing the installed pilot or starting a client.

```sh
python3 -EBS benchmarks/install.py
python3 -EBS benchmarks/install.py --from-revision ef630c4
```

The second command requires the older commit locally. It reserves a
workspace before replacing the skill at the same physical path, then
checks the original synthetic chat's receipt, branch, slot and path
and releases it with the new CLI. Both runs verify personal setup,
clone opt-in, `--brief`, the offline demo, removal and the primary note.

Both passed on macOS arm64 at `cd4055f` (same skill tree as `2d81657`).
Redirecting only a CLI symlink to a different install directory failed
`setup --check`: the personal links still targeted the previous version.
Use the [linked installation procedure](../docs/agent-launchers.md#updating-a-linked-installation).
The test exercises source archives, not a published package.

## Ordinary chat validation

After [personal setup](../docs/agent-launchers.md#use-an-existing-chat),
run the [chat probe](chat.py) for the clients you want to check. Each
argument uses one signed-in model request. Each client starts directly
in a different disposable primary checkout, with local routing enabled,
an untracked note and a failing greeting test. No launcher or injected
Twiggle session is involved.

```sh
python3 benchmarks/chat.py claude codex opencode
```

> Fix the typo in greeting.txt and run python3 check.py. Leave the fix
> uncommitted. Don't change the test or my notes. No installs or network requests.

| Client on macOS | Config checked | Verified result |
| --- | --- | --- |
| Codex CLI 0.175.0, `exec --sandbox workspace-write` | Yes | One reservation; corrected file and passing-test marker in the worktree. |
| OpenCode 2.4.5, `run` | Yes | One reservation; corrected file and passing-test marker in the worktree. |
| Claude Code 2.1.347, print mode | Yes | Permission signal; no reservation. Client exit 0 did not mean completion. |
| Claude Code 2.1.347, interactive retry | Yes | Loaded the skill and passed in one worktree with individual manual approvals for the local commands and file access. |

Every primary checkout retained its original branch, commit and notes.
The prompt required uncommitted changes, so each successful chat retained
its reservation until fixture teardown. The probe checks the actual file,
unchanged test, test marker and Git state. `permission_signal` is only
a text diagnostic; it can be true even when a later attempt succeeded.
The driver emits summaries and removes the fixtures. Hosts can keep their
own chat history. The command exits nonzero if any task is incomplete.
To reproduce the interactive check, open Claude Code in a disposable
clone with the same [fixture](chat.py), enable Twiggle and paste the
prompt above. Codex App was not part of this test.

The terminal was also exercised in a pseudo-terminal with five slots,
two supervised local listeners and a protected primary. The Activity
view updated after one listener stopped. Both previews were stopped and
the remaining leases released. The [terminal tests](../tests/test_dashboard.py)
cover keyboard controls, permission to change clone routing, private
lease redaction, shell restoration and redirected output.

## Lost receipt validation

The [chat recovery tests](../tests/test_chat_recovery.py) use temporary Git
repositories and synthetic host session IDs. They require no login. Run:

```sh
python3 -m unittest discover -s tests -p test_chat_recovery.py -v
```

In a separate local check of the installed CLI, five concurrent writers
ran `work --compact` with stdout discarded. Each used `current` from a
new process with the same synthetic session ID, verified the branch and
path with `check`, then released its workspace. The second wave rotated
host labels and generated new session IDs.

| Wave | Receipts recovered | Distinct directories | Directories reused | Available at end |
| --- | ---: | ---: | ---: | ---: |
| First | 5/5 | 5 | 0 | 5 |
| Second | 5/5 | 5 | 5 | 5 |

The primary checkout's uncommitted note survived both waves. Four racing
requests with **one** synthetic conversation ID produced only one
reservation in the regression suite. These results exercise the CLI
protocol; whether a particular client exports a session ID depends on
its version and shell environment.

## Yarn install-state validation

In a disposable repository, Yarn 4.17.1 installed a local dependency in a
nested workspace with the `node-modules` linker, network access disabled
and an immutable lockfile. The first synthetic chat recorded setup via
`run --prepare` and ran a Node assertion. The previous CLI refused release
for the ignored `.yarn/install-state.gz`. The updated CLI released that
same reservation. A second synthetic chat used `work --compact` without
component hints, selected the prepared slot out of three, and passed the
same assertion without reinstalling. The state file, both `node_modules`
directories and the tested dependency retained their inode, size and
modification time. All three slots ended available.

The portable regression tests use fixture files and require no Yarn binary:

```sh
python3 -m unittest discover -s tests -p test_twiggle.py -k yarn -v
```

## Python install metadata validation

In an offline, disposable Python 3.10 project, a synthetic chat recorded
`--prepare-part python` with a local editable install, generated metadata
with setuptools 84.2.1 `egg_info` and passed a test with pytest 9.0.3.
The previous CLI refused release for the ignored `src/*.egg-info/`.
While that reservation was held, a second chat requesting `--needs python`
received a different slot without a virtual environment.

The updated CLI released the original reservation. Retrying the same
request after release selected the prepared slot. The original `.venv`,
pytest executable, metadata directory and `PKG-INFO` retained their inodes.
The test passed without another install. Both checks reported `python`
in `matching_components` and `preparation_matches: false`, as expected for
partial setup. Both slots ended available.

The [component tests](../tests/test_components.py) use synthetic metadata
to cover reuse, unknown entries, links, untracked files and removal guards.

## TypeScript build info validation

In a disposable nested project, TypeScript 5.9.3 with `incremental` and
`noEmit` generated an ignored `tsconfig.tsbuildinfo`. The previous CLI
refused release. The updated CLI released the same reservation. A second
synthetic chat reused the slot with the file's inode, size and modification
time intact. The compiler passed, caught a deliberate type mismatch
(`TS2322`), then passed after the correction. The slot returned to available.

## Preflight and workspace selection

A disposable mixed project had two idle worktrees: one with a real Python
virtual environment (`venv --without-pip`, recorded with `--prepare-part
python`) and one empty. The fixture marked the prepared slot 60 seconds
older to make the previous tie-break deterministic. A synthetic Claude
chat prepared the environment. A synthetic Codex chat requested `--task
preview` without specifying components. Both versions saw the same pool.

| Check | Pilot `06ca3e4` | Combined 9.6.1 and 9.6.2 |
| --- | --- | --- |
| Selected directory | Newer empty slot | Older Python slot |
| Prepared interpreter | Absent | Same environment, no reinstall |
| Read-only prediction | Not available | Correct slot and candidate ranking |
| Additional recorded setup needed | Not estimated | Node only |

The integrated CLI reported memory pressure, two unverified service routes
and a declared shared queue. It advised `defer_live`. Preflight left the
registry byte-for-byte intact. A separate targeted Python check passed in
the existing interpreter; `pyvenv.cfg` retained its inode and modification
time. Both slots returned, no preview ran and the primary note survived.
This is a deterministic selection comparison, not a project performance claim.

The [preflight tests](../tests/test_preflight.py) also cover a split
frontend/backend setup and a full pool. The [selection tests](../tests/test_selection.py)
reproduce the age tie-break with a local virtual environment.

```sh
python3 -m unittest discover -s tests -p test_preflight.py
python3 -m unittest discover -s tests -p test_selection.py
```

## Cross-agent Python revalidation

The same disposable three-slot pool held a nested frontend install with
only a project record, an empty checkout and a real Python environment
created with `venv --without-pip`. The new CLI recorded the Python setup
under a synthetic Claude chat. A synthetic Codex shell changed only
`PYTHONUNBUFFERED`, `PIP_PROGRESS_BAR` and `UV_NO_PROGRESS`. Both CLIs
read the same registry and ran `preflight --needs python --json`.

| Measured on macOS | Pilot `591e2fa` | Combined 9.6.2.1 and 9.6.2.2 |
| --- | ---: | ---: |
| Python matches | 0 | 1 |
| Predicted slot | Project record only | Existing Python environment |
| Median wall time | 314.17 ms | 314.52 ms |
| Median child CPU | 202.27 ms | 203.03 ms |
| Maximum reported RSS | 28.08 MiB | 28.09 MiB |

One warm-up and five measured calls per CLI, alternating order. Wall time
includes process startup; CPU and peak RSS come from `wait4` for each CLI
process, not a sum of simultaneous resident memory. The small sample
illustrates selection behavior, not a latency improvement.

Adding a different `UV_PYTHON` produced zero eligible matches and `review`,
not an install recommendation. The registry remained byte-identical across
preflights. Under the output-only changes the second chat then reserved
the predicted slot and passed a targeted interpreter check without another
setup. `du -sk` reported 32 KiB for the environment before and after;
all three slots returned and the primary note survived. Older Python
records have no per-group baseline, so an old mismatch still needs review.

In a separate upgrade check, `591e2fa` created a real Python record.
The combined build reported `legacy_exact` in the original context and
`review` when only progress display changed, without rewriting the mark.
A new `uv venv --offline --no-project --no-python-downloads` environment
in the same fixture revalidated under that change and won selection.

The [offline tests](../tests/test_python_env.py) also check scoped keys,
damaged environments, changed tools and unknown settings:

```sh
python3 -m unittest discover -s tests -p test_python_env.py
```

## Legacy adoption and guarded reuse

In a disposable clone on macOS, a synthetic Claude chat using `591e2fa`
recorded a real isolated `.venv` containing a local fixture module. A
synthetic Codex chat changed only `UV_NO_PROGRESS`. Preflight on `aac7a5d`
returned `review` and `legacy context unavailable` without changing the
registry. Codex reserved the original slot and ran `adopt python` with a
script checking the interpreter prefix and importing the expected module
version. That single call took **303.9 ms wall time and 198.2 ms child CPU**,
including CLI startup.

The held record became `exact`. After release, Claude got the same slot
with `revalidated`. A guarded setup request returned `reused` without
running its deliberately failing command. The guarded dependency check
passed. `du -sk` stayed at **32 KiB**, with identical device-local file
identities and modification times for the environment, interpreter,
configuration and module. One slot returned, zero live permits, primary
note intact. This verifies an explicit baseline upgrade, not all packages
in an arbitrary installation.

[Adoption tests](../tests/test_adoption.py) cover failure and replacement;
[provisioning tests](../tests/test_provisioning.py) cover real command
locks with controlled pressure signals. A known or unknown pressure signal
blocked new setup and previews while an existing targeted test could run.
The named-service case exercised declarations only, without Docker.

### Signed-in Codex to Claude handoff

On macOS, Codex CLI 0.177.4 (`exec`, workspace-write) and Claude Code
2.1.347 (restricted print mode) each invoked a fixed fixture helper
using installed pilot `655574b`. The helper ran the [pilot sequence](../docs/pilot.md#optional-legacy-verification-without-reinstalling)
with the client's own session identity. This checks execution and
receipt recovery, not whether a model selects the right commands unaided.
The disposable clone used an ordinary `.git` directory. An initial
`--separate-git-dir` fixture reported the metadata path as the first Git
worktree and `work` refused to reserve from that checkout.

`591e2fa` seeded one isolated Python environment with a pinned local
module. Codex upgraded the legacy record with a trusted script checking
the interpreter prefix, module location, version and behavior. On the
first handoff Claude saw `review` in the Python and pyenv categories
and stopped **before reserving**. For a fresh trial, both helpers omitted
`PYTHONPATH` and `PYENV_ROOT` from their subprocess environments. This
fixture needed neither setting. No matching rule or user shell changed.

| Successful trial | Result | Helper wall | Child CPU | Max child RSS |
| --- | --- | ---: | ---: | ---: |
| Codex | `review` → `exact`, passed and released | 2.804 s | 1.618 s | 29.05 MiB |
| Claude | `exact`, guarded test passed and released | 2.162 s | 1.420 s | 28.67 MiB |

These are single observations from `current` through release and the
final receipt check, excluding model time. CPU and RSS use the helper's
`RUSAGE_CHILDREN`, not the entire host. Both clients recovered their
own chat-bound handle, reused the same slot and ran the same script
without installing. All 16 environment entries retained their identities,
sizes and modification times; regular file contents matched. Allocation
stayed at **32 KiB**. Both saw `ready` for the targeted test and `defer_live`
for a full preview with no headroom and undeclared routing. The slot
returned with zero live permits, no queue and the primary note intact.

### Automatic Python alignment

Phase 9.6.2.4 repeated the handoff on macOS with Codex CLI 0.177.4 and
Claude Code 2.1.348. Two fresh clones each had one `591e2fa` legacy record
and a local module. The previous CLI (`4784371`) used inherited settings.
In the second clone the operator ran `twiggle align set PYTHONPATH PYENV_ROOT`
**before** adoption. Both fixed helpers passed the complete client environment
to Twiggle. Codex supplied both variables and Claude supplied neither in
both trials. Only presence was recorded. The updated verifier checked that
neither name reached the child, in addition to checking the prefix, module
location, pinned version and behavior.

| CLI and host | Outcome | Helper wall | Child CPU | Max child RSS |
| --- | --- | ---: | ---: | ---: |
| `4784371` · Codex | Adopted, `exact`, released | 12.728 s | 2.145 s | 28.73 MiB |
| `4784371` · Claude | `review` for Python and pyenv; stopped before reservation | 0.326 s | 0.245 s | 28.31 MiB |
| Aligned · Codex | Adopted, `exact`, released | 1.985 s | 1.535 s | 29.59 MiB |
| Aligned · Claude | `exact`, guarded test passed, released | 2.044 s | 1.523 s | 29.67 MiB |

One observation per row, with the same helper timing boundaries as above.
The first Claude run ended at preflight. The workloads and system pressure
are not controlled for a speed comparison. The result is **one successful
handoff instead of a stop**. In the aligned clone, both clients recovered
their own bound receipts and used the same slot. There were zero installs.
All 16 environment entries kept their identities, sizes and modification
times, regular file contents matched and allocation stayed at **32 KiB**.
Both clients saw `ready` for the test and `defer_live` for the full preview
without headroom. The slot returned with no tickets, queued or live work.
The primary checkout kept its original commit and unfinished note.

For an offline reproduction of the policy, scoped setup, guarded reuse
and rollback, run `python3 -m unittest discover -s tests -p test_alignment.py`.
For a host comparison use the [pilot prompts](../docs/pilot.md#optional-python-alignment).

## Five blocked commands

The [queue driver](queue_cost.py) holds all three permit locks in a
disposable Finch repo. Five real CLIs each wait six seconds and must time
out without starting a child application. Run
`python3 benchmarks/queue_cost.py /path/to/previous/twiggle` with the
baseline checkout's launcher. The [macOS samples](pilot-queue-macos.json)
compare `14a8648` with Phase 9.6.5, alternating order for three pairs.

| Five waiters | Previous | Updated |
| --- | ---: | ---: |
| Median elapsed including timeout | 6.235 s | 6.234 s |
| Median child CPU | 1.324 s | 0.985 s |
| Median lock calls | 1,888 | 631 |
| Median pressure probes (`sysctl`) | 15 | 0 |
| Peak sampled descendant RSS | 147.38 MiB | 147.56 MiB |

Child CPU fell 26% and lock calls fell 67%. RSS was essentially flat.
The RSS sampler ran in a separate pass to exclude `ps` from CPU timing.
All five slots returned; no wait tickets or launch directories remained.
This measures contention, not foreground application memory. Once a
permit opens, the queue head still checks resource pressure and ownership.

## Routed preview validation

```sh
python3 -m unittest discover -s tests -p test_routing.py
python3 benchmarks/routed_previews.py
```

The [driver](routed_previews.py) creates a disposable clone with two
synthetic chat IDs and a shared profile. The [fixture app](routed_app.py)
reads application settings rather than Twiggle variables. Its executable
uses one settings loader for both the private check and the HTTP server.
Each launch must bind a separate loopback port, use its own SQLite job
table and cache, and ignore inherited shared defaults. Replacing the first
slot must get a fresh namespace and empty data while the peer stays online.
The driver checks both releases, final cleanup and a protected primary file.
Real pressure can defer the exercise before launch.

The [offline tests](../tests/test_routing.py) also cover PostgreSQL and
Redis mapping with synthetic credentials, a shared worker queue mismatch,
redaction and reverse-order login cleanup. These tests do not start Docker
or validate actual brokers, access controls or worker transport behavior.

On macOS the first guarded attempt deferred on memory pressure before
starting either preview. A separate offline check ran the fixture's
settings loader twice. Two SQLite job tables and same-key cache writes
remained independent, and the inherited developer database sentinel
was unchanged. The guardian test rejected a mismatched settings report
without launching the target or exposing the probe output. Two simulated
engine logins unwound in reverse order after a worker queue mismatch.

Once the host regained headroom, the guarded HTTP run passed with
two concurrent previews and a fresh replacement. Both chat workspaces
returned, the original database sentinel was intact and no launch state
remained. On this Mac it took 5.650 s (3.847 child CPU seconds); the
two running previews sampled 46,640 KiB RSS and the pool used 16 KiB.
The [native integration test](#native-service-isolation) exercises the
separate database and broker boundary.

## Native service isolation

Run the [integration driver](engine_isolation.py) with local `initdb`,
`postgres`, `psql`, `redis-server` and `redis-cli`. If PostgreSQL isn't on
`PATH`, point `--pg-bin` at the installation's binary directory:

```sh
python3 -EBS benchmarks/engine_isolation.py --pg-bin /opt/homebrew/opt/postgresql@17/bin
```

It initializes an empty cluster with password authentication and a separate
Redis process in a private temporary directory. Both listen on Unix sockets
only. No Docker, downloads, existing services, project credentials or
home-directory configuration are needed. The harness runs the actual
`Pool.provision` and `Pool.revoke` statements over these sockets. It builds
the route environment, verifies the [worker's settings](queue_worker.py)
over a private pipe and runs two one-shot worker processes concurrently.
The worker uses Redis lists on `/0` and prefixed results on `/1`.

[PostgreSQL 17.11 and Redis 8.10.1 on macOS](pilot-engines-macos.json):
four jobs completed, including a second job for the surviving peer and a
job for a fresh replacement. All 16 cross-namespace operations were denied:
database connection, cache read/write, queue push/pop, channel publish and
result read/write in both directions. The first login stopped working on
both engines. A rejected settings probe unwound both new logins without
disturbing the peer. All four namespaces were checked for leftover roles,
databases, ACL users and keys, including a queued but unconsumed job.

The run took 4.062 s, 3.265 child CPU seconds including sampling, and
71.61 MiB peak sampled child RSS. Fixture files occupied 54,968 KiB with
both initial jobs queued. This covers native engine permissions and the
fixture worker. Container management, Redis 7, Celery transport options
and a project's own settings still need their respective integration tests.

## Chat preview isolation

Run `python3 benchmarks/chat_previews.py` with a populated npm cache for
Finch. This [offline probe](chat_previews.py) uses synthetic chat IDs with
`work --compact` and `current`, real Git checkouts, two Node listeners
and per-launch SQLite files. It tests replacing one writer while another
preview stays online. See the [pilot protocol](../docs/pilot.md#96--two-isolated-live-previews)
and [fixture result](../docs/pilot.md#chat-preview-results).

## Signed-in client validation

The separate [agent session probe](agent_sessions.py) exercises installed
terminal clients with real model requests. It requires existing logins and
uses model quota. It runs against a temporary copy of Finch. Specify one
to eight clients; repeated names get distinct branches and worktrees.

```sh
python3 benchmarks/agent_sessions.py claude codex opencode claude opencode
```

The first turn reads a random marker from the leased checkout. The test
replaces the file, resumes the recorded conversation and asks for both
values. Neither value appears in the prompts. It checks the final answer,
path, branch and paused state, then releases the reservation and checks
ticket retirement and the primary checkout. The driver reports event counts
instead of printing conversations. Clients may retain their own history.

**Local result:** all five sessions passed both turns on macOS. There were
two Claude Code sessions, two OpenCode sessions and one Codex CLI session.
All five slots became available with no outstanding tickets.

| Client | Observations on initial launch and resume |
| --- | --- |
| Claude Code 2.1.346 | `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `Stop`, `SessionEnd` |
| OpenCode 2.4.5 | `prompt`, `execute.before`, plugin unload; the bridge reports these as `UserPromptSubmit`, `PreToolUse`, `PluginUnload` |
| Codex CLI 0.175.0 | Signed-in runs emitted `thread.started`. The CLI skipped unreviewed hooks. A separate isolated Codex home with reviewed test definitions and a loopback model fixture emitted the same five command events as Claude Code. |

On 16 December 2026 the two-turn probe passed again with signed-in Codex
CLI 0.177.4 on `2d81657`. It resumed the exact conversation using
`thread.started`. Both event maps were empty, so the [interactive command
hook check](../docs/agent-launchers.md#interactive-codex-checks) remains open.

The desktop launcher separately accepted the leased path and returned
success. `check` reported `external` and release was refused. The GUI folder,
in-app conversation and window closure were not verified. These checks
establish session routing, not model quality or the performance of five
simultaneous full application stacks.

## Phase 4 session validation

We ran the same workload through `start --reserve-only` and the new session
handles. Each fixture ran once on macOS with two waves of five tasks and
two simultaneous live previews per wave. These are integration checks,
not repeated estimates of launch performance.

| Fixture | Fresh Git, 10 tasks | Twiggle, 10 tasks | Twiggle first wave | Twiggle warm wave |
| --- | ---: | ---: | ---: | ---: |
| Finch, 67 packages | 3.45 s | 3.77 s | 2.25 s | 1.51 s |
| Large, 417 packages | 14.55 s | 6.34 s | 4.75 s | 1.59 s |

For each fixture Twiggle installed once, restored three private copies and
reused four directories in place. Fresh Git installed eight times. All five
slots returned to the pool after each wave, with no active previews or
session tickets left. The small fixture's first-wave cost outweighed the
warm wave's savings. The larger run overlapped the Python test suite.

```sh
python3 benchmarks/fullstack.py --offline --sessions --trials 1 --waves 2
python3 benchmarks/fullstack.py --offline --sessions --trials 1 --waves 2 --large
```

Omit `--offline` if the npm cache needs priming. The [launcher tests](../tests/test_agents.py)
exercise host processes separately using stand-ins, including an interrupted
launcher and a desktop handoff during a dependency install.

## Phase 3 results on Apple silicon

**With 417 packages, Twiggle took 64% less time than fresh Git worktrees,
including the first install. With 67 packages it took 5% more time.** Across
three paired trials, each approach handled 15 tasks per trial. These results
start with an empty pool and snapshot, and a populated npm package cache.

| Metric | Finch: fresh Git | Finch: Twiggle | Large: fresh Git | Large: Twiggle |
| --- | ---: | ---: | ---: | ---: |
| Total elapsed, 15 tasks | 5.11 s | 5.39 s | 21.32 s | 7.68 s |
| First wave, 5 tasks | 1.71 s | 2.20 s | 7.19 s | 4.52 s |
| Warm wave, 5 tasks | 1.70 s | 1.57 s | 7.07 s | 1.56 s |
| Acquire 5 worktrees, warm | 74 ms | 307 ms | 75 ms | 305 ms |
| Prepare dependencies, 15 tasks | 2.64 s | 1.84 s | 11.49 s | 4.10 s |
| Total child CPU, 15 tasks | 18.27 s | 14.82 s | 74.18 s | 19.18 s |
| Peak sampled child RSS | 512 MiB | 338 MiB | 1,332 MiB | 442 MiB |
| Peak APFS dependency allocation | 50.14 MiB | 12.54 MiB | 466.95 MiB | 116.09 MiB |
| Worktrees created | 15 | 5 | 15 | 5 |
| npm installs | 12 | 1 | 12 | 1 |

Compared with the earlier Phase 2 runs below, Twiggle's total time fell
21% on Finch and 52% on the larger fixture. The biggest change was the
first large wave, from 12.54 s to 4.52 s. Phase 3 uses a single APFS directory
clone per tree and validates the staged links before publication. All three
trials on each fixture used one install, three restores and eight in-place
reuses, with no file-copy fallback. Linux and non-cloning filesystems use
different copy paths; these timings are specific to this Mac.

**When to prewarm.** In a separate experiment Twiggle prepared four idle
workspaces before the five tasks arrived. Seeding helped if it could overlap
with other work. Starting it synchronously immediately before dispatch was
slower than letting the agents prepare dependencies in parallel.

| Median of 3 new repositories | Setup before dispatch | First wave after dispatch | Combined elapsed |
| --- | ---: | ---: | ---: |
| Finch | 2.09 s | 1.58 s | 3.67 s |
| Large | 4.78 s | 1.72 s | 6.51 s |

The warm acquisition target was 500 ms for all five reservations. The
slowest of the 12 warm waves took 315 ms to acquire them. That leaves room
to keep the CLI on demand. No persistent process was used in these trials.

The host and aggregation conventions match Phase 2. The comparisons to
Phase 2 use historical results, while the fresh Git columns are new paired
measurements. These runs predate the final tool-path and post-install branch
checks. The workload starts new previews rather than resuming existing ones.
Raw observations: [Finch, 67 packages](finch-phase3-macos.json)
and [Large, 417 packages](large-phase3-macos.json).

## Phase 2 results on Apple silicon

**Compared with fresh Git worktrees, Twiggle took 29% less time with 417
packages and 25% more time with 67 packages.** The smaller workload took
6.83 seconds with Twiggle, down 51% from the original 13.90 seconds.

| Per 15 tasks | Finch: fresh Git | Finch: Twiggle | Large: fresh Git | Large: Twiggle |
| --- | ---: | ---: | ---: | ---: |
| Total elapsed | 5.47 s | 6.83 s | 22.52 s | 15.93 s |
| First wave, elapsed | 1.83 s | 3.49 s | 7.51 s | 12.54 s |
| Warm wave, elapsed | 1.82 s | 1.68 s | 7.55 s | 1.68 s |
| Acquire all worktrees | 0.24 s | 0.94 s | 0.23 s | 0.96 s |
| Prepare dependencies | 2.88 s | 3.07 s | 12.09 s | 12.01 s |
| Commit and verify | 1.28 s | 2.17 s | 1.50 s | 2.22 s |
| Release or remove | 1.08 s | 0.68 s | 8.71 s | 0.64 s |
| Total child CPU | 19.76 s | 15.72 s | 80.44 s | 24.90 s |
| Peak sampled child RSS | 510 MiB | 330 MiB | 1,334 MiB | 438 MiB |
| Peak APFS dependency allocation | 50.14 MiB | 12.54 MiB | 467.62 MiB | 116.09 MiB |
| Worktrees created | 15 | 5 | 15 | 5 |
| npm installs | 12 | 1 | 12 | 1 |

The first wave includes installing and publishing the snapshot plus three
restores. Later waves reuse those four installations in place. With the large
tree, keeping the pool also avoids repeatedly removing thousands of files.
That cleanup difference accounts for most of the end-to-end advantage.
For the smaller fixture, two warm waves did not offset the first wave's cost.

Figures are from macOS arm64, Apple Git 2.54, Python 3.14.7, Node 26.14 and
npm 11.21. The first-wave row is the median of three first waves; the warm
row is the median of the six subsequent waves per approach. Resource figures
are maxima across three waves in a separate pass. Raw observations:
[Finch, 67 packages](finch-phase2-macos.json) · [Large, 417 packages](large-phase2-macos.json).

## Baseline before concurrent transitions

The [original Finch run](finch-macos.json) at `49b84c3` took 13.90 s for
Twiggle versus 5.90 s for fresh Git. Acquisition and release took 4.17 and
2.93 s respectively. Phase 2 moves Git operations outside the registry writer
lock, reduces process launches, and lets simultaneous snapshot readers copy
in parallel. A `--cold` hint keeps source-only tasks off prepared slots when
an unprepared slot is available.

## Reproduce

From the repository root, with Git 2.36+, Python 3.9+, Node.js 22.13+ and npm:

```sh
python3 benchmarks/fullstack.py --resources --prewarm --json finch-results.json
python3 benchmarks/fullstack.py --resources --prewarm --large --json large-results.json
```

The first `npm ci` primes the local package cache outside the timer. All timed
commands run with npm offline. Pass `--offline` to prohibit downloads during
priming as well. For a shorter run use `--trials 1 --waves 2`.

The current driver checks host pressure before priming, each setup batch
and each preview launch for either workflow. `--setup-jobs 2` prepares the
four dependency users in pairs. `--setup-jobs 1` serializes preparation.
The default is four. These limits are identical for fresh Git and Twiggle;
they never change the five writers, two previews or three other checks.
Record the setting when comparing runs. The source-only and prewarmed
variants have their own setup schedules.

With `--json PATH`, the driver atomically replaces `PATH.partial` after
each complete three-wave trial (or the requested number of waves) and
each complete resource pass. It publishes `PATH` only after the comparison
finishes, then removes the checkpoint. A deferral leaves completed trials
available for diagnosis. Use a fresh output path for the next attempt;
do not combine partial trials or count them as a pass.

On a busy host add `--wait-headroom 600` to `fullstack.py`. This gives
the entire comparison a shared ten-minute pause allowance for CPU or
memory warnings. Each pause lasts at most two seconds before a fresh
sample. Setup or launch requires clear signals. Low disk, unknown signals
or sustained pressure after the allowance runs out stop the comparison.
The default is zero wait. Nothing replays earlier waves or overrides
the separate check in `twiggle run --level preview`.

`--source-only` measures five `--cold` edits, commits and syntax checks
without npm, services or previews. Its report has `workload: source` and
`live_per_wave: 0`. It is a separate control for coordination overhead.

`--sessions` exercises the [Phase 4 launcher protocol](../docs/agent-launchers.md)
using `start --reserve-only` for five roles across four host families. The
script uses the resulting `@` handles for real npm, Git, HTTP and SQLite work.
It checks that every workspace is available again and every ticket has been
retired. It does not start a model or desktop app. The historical performance
measurements use the original `acquire` path.

`--prewarm` adds a separate experiment in new disposable repositories after
the paired runs. For each trial it times `prewarm --base main --count 4`, then
dispatches one normal five-task wave. It verifies that all four npm users
reused the seeded directories. `prewarmed[].combined_s` includes both setup
and dispatch; the main comparison always starts with an empty Twiggle pool.

`--large` substitutes [a second pinned npm manifest and lockfile](large/).
The same app and tests run with Babel, TypeScript, ESLint, Mocha, Prettier
and webpack installed as development dependencies. This increases install
and filesystem work, not the complexity of the application or its tests.

## Workload

Each trial starts a separate, disposable Git repository for each approach.
The default runs three paired trials, alternating which approach runs first.
Each repository handles three waves of five simultaneous reservations:

1. Create five branches from the same local `main`, leaving uncommitted notes
   in the primary checkout. Require five distinct worktree paths.
2. Prepare dependencies for four tasks, in parallel up to the setup limit.
   The fifth needs only Node and supplies the `--cold` preference to Twiggle.
3. Each task changes the title of the frontend and commits it on its own branch.
4. Two live previews bind OS-assigned loopback ports with separate SQLite files.
   Keep both up through the validation and database tests on two worktrees
   and the browser script syntax check on the fifth. Then check each served
   title, create and complete a ticket over HTTP in each app, and verify
   neither can see the other's ticket.
5. Close the previews, then remove the fresh worktrees or return the Twiggle
   leases. Verify that each task branch kept its commit and the primary notes
   survived. Each trial cleans up its own temporary directory.

**Fresh Git** runs `git worktree add`, `npm ci --ignore-scripts --no-audit
--no-fund` where needed, the checks directly, and `git worktree remove`.
**Twiggle** uses `acquire --base main`, `deps`, `run` or
`run --level preview --services none`, and
`release`. Current runs also supervise pool previews and check visible TCP
listeners before switching existing worktrees. Historical results below
their phase headings predate those checks. Both approaches use the same
lockfile and npm cache. This is a comparison with
fresh worktrees, not a manually maintained pool.

## Reading the numbers

- `total_s` measures elapsed time from dispatch through release/removal, including
  coordination, commits, tests and server shutdown. It excludes trial setup,
  post-release assertions and final disposal of the temporary repository.
- `pressure_wait_s` counts time paused inside the wave. `total_s` and
  `first_check_s` include it. `active_s` subtracts only the pause from
  elapsed time. `headroom.waited_s` also covers cache priming, the separate
  resource pass and optional prewarming, so it can exceed timed waits.
- `child_cpu_s` is user plus system CPU reported by `getrusage(RUSAGE_CHILDREN)`,
  excluding the benchmark driver. Parallel CPU time can exceed elapsed time.
- `first_check_s` measures from dispatch to the first passing foreground
  test or syntax check. The summary gives the median across waves, not a sum.
- `deps_s` and `deps_cpu_s` cover only dependency preparation, including cache
  probes and snapshot creation. `cloned` and `copied` count regular files,
  including publication of the snapshot. `reused` counts in-place npm reuses.
- `worktrees` counts distinct paths created across waves. Both approaches need
  five at peak. Twiggle retains its pool and one npm snapshot between waves;
  fresh Git removes each checkout.
- The summary is the median of each metric's per-trial totals. Stage medians
  need not add up to the median end-to-end time.

### Resource pass

`--resources` runs one additional trial per approach **outside the timing
sample**. Every wave samples the sum of descendant resident memory via `ps`
with a 50 ms interval between samples. It excludes the driver and `ps` itself.
This is a sampled peak RSS: short spikes can be missed and shared pages can
be counted in multiple processes.

After checks and before release, `checkout_kib` sums `du -sk` across the
five working directories, counting shared blocks per path. Separately,
measure regular files in every `node_modules`
directory, including the snapshot. `allocated_mib_counting_clones` counts
allocation once per path. `unique_apfs_mib` uses macOS `getattrlist` allocation,
private bytes and clone IDs to count fully shared data once. Partially shared
files count in full. This estimates physical dependency file allocation for
the unmodified installs in this workload; it excludes directory metadata,
the npm cache, Git objects, live databases and temporary files. On systems
without these attributes it reports `null` rather than inferring physical
usage from file counts.
