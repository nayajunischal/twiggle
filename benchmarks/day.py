"""Compressed development day: six concurrent Relay writers, bursts, faults and idle gaps."""

import argparse
import json
import platform
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from fullstack import CLI, Task, child_cpu, run
from relay import (
    NEEDS,
    ROLES,
    check_ui,
    edit,
    finish,
    fixture,
    hold,
    live_tasks,
    pool_ids,
    prepare,
    relay_environment,
    resources,
    verify_apps,
    verify_removed,
    verify_repo,
)
from relay_checks import conflict, interrupt_writer, lock_change, verify_empty
from usage import monitor

HINTS = {"docs": "Update API runbook", "api": "Test FastAPI endpoint", "ui": "Build React UI",
         "full": "Full stack preview", "migrate": "Postgres migration", "audit": "Update README"}
IDLE = 12


def status(repo, env):
    return json.loads(run(repo, env, CLI, "status", "--json"))


def wave(repo, env, number, fault, seen, commits):
    def claim(role):
        branch = f"day-{number}-{role}"
        receipt = json.loads(run(repo, env, CLI, "start", ROLES.get(role, "codex-app"), branch,
                                 "--base", "main", "--reserve-only", "--task", HINTS[role]))
        if ",".join(receipt["requested_components"]) != NEEDS.get(role, ""):
            raise RuntimeError(f"Wrong task classification: {role}")
        return Task(branch, Path(receipt["path"]), receipt["session"])

    def work(role):
        task = tasks[role]
        setup = prepare(task, env, "docs" if role == "audit" else role)
        return setup, edit(task, env, role)

    def audit():
        # A fourth request arrives while all three foreground slots are in use.
        task = tasks["audit"]
        result = run(repo, env, CLI, "run", "--live", "--wait", "60", "--priority", "background",
                     "--release-on-success", task.lease, "--", "python3", "-c", """
import os, pathlib, sqlite3
file = pathlib.Path(os.environ['TWIGGLE_DB_PATH'])
assert not file.exists()
with sqlite3.connect(file) as db:
    db.execute("CREATE TABLE notes AS SELECT ? AS body", (pathlib.Path("RUNBOOK.md").read_text(),))
    print(db.execute("SELECT body FROM notes").fetchone()[0])
""")
        if task.branch not in result:
            raise RuntimeError("Queued check read another writer's file")
        return time.perf_counter()

    row = {"wave": number, "fault": fault}
    cpu, start = child_cpu(), time.perf_counter()
    with ThreadPoolExecutor(max_workers=len(HINTS)) as pool, monitor(row):
        tasks = dict(zip(HINTS, pool.map(claim, HINTS)))
        if len({t.path for t in tasks.values()}) != len(tasks):
            raise RuntimeError("Duplicate writer")
        row["acquire_s"] = round(time.perf_counter() - start, 3)
        setups, revisions = zip(*pool.map(work, HINTS))
        saved = dict(zip(HINTS, revisions))
        row["npm_installs"] = sum(s.get("npm") == "installed" for s in setups)
        row["venv_creations"] = sum(s.get("venv") == "created" for s in setups)
        ui = pool.submit(check_ui, tasks["ui"], env, repo.parent / f"build-{number}")
        launch = time.perf_counter()
        with live_tasks(env, tasks, {"api": "api", "full": "full", "migrate": "migrate"}, shared=True) as info:
            row["startup_s"] = round(time.perf_counter() - launch, 3)
            ui.result()
            ids = pool_ids(repo, env, {"postgres": 3, "redis": 1})
            row["container_starts"] = len(set(ids.values()) - seen)
            seen.update(ids.values())
            submitted = time.perf_counter()
            queued = pool.submit(audit)
            verify_apps(tasks, info)
            if fault == "interruption":
                saved["docs"] = interrupt_writer(tasks["docs"], env)
            else:
                docs = tasks["docs"]
                run(docs.path, env, *docs.command("git", "ls-files", "--error-unmatch", "api.py"))
            snapshot = status(repo, env)
            if snapshot["live"] != 3 or len(snapshot["queue"]) != 1:
                raise RuntimeError("Expected three live commands and one waiting")
            row["scheduled_limit"] = snapshot["resources"]["scheduled_limit"]
            row["pressure"] = snapshot["resources"]["pressure"]
            row.update(resources(repo, env, tasks, ids.values()))
        row["queued_check_s"] = round(queued.result() - submitted, 3)
        verify_empty(ids, env, repo)
        if fault == "conflict":
            conflict(repo, tasks["migrate"], env, shared=True, held=True)
        if fault == "lockfile":
            saved["full"] = lock_change(tasks["full"], env)
            row["npm_installs"] += 1
        list(pool.map(lambda role: finish(repo, env, "twiggle", tasks[role]), ROLES))
    verify_repo(repo, env, tasks, saved, "twiggle")
    commits.update({tasks[role].branch: commit for role, commit in saved.items()})
    row.update(elapsed_s=round(time.perf_counter() - start, 3), child_cpu_s=round(child_cpu() - cpu, 3))
    print(f"Wave {number}: {row['elapsed_s']} s, {fault or 'normal'}, {row['container_starts']} starts",
          file=sys.stderr, flush=True)
    return row


def exercise(repo, env, waves, seed):
    fixture(repo, env)
    seen, commits, rows = set(), {}, []
    faults = ["interruption", "conflict", "lockfile"] * max(1, waves // 5)
    faults += [None] * (waves - len(faults))
    random.Random(seed).shuffle(faults)
    start = time.perf_counter()
    with hold(repo, env, IDLE):
        for number, fault in enumerate(faults, 1):
            rows.append(wave(repo, env, number, fault, seen, commits))
            if number == waves // 2:
                # Leave the foreground holder running through one real idle deadline.
                idle = time.perf_counter()
                time.sleep(IDLE + 3)
                verify_removed(repo, env, seen)
                idle_elapsed = time.perf_counter() - idle
    verify_removed(repo, env, seen)
    state = status(repo, env)
    if (state["live"] or state["queue"] or state["services"]["held"]
            or state["activity"]["released"] != waves * len(HINTS) or state["pool"] != state["available"]):
        raise RuntimeError("Incomplete command, service or lease cleanup")
    heads = run(repo, env, "git", "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads/day-*")
    if dict(line.split() for line in heads.splitlines()) != commits:
        raise RuntimeError("Saved branches differ after reuse")
    return {"system": [platform.system(), platform.machine()], "seed": seed, "writers": len(HINTS),
            "saved_branches": len(commits), "containers": len(seen), "available": state["available"],
            "activity": state["activity"], "idle_max_s": IDLE, "idle_gap_s": round(idle_elapsed, 3),
            "elapsed_s": round(time.perf_counter() - start, 3), "waves": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--waves", type=int, default=10)
    parser.add_argument("--seed", type=int, default=713)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    if args.waves < 3:
        parser.error("at least three waves are needed to cover all faults")
    env = relay_environment()
    if args.offline:
        env.update(npm_config_offline="true", UV_OFFLINE="1")
    with TemporaryDirectory(prefix="twiggle-day-") as directory:
        repo = Path(directory).resolve() / "primary"
        report = exercise(repo, env, args.waves, args.seed)
    output = json.dumps(report, indent=2)
    print(output)
    if args.json:
        args.json.write_text(output + "\n")


if __name__ == "__main__":
    main()
