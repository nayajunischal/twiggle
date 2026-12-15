#!/usr/bin/env python3
"""Timed discovery and two five-writer waves in a disposable mixed monorepo."""

import argparse
import json
import platform
import shutil
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from fullstack import CLI, INSTALL, Task, copy_app, run
from relay import APP, finish, relay_environment, verify_repo

PARTS = {"coffee": "node:apps/coffee", "desk": "node:apps/desk", "api": "python:services/api",
         "libraries": "node:platform", "docs": ""}
HINTS = {"coffee": "Node tests in apps/coffee/test", "desk": "Check apps/desk/src/main.tsx",
         "api": "Test services/api/api.py", "libraries": "npm test platform/packages/feature-0",
         "docs": "Update README"}


def fixture(repo, env, count):
    copy_app(repo / "apps/coffee", large=True)
    for folder, files in {
        "apps/desk": ("package.json", "package-lock.json", "tsconfig.json", "src/main.tsx",
                      "src/theme.css", "src/desk.css", "index.html"),
        "services/api": ("pyproject.toml", "uv.lock", "api.py", "jobs.py", "store.py", "migrations/001_queue.sql"),
    }.items():
        for name in files:
            dest = repo / folder / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(APP / name, dest)
    (repo / ".gitignore").write_text("node_modules/\n.venv/\n__pycache__/\n")
    (repo / "README.md").write_text("# Operations\n")
    workspace = repo / "platform"
    workspace.mkdir()
    (workspace / "package.json").write_text(json.dumps({
        "name": "platform", "private": True, "workspaces": ["packages/*"], "scripts": {"test": "node verify.cjs"},
    }))
    for index in range(count):
        package = workspace / "packages" / f"feature-{index}"
        package.mkdir(parents=True)
        (package / "package.json").write_text(json.dumps({
            "name": f"@platform/feature-{index}", "version": "1.0.0", "scripts": {"check": "node index.js"},
        }))
        for number in range(10):
            (package / f"rule-{number}.js").write_text(f"module.exports = {index} + {number};\n")
        (package / "index.js").write_text("module.exports = " + " + ".join(
            f"require('./rule-{number}')" for number in range(10)) + ";\n")
    (workspace / "verify.cjs").write_text(
        f"for (let i = 0; i < {count}; i++) "
        "require('node:assert').equal(require(`@platform/feature-${i}`), 10*i+45);\n")
    run(workspace, env, "npm", "install", "--offline", "--package-lock-only", "--ignore-scripts", "--no-audit",
        "--no-fund")
    run(repo, env, "git", "init", "-q", "-b", "main")
    run(repo, env, "git", "add", ".")
    run(repo, env, "git", "commit", "-qm", "Mixed monorepo")
    (repo / "private.txt").write_text("protected\n")


def discovery(repo, env, baseline, trials):
    clients = {"scoped": CLI}
    if baseline:
        clients["baseline"] = baseline.resolve(strict=True)
    samples = {key: [] for key in clients}
    expected = None
    for trial in range(trials):
        for key in (reversed(clients) if trial % 2 else clients):
            start = time.perf_counter()
            result = json.loads(run(repo, env, clients[key], "inspect"))["profile"]
            samples[key].append(round((time.perf_counter() - start) * 1000, 2))
            if expected is not None and result["scripts"] != expected:
                raise RuntimeError("Script discovery changed between runs")
            expected = result["scripts"]
            if key == "scoped" and not set(filter(None, PARTS.values())).issubset(result["component_fingerprints"]):
                raise RuntimeError("Missing locked install roots")
    if (repo / ".git/twiggle").exists():
        raise RuntimeError("Inspection allocated a pool")
    return {"manifests": len(expected), "inspect_ms": samples,
            "median_ms": {key: statistics.median(values) for key, values in samples.items()}}


def wave(repo, env, number, previous):
    roles = list(PARTS) if not previous else list(reversed(PARTS))

    def claim(role):
        branch = f"wave-{number}-{role}"
        part = PARTS[role]
        flags = ["--task", HINTS[role]] if previous else (["--needs", part] if part else ["--cold"])
        result = json.loads(run(repo, env, CLI, "start", "codex", branch, "--reserve-only", "--base", "main", *flags))
        if result["requested_components"] != ([part] if part else []):
            raise RuntimeError(f"Wrong install root for {role}")
        if previous and (result["path"] != str(previous[role].path)
                         or result["matching_components"] != ([part] if part else [])):
            raise RuntimeError(f"Lost the prepared {role} worktree")
        return Task(branch, Path(result["path"]), result["session"]), bool(result["matching_components"])

    def verify(role):
        task = tasks[role]
        part = PARTS[role]
        folder = part.partition(":")[2]
        if part:
            if not previous:
                command = (["uv", "sync", "--project", folder, "--locked", "--python", "3.13"]
                           if role == "api" else [*INSTALL, "--prefix", folder])
                run(repo, env, CLI, "run", "--prepare-part", part, task.lease, "--", *command)
            if json.loads(run(repo, env, CLI, "check", task.lease))["matching_components"] != [part]:
                raise RuntimeError(f"Unexpected {role} preparation")
        files = {"docs": "README.md", "coffee": "orders.js", "api": "api.py",
                 "desk": "src/main.tsx", "libraries": "verify.cjs"}
        with (task.path / folder / files[role]).open("a") as source:
            source.write(f"\n{'#' if role in ('docs', 'api') else '//'} {task.branch}\n")
        run(task.path, env, "git", "commit", "-qam", task.branch)
        checks = {
            "docs": ["git", "ls-files", "--error-unmatch", "services/api/api.py"],
            "coffee": ["npm", "--prefix", folder, "test"],
            "desk": ["npm", "--prefix", folder, "run", "check"],
            "libraries": ["npm", "--prefix", folder, "test"],
            "api": ["services/api/.venv/bin/python", "-c",
                    ("import sys; sys.path.insert(0,'services/api'); from api import Ticket; "
                     "assert Ticket(customer=' Quinn ',subject='Delivery').customer == 'Quinn'")],
        }
        run(task.path, env, *task.command(*checks[role]))
        return run(task.path, env, "git", "rev-parse", "HEAD")

    with ThreadPoolExecutor(max_workers=5) as pool:
        start = time.perf_counter()
        claimed, hits = zip(*pool.map(claim, roles))
        tasks = dict(zip(roles, claimed))
        acquired = time.perf_counter()
        if len({t.path for t in tasks.values()}) != len(roles):
            raise RuntimeError("Duplicate writer")
        commits = dict(zip(roles, pool.map(verify, roles)))
        list(pool.map(lambda task: finish(repo, env, "twiggle", task), tasks.values()))
        end = time.perf_counter()
    verify_repo(repo, env, tasks, commits, "twiggle")
    return tasks, {"wave": number, "acquire_s": round(acquired - start, 3), "elapsed_s": round(end - start, 3),
                   "prepared_hits": sum(hits), "writers": len(tasks)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packages", type=int, default=96)
    parser.add_argument("--trials", type=int, default=3, help="number of inspect samples per CLI")
    parser.add_argument("--baseline-cli", type=Path, help="trusted older Twiggle executable for inspect only")
    parser.add_argument("--offline", action="store_true", help="use only populated package caches")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    if min(args.trials, args.packages) < 1:
        parser.error("trials and packages must be positive")
    env = relay_environment()
    if args.offline:
        env.update(npm_config_offline="true", UV_OFFLINE="1")
    with TemporaryDirectory(prefix="twiggle-monorepo-") as tmp:
        repo = Path(tmp).resolve() / "primary"
        fixture(repo, env, args.packages)
        report = {"system": [platform.system(), platform.machine()], "workspace_packages": args.packages,
                  "tracked_files": len(run(repo, env, "git", "ls-files").splitlines()),
                  **discovery(repo, env, args.baseline_cli, args.trials), "waves": []}
        tasks = {}
        for number in (1, 2):
            tasks, result = wave(repo, env, number, tasks)
            report["waves"].append(result)
    output = json.dumps(report, indent=2)
    print(output)
    if args.json:
        args.json.write_text(output + "\n")


if __name__ == "__main__":
    main()
