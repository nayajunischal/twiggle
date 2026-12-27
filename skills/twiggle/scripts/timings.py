"""Opt-in, process-local CLI instrumentation. Never log argv, paths or program output."""

import atexit
import fcntl
import json
import os
import subprocess
import sys
import time
from collections import deque

GIT = {"branch", "cat-file", "check-ignore", "check-ref-format", "checkout", "clone", "fetch", "for-each-ref",
       "ls-files", "ls-tree", "remote", "rev-parse", "status", "switch", "worktree", "apply", "--version"}
TOOLS = {"docker", "du", "lsof", "node", "npm", "ps", "sysctl", "xcrun"}
PREFIX = "twiggle-timing: "
MAX_EVENTS = 4096


# discovery.git's fixed arguments before the folder; kept here so timing
# needs no other module.
GIT_PREFIX = ("--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "submodule.recurse=false", "-C")


def label(argv):
    if not isinstance(argv, (tuple, list)) or not argv:
        return "program"
    name = os.path.basename(os.fsdecode(argv[0]))
    lead = len(GIT_PREFIX)
    if name == "git" and len(argv) > lead + 2 and tuple(argv[1:lead + 1]) == GIT_PREFIX:
        return "git." + argv[lead + 2] if argv[lead + 2] in GIT else "git"
    return name if name in TOOLS else "program"


def enable(action):
    """Installed only in a one-shot CLI (or guardian), after argument parsing."""
    start = time.perf_counter_ns()
    # A wait may last a day. Never retain a day's worth of per-lock samples.
    events = deque(maxlen=MAX_EVENTS)
    total = 0

    def record(name, began):
        nonlocal total
        total += 1
        events.append([name, round((began - start) / 1e6, 3), round((time.perf_counter_ns() - began) / 1e6, 3)])

    class Child(subprocess.Popen):
        def __init__(self, args, *more, **kwargs):
            self.began = time.perf_counter_ns()
            self.name = label(args)
            try:
                super().__init__(args, *more, **kwargs)
            except OSError:
                record(self.name, self.began)
                raise

        def finished(self, code):
            if code is not None and self.began is not None:
                record(self.name, self.began)
                self.began = None
            return code

        def wait(self, *args, **kwargs):
            return self.finished(super().wait(*args, **kwargs))

        def poll(self):
            return self.finished(super().poll())

    def timed(name, call):
        def invoke(*args, **kwargs):
            began = time.perf_counter_ns()
            try:
                return call(*args, **kwargs)
            finally:
                record(name, began)
        return invoke

    # run(), check_output() and all direct Popen uses share the same factory.
    # No environment variables, persistent hooks or changes to child interpreters.
    subprocess.Popen = Child
    fcntl.flock = timed("flock", fcntl.flock)
    os.fsync = timed("fsync", os.fsync)

    @atexit.register
    def report():
        data = {"action": action, "elapsed_ms": round((time.perf_counter_ns() - start) / 1e6, 3),
                "events": sorted(events, key=lambda event: event[1])}
        if total > len(events):
            data["dropped_events"] = total - len(events)
        try:
            print(PREFIX + json.dumps(data, separators=(",", ":")), file=sys.stderr, flush=True)
        except OSError:
            pass
