#!/usr/bin/env python3
"""Sustained worktree rotation beside two supervised and one independent Finch server."""

import argparse
import json
import math
import platform
import select
import statistics
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from fullstack import (
    CLI,
    INSTALL,
    child_cpu,
    copy_app,
    environment,
    request,
    require_headroom,
    run,
)

HOSTS = ("claude", "codex", "opencode", "codex-app", "claude", "codex")


def write_report(path, data):
    """A lost writer must not leave a half-written checkpoint or final report."""
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        pending = Path(stream.name)
        try:
            json.dump(data, stream, indent=2)
            stream.write("\n")
            stream.flush()
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


@contextmanager
def server(repo, env, task=None):
    # stdin is only a fallback for cleanup on benchmark failure. Leave it
    # open during both the explicit stop and the simulated controller loss.
    require_headroom(repo)
    prefix = [CLI, "run", "--level", "preview", "--services", "none",
              "--orphan-grace", "2", task["session"], "--"] if task else []
    command = [*prefix, "node", "server.js", "--until-eof"]
    with subprocess.Popen(command, cwd=repo, env=dict(env, PORT="0", FINCH_DB=":memory:"),
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        try:
            if not select.select([proc.stdout], [], [], 20)[0]:
                raise RuntimeError("Finch did not start")
            url = proc.stdout.readline().strip()
            if not url.startswith("http://127.0.0.1:") or not request(url, "/api/orders")["orders"]:
                raise RuntimeError("Unexpected Finch response")
            yield proc, url
        finally:
            proc.communicate(timeout=15)


def percentiles(values):
    ordered = sorted(values)
    return {"n": len(ordered), "p50": round(statistics.median(ordered), 3),
            **{f"p{p}": ordered[math.ceil(p * len(ordered) / 100) - 1] for p in (95, 99)},
            "max": ordered[-1]}


def timed(repo, env, client, profile, *args):
    flags = ["--timings"] if profile else []
    start = time.perf_counter()
    proc = subprocess.run([client, *flags, *args], cwd=repo, env=env, capture_output=True, text=True,
                          timeout=120, check=False)
    elapsed = round(1000 * (time.perf_counter() - start), 2)
    if proc.returncode:
        raise RuntimeError(f"{args[0]} failed: {proc.stderr}")
    sample = {"wall_ms": elapsed}
    if profile:
        prefix = "twiggle-timing: "
        trace, = [json.loads(line[len(prefix):]) for line in proc.stderr.splitlines() if line.startswith(prefix)]
        sample.update(trace)
    return json.loads(proc.stdout), sample


def rotate(repo, env, client, label, number, pool, saved, profile, slowest):
    def claim(i):
        return timed(repo, env, client, profile, "start", HOSTS[i], f"batch-{label}-{number}-{i}",
                     "--base", "main", "--cold", "--reserve-only")

    def save(task):
        path = Path(task["path"])
        (path / "notes.md").write_text(task["branch"])
        run(path, env, "git", "add", "notes.md")
        run(path, env, "git", "commit", "-qm", task["branch"])
        return run(path, env, "git", "rev-parse", "HEAD")

    cpu = child_cpu()
    start = time.perf_counter()
    tasks, starts = zip(*pool.map(claim, range(len(HOSTS))))
    acquired = time.perf_counter()
    if len({t["path"] for t in tasks}) != len(tasks) or any(t["action"] != "reused" for t in tasks):
        raise RuntimeError("Expected six distinct warm slots")
    saved.update(zip((t["branch"] for t in tasks), pool.map(save, tasks)))
    release = time.perf_counter()
    releases = [row for _, row in pool.map(lambda t: timed(repo, env, client, profile, "release", t["session"]), tasks)]
    end = time.perf_counter()
    row = {"client": label, "wave": number, "acquire_ms": round(1000 * (acquired - start), 2),
           "release_ms": round(1000 * (end - release), 2), "wave_s": round(end - start, 3),
           "child_cpu_s": round(child_cpu() - cpu, 3)}
    for phase, samples in (("acquire", starts), ("release", releases)):
        row[phase + "_writers_ms"] = [s["wall_ms"] for s in samples]
        if profile:
            events = [event for s in samples for event in s["events"]]
            row[phase + "_calls"] = {name: sum(e[0].startswith(name) for e in events)
                                     for name in ("git.", "lsof", "xcrun")}
            worst = max(samples, key=lambda s: s["wall_ms"])
            if worst["wall_ms"] > slowest.get(phase, {}).get("wall_ms", 0):
                slowest[phase] = dict(worst, wave=number)
    return row


def summary(rows, clients):
    results = {}
    for label in clients:
        selected = [r for r in rows if r["client"] == label]
        if selected:
            results[label] = {key: percentiles([r[key] for r in selected])
                              for key in ("acquire_ms", "release_ms", "wave_s", "child_cpu_s")}
            for phase in ("acquire", "release"):
                key = phase + "_writers_ms"
                results[label][key] = percentiles([v for r in selected for v in r[key]])
    return results


def exercise(repo, env, args):
    clients = {"current": CLI}
    if args.baseline_cli:
        clients["baseline"] = args.baseline_cli.resolve(strict=True)
    copy_app(repo, False)
    run(repo, env, "git", "init", "-qb", "main")
    run(repo, env, "git", "add", ".")
    run(repo, env, "git", "commit", "-qm", "Finch")
    if args.extra_branches:
        # Reproduce a long-lived clone without timing the creation of the refs.
        run(repo, env, "git", "config", "gc.auto", "0")
        run(repo, env, "git", "config", "maintenance.auto", "false")
        base = run(repo, env, "git", "rev-parse", "HEAD")
        seeded = {f"refs/heads/history/{i}": base for i in range(args.extra_branches)}
        updates = "".join(f"create {ref} {oid}\n" for ref, oid in seeded.items())
        subprocess.run(["git", "update-ref", "--stdin"], cwd=repo, env=env, input=updates,
                       text=True, check=True, timeout=120)
    (repo / "private.txt").write_text("protected")
    require_headroom(repo)
    run(repo, env, *INSTALL)
    previews = []
    for i, host in enumerate(HOSTS[:2]):
        require_headroom(repo)
        previews.append(json.loads(run(repo, env, CLI, "start", host, f"preview-{i}", "--base", "main",
                                       "--npm", "--reserve-only")))
    saved, rows = {}, []
    slowest = {label: {} for label in clients}
    with ExitStack() as stack, ThreadPoolExecutor(len(HOSTS)) as pool:
        direct, original = stack.enter_context(server(repo, env))
        first, one = stack.enter_context(server(repo, env, previews[0]))
        second, two = stack.enter_context(server(repo, env, previews[1]))
        warmup = list(pool.map(lambda i: json.loads(run(repo, env, CLI, "acquire", f"warm-{i}", "--cold",
                                                       "--base", "main", "--owner", "bench")), range(len(HOSTS))))
        list(pool.map(lambda t: run(repo, env, CLI, "release", t["lease"]), warmup))
        started = time.perf_counter()
        for index in range(args.waves):
            if args.interval:
                time.sleep(max(0, started + index * args.interval - time.perf_counter()))
            for label in (reversed(clients) if index % 2 else clients):
                row = rotate(repo, env, clients[label], label, index + 1, pool, saved, args.profile, slowest[label])
                disk = ["--disk"] if args.interval else []
                state = json.loads(run(repo, env, CLI, "status", "--json", *disk, "--port", original.rsplit(":", 1)[1]))
                usage = state["usage"]
                actual = {(s["port"], p["managed"]) for p in usage["processes"] for s in p["listeners"]}
                expected = {(int(url.rsplit(":", 1)[1]), url != original) for url in (original, one, two)}
                if (usage["scan"] != "ok" or not usage["port"]["listening"] or actual != expected
                        or state["live"] != 2 or state["available"] != 6):
                    raise RuntimeError("Incorrect listener ownership or slot inventory")
                for url in (original, one, two):
                    request(url, "/api/orders")
                row.update(pressure=state["resources"]["pressure"], rss_kib=usage["rss_kib"], cpu_pct=usage["cpu_pct"])
                if disk:
                    row["pool_allocated_kib"] = sum(item["allocated_kib"] for item in state["worktrees"]
                                                    if item["kind"] == "pool")
                rows.append(row)
            elapsed = round(time.perf_counter() - started, 3)
            if args.interval and args.json:
                checkpoint = args.json.with_name(args.json.name + ".partial")
                write_report(checkpoint, {"elapsed_s": elapsed, "completed_waves": index + 1, "commits": saved,
                                          "latency": summary(rows, clients), "samples": rows})
        disk = json.loads(run(repo, env, CLI, "status", "--disk", "--json"))["worktrees"]
        pool_kib = sum(item["allocated_kib"] for item in disk if item["kind"] == "pool")
        run(repo, env, CLI, "stop", previews[0]["session"])
        if first.wait(timeout=10) != 143:
            raise RuntimeError("Expected explicit cancellation")
        start = time.perf_counter()
        second.kill()
        second.wait(timeout=5)
        if not select.select([second.stdout], [], [], 10)[0] or second.stdout.read():
            raise RuntimeError("Orphan did not shut down")
        orphan_s = round(time.perf_counter() - start, 3)
        for task in previews:
            run(repo, env, CLI, "release", task["session"])
        if direct.poll() is not None or not request(original, "/api/orders")["orders"]:
            raise RuntimeError("Developer server interrupted")
    final = json.loads(run(repo, env, CLI, "status", "--json"))
    heads = run(repo, env, "git", "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads/batch-*")
    if args.extra_branches:
        history = run(repo, env, "git", "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads/history")
        if dict(line.split() for line in history.splitlines()) != seeded:
            raise RuntimeError("Seeded branch history changed")
        if not all((repo / ".git" / ref).is_file() for ref in seeded):
            raise RuntimeError("Expected loose branches throughout the rotation")
    home = repo / ".git/twiggle"
    if (final["live"] or final["queue"] or final["available"] != 8
            or final["usage"]["processes"] or final["usage"]["scan"] != "ok"
            or any(home.glob("run-*")) or any(home.glob("*.ticket")) or (repo / "private.txt").read_text() != "protected"
            or len(saved) != args.waves * len(HOSTS) * len(clients) or len(set(saved.values())) != len(saved)
            or dict(line.split() for line in heads.splitlines()) != saved):
        raise RuntimeError("Incomplete cleanup or lost work")
    latency = summary(rows, clients)
    medians = {label: {k: v["p50"] for k, v in latency[label].items()} for label in clients}
    return {"system": [platform.system(), platform.machine()], "writers": len(HOSTS), "saved_branches": len(saved),
            "available": final["available"], "pool_allocated_kib": pool_kib, "orphan_s": orphan_s,
            "elapsed_s": elapsed, "interval_s": args.interval, "extra_branches": args.extra_branches,
            "median": medians, "latency": latency,
            "slowest": slowest if args.profile else {}, "samples": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--waves", type=int, default=10)
    parser.add_argument("--interval", type=int, default=0, help="minimum seconds between scheduled wave starts")
    parser.add_argument("--extra-branches", type=int, default=0, help="seed local branches before the measured waves")
    parser.add_argument("--profile", action="store_true", help="collect --timings on both clients")
    parser.add_argument("--baseline-cli", type=Path, help="also time the earlier CLI on the same warm slots")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    if args.waves < 1 or args.interval < 0 or args.extra_branches < 0:
        parser.error("at least one wave and nonnegative interval and branch count required")
    env = environment()
    if args.offline:
        env["npm_config_offline"] = "true"
    with TemporaryDirectory(prefix="twiggle-lifecycle-") as directory:
        report = exercise(Path(directory).resolve() / "primary", env, args)
    if args.json:
        write_report(args.json, report)
        if args.interval:
            args.json.with_name(args.json.name + ".partial").unlink(missing_ok=True)
    print(json.dumps({k: v for k, v in report.items() if k not in ("samples", "slowest")}, indent=2))


if __name__ == "__main__":
    main()
