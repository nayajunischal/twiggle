"""Measure five blocked callers; hold real permits without starting any server."""

import argparse
import fcntl
import json
import statistics
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, nullcontext
from pathlib import Path

from fullstack import CLI, child_cpu, copy_app, environment, run
from usage import monitor


def wave(repo, env, client, tasks, seconds, measure=False):
    def wait(task):
        proc = subprocess.run([client, "--timings", "run", "--live", "--wait", str(seconds),
                               task["lease"], "--", "false"], cwd=repo, env=env, capture_output=True,
                              text=True, check=False, timeout=seconds + 20)
        if proc.returncode != 1 or "timed out waiting for a live permit" not in proc.stderr:
            raise RuntimeError("expected permit timeout")
        trace, = [json.loads(s.removeprefix("twiggle-timing: ")) for s in proc.stderr.splitlines()
                  if s.startswith("twiggle-timing: ")]
        return [event[0] for event in trace["events"]]

    row = {}
    home = repo / ".git/twiggle"
    with ExitStack() as stack:
        for number in range(1, 4):
            stream = stack.enter_context((home / f"live-{number}.lock").open("a"))
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        start, cpu = time.monotonic(), child_cpu()
        with monitor(row) if measure else nullcontext(), ThreadPoolExecutor(len(tasks)) as pool:
            traces = list(pool.map(wait, tasks))
        if not measure:
            row.update(wall_s=round(time.monotonic() - start, 3), child_cpu_s=round(child_cpu() - cpu, 3),
                       flocks=sum(t.count("flock") for t in traces), sysctls=sum(t.count("sysctl") for t in traces))
    if any(home.glob("wait-*.json")) or any(home.glob("run-*")):
        raise RuntimeError("queue or live state leaked")
    return row


def exercise(repo, baseline, trials, seconds):
    env = environment()
    copy_app(repo, False)
    run(repo, env, "git", "init", "-qb", "main")
    run(repo, env, "git", "add", ".")
    run(repo, env, "git", "commit", "-qm", "Finch")
    tasks = [json.loads(run(repo, env, CLI, "acquire", f"task-{i}", "--owner", "bench", "--base", "HEAD"))
             for i in range(5)]
    clients = {"baseline": baseline.resolve(strict=True), "current": CLI}
    results = {name: [] for name in clients}
    for i in range(trials):
        for name in (reversed(clients) if i % 2 else clients):
            results[name].append(wave(repo, env, clients[name], tasks, seconds))
    # Sample in a separate pass so ps CPU never counts as queue overhead.
    memory = {name: wave(repo, env, client, tasks, seconds, measure=True) for name, client in clients.items()}
    for task in tasks:
        run(repo, env, CLI, "release", task["lease"])
    state = json.loads(run(repo, env, CLI, "status", "--json", "--disk"))
    if state["available"] != 5 or state["live"] or state["queue"]:
        raise RuntimeError("incomplete cleanup")
    medians = {key: {k: statistics.median(row[k] for row in rows) for k in rows[0]}
               for key, rows in results.items()}
    return {"waiters": len(tasks), "timeout_s": seconds, "available": state["available"],
            "pool_kib": sum(w["allocated_kib"] for w in state["worktrees"] if w["kind"] == "pool"),
            "medians": medians, "samples": results, "memory": memory}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline_cli", type=Path)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--seconds", type=int, default=6)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    if args.trials < 1 or not 1 <= args.seconds <= 60:
        parser.error("expected positive trial count and 1 to 60 seconds")
    with tempfile.TemporaryDirectory(prefix="twiggle-queue-") as folder:
        report = exercise(Path(folder).resolve() / "primary", args.baseline_cli, args.trials, args.seconds)
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report["medians"], indent=2))
