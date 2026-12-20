"""Replay pinned upstream dependency updates in disposable, offline Twiggle pools.

Python 3.11+. Only the warm-up uses the network. Fetch two files per revision,
check their combined digest, and never run an upstream project command.
"""

import argparse
import csv
import ctypes
import hashlib
import json
import os
import platform
import re
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sync import ROOT, files
from usage import write_report

# Repository, manager, (parent, digest), (dependency commit, digest).
CASES = {
    "flask": ("pallets/flask", "uv",
              ("548994ea0c61465574cbfdd636a894a692f54b94",
               "83faad417befc7751d3905e63ab5267e66416c29af2a1f88a5b48c9bb1ee71ad"),
              ("ff6fa22f4d961a28567db11430208b964620f511",
               "c3a1ba237593f7d66b8715d9f03d842800e30da9703bff998bd0aa38103cb2fd")),
    "fastapi": ("astral-sh/uv-docker-example", "uv",
                ("ba08cd65bf32e1c01920df67375746adb833b822",
                 "07d49d7da8d911b2aba2d0a8356713efc58e0b1bdb1e1b7566672db90ed63721"),
                ("694c26ad90e4cee1d42f4575dc850a4ae056828b",
                 "5962df27d55e01525006b03c954b3bc35f7ce5d97d8c759ac43839ca29dbb9b8")),
    "commander": ("tj/commander.js", "npm",
                  ("ee35226a89490fc6fe5bc17bc47b0438d1948118",
                   "26a8436c4516945351ec0c6217b861f364c760527e61811ea40973e5b85f46dc"),
                  ("84effd133d1b08b9d5af36545d7a0175ddb37f25",
                   "3c642da91c7cf7e03f4898d6f9ed8a2a5c969e66f7fca39ef6d232964d710120")),
    "jinja": ("pallets/jinja", "uv",
              ("49c48a0b313eca05a5547b2a0c821c0c5c5166fe",
               "eca48a7e4130a4d3f342a7f658f831426018a52be5b2cf7f80330176729f221d"),
              ("9508c57faabb5c1d799bb5f67732048bed5602bb",
               "cd6df0d7284c3bd5b47eeebbab78ce86722fbd0d965c88adfdcaef2d6ec76911")),
    "pygments": ("astral-sh/uv-docker-example", "uv",
                 ("51239116299d7d70ee0c065ce4f889e98683d557",
                  "43d23dd996d282b0881b9ccb1926fbdd26c651d58ff010ca894c06648d1a2965"),
                 ("ba08cd65bf32e1c01920df67375746adb833b822",
                  "07d49d7da8d911b2aba2d0a8356713efc58e0b1bdb1e1b7566672db90ed63721")),
    "markupsafe": ("pallets/markupsafe", "uv",
                   ("63b9aa8e32598ecf32a9738bae2c13951c3e159b",
                    "861aa39e9083997195edbc830e0fa32ce2fd510a76c827c2f35ecd41badfc7d9"),
                   ("4e111271b1494995708a9e878a10829b5e10c7ba",
                    "7326b1b92681d1426224f723c5402fdcd797699bff40ffe19a29a3ef231ec458")),
    "werkzeug": ("pallets/werkzeug", "uv",
                 ("ef9c58f4ec28d43505da989fb6867af675930b41",
                  "435bafbcc6ceb7aa693697bff1d0f80e04a8728cfaefb690be15b5005c312326"),
                 ("009eb5242652216fcdbe3e20eca08c7c0ce6c5da",
                  "d462c7d83eb66a8f23762744a4918870e69345fc843814c956097f2b7ce3bd15")),
    "markupsafe-wide": ("pallets/markupsafe", "uv",
                        ("c392c4e0187aa6ffcd2a2f9b53c56cf429391fd1",
                         "f3cfcff80ed299f58871a07b943b8eb93f7dff0e791273b663d166d0719d6063"),
                        ("f02a96e52e46dae4441e5c286126b1f4c61e4d69",
                         "18d381947dcba32401db409079aff72732334ccf0fc10e942f397243a0e6f53e")),
    "werkzeug-watchdog": ("pallets/werkzeug", "uv",
                          ("af48e0ff10e799507c329bad23ac4b96ed9fd364",
                           "1370ac7e717a3a8562455402c01fdf46b52f757c1a9aa2426dbdbad8e14080d4"),
                          ("143dae88a4125c5b7893d233f5ff97ae970bf084",
                           "3c81a10b2a04fb5a793ef731963f142ed369261819c02a111fe35f455217bdc4")),
    "flask-dev": ("pallets/flask", "uv",
                  ("9fcd34c9f3065640bd1cd86234216ca068633fb9",
                   "1bd6e66bb845e47134b431f1eb4ae222925e7889ff3f32a49cf37470c96b779c"),
                  ("954f5684e4841aad84a8eec7ace7b81a0d3f6831",
                   "75c41d1f995cd7891ea413e5199e4253091bb2680c50f7f2a2b82a1b65dcfe6a")),
    "werkzeug-dev": ("pallets/werkzeug", "uv",
                     ("d58d5e81ba3aa340daff5e387c3619190e7175dc",
                      "da64bbc309da207041cc4d548c436bdd1614ceceeed11506334a9c81ff64666f"),
                     ("4179e9ec5733ae5dbb0964652d0f218d995c673f",
                      "189ee9fa298dfa01cb998bc73d90e11d1694a3ded016e364b60d7c36e8d6ef24")),
}


def run(root, env, *args):
    proc = subprocess.run(args, cwd=root, env=env, capture_output=True, timeout=240, check=False)
    if proc.returncode:
        # Don't include argv: a lease may be present.
        raise RuntimeError((proc.stderr or proc.stdout).decode(errors="replace")[-1200:])
    return proc.stdout


def warm(home, env, repo, manager, revision):
    sha, expected = revision
    root = home / sha
    root.mkdir()
    names = ("pyproject.toml", "uv.lock") if manager == "uv" else ("package.json", "package-lock.json")
    inputs = {name: run(root, env, "curl", "-qfsS", "--max-time", "45", "--retry", "2",
                        f"https://raw.githubusercontent.com/{repo}/{sha}/{name}") for name in names}
    if hashlib.sha256(b"".join(inputs.values())).hexdigest() != expected:
        raise ValueError("upstream inputs differ from reviewed revision")
    for name, data in inputs.items():
        (root / name).write_bytes(data)
    if manager == "uv":
        run(root, env, "uv", "sync", "--locked", "--no-install-project", "--no-build", "--link-mode=copy")
    else:
        run(root, env, "npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund")
    return inputs


def sample_writes(stop):
    """Sample macOS rusage_info_v4 for our descendants, keeping each process's peak.

    These are lower bounds: very short processes and writes after a final
    sample can be missed. File churn is measured independently on all hosts.
    """
    if sys.platform != "darwin":
        return {}
    libc = ctypes.CDLL(None)
    children = (ctypes.c_int * 128)()
    usage = (ctypes.c_uint64 * 37)()
    counts = {}
    while not stop.is_set():
        todo = [os.getpid()]
        while todo:
            parent = todo.pop()
            count = libc.proc_listchildpids(parent, children, ctypes.sizeof(children))
            for pid in children[:max(0, count)]:
                todo.append(pid)
                if not libc.proc_pid_rusage(pid, 4, ctypes.byref(usage)):
                    # ri_proc_start_abstime, ri_diskio_byteswritten, ri_logical_writes.
                    counts[pid, usage[10]] = (usage[19], usage[29])
        stop.wait(0.01)
    if not counts:
        return {}
    return {"sampled_disk_write_bytes": sum(x for x, _ in counts.values()),
            "sampled_logical_write_bytes": sum(y for _, y in counts.values())}


def inventory(target, node):
    """Compare actual payloads, including dependency declarations, outside the timer."""
    base = target if node else next(target.glob("lib/python*/site-packages"))
    result = {}
    for p in base.rglob("*"):
        if p.is_symlink():
            result[str(p.relative_to(base))] = os.readlink(p)
        elif p.is_file():
            if not node and (p.name in {"RECORD", "uv_cache.json"} or "__pycache__" in p.parts):
                continue  # Entry-point hashes and install metadata vary by environment.
            with p.open("rb") as stream:
                result[str(p.relative_to(base))] = hashlib.file_digest(stream, "sha256").hexdigest()
    return result


def prediction(changed, total, start):
    if not 0 <= changed <= total or not total:
        raise ValueError("invalid change estimate")
    return dict(changed=changed, total=total, choice="candidate" if 3 * changed <= total else "clean",
                planning_seconds=round(time.monotonic() - start, 6))


def predict_uv(path, env):
    """Benchmark only: predict before either install, using the parent and a locked uv plan."""
    start = time.monotonic()
    plan = json.loads(run(path, env, "uv", "sync", "--locked", "--no-build", "--no-install-project",
                          "--link-mode=copy", "--dry-run", "--output-format", "json"))["sync"]
    if plan["action"] != "check":
        raise ValueError("expected an existing uv environment")
    old = {}
    for dist in path.glob(".venv/lib/python*/site-packages/*.dist-info"):
        name = re.sub(r"[-_.]+", "-", dist.name.split("-", 1)[0].lower())
        if name in old:
            raise ValueError("duplicate installed distribution")
        old[name] = dist
    removed, installed = set(), set()
    for item in plan["changes"]:
        group = {"installed": installed, "uninstalled": removed}[item["action"]]
        group.add(item["name"])
    if not removed <= old.keys() or installed & (old.keys() - removed):
        raise ValueError("unexpected uv change plan")
    count = prediction(len(removed | installed), len(old.keys() | installed), start)
    # Use sizes only. Never open files named by RECORD. Additions have no old footprint.
    sizes = {}
    for name, folder in old.items():
        with (folder / "RECORD").open(encoding="utf-8", newline="") as stream:
            sizes[name] = sum(int(size) for _, _, size in csv.reader(stream) if size)
    footprint = prediction(sum(sizes[k] for k in removed), sum(sizes.values()), start)
    return {"packages": count, "bytes": footprint}


def replay(parent, env, node, old, new, reverse, predict):
    root = parent / "repo"
    root.mkdir()
    part, folder = ("node", "node_modules") if node else ("python", ".venv")

    def cli(*args):
        return json.loads(run(root, env, ROOT / "twiggle", *args))

    def commit(inputs, title):
        for name, data in inputs.items():
            (root / name).write_bytes(data)
        run(root, env, "git", "add", ".")
        run(root, env, "git", "commit", "-qm", title)

    def acquire(name):
        return cli("acquire", "task/" + name, "--owner", "bench:local", "--needs", part)

    def sync(task, action, *flags):
        path = Path(task["path"])
        target = path / folder
        before = files(target)
        stop = threading.Event()
        with ThreadPoolExecutor(max_workers=1) as pool:
            writes = pool.submit(sample_writes, stop)
            start = time.monotonic()
            try:
                report = cli("sync", "--needs", part, "--json", *flags, task["lease"])
            finally:
                seconds = time.monotonic() - start
                stop.set()
        if report["action"] != action or not report["verified"] or report.get("warning"):
            raise RuntimeError(report)
        after = files(target)
        if run(path, env, "git", "status", "--porcelain"):
            raise RuntimeError("setup left a dirty checkout")
        return dict(action=action, seconds=round(seconds, 3), packages=report["packages"],
                    changed_bytes=sum(row[2] for p, row in after.items() if before.get(p) != row),
                    backup_logical_bytes=0 if action == "reused" else sum(row[2] for row in before.values()),
                    **writes.result())

    run(root, env, "git", "init", "-qb", "main")
    (root / ".gitignore").write_text(folder + "/\n")
    commit(old, "parent")
    a, b = acquire("first"), acquire("second")
    for task in (a, b):
        sync(task, "installed")
        cli("release", task["lease"])
    prior = {a["id"], b["id"]}
    commit(new, "update")
    a, b = acquire("candidate"), acquire("reference")
    current = {a["id"], b["id"]}
    if (node and prior & current) or (not node and prior != current):
        raise RuntimeError("unexpected workspace selection")
    pair = [(a, "installed" if node else "refreshed", "--incremental"), (b, "installed")]
    results = {}
    if predict:
        results["predictions"] = predict_uv(Path(a["path"]), env)
    for task, action, *flags in pair[::-1] if reverse else pair:
        results["candidate" if flags else "clean"] = sync(task, action, *flags)
    left, right = (inventory(Path(t["path"]) / folder, node) for t in (a, b))
    if left != right:
        raise RuntimeError(f"payload mismatch: {[p for p in left.keys() | right.keys() if left.get(p) != right.get(p)][:8]}")
    results["reuse"] = sync(a, "reused")
    if results["reuse"]["changed_bytes"]:
        raise RuntimeError("unchanged sync rewrote files")
    for task in (a, b):
        run(root, env, ROOT / "twiggle", "run", "--level", "test", "--needs", part, task["lease"], "--", "true")
        cli("release", task["lease"])
    return results


def benchmark(case, rounds, predict=False):
    repo, manager, parent, update = CASES[case]
    with tempfile.TemporaryDirectory() as temp:
        home = Path(temp).resolve()
        env = dict(PATH=os.environ["PATH"], HOME=str(home), XDG_STATE_HOME=str(home / "state"),
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="Replay",
                   GIT_COMMITTER_NAME="Replay", GIT_AUTHOR_EMAIL="test@example.org", GIT_COMMITTER_EMAIL="test@example.org",
                   UV_PYTHON="3.13", UV_PYTHON_DOWNLOADS="never", UV_CACHE_DIR=str(home / "uv-cache"),
                   npm_config_update_notifier="false", npm_config_ignore_scripts="true", npm_config_userconfig=os.devnull)
        inputs = [warm(home, env, repo, manager, version) for version in (parent, update)]
        env.update(UV_OFFLINE="1", npm_config_offline="true")
        samples = []
        for i in range(rounds):
            with tempfile.TemporaryDirectory(dir=home) as trial:
                samples.append(replay(Path(trial), env, manager == "npm", *inputs, i % 2, predict))
        medians = {key: statistics.median(row[key]["seconds"] for row in samples)
                   for key in ("candidate", "clean", "reuse")}
        if predict:
            for metric in ("packages", "bytes"):
                costs = []
                for row in samples:
                    estimate = row["predictions"][metric]
                    costs.append(row[estimate["choice"]]["seconds"] + estimate["planning_seconds"])
                medians[metric] = round(statistics.median(costs), 6)
        return dict(repo=repo, parent=parent[0], update=update[0], manager=manager,
                    version=run(home, env, manager, "--version").decode().strip(),
                    median_seconds=medians, samples=samples)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", nargs="+", choices=CASES)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--predict", action="store_true", help="score two experimental uv selection rules")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    if args.predict and any(CASES[case][1] != "uv" for case in args.cases):
        parser.error("--predict supports uv cases only")
    report = {"platform": platform.platform(), "results": []}
    for case in args.cases:
        result = benchmark(case, args.rounds, args.predict)
        print(case, result["median_seconds"], flush=True)
        report["results"].append(result)
        if args.report:
            write_report(args.report, report)
