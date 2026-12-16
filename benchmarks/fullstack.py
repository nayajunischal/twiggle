#!/usr/bin/env python3
"""Compare fresh Git worktrees with Twiggle using the same five Finch Coffee tasks."""

import argparse
import json
import os
import platform
import resource
import select
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.request import Request, urlopen

from usage import disk_usage, monitor, write_report

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "examples" / "finch"
CLI = ROOT / "twiggle"
INSTALL = ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"]


@dataclass
class ResourceBudget:
    """Common limits for both workflows, including the resource pass."""
    limit: int
    setup_jobs: int = 4
    spent: float = 0.0


def require_headroom(root, wait=None):
    # Apply the same host gate to fresh Git, cache priming and pool setup.
    scripts = str(ROOT / "skills/twiggle/scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    from orchestration import budget
    from provisioning import pressure_issues

    while True:
        resources = budget(root)
        issues = pressure_issues(resources)
        if not issues:
            return
        signals = resources["pressure"]
        delay = min(2, wait.limit - wait.spent) if wait else 0
        if delay <= 0 or signals.get("disk") is not False or None in signals.values():
            print("Finch comparison deferred: " + ", ".join(issues), file=sys.stderr)
            raise SystemExit(75)  # Temporary failure, distinct from a failed check.
        before = time.monotonic()
        time.sleep(delay)
        wait.spent += time.monotonic() - before


def run(cwd, env, *cmd):
    result = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True,
                            timeout=120, check=False)
    if result.returncode:
        raise RuntimeError(f"{Path(cmd[0]).name} failed: {result.stderr or result.stdout}")
    return result.stdout.strip()


def add_worktree(repo, env, branch, path):
    """A parallel Git registration can briefly lack its commondir file."""
    for attempt in range(3):
        try:
            return run(repo, env, "git", "worktree", "add", "--no-track", "-b", branch, path, "main")
        except RuntimeError as error:
            transient = str(error).strip().endswith(("/commondir: No such file or directory",
                                                     "/commondir: Undefined error: 0"))
            if (attempt == 2 or not transient
                    or os.path.lexists(path) or run(repo, env, "git", "branch", "--list", branch)):
                raise
            time.sleep(0.025 * (attempt + 1))


def copy_app(path, large):
    # Never import local databases, credentials, or an existing dependency tree.
    path.mkdir(parents=True)
    for name in (".gitignore", "package.json", "package-lock.json", "server.js", "orders.js",
                 "public/index.html", "public/app.js", "public/style.css", "public/finch.svg",
                 "test/orders.test.js", "test/http.test.js"):
        (path / name).parent.mkdir(exist_ok=True)
        source = ROOT / "benchmarks/large" if large and name.startswith("package") else APP
        shutil.copyfile(source / name, path / name)


def environment():
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("GIT_", "NPM_CONFIG_", "NODE_", "FINCH_", "TWIGGLE_"))}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_AUTHOR_NAME="Benchmark", GIT_COMMITTER_NAME="Benchmark",
               GIT_AUTHOR_EMAIL="benchmark@example.org", GIT_COMMITTER_EMAIL="benchmark@example.org",
               npm_config_userconfig=os.devnull, npm_config_update_notifier="false",
               NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
    return env


@dataclass
class Task:
    branch: str
    path: Path
    lease: str = ""

    def command(self, *args, live=False, services=None):
        if not self.lease:
            return args
        flags = ["--live"] if live else []
        if services:
            flags.extend(["--services", services])
        return [CLI, "run", *flags, self.lease, "--", *args]


@contextmanager
def preview(task, env, database, wait=None):
    require_headroom(task.path, wait)
    command = ["node", "server.js", "--until-eof"]
    if task.lease:
        command = [CLI, "run", "--level", "preview", "--services", "none", task.lease, "--", *command]
    settings = dict(env, PORT="0")
    if not task.lease:
        settings["FINCH_DB"] = str(database)
    process = subprocess.Popen(command, cwd=task.path, env=settings,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                               start_new_session=True)
    try:
        if not select.select([process.stdout], [], [], 15)[0]:
            raise RuntimeError("timed out starting Finch")
        url = process.stdout.readline().strip()
        if not url.startswith("http://127.0.0.1:"):
            raise RuntimeError("Finch did not report a loopback URL")
        yield url
    finally:
        try:
            process.communicate(timeout=10)  # EOF shuts down just this foreground server.
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            raise
        if process.returncode:
            raise RuntimeError(f"Finch exited with status {process.returncode}")


def request(url, path="", method="GET", data=None):
    body = None if data is None else json.dumps(data).encode()
    req = Request(url + path, data=body, method=method, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=5) as response:
        return json.load(response) if path else response.read().decode()


@contextmanager
def live_pair(tasks, env, folder, wait):
    with ExitStack() as stack:
        urls = [stack.enter_context(preview(task, env, folder / f"{task.branch}.sqlite", wait))
                for task in tasks]
        if len(set(urls)) != len(tasks):
            raise RuntimeError("server ports collided")
        yield
        for task, url in zip(tasks, urls):
            if f"<title>{task.branch} ·" not in request(url):
                raise RuntimeError("wrong frontend revision")
            ticket = request(url, "/api/orders", "POST",
                             {"name": task.branch, "drink": "Latte", "style": "Iced"})
            request(url, f"/api/orders/{ticket['id']}", "PATCH",
                    {"version": ticket["version"], "status": "ready"})
        for task, url in zip(tasks, urls):
            orders = request(url, "/api/orders")["orders"]
            written = [o for o in orders if o["name"].startswith("task-")]
            if len(written) != 1 or written[0]["name"] != task.branch or written[0]["status"] != "ready":
                raise RuntimeError("order missing or leaked across tasks")


def child_cpu():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


def wave(repo, env, managed, number, resources=None, sessions=False, source_only=False, wait=None):
    def acquire(i):
        branch = f"task-{number}-{i}"
        if managed:
            flags = ["--cold"] if source_only or i == 4 else []
            if sessions:
                host = ("claude", "codex", "opencode", "codex-app", "claude")[i]
                info = json.loads(run(repo, env, CLI, "start", host, branch, "--base", "main",
                                      "--reserve-only", *flags))
                return Task(branch, Path(info["path"]), info["session"])
            info = json.loads(run(repo, env, CLI, "acquire", branch, "--base", "main",
                                  "--owner", f"bench:{i}", *flags))
            return Task(branch, Path(info["path"]), info["lease"])
        path = repo.parent / branch
        add_worktree(repo, env, branch, path)
        return Task(branch, path)

    def prepare(task):
        if managed:
            return json.loads(run(repo, env, CLI, "deps", task.lease))
        run(task.path, env, *INSTALL)
        return {"action": "installed"}

    def edit(task):
        page = task.path / "public/index.html"
        initial = page.read_text()
        if "<title>Order rail ·" not in initial:
            raise RuntimeError("task did not start at main")
        page.write_text(initial.replace("<title>Order rail ·", f"<title>{task.branch} ·"))
        run(task.path, env, "git", "commit", "-qam", task.branch)

    def finish(task):
        if managed:
            run(repo, env, CLI, "release", task.lease)
        else:
            run(repo, env, "git", "worktree", "remove", task.path)

    def check(task):
        args = ("--check", "public/app.js") if source_only or task == tasks[4] else ("--test", "test/orders.test.js")
        run(task.path, env, *task.command("node", *args))
        return time.perf_counter()

    with ThreadPoolExecutor(max_workers=5) as pool:
        cpu = child_cpu()
        waited = wait.spent if wait else 0
        start = time.perf_counter()
        tasks = list(pool.map(acquire, range(5)))
        if len({t.path for t in tasks}) != 5:
            raise RuntimeError("checkout assigned twice")
        acquired = time.perf_counter()
        deps_cpu = child_cpu()
        setups = []
        if not source_only:
            # Keep five leases, but bound simultaneous npm processes. Recheck
            # headroom between batches instead of queueing all four upfront.
            size = wait.setup_jobs if wait else 4
            for index in range(0, 4, size):
                require_headroom(repo, wait)
                setups.extend(pool.map(prepare, tasks[index:min(index + size, 4)]))
        deps_cpu = child_cpu() - deps_cpu
        prepared = time.perf_counter()
        list(pool.map(edit, tasks))
        if source_only:
            first = min(pool.map(check, tasks))
        else:
            # Both listeners must be up for all three foreground checks.
            with live_pair(tasks[:2], env, repo.parent, wait):
                first = min(pool.map(check, tasks[2:]))
        verified = time.perf_counter()
        pause = wait.spent - waited if wait else 0
        if resources is not None:
            resources["pressure_wait_s"] = pause
            resources["checkout_kib"] = sum(int(run(repo, env, "du", "-sk", task.path).split()[0])
                                            for task in tasks)
            roots = [task.path / "node_modules" for task in tasks]
            roots.append(repo / ".git/twiggle/npm-snapshot/node_modules")
            resources.update(disk_usage(roots))
        list(pool.map(finish, tasks))
        end = time.perf_counter()
        cpu = child_cpu() - cpu

    if ((repo / "notes.txt").read_text() != "private"
            or run(repo, env, "git", "status", "--porcelain", "--ignored") != "?? notes.txt"):
        raise RuntimeError("primary checkout was touched")
    if managed:
        report = json.loads(run(repo, env, CLI, "status", "--json"))
        home = repo / ".git/twiggle"
        if (report["available"] != 5 or report["live"] or report["queue"] or report["usage"]["scan"] != "ok"
                or report["usage"]["processes"] or any(home.glob("*.ticket")) or any(home.glob("run-*"))):
            raise RuntimeError("agent session or live permit leaked after release")
    for task in tasks:
        if task.branch not in run(repo, env, "git", "show", f"{task.branch}:public/index.html"):
            raise RuntimeError("task commit was not preserved")
    return {
        "wave": number, "total_s": end - start, "child_cpu_s": cpu,
        "pressure_wait_s": pause, "active_s": end - start - pause,
        "acquire_s": acquired - start, "deps_s": prepared - acquired, "deps_cpu_s": deps_cpu,
        "first_check_s": first - start, "edit_verify_s": verified - prepared, "release_s": end - verified,
        **{action: sum(s["action"] == action for s in setups)
           for action in ("installed", "restored", "reused")},
        **{method: sum(s.get(method, 0) for s in setups) for method in ("cloned", "copied")},
        "paths": [t.path.name for t in tasks],
    }


def trial(directory, env, mode, waves, large, measure=False, sessions=False, source_only=False, wait=None):
    repo = directory / "primary"
    copy_app(repo, large)
    run(repo, env, "git", "init", "-q", "-b", "main")
    run(repo, env, "git", "add", ".")
    run(repo, env, "git", "commit", "-qm", "Finch Coffee")
    (repo / "notes.txt").write_text("private")
    if mode == "prewarmed":
        require_headroom(repo, wait)
        start = time.perf_counter()
        seed = json.loads(run(repo, env, CLI, "prewarm", "--base", "main", "--count", "4"))
        setup_s = time.perf_counter() - start
        row = wave(repo, env, True, 1, sessions=sessions, wait=wait)
        if row["reused"] != 4 or not {s["id"] for s in seed["worktrees"]}.issubset(row["paths"]):
            raise RuntimeError("prewarmed worktrees were not reused")
        row.pop("paths")
        print(f"prewarm setup {setup_s:.2f}s + first wave {row['total_s']:.2f}s", file=sys.stderr)
        return {"setup_s": setup_s, "first_wave": row, "combined_s": setup_s + row["total_s"],
                "actions": [s["action"] for s in seed["worktrees"]]}
    results = []
    paths = set()
    for i in range(1, waves + 1):
        if measure:
            metrics = {"wave": i}
            with monitor(metrics):
                wave(repo, env, mode == "twiggle", i, metrics, sessions=sessions, source_only=source_only, wait=wait)
            results.append(metrics)
            continue
        row = wave(repo, env, mode == "twiggle", i, sessions=sessions, source_only=source_only, wait=wait)
        paths.update(row.pop("paths"))
        results.append(row)
        print(f"{mode:7s} wave {i}: {row['total_s']:.2f}s, {row['installed']} installs, "
              f"{row['restored']} restores, {row['reused']} in-place reuses", file=sys.stderr)
    if measure:
        return {"mode": mode, "waves": results}
    return {"mode": mode, "worktrees": len(paths), "waves": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--waves", type=int, default=3)
    parser.add_argument("--offline", action="store_true", help="require a pre-populated npm cache")
    parser.add_argument("--large", action="store_true", help="add the locked JS development toolchain")
    parser.add_argument("--resources", action="store_true", help="add a separate RSS and disk pass")
    parser.add_argument("--prewarm", action="store_true", help="time a seeded first wave and its setup separately")
    parser.add_argument("--sessions", action="store_true", help="use host session tickets without launching agents")
    parser.add_argument("--source-only", action="store_true", help="five edits and syntax checks; no setup or previews")
    parser.add_argument("--wait-headroom", type=int, default=0, metavar="SECONDS",
                        help="total pause allowance for temporary CPU or memory pressure (0–1800)")
    parser.add_argument("--setup-jobs", type=int, choices=(1, 2, 4), default=4,
                        help="maximum concurrent dependency preparations in either workflow")
    parser.add_argument("--json", type=Path, help="save raw observations and median totals")
    args = parser.parse_args()
    if min(args.trials, args.waves) <= 0:
        parser.error("trials and waves must be positive")
    if args.source_only and args.prewarm:
        parser.error("source-only checks never prewarm")
    if not 0 <= args.wait_headroom <= 1800:
        parser.error("expected a headroom wait of 0 to 1800 seconds")
    if args.setup_jobs != 4 and (args.prewarm or args.source_only):
        parser.error("--setup-jobs applies to the unseeded preview comparison only")
    wait = ResourceBudget(args.wait_headroom, args.setup_jobs)
    partial = args.json.with_name(args.json.name + ".partial") if args.json else None
    if partial and (args.json.exists() or partial.exists()):
        parser.error("choose a fresh --json path to preserve prior results")

    def checkpoint():
        if partial:
            write_report(partial, dict(report, status="partial", trials=args.trials, waves=args.waves,
                                       waited_s=round(wait.spent, 3)))
    env = environment()
    if args.offline:
        env["npm_config_offline"] = "true"
    with tempfile.TemporaryDirectory(prefix="twiggle-bench-") as temp:
        root = Path(temp).resolve()
        prime = root / "prime"
        copy_app(prime, args.large)
        if not args.source_only:
            require_headroom(prime, wait)
            run(prime, env, *INSTALL)
        env["npm_config_offline"] = "true"
        report = {
            "fixture": "large" if args.large else "finch",
            "packages": len(json.loads((prime / "package-lock.json").read_text())["packages"]) - 1,
            "system": [platform.system(), platform.machine()],
            "node": run(prime, env, "node", "--version"),
            "npm": None if args.source_only else run(prime, env, "npm", "--version"),
            "git": run(prime, env, "git", "--version"), "python": platform.python_version(),
            "tasks_per_wave": 5, "live_per_wave": 0 if args.source_only else 2, "runs": [],
            "workload": "source" if args.source_only else "guarded",
            "sessions": args.sessions, "setup_jobs": 0 if args.source_only else args.setup_jobs,
        }
        for i in range(args.trials):
            for mode in (("git", "twiggle") if i % 2 == 0 else ("twiggle", "git")):
                with tempfile.TemporaryDirectory(dir=root) as directory:
                    report["runs"].append(trial(Path(directory), env, mode, args.waves, args.large,
                                                sessions=args.sessions, source_only=args.source_only, wait=wait))
                checkpoint()
        if args.resources:
            report["resources"] = []
            for mode in ("git", "twiggle"):
                with tempfile.TemporaryDirectory(dir=root) as directory:
                    metrics = trial(Path(directory), env, mode, args.waves, args.large, measure=True,
                                    sessions=args.sessions, source_only=args.source_only, wait=wait)
                    report["resources"].append(metrics)
                    print(mode, metrics["waves"], file=sys.stderr)
                checkpoint()
        if args.prewarm:
            report["prewarmed"] = []
            for _ in range(args.trials):
                with tempfile.TemporaryDirectory(dir=root) as directory:
                    report["prewarmed"].append(trial(Path(directory), env, "prewarmed", 1, args.large,
                                                     sessions=args.sessions, wait=wait))
    report["headroom"] = {"limit_s": wait.limit, "waited_s": round(wait.spent, 3)}
    medians = {}
    for mode in ("git", "twiggle"):
        runs = [r for r in report["runs"] if r["mode"] == mode]
        totals = {key: statistics.median(sum(w[key] for w in r["waves"]) for r in runs)
                  for key in runs[0]["waves"][0] if key not in ("wave", "first_check_s")}
        totals["median_first_check_s"] = statistics.median(w["first_check_s"] for r in runs for w in r["waves"])
        totals["worktrees"] = statistics.median(r["worktrees"] for r in runs)
        medians[mode] = {k: round(v, 3) for k, v in totals.items()}
    report["median_totals"] = medians
    print(json.dumps(medians, indent=2))
    if args.json:
        write_report(args.json, report)
        partial.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
