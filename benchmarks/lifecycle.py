#!/usr/bin/env python3
"""Sustained worktree rotation beside two supervised and one independent Finch server."""

import argparse
import json
import platform
import select
import statistics
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from fullstack import CLI, INSTALL, child_cpu, copy_app, environment, request, run

HOSTS = ("claude", "codex", "opencode", "codex-app", "claude", "codex")


@contextmanager
def server(repo, env, task=None):
    # stdin is only a fallback for cleanup on benchmark failure. Leave it
    # open during both the explicit stop and the simulated controller loss.
    prefix = [CLI, "run", "--live", "--orphan-grace", "2", task["session"], "--"] if task else []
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


def rotate(repo, env, client, label, number, pool, saved):
    def claim(i):
        return json.loads(run(repo, env, client, "start", HOSTS[i], f"batch-{label}-{number}-{i}",
                              "--base", "main", "--cold", "--reserve-only"))

    def save(task):
        path = Path(task["path"])
        (path / "notes.md").write_text(task["branch"])
        run(path, env, "git", "add", "notes.md")
        run(path, env, "git", "commit", "-qm", task["branch"])
        return run(path, env, "git", "rev-parse", "HEAD")

    cpu = child_cpu()
    start = time.perf_counter()
    tasks = list(pool.map(claim, range(len(HOSTS))))
    acquired = time.perf_counter()
    if len({t["path"] for t in tasks}) != len(tasks) or any(t["action"] != "reused" for t in tasks):
        raise RuntimeError("Expected six distinct warm slots")
    saved.update(zip((t["branch"] for t in tasks), pool.map(save, tasks)))
    release = time.perf_counter()
    list(pool.map(lambda t: run(repo, env, client, "release", t["session"]), tasks))
    end = time.perf_counter()
    return {"client": label, "wave": number, "acquire_ms": round(1000 * (acquired - start), 2),
            "release_ms": round(1000 * (end - release), 2), "wave_s": round(end - start, 3),
            "child_cpu_s": round(child_cpu() - cpu, 3)}


def exercise(repo, env, args):
    clients = {"current": CLI}
    if args.baseline_cli:
        clients["baseline"] = args.baseline_cli.resolve(strict=True)
    copy_app(repo, False)
    run(repo, env, "git", "init", "-qb", "main")
    run(repo, env, "git", "add", ".")
    run(repo, env, "git", "commit", "-qm", "Finch")
    (repo / "private.txt").write_text("protected")
    run(repo, env, *INSTALL)
    previews = [json.loads(run(repo, env, CLI, "start", host, f"preview-{i}", "--base", "main",
                               "--npm", "--reserve-only")) for i, host in enumerate(HOSTS[:2])]
    saved, rows = {}, []
    with ExitStack() as stack, ThreadPoolExecutor(len(HOSTS)) as pool:
        direct, original = stack.enter_context(server(repo, env))
        first, one = stack.enter_context(server(repo, env, previews[0]))
        second, two = stack.enter_context(server(repo, env, previews[1]))
        warmup = list(pool.map(lambda i: json.loads(run(repo, env, CLI, "acquire", f"warm-{i}", "--cold",
                                                       "--base", "main", "--owner", "bench")), range(len(HOSTS))))
        list(pool.map(lambda t: run(repo, env, CLI, "release", t["lease"]), warmup))
        for index in range(args.waves):
            for label in (reversed(clients) if index % 2 else clients):
                row = rotate(repo, env, clients[label], label, index + 1, pool, saved)
                state = json.loads(run(repo, env, CLI, "status", "--json", "--port", original.rsplit(":", 1)[1]))
                usage = state["usage"]
                actual = {(s["port"], p["managed"]) for p in usage["processes"] for s in p["listeners"]}
                expected = {(int(url.rsplit(":", 1)[1]), url != original) for url in (original, one, two)}
                if (usage["scan"] != "ok" or not usage["port"]["listening"] or actual != expected
                        or state["live"] != 2 or state["available"] != 6):
                    raise RuntimeError("Incorrect listener ownership or slot inventory")
                for url in (original, one, two):
                    request(url, "/api/orders")
                row.update(pressure=state["resources"]["pressure"], rss_kib=usage["rss_kib"], cpu_pct=usage["cpu_pct"])
                rows.append(row)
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
    home = repo / ".git/twiggle"
    if (final["live"] or final["available"] != 8 or final["usage"]["processes"] or final["usage"]["scan"] != "ok"
            or any(home.glob("run-*")) or any(home.glob("*.ticket")) or (repo / "private.txt").read_text() != "protected"
            or dict(line.split() for line in heads.splitlines()) != saved):
        raise RuntimeError("Incomplete cleanup or lost work")
    medians = {label: {key: round(statistics.median(r[key] for r in rows if r["client"] == label), 3)
                       for key in ("acquire_ms", "release_ms", "wave_s", "child_cpu_s")} for label in clients}
    return {"system": [platform.system(), platform.machine()], "writers": len(HOSTS), "saved_branches": len(saved),
            "available": final["available"], "pool_allocated_kib": pool_kib, "orphan_s": orphan_s,
            "median": medians, "samples": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--waves", type=int, default=10)
    parser.add_argument("--baseline-cli", type=Path, help="also time the earlier CLI on the same warm slots")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    if args.waves < 1:
        parser.error("at least one wave required")
    env = environment()
    if args.offline:
        env["npm_config_offline"] = "true"
    with TemporaryDirectory(prefix="twiggle-lifecycle-") as directory:
        report = exercise(Path(directory).resolve() / "primary", env, args)
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "samples"}, indent=2))


if __name__ == "__main__":
    main()
