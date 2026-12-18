"""Fail one filesystem step at a time, to prove an outcome survives each one.

A sweep runs an action once while recording every step it takes on the files
it cares about. It then re-runs the action once per recorded step, with only
that step failing, and checks the caller's invariants after each run. New
steps added to a command are swept automatically, without new one-off tests.

Steps are in-process calls: Path methods and os.fchmod. Subprocesses (the CLI
under the MCP server, the output relay) are not patched; sweep them from a
test that calls their code in-process.
"""

import errno
import os
from contextlib import ExitStack, contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

STEPS = {
    "mkdir": (Path, "mkdir"),
    "rename": (Path, "rename"),
    "unlink": (Path, "unlink"),
    "rmdir": (Path, "rmdir"),
    "read_text": (Path, "read_text"),
    "read_bytes": (Path, "read_bytes"),
    "write_text": (Path, "write_text"),
    "fchmod": (os, "fchmod"),
}


def denied(target):
    return PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(target))


@contextmanager
def watch(steps, key, fault=None, error=denied):
    """Record (step, key(step, target)) for each call whose key is not None.
    With `fault` set to one such pair, its first call raises `error(target)`."""
    seen, fired = [], []
    with ExitStack() as stack:
        for step in steps:
            owner, attr = STEPS[step]
            real = getattr(owner, attr)

            def spy(target, *args, _step=step, _real=real, **kwargs):
                name = key(_step, target)
                if name is not None:
                    if (_step, name) not in seen:
                        seen.append((_step, name))
                    if (_step, name) == fault and not fired:
                        fired.append(target)
                        raise error(target)
                return _real(target, *args, **kwargs)

            stack.enter_context(patch.object(owner, attr, spy))
        yield SimpleNamespace(seen=seen, fired=fired)


def sweep(case, steps, key, action, check, error=denied):
    """Run `action()` once to find its steps, then once per step with that step
    failing. `check(fault, outcome)` gets ("step", key) and whatever the action
    returned or raised. Returns the steps found, so a test can require some."""
    with watch(steps, key) as first:
        check(None, capture(action))
    for fault in list(first.seen):
        with case.subTest(step=fault[0], target=fault[1]):
            with watch(steps, key, fault, error) as run:
                outcome = capture(action)
            case.assertTrue(run.fired, f"{fault} was not reached on a second run")
            check(fault, outcome)
    return first.seen


def capture(action):
    try:
        return action()
    except Exception as error:  # noqa: BLE001 -- the check decides what is acceptable.
        return error
