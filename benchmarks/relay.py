#!/usr/bin/env python3
"""Compare three ways to run five Relay tasks on a local Docker engine."""

import argparse
import json
import os
import platform
import select
import shutil
import signal
import statistics
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError

from fullstack import (
    CLI,
    ROOT,
    Task,
    add_worktree,
    child_cpu,
    environment,
    request,
    run,
)
from usage import disk_usage, monitor

APP = ROOT / "examples/relay"
FILES = (
    ".gitignore", "package.json", "package-lock.json", "pyproject.toml", "uv.lock", "compose.yaml",
    "tsconfig.json", "index.html", "src/main.tsx", "src/desk.css", "src/theme.css", "web.mjs",
    "api.py", "jobs.py", "store.py", "migrations/001_queue.sql", "dev.py", "prepare.py",
)
MODES = ("git", "manual", "twiggle")
SERVICE_MODES = ("twiggle", "shared", "held")
ROLES = {"ui": "claude", "api": "codex", "docs": "opencode", "migrate": "claude", "full": "codex"}
NEEDS = {"ui": "node", "api": "python", "migrate": "python", "full": "node,python"}
LIVE = ("api", "migrate", "full")


def fixture(repo, env):
    for name in FILES:
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(APP / name, target)
    run(repo, env, "git", "init", "-q", "-b", "main")
    run(repo, env, "git", "add", ".")
    run(repo, env, "git", "commit", "-qm", "Relay")
    (repo / "private.txt").write_text("protected\n")


def acquire(repo, env, mode, role, number):
    branch = f"relay-{number}-{role}"
    if mode in SERVICE_MODES:
        flags = ["--cold"] if role == "docs" else ["--needs", NEEDS[role]]
        info = json.loads(run(repo, env, CLI, "start", ROLES[role], branch, "--reserve-only",
                              "--base", "main", *flags))
        return Task(branch, Path(info["path"]), info["session"])
    path = repo.parent / (role if mode == "manual" else branch)
    if mode == "manual" and path.exists():
        run(path, env, "git", "switch", "--no-track", "-c", branch, "main")
    else:
        add_worktree(repo, env, branch, path)
    return Task(branch, path)


def prepare(task, env, role):
    if role == "docs":
        return {}
    cmd = ["python3", "prepare.py", role]
    if task.lease:
        flags = ["--prepare"] if role == "full" else ["--prepare-part", NEEDS[role]]
        cmd = [CLI, "run", *flags, task.lease, "--", *cmd]
    return json.loads(run(task.path, env, *cmd))


def edit(task, env, role):
    if role in ("ui", "full"):
        page = task.path / "index.html"
        page.write_text(page.read_text().replace("Support queue", task.branch))
    elif role == "api":
        with (task.path / "api.py").open("a") as source:
            source.write(f'\n\n@app.get("/api/revision")\ndef revision():\n    return "{task.branch}"\n')
    elif role == "migrate":
        (task.path / "migrations/002_open.sql").write_text(
            f"-- {task.branch}\nCREATE INDEX open_queue ON tickets (urgent, id) WHERE NOT resolved;\n")
    else:
        (task.path / "RUNBOOK.md").write_text(
            f"# {task.branch}\n\nRun `.venv/bin/python dev.py api` for the [API](api.py).\n")
    run(task.path, env, "git", "add", ".")
    run(task.path, env, "git", "commit", "-qm", task.branch)
    return run(task.path, env, "git", "rev-parse", "HEAD")


def finish(repo, env, mode, task):
    if mode in SERVICE_MODES:
        run(repo, env, CLI, "release", task.lease)
    elif mode == "manual":
        run(task.path, env, "git", "switch", "--detach")
    else:
        run(repo, env, "git", "worktree", "remove", task.path)


def check_ui(task, env, output):
    run(task.path, env, *task.command("npm", "run", "build", "--", "--outDir", output))
    if task.branch not in (output / "index.html").read_text():
        raise RuntimeError("UI build used the wrong branch")


@contextmanager
def launch(task, env, mode, shared=False):
    services = "postgres,redis" if mode in ("full", "preview") else "postgres"
    command = task.command(".venv/bin/python", "dev.py", mode, "--until-eof", live=True,
                           services=services if shared else None)
    with subprocess.Popen(command, cwd=task.path, env=env, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True, start_new_session=True) as proc:
        try:
            yield proc
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=120)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGTERM)
                proc.wait(timeout=30)
                raise
            if proc.returncode:
                raise RuntimeError(f"Relay {mode} exited with status {proc.returncode}")


def containers(repo, env, project, *, stopped=False):
    label = f"label=com.docker.compose.project={project}"
    args = ["-a"] if stopped else []
    return run(repo, env, "docker", "ps", *args, "-q", "--filter", label).splitlines()


@contextmanager
def live_tasks(env, tasks, modes, shared=False):
    with ExitStack() as stack:
        processes = {role: stack.enter_context(launch(tasks[role], env, mode, shared))
                     for role, mode in modes.items()}
        info = {}
        try:
            for role, proc in processes.items():
                if not select.select([proc.stdout], [], [], 120)[0]:
                    raise RuntimeError(f"Timed out starting {role}")
                line = proc.stdout.readline()
                if not line:
                    raise RuntimeError(f"Missing {role} readiness record")
                info[role] = json.loads(line)
                if info[role]["schema"] != (2 if role == "migrate" else 1):
                    raise RuntimeError("Unexpected database schema")
            projects = {item["project"] for item in info.values()}
            urls = {item["url"] for item in info.values() if "url" in item}
            if len(projects) != len(info) or len(urls) != sum(m != "migrate" for m in modes.values()):
                raise RuntimeError("App namespaces or preview URLs collided")
            yield info
        finally:
            # Signal all three projects before joining any one of them.
            for proc in processes.values():
                proc.stdin.close()


def verify_cleanup(repo, env, info):
    for item in info.values():
        project = item["project"]
        label = f"label=com.docker.compose.project={project}"
        if containers(repo, env, project, stopped=True) or any(
            run(repo, env, "docker", kind, "ls", "-q", "--filter", label) for kind in ("network", "volume")
        ):
            raise RuntimeError(f"Compose cleanup incomplete for {project}")


def pool_ids(repo, env, expected):
    pools = {}
    for path in (repo / ".git/twiggle").glob("service-*.json"):
        state = json.loads(path.read_text())
        kind = path.stem.removeprefix("service-")
        if len(state["users"]) != expected.get(kind):
            raise RuntimeError(f"Unexpected {kind} reservations")
        pools[kind] = state["id"]
    if set(pools) != set(expected):
        raise RuntimeError("Unexpected service allocation")
    if pools:
        running = run(repo, env, "docker", "ps", "--no-trunc", "-q", "--filter", "label=dev.twiggle.service")
        if not set(pools.values()).issubset(running.splitlines()):
            raise RuntimeError("Missing shared container")
    return pools


def verify_removed(repo, env, ids):
    pool_ids(repo, env, {})
    remaining = run(repo, env, "docker", "ps", "-aq", "--no-trunc", "--filter", "label=dev.twiggle.service")
    if set(ids).intersection(remaining.splitlines()):
        raise RuntimeError("Shared containers left behind")


@contextmanager
def hold(repo, env, idle_seconds=None):
    flags = ["--idle-seconds", str(idle_seconds)] if idle_seconds else []
    with subprocess.Popen([CLI, "services", "hold", *flags], cwd=repo, env=env, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as proc:
        try:
            if not select.select([proc.stdout], [], [], 10)[0] or not json.loads(proc.stdout.readline())["held"]:
                raise RuntimeError("Service batch did not start")
            yield
        finally:
            proc.stdin.close()
            if proc.wait(timeout=120):
                raise RuntimeError("Batch did not close cleanly")


def expect_error(code, *args):
    try:
        request(*args)
    except HTTPError as error:
        if error.code == code:
            return
        raise
    raise RuntimeError(f"Expected HTTP {code}")


def verify_apps(tasks, info, *, both_full=False):
    for role in ("api", "full"):
        url = info[role]["url"]
        marker = tasks[role].branch
        if role == "api" and request(url, "/api/revision") != marker:
            raise RuntimeError("Wrong API revision")
        if role == "full" and marker not in request(url):
            raise RuntimeError("Wrong frontend revision")
        expect_error(422, url, "/api/tickets", "POST", {"customer": "", "subject": "invalid"})
        ticket = request(url, "/api/tickets", "POST", {"customer": "Relay test", "subject": marker, "urgent": True})
        path = f"/api/tickets/{ticket['id']}"
        update = {"version": ticket["version"], "resolved": True}
        saved = request(url, path, "PATCH", update)
        expect_error(409, url, path, "PATCH", update)
        request(url, path, "PATCH", {"version": saved["version"], "resolved": False})

    for role in ("api", "full"):
        url = info[role]["url"]
        rows = request(url, "/api/tickets")
        if len(rows) != 7 or rows[0]["subject"] != tasks[role].branch or rows[0]["version"] != 3:
            raise RuntimeError("Ticket missing or visible across databases")
        if role == "api" and not both_full:
            expect_error(404, url, "/api/handoffs", "POST")
            continue
        job = request(url, "/api/handoffs", "POST")["id"]
        path = f"/api/handoffs/{job}"
        deadline = time.monotonic() + 15
        while not (sheet := request(url, path)["sheet"]):
            if time.monotonic() >= deadline:
                raise RuntimeError("Celery did not return a handoff")
            time.sleep(0.05)
        if (sheet["open"], sheet["urgent"]) != (6, 3) or tasks[role].branch not in sheet["lines"][0]:
            raise RuntimeError("Wrong worker or stale result")
        if both_full:
            other = "api" if role == "full" else "full"
            if request(info[other]["url"], path)["sheet"] is not None:
                raise RuntimeError("Redis result visible in the other stack")


def resources(repo, env, tasks, ids):
    memory = cpu = 0
    for container in ids:
        stats = run(repo, env, "docker", "exec", container, "cat",
                    "/sys/fs/cgroup/memory.current", "/sys/fs/cgroup/cpu.stat").splitlines()
        memory += int(stats[0])
        cpu += int(dict(line.split() for line in stats[1:])["usage_usec"])
    roots = [t.path / folder for t in tasks.values() for folder in ("node_modules", ".venv")]
    return {"container_memory_mib": round(memory / 2**20, 2), "container_cpu_s": cpu / 1e6,
            **disk_usage(roots)}


def verify_repo(repo, env, tasks, commits, mode):
    if (run(repo, env, "git", "status", "--porcelain", "--ignored") != "?? private.txt"
            or (repo / "private.txt").read_text() != "protected\n"
            or run(repo, env, "git", "branch", "--show-current") != "main"):
        raise RuntimeError("Primary checkout modified")
    for role, commit in commits.items():
        if run(repo, env, "git", "rev-parse", tasks[role].branch) != commit:
            raise RuntimeError("Task commit lost")
    if mode in SERVICE_MODES:
        status = json.loads(run(repo, env, CLI, "status", "--json"))
        if status["available"] != status["pool"] or status["live"] or any((repo / ".git/twiggle").glob("*.ticket")):
            raise RuntimeError("Leaked lease, permit or session")


def wave(repo, env, mode, number, seen, metrics=None):
    shared = mode in ("shared", "held")
    with ThreadPoolExecutor(max_workers=5) as pool:
        def parallel(fn):
            return dict(zip(ROLES, pool.map(fn, ROLES)))

        cpu = child_cpu()
        start = time.perf_counter()
        tasks = parallel(lambda role: acquire(repo, env, mode, role, number))
        if len({t.path for t in tasks.values()}) != 5:
            raise RuntimeError("Duplicate writer")
        acquired = time.perf_counter()
        setups = parallel(lambda role: prepare(tasks[role], env, role))
        prepared = time.perf_counter()
        commits = parallel(lambda role: edit(tasks[role], env, role))
        edited = time.perf_counter()
        ui = pool.submit(check_ui, tasks["ui"], env, repo.parent / f"ui-{number}")
        docs = tasks["docs"]
        link = pool.submit(run, docs.path, env, *docs.command("git", "ls-files", "--error-unmatch", "api.py"))
        with live_tasks(env, tasks, {role: role for role in LIVE}, shared) as info:
            ready = time.perf_counter()
            ui.result()
            link.result()
            if docs.branch not in (docs.path / "RUNBOOK.md").read_text():
                raise RuntimeError("Wrong runbook")
            if shared:
                ids = list(pool_ids(repo, env, {"postgres": 3, "redis": 1}).values())
            else:
                ids = [cid for item in info.values() for cid in containers(repo, env, item["project"])]
            if len(set(ids)) != (2 if shared else 4):
                raise RuntimeError("Unexpected number of containers")
            verify_apps(tasks, info)
            if metrics is not None:
                metrics.update(resources(repo, env, tasks, ids))
            verified = time.perf_counter()
        down = time.perf_counter()
        parallel(lambda role: finish(repo, env, mode, tasks[role]))
        end = time.perf_counter()
        cpu = child_cpu() - cpu
    started = len(set(ids) - seen)
    seen.update(ids)
    if mode == "held":
        idle = pool_ids(repo, env, {"postgres": 0, "redis": 0})
        if set(idle.values()) != seen:
            raise RuntimeError("Held service was replaced")
    elif shared:
        verify_removed(repo, env, ids)
    else:
        verify_cleanup(repo, env, info)
    verify_repo(repo, env, tasks, commits, mode)
    return {
        "wave": number, "total_s": end - start, "child_cpu_s": cpu, "containers": len(ids),
        "containers_started": started,
        "acquire_s": acquired - start, "prepare_s": prepared - acquired, "edit_s": edited - prepared,
        "startup_s": ready - edited, "verify_s": verified - ready, "teardown_s": down - verified,
        "release_s": end - down, "worktrees": [str(t.path) for t in tasks.values()],
        "npm_installs": sum(row.get("npm") == "installed" for row in setups.values()),
        "venv_creations": sum(row.get("venv") == "created" for row in setups.values()),
    }


def trial(root, env, mode, waves, measure=False):
    with TemporaryDirectory(dir=root) as directory:
        repo = Path(directory) / "primary"
        fixture(repo, env)
        results = []
        paths, seen = set(), set()
        start = time.perf_counter()
        with hold(repo, env) if mode == "held" else nullcontext():
            opening = time.perf_counter() - start
            previous_cpu = 0
            for number in range(1, waves + 1):
                if measure:
                    metrics = {"wave": number}
                    with monitor(metrics):
                        wave(repo, env, mode, number, seen, metrics)
                    if mode == "held":
                        current = metrics["container_cpu_s"]
                        metrics["container_cpu_s"] = round(current - previous_cpu, 6)
                        previous_cpu = current
                    results.append(metrics)
                else:
                    row = wave(repo, env, mode, number, seen)
                    paths.update(row.pop("worktrees"))
                    results.append(row)
            start, cpu = time.perf_counter(), child_cpu()
        if mode == "held":
            closing = time.perf_counter() - start
            if not measure:
                results[0]["startup_s"] += opening
                results[0]["total_s"] += opening
                results[-1]["teardown_s"] += closing
                results[-1]["total_s"] += closing
                results[-1]["child_cpu_s"] += child_cpu() - cpu
            verify_removed(repo, env, seen)
        result = {"mode": mode, "waves": results}
        if not measure:
            result["worktrees"] = len(paths)
            for row in results:
                print(f"{mode:7s} wave {row['wave']}: {row['total_s']:.2f}s, {row['npm_installs']} npm installs, "
                      f"{row['venv_creations']} new venvs, {row['containers_started']} starts", file=sys.stderr)
        return result


def relay_environment():
    env = {k: v for k, v in environment().items() if not k.startswith(
        ("RELAY_", "UV_", "VIRTUAL_ENV", "PYTHON", "COMPOSE_", "CELERY_"))}
    env.update(UV_NO_CONFIG="1", UV_PYTHON_DOWNLOADS="never", UV_LINK_MODE="copy")
    return env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--waves", type=int, default=2)
    parser.add_argument("--trials", type=int, default=1)
    parser.add_argument("--offline", action="store_true", help="require populated npm and uv caches")
    parser.add_argument("--resources", action="store_true", help="separate RSS, cgroup v2 and disk pass")
    strategies = parser.add_mutually_exclusive_group()
    strategies.add_argument("--compare-services", action="store_true",
                            help="compare Twiggle with Compose, overlapping engines and a foreground batch hold")
    strategies.add_argument("--compare-all", action="store_true",
                            help="include fresh Git and manual pooling alongside the three service strategies")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    if min(args.trials, args.waves) < 1:
        parser.error("waves and trials must be positive")
    env = relay_environment()
    offline = dict(env, npm_config_offline="true", UV_OFFLINE="1")
    with TemporaryDirectory(prefix="twiggle-relay-") as directory:
        root = Path(directory).resolve()
        docker = run(root, env, "docker", "version", "--format", "{{.Server.Version}}")
        images = run(root, env, "docker", "image", "inspect", "--format", "{{.Id}}",
                     "postgres:17-bookworm", "redis:7-alpine").splitlines()
        prime = root / "prime"
        fixture(prime, env)
        run(prime, offline if args.offline else env, "python3", "prepare.py", "full")
        report = {
            "system": [platform.system(), platform.machine()], "docker": docker, "images": images,
            "compose": run(root, env, "docker", "compose", "version", "--short"),
            "node": run(root, env, "node", "-v"), "npm": run(root, env, "npm", "-v"),
            "uv": run(root, env, "uv", "--version"), "python": run(prime, env, ".venv/bin/python", "-V"),
            "tasks": list(ROLES), "twiggle_needs": {**NEEDS, "docs": "cold"}, "runs": [],
        }
        modes = SERVICE_MODES if args.compare_services else MODES
        if args.compare_all:
            modes = (*MODES, "shared", "held")
        for i in range(args.trials):
            shift = i % len(modes)
            for mode in modes[shift:] + modes[:shift]:
                report["runs"].append(trial(root, offline, mode, args.waves))
        if args.resources:
            report["resources"] = [trial(root, offline, mode, args.waves, measure=True) for mode in modes]
    totals = {}
    for mode in modes:
        runs = [r for r in report["runs"] if r["mode"] == mode]
        totals[mode] = {key: round(statistics.median(sum(w[key] for w in r["waves"]) for r in runs), 3)
                        for key in runs[0]["waves"][0] if key != "wave"}
        totals[mode]["worktrees"] = statistics.median(r["worktrees"] for r in runs)
    report["median_totals"] = totals
    print(json.dumps(totals, indent=2))
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
