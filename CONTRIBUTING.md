# Contributing

Twiggle is a stdlib-only Python tool. There is no hosted CI, so every change
is checked locally.

## Checks

```sh
./check                      # whitespace, Ruff, unit tests, offline demo, install rehearsal
./check --python python3.9   # also run the unit tests under the oldest supported Python
./check --skip demo,install  # skip named steps while iterating
./check --install-hook       # run ./check before every git push
```

`./check` prints a summary and exits non-zero if any step fails. The install
rehearsal installs the last commit, so commit before relying on it. Install Ruff
with `pip install ruff`; without it, lint is skipped with a note (or fails
with `--strict`). Run the suite on macOS too before merging changes to
process, lock or file handling.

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
from faults import sweep

found = sweep(self, ["unlink", "read_text"], key, action, check)
```

`key(step, target)` names a step by what it touches (return `None` to ignore
it), with random IDs collapsed so runs compare. `check(fault, outcome)` gets
the failed step, or `None` for the clean run, and the action's result or
exception. Sweeps patch in-process calls only, so call the code under test
in-process rather than through the CLI.

## Where things live

The [code map](docs/architecture.md#code-map) lists each module's job.
