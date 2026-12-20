"""Compare end-to-end locked setup on the same change in two warm worktrees.

Run with python3 -EBS benchmarks/sync.py pnpm uv yarn poetry. All archives
are local. Byte counts are logical file churn, not physical disk writes:
APFS clones, compression and the managers' shared caches affect those.
"""

import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "skills/twiggle/scripts"))


def files(folder):
    result = {}
    for path in folder.rglob("*"):
        if not path.is_symlink() and path.is_file():
            info = path.stat()
            result[path.relative_to(folder)] = (info.st_ino, info.st_ctime_ns, info.st_size)
    return result


def trial(repo, manager, count, rounds):
    import sync_fixture as fixture
    import sync_verify

    env = fixture.offline(dict(os.environ, XDG_STATE_HOME=str(repo.parent / "state"),
                               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                               GIT_AUTHOR_NAME="Benchmark", GIT_COMMITTER_NAME="Benchmark",
                               GIT_AUTHOR_EMAIL="bench@example.org", GIT_COMMITTER_EMAIL="bench@example.org"))
    node = manager in fixture.NODE
    part = "node" if node else "python"

    def run(*cmd):
        result = subprocess.run(cmd, cwd=repo, env=env, capture_output=True, text=True, timeout=180)
        if result.returncode:
            raise RuntimeError(result.stderr or result.stdout)
        return result.stdout

    def cli(*args):
        return json.loads(run(ROOT / "twiggle", *args))

    def commit(packages):
        fixture.project(repo, manager, packages, env)
        run("git", "add", ".")
        run("git", "commit", "-qm", "locked dependencies")

    def sync(task, incremental=False):
        root = Path(task["path"])
        target = root / ("node_modules" if node else ".venv")
        before = files(target)
        opts = ["--incremental"] if incremental else []
        start = time.monotonic()
        result = cli("sync", "--json", "--needs", part, *opts, task["lease"])
        elapsed = time.monotonic() - start
        after = files(target)
        if node:
            graph = {p.parent.name: json.loads(p.read_text())["version"]
                     for p in root.glob("node_modules/tw*/package.json")}
        else:
            graph = sync_verify.python_packages(root)
            graph.pop("pip", None)
        assert graph == packages and result["verified"] and not result.get("warning"), result
        assert not run("git", "-C", root, "status", "--porcelain")
        changed = sum(row[2] for p, row in after.items() if before.get(p) != row)
        saved = sum(row[2] for row in before.values())
        return dict(action=result["action"], seconds=round(elapsed, 3),
                    changed_bytes=changed, original_bytes_held_during_setup=saved)

    run("git", "init", "-qb", "main")
    stable = {f"twbench{i:04}": "1.0.0" for i in range(count)}
    for name, version in stable.items():
        fixture.archive(repo, name, version, node, os.urandom(128 * 1024))
    samples = []
    for i in range(rounds + 1):
        packages = {**stable, **(fixture.UPDATED if i % 2 else fixture.INITIAL)}
        commit(packages)
        tasks = [cli("acquire", f"task/bench{i}-{n}", "--owner", "bench:local", "--needs", part)
                 for n in range(2)]
        for n, task in enumerate(tasks):
            result = sync(task, bool((n + i) % 2))
            if i:
                assert result["action"] == ("refreshed" if (n + i) % 2 else "installed")
                samples.append(result)
        for task in tasks:
            cli("release", task["lease"])
    medians = {key: statistics.median(row["seconds"] for row in samples if row["action"] == key)
               for key in ("installed", "refreshed")}
    print(json.dumps(dict(manager=manager, packages=len(packages), median_seconds=medians,
                          samples=samples)), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("managers", nargs="+", choices=("pnpm", "uv", "yarn", "poetry"))
    parser.add_argument("--stable", type=int, default=50)
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    for name in args.managers:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp).resolve() / "repo"
            project.mkdir()
            trial(project, name, args.stable, args.rounds)
