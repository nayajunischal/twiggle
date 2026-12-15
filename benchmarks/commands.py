#!/usr/bin/env python3
"""Exercise every CLI action once, recording only redacted timing events on disposable Finch."""

import argparse
import json
import os
import platform
import select
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from fullstack import CLI, copy_app, environment, run


def exercise(root, env):
    repo = root / "primary"
    copy_app(repo, False)
    run(repo, env, "git", "init", "-qb", "main")
    run(repo, env, "git", "add", ".")
    run(repo, env, "git", "commit", "-qm", "Finch")
    # Launch only a fixture that immediately returns. No account, network or GUI.
    host = root / "codex"
    host.write_text('#!/bin/sh\ntest "$1" = app && test "$2" = "$PWD"\n')
    host.chmod(0o755)
    env["PATH"] = str(root) + os.pathsep + env["PATH"]
    samples = {}

    def save(name, start, stderr):
        wall = round((time.perf_counter() - start) * 1000, 2)
        prefix = "twiggle-timing: "
        traces = [json.loads(line[len(prefix):]) for line in stderr.splitlines() if line.startswith(prefix)]
        if not traces or traces[-1]["action"] != name.split()[0]:
            raise RuntimeError(f"Missing {name} trace")
        label = "release session" if name == "release" and name in samples else name
        samples[label] = {"wall_ms": wall, "traces": traces}

    def cli(*args):
        name = " ".join(args[:2]) if args[0] == "services" else args[0]
        start = time.perf_counter()
        proc = subprocess.run([CLI, "--timings", *args], cwd=repo, env=env, text=True, input="",
                              capture_output=True, timeout=120, check=False)
        if proc.returncode:
            raise RuntimeError(f"{name} exited with {proc.returncode}")
        save(name, start, proc.stderr)
        if proc.stdout and name != "demo":
            return json.loads(proc.stdout)

    cli("demo")
    cli("inspect")
    cli("plan", "Test Node")
    cli("doctor", "--json")
    cli("prewarm", "--base", "main", "--count", "1")
    task = cli("acquire", "check", "--base", "main", "--owner", "profile")
    if cli("deps", task["lease"])["action"] != "reused":
        raise RuntimeError("Expected a warm install")
    cli("release", task["lease"])
    session = cli("start", "codex-app", "preview", "--reserve-only", "--base", "main")["session"]
    cli("resume", session)
    if cli("check", session)["agent"]["state"] != "external":
        raise RuntimeError("Missing fixture handoff")
    cli("pause", session, "--closed")
    start = time.perf_counter()
    with subprocess.Popen([CLI, "--timings", "run", "--live", session, "--", sys.executable, "-c",
                           "import sys;print('ready',flush=True);sys.stdin.read()"],
                          cwd=repo, env=env, text=True, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as live:
        try:
            if not select.select([live.stdout], [], [], 30)[0] or live.stdout.readline() != "ready\n":
                raise RuntimeError("Live task failed to start")
            if cli("status", "--json")["live"] != 1:
                raise RuntimeError("Expected one live command")
            cli("stop", session)
            if live.wait(timeout=15) != 143:
                raise RuntimeError("Expected cancellation")
            save("run", start, live.stderr.read())
        finally:
            live.stdin.close()
    cli("release", session)
    cli("services", "hold")
    cli("services", "gc")
    if any(row["state"] not in ("protected", "removable") for row in cli("gc")["worktrees"]):
        raise RuntimeError("Unreleased task")
    return {"system": [platform.system(), platform.machine()], "commands": samples}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    env = environment()
    if args.offline:
        env["npm_config_offline"] = "true"
    with TemporaryDirectory(prefix="twiggle-profile-") as tmp:
        report = exercise(Path(tmp).resolve(), env)
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + "\n")
    for name, sample in report["commands"].items():
        print(f"{name:16} {sample['wall_ms']:8.2f} ms")


if __name__ == "__main__":
    main()
