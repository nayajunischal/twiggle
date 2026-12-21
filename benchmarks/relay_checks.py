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
    hold,
    live_tasks,
    pool_ids,
    prepare,
    relay_environment,
    verify_apps,
    verify_cleanup,
    verify_removed,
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


def conflict(repo, task, env, shared=False, held=False):
    duplicate = task.path / "migrations/002_wrong.sql"
    duplicate.write_text("ALTER TABLE tickets ADD COLUMN conflicting boolean;\n")
    command = task.command(".venv/bin/python", "dev.py", "migrate", live=True,
                           services="postgres" if shared else None)
    stderr = refused(task, env, "MigrationConflict: Conflicting migration", *command)
    project = re.search(r"Relay Compose project: (relay-[a-f0-9]{20})", stderr)
    if check(task, env)["running"]:
        raise RuntimeError("Failed migration left an active command")
    if held:
        state = json.loads(run(repo, env, CLI, "status", "--json"))
        if any(row["users"] for row in state["services"]["pools"].values()):
            raise RuntimeError("Failed migration left service users behind")
    elif shared:
        pool_ids(repo, env, {})
    elif project:
        verify_cleanup(repo, env, {"failed": {"project": project[1]}})
    else:
        raise RuntimeError("Failed migration didn't report its project")
    duplicate.unlink()


def verify_empty(ids, env, repo):
    # Query these two test containers directly; never expose login URLs in reports.
    if run(repo, env, "docker", "exec", ids["postgres"], "psql", "-AtU", "postgres", "-c",
           "SELECT datname FROM pg_database WHERE datname LIKE 'tw%' "
           "UNION SELECT rolname FROM pg_roles WHERE rolname LIKE 'tw%'"):
        raise RuntimeError("A retired task database or login survived")
    redis = ["docker", "exec", ids["redis"], "redis-cli", "-e"]
    if run(repo, env, *redis, "ACL", "USERS") != "default" or any(
        run(repo, env, *redis, "-n", db, "DBSIZE") != "0" for db in ("0", "1")
    ):
        raise RuntimeError("A retired Redis login or key survived")


def service_recovery(repo, env, tasks):
    first, peer = tasks["api"], tasks["full"]
    cache_only = peer.command(".venv/bin/python", "-c", """
import os, redis
assert "TWIGGLE_POSTGRES_URL" not in os.environ
cache = redis.Redis.from_url(os.environ["TWIGGLE_REDIS_URL"] + "/1")
cache.set(os.environ["TWIGGLE_NAMESPACE"] + ":result", "temporary")
""", live=True, services="redis")
    owner_script = """
import os, sys, redis, psycopg
name = os.environ["TWIGGLE_NAMESPACE"]
with psycopg.connect(os.environ["TWIGGLE_POSTGRES_URL"]) as db:
    db.execute("CREATE TABLE private_data (id integer)")
cache = redis.Redis.from_url(os.environ["TWIGGLE_REDIS_URL"])
cache.set(name + ":ticket", "private")
print(name, flush=True)
sys.stdin.read()
assert cache.get(name + ":ticket") == b"private"
print("preserved", flush=True)
"""
    owner = first.command(".venv/bin/python", "-c", owner_script, live=True, services="postgres,redis")
    with hold(repo, env):
        pool_ids(repo, env, {})
        run(peer.path, env, *cache_only)
        initial = pool_ids(repo, env, {"redis": 0})
        with subprocess.Popen(owner, cwd=first.path, env=env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True) as proc:
            try:
                if not select.select([proc.stdout], [], [], 60)[0]:
                    raise RuntimeError("Shared service probe did not start")
                other = proc.stdout.readline().strip()
                if not re.fullmatch("tw[a-f0-9]{24}", other):
                    raise RuntimeError("Missing service namespace")
                ids = pool_ids(repo, env, {"postgres": 1, "redis": 1})
                if initial["redis"] != ids["redis"]:
                    raise RuntimeError("A second request replaced the held cache")
                proc.kill()
                proc.wait(timeout=10)
                run(repo, env, CLI, "services", "gc")
                pool_ids(repo, env, {"postgres": 1, "redis": 1})
                probe = peer.command(".venv/bin/python", "-c", """
import os, sys, redis, psycopg
other = sys.argv[1]
url = os.environ["TWIGGLE_POSTGRES_URL"]
with psycopg.connect(url) as db:
    assert db.execute("SELECT current_user").fetchone()[0] != other
try:
    psycopg.connect(url, dbname=other, connect_timeout=3).close()
except psycopg.OperationalError as error:
    if "permission denied for database" not in str(error):
        raise
else:
    raise RuntimeError("Cross-task database access succeeded")
cache = redis.Redis.from_url(os.environ["TWIGGLE_REDIS_URL"])
assert cache.ping()
for command in (("GET", other + ":ticket"), ("SET", other + ":ticket", "wrong"),
                ("PUBLISH", other + ":jobs", "wrong"), ("FLUSHDB",)):
    try:
        cache.execute_command(*command)
    except redis.exceptions.NoPermissionError:
        continue
    raise RuntimeError("Cross-task or destructive Redis operation succeeded")
""", other, live=True, services="postgres,redis")
                run(peer.path, env, *probe)
                pool_ids(repo, env, {"postgres": 1, "redis": 1})
            finally:
                proc.stdin.close()
            if not select.select([proc.stdout], [], [], 10)[0] or proc.stdout.readline().strip() != "preserved":
                raise RuntimeError("Surviving child lost its private data")
            if proc.stdout.read():
                raise RuntimeError("Unexpected output after exit")
        run(repo, env, CLI, "services", "gc")
        pool_ids(repo, env, {"postgres": 0, "redis": 0})
        verify_empty(ids, env, repo)
        # Now leave stdin open beyond the deadline. The surviving guardian
        # must retire its user data, without a gc call or a replacement app.
        abandoned = [CLI, "run", "--live", "--orphan-grace", "2", "--services", "postgres,redis",
                     first.lease, "--", ".venv/bin/python", "-c", owner_script]
        with subprocess.Popen(abandoned, cwd=first.path, env=env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True) as proc:
            try:
                if not select.select([proc.stdout], [], [], 60)[0] or not re.fullmatch(
                    "tw[a-f0-9]{24}", proc.stdout.readline().strip()
                ):
                    raise RuntimeError("Abandoned service probe did not start")
                proc.kill()
                proc.wait(timeout=10)
                if not select.select([proc.stdout], [], [], 30)[0] or proc.stdout.read():
                    raise RuntimeError("Expected automatic retirement after the orphan grace period")
            finally:
                proc.stdin.close()
        if check(first, env)["running"] or pool_ids(repo, env, {"postgres": 0, "redis": 0}) != ids:
            raise RuntimeError("Orphan shutdown leaked the reservation or changed a held engine")
        verify_empty(ids, env, repo)
    verify_removed(repo, env, ids.values())
    print("Cross-task access denied; surviving child protected; abandoned data reclaimed: passed")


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
    parser.add_argument("--shared", action="store_true", help="exercise Twiggle's shared Docker services")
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

        modes = {"api": "preview" if args.shared else "full", "full": "full", "migrate": "migrate"}
        with live_tasks(env, tasks, modes, args.shared) as info:
            if args.shared:
                ids = pool_ids(repo, env, {"postgres": 3, "redis": 2})
                if info["api"]["worker"] != "deferred" or info["full"]["worker"] != "ready":
                    raise RuntimeError("Unexpected worker allocation")
                task = tasks["full"]
                cmd = [task.lease, "--", ".venv/bin/python", "dev.py", "full", "--until-eof"]
                reused = json.loads(run(task.path, env, CLI, "run", "--reuse-live",
                                        "--services", "redis,postgres", *cmd))
                if reused["action"] != "reused" or reused["live"]["url"] != info["full"]["url"]:
                    raise RuntimeError("Matching service preview not reused")
                refused(task, env, "differs", CLI, "run", "--reuse-live", "--services", "postgres", *cmd)
            for role in ("api", "full"):
                live = check(tasks[role], env)["live"]
                if live["url"] != info[role]["url"] or not live["revision_matches"]:
                    raise RuntimeError("Preview discovery mismatch")
            refused(tasks["full"], env, "still running", CLI, "release", tasks["full"].lease)
            refused(tasks["docs"], env, "all live slots are busy", *tasks["docs"].command("true", live=True))
            verify_apps(tasks, info, both_full=True)
            print("Isolated databases, workers, Redis results, ports and live permits: passed")
            if args.signed_in:
                clients(repo, tasks, env)
            commits["docs"] = interrupt_writer(tasks["docs"], env)
        if args.shared:
            verify_removed(repo, env, ids.values())
            service_recovery(repo, env, tasks)
        else:
            verify_cleanup(repo, env, info)
        conflict(repo, tasks["migrate"], env, args.shared)
        commits["full"] = lock_change(tasks["full"], env)
        for task in tasks.values():
            finish(repo, env, "twiggle", task)
        verify_repo(repo, env, tasks, commits, "twiggle")
        print("Interrupted writer, conflicting migration, lockfile invalidation and cleanup: passed")


if __name__ == "__main__":
    main()
