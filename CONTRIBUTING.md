# Contributing

Twiggle uses only the Python standard library at runtime. Run local checks
before opening a PR. CI also checks Linux, macOS, secrets and distributions.
See [release checks](docs/releasing.md) and the [security policy](SECURITY.md).

## Checks

```sh
./check                      # whitespace, Ruff, unit tests, offline demo, install rehearsal
./check --jobs 4             # split the tests across four processes
./check --shard 2/4          # reproduce just the second of four test shards
./check --shard 1-3/6        # run the first three of six shards in parallel
./check --python python3.9   # also run the unit tests under the oldest supported Python
./check --skip demo,install  # skip named steps while iterating
./check --install-hook       # run ./check before every git push
```

`./check` prints a summary and exits non-zero if any step fails. The install
rehearsal installs the last commit, so commit before relying on it. Install Ruff
with `pip install ruff`; without it, lint is skipped with a note (or fails
with `--strict`). `ruff.toml` pins the rule set and the oldest supported Python, so
every Ruff version checks the same rules. Fix findings rather than adding
`noqa` comments or per-file ignores. Run the suite on macOS too before merging changes to
process, lock or file handling.

CI runs four test processes on Linux and three on each macOS machine. The
macOS tests are split across two Intel machines, and the `source (macOS)`
check passes only if both do. Pushes to `main` also run the suite on an Apple
Silicon machine. GitHub often has none free, so that check isn't required and
releases don't wait for it. If it fails, look at why: "not acquired by Runner"
means no test ran, and you can re-run the job. When updating uv,
verify the pinned checksums for Linux x86-64 and both macOS architectures.

Each process discovers the same suite and gets a private state
directory. [The shard planner](tests/shard.py) assigns longer tests first,
using timing estimates and stable test IDs. New tests are included automatically.
Python 3.12+ prints the five slowest tests per shard to help tune the estimates.
A failed shard fails the job, and the log includes the command
to rerun it. Use the same revision, Python version and shard count when
reproducing a failure. Whitespace, lint, demo and install run once per
platform. Local checks default to one process.

On macOS, `lsof` can fail a scan if a listener exits between probes.
The parallel runner gives tests that launch short-lived listener processes
exclusive access for their duration. Include new cases like these in
`guarded_result` in `tests/shard.py`. Other tests still run in parallel.

`RepoCase` creates one initial Git repository per test worker.
Each test gets a separate copy, including its own Git objects, index, refs,
hooks and configuration. Keep changes inside `self.repo` and its temporary
parent. Each worker shares temporary compiler caches, so tests of cold startup
or cache permissions should set their own cache directory.

Dependency sync tests use real package managers with disposable local
packages. The test helper supplies a fixed resource sample so runner load
doesn't decide whether an install starts. Explicit pressure cases verify
that busy or unknown CPU, memory and disk signals defer an update and
preserve the existing installation. The shipped CLI still samples the host.

`./check` clears the variables that point Git at one repository (such as
`GIT_DIR`, which Git exports to hooks in linked worktrees) before running
anything, and the shared test fixture clears them too, so a test can never
commit into the repository being checked. `--install-hook` writes only to
this repository's own hooks folder: it refuses when `core.hooksPath` is set,
refuses links, and never replaces a hook it did not write. If its own hook is
there but not executable, which makes Git skip it, it says so and shows the
`chmod +x` that restores it.

## Act on what was checked

A checkout is writable by the task in it, so any folder can become a link
between a check by path and an action by path. Code that moves, copies,
chmods or reads files in a checkout reaches them through `safepath`
(folder descriptors that refuse links) and acts through those descriptors,
never through a path checked earlier. Tests for such code swap a folder for
a link between the check and the action, and must fail on a path-based
version.

## Report the outcome before cleanup

The most common bug class in this codebase: a step fails after the real work
is done, the caller loses the result, and then repeats a command that had
already run. Follow
[outcome.py](skills/twiggle/scripts/outcome.py) instead of handling it by hand:

- Set the result as soon as the effect has happened (the process exited, the
  file moved, the backup was deleted).
- Run cleanup after it through `Cleanup.attempt`, and finish with
  `Cleanup.report(result, remedy)`. Failures become one standard
  `cleanup_warning`, never an error.
- If a command fails after part of its effect happened, raise `Partial`. Its
  message starts with `Already done:`, so a caller never repeats that part.

## Sweep failures, not one case at a time

[tests/faults.py](tests/faults.py) runs an action once to record each
filesystem step it takes, then runs it again once per step with only that
step failing, and checks your invariants after each run. New steps are
covered without new tests. See the sweeps in
[test_mcp.py](tests/test_mcp.py) and [test_sensitive.py](tests/test_sensitive.py):

```python
from faults import steps_of, sweep

steps = ["unlink", "read_bytes", ("git", releasing, "git"), ("save", registry.Registry, "save")]
found = sweep(self, steps, key, action, check)
```

A step is a name from `faults.STEPS` (Path methods and `os.fchmod`) or a
`(name, owner, attribute)` triple for any other call. `key(step, target,
*args)` names a call by what it touches (return `None` to ignore it), with
random IDs collapsed so runs compare. Repeated calls are counted, so the
second registry save fails on its own run. `check(fault, outcome)` gets
`(step, key, n)`, or `None` for the clean run, and the action's result or
exception. Sweeps patch in-process calls only, so call the code under test
in-process rather than through the CLI.

## Where things live

The [code map](docs/architecture.md#code-map) lists each module's job.
