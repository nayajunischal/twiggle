#!/usr/bin/env python3
"""Untimed Relay isolation and recovery checks. Optional real host turns use account quota."""

import argparse
import json
import re
import select
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_sessions import exercise
from fullstack import CLI, run
from relay import (
    ROLES,
    acquire,
    edit,
    finish,
    fixture,
    live_tasks,
    prepare,
    relay_environment,
    verify_apps,
    verify_cleanup,
    verify_repo,
)


def check(task, env):
    return json.loads(run(task.path, env, CLI, "check", task.lease))


def refused(task, env, reason, *command):
    result = subprocess.run(command, cwd=task.path, env=env, capture_output=True,
                            text=True, check=False, timeout=120)
    if result.returncode == 0 or reason not in result.stderr:
        raise RuntimeError(f"Expected refusal: {reason}")
    return result.stderr


def interrupt_writer(task, env):
    command = task.command("python3", "-c", """
import sys
with open("draft.md", "w") as draft:
    draft.write("unfinished")
print("writing", flush=True)
sys.stdin.read()
""")
    with subprocess.Popen(command, cwd=task.path, env=env, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as proc:
        try:
            if not select.select([proc.stdout], [], [], 10)[0] or proc.stdout.readline().strip() != "writing":
                raise RuntimeError("Test writer failed to start")
            proc.terminate()  # Stop only the Twiggle supervisor, leaving its writer alive.
            proc.wait(timeout=10)
            refused(task, env, "still running", CLI, "release", task.lease)
        finally:
            proc.communicate(timeout=10)
    refused(task, env, "untracked changes", CLI, "release", task.lease)
    if (task.path / "draft.md").read_text() != "unfinished":
        raise RuntimeError("Interrupted draft was lost")
    run(task.path, env, "git", "add", "draft.md")
    run(task.path, env, "git", "commit", "-qm", "Recover draft")
    return run(task.path, env, "git", "rev-parse", "HEAD")


def conflict(repo, task, env):
    duplicate = task.path / "migrations/002_wrong.sql"
    duplicate.write_text("ALTER TABLE tickets ADD COLUMN conflicting boolean;\n")
    command = task.command(".venv/bin/python", "dev.py", "migrate", live=True)
    stderr = refused(task, env, "MigrationConflict: Conflicting migration", *command)
    project = re.search(r"Relay Compose project: (relay-[a-f0-9]{20})", stderr)
    if not project or check(task, env)["running"]:
        raise RuntimeError("Failed migration left an active command")
    verify_cleanup(repo, env, {"failed": {"project": project[1]}})
    duplicate.unlink()


def lock_change(task, env):
    before = check(task, env)
    if not before["preparation_matches"] or before["matching_components"] != ["node", "python"]:
        raise RuntimeError("Full setup was not recorded")
    package = task.path / "package.json"
    lockfile = task.path / "package-lock.json"
    manifest = json.loads(package.read_text())
    lock = json.loads(lockfile.read_text())
    # Promote an existing transitive type package; this works offline.
    for root in (manifest, lock["packages"][""]):
        root["devDependencies"]["csstype"] = lock["packages"]["node_modules/csstype"]["version"]
    package.write_text(json.dumps(manifest, indent=2) + "\n")
    lockfile.write_text(json.dumps(lock, indent=2) + "\n")
    run(task.path, env, "git", "commit", "-qam", "Change locked inputs")
    changed = check(task, env)
    if changed["preparation_matches"] or changed["matching_components"] != ["python"]:
        raise RuntimeError("Changed Node inputs should invalidate only Node and complete preparation")
    result = prepare(task, env, "full")
    if result != {"npm": "installed", "venv": "synced"} or not check(task, env)["preparation_matches"]:
        raise RuntimeError("Changed dependencies were not reinstalled")
    return run(task.path, env, "git", "rev-parse", "HEAD")


def clients(repo, tasks, env):
    def probe(role):
        task = tasks[role]
        receipt = {"host": ROLES[role], "session": task.lease, "branch": task.branch, "path": str(task.path)}
        result = exercise(repo, env, receipt, release=False)
        if not result["conversation"]:
            raise RuntimeError(f"{role}: unverified conversation")
        return result

    with ThreadPoolExecutor(max_workers=len(tasks)) as pool:
        print(json.dumps(dict(zip(tasks, pool.map(probe, tasks))), indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--signed-in", action="store_true", help="also run five real, two-turn host probes")
    parser.add_argument("--offline", action="store_true", help="require populated npm and uv caches")
    args = parser.parse_args()
    env = relay_environment()
    if args.offline:
        env.update(npm_config_offline="true", UV_OFFLINE="1")
    with TemporaryDirectory(prefix="twiggle-relay-check-") as directory:
        repo = Path(directory).resolve() / "primary"
        fixture(repo, env)
        tasks = {role: acquire(repo, env, "twiggle", role, 1) for role in ROLES}
        if len({task.path for task in tasks.values()}) != len(tasks):
            raise RuntimeError("Duplicate writer")
        commits = {}
        for role, task in tasks.items():
            prepare(task, env, "full" if role == "api" else role)
            commits[role] = edit(task, env, role)

        with live_tasks(env, tasks, {"api": "full", "full": "full", "migrate": "migrate"}) as info:
            for role in ("api", "full"):
                live = check(tasks[role], env)["live"]
                if live["url"] != info[role]["url"] or not live["revision_matches"]:
                    raise RuntimeError("Preview discovery mismatch")
            refused(tasks["full"], env, "still running", CLI, "release", tasks["full"].lease)
            refused(tasks["docs"], env, "all three live slots", *tasks["docs"].command("true", live=True))
            verify_apps(tasks, info, both_full=True)
            print("Isolated databases, workers, Redis results, ports and live permits: passed")
            if args.signed_in:
                clients(repo, tasks, env)
            commits["docs"] = interrupt_writer(tasks["docs"], env)
        verify_cleanup(repo, env, info)
        conflict(repo, tasks["migrate"], env)
        commits["full"] = lock_change(tasks["full"], env)
        for task in tasks.values():
            finish(repo, env, "twiggle", task)
        verify_repo(repo, env, tasks, commits, "twiggle")
        print("Interrupted writer, conflicting migration, lockfile invalidation and cleanup: passed")


if __name__ == "__main__":
    main()
