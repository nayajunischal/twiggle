#!/usr/bin/env python3
"""Submit one offline Finch benchmark to the macOS login session or inspect its report."""

import argparse
import json
import math
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEDULES = {"day": (49, 600), "smoke": (2, 2)}
MAX_WAIT = 7200


def label(folder):
    return "dev.twiggle." + folder.name


def submit(parent, schedule):
    if sys.platform != "darwin":
        raise SystemExit("launchd requires macOS; run lifecycle.py directly on other systems")
    tools = [shutil.which(name) for name in ("python3", "node", "npm", "git", "lsof")]
    if not all(tools):
        raise SystemExit("requires python3, node, npm, git and lsof")
    folder = Path(tempfile.mkdtemp(dir=parent, prefix="twiggle-endurance-")).resolve()
    snapshot = folder / "snapshot"
    snapshot.mkdir()
    scratch = folder / "scratch"
    scratch.mkdir()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    names = ["twiggle", "skills/twiggle/scripts", "examples/finch", "benchmarks/endurance.py",
             "benchmarks/lifecycle.py", "benchmarks/fullstack.py", "benchmarks/usage.py"]
    if schedule == "five":
        names.append("benchmarks/large")
    archive = subprocess.check_output(["git", "archive", revision, *names], cwd=ROOT)
    subprocess.run(["/usr/bin/tar", "-xf", "-"], input=archive, cwd=snapshot, check=True)
    (folder / "source.json").write_text(json.dumps({"revision": revision, "deadline": time.time() + MAX_WAIT,
                                               "schedule": schedule}))
    paths = list(dict.fromkeys(str(Path(tool).parent) for tool in tools))
    path = os.pathsep.join([*paths, "/usr/bin", "/bin", "/usr/sbin", "/sbin"])
    # No login item. Each queued attempt exits without holding any resources.
    args = ["/usr/bin/env", "-i", f"HOME={Path.home()}", f"PATH={path}", f"TMPDIR={scratch}",
            "LANG=en_US.UTF-8", "PYTHONDONTWRITEBYTECODE=1", tools[0], "-IB",
            str(snapshot / "benchmarks/endurance.py"), "--worker"]
    job = {"Label": label(folder), "ProgramArguments": args, "WorkingDirectory": str(snapshot),
           "RunAtLoad": True, "StartInterval": 300, "StandardOutPath": str(folder / "output.log"),
           "StandardErrorPath": str(folder / "error.log")}
    plist = folder / "session.plist"
    plist.write_bytes(plistlib.dumps(job))
    subprocess.run(["/bin/launchctl", "bootstrap", f"gui/{os.getuid()}", plist], check=True)
    print(json.dumps({"directory": str(folder), "label": label(folder), "revision": revision, "schedule": schedule}))


def complete(data, waves, interval):
    return (data["saved_branches"] == waves * 6 and data["writers"] == 6 and data["available"] == 8
            and [row["wave"] for row in data["samples"]] == list(range(1, waves + 1))
            and data["interval_s"] == interval and math.isfinite(data["elapsed_s"])
            and data["elapsed_s"] >= (waves - 1) * interval)


def comparison_complete(data):
    """A source-only run or a partial trial must not satisfy the guarded benchmark."""
    def measured(wave):
        # Older guarded runs had no optional pause; their entire wave was active.
        elapsed = wave["total_s"]
        paused = wave.get("pressure_wait_s", 0)
        active = wave.get("active_s", elapsed)
        return (sum(wave[k] for k in ("installed", "restored", "reused")) == 4
                and math.isfinite(elapsed) and 0 <= paused < wave["first_check_s"] <= elapsed
                and math.isclose(active + paused, elapsed) and wave["child_cpu_s"] > 0)

    return (data.get("status") != "partial" and data["workload"] == "guarded"
            and data["sessions"] and data["packages"] == 417
            and data["tasks_per_wave"] == 5 and data["live_per_wave"] == 2
            and [r["mode"] for r in data["runs"]] == ["git", "twiggle", "twiggle", "git", "git", "twiggle"]
            and [r["mode"] for r in data["resources"]] == ["git", "twiggle"]
            and all([w["wave"] for w in r["waves"]] == [1, 2, 3] for r in data["runs"] + data["resources"])
            and all(measured(w) for r in data["runs"] for w in r["waves"])
            and all(w["rss_samples"] > 0 and w["peak_child_rss_mib"] > 0 and w["dependency_files"] > 0
                    for r in data["resources"] for w in r["waves"]))


def progress(folder):
    """Read an atomic checkpoint or final report without inspecting the live clone."""
    source = json.loads((folder / "source.json").read_text())
    state = json.loads((folder / "state.json").read_text())
    if any(state.get(k) != source[k] for k in ("revision", "schedule", "deadline")):
        raise ValueError("launcher state and frozen source disagree")
    schedule = source["schedule"]
    result = {"revision": source["revision"], "schedule": schedule, "status": state["status"],
              "verified_day": False}
    if schedule == "five":
        if state["status"] == "complete":
            data = json.loads((folder / "five.json").read_text())
            if not comparison_complete(data):
                raise ValueError("incomplete five-writer comparison")
            result["median_totals"] = data["median_totals"]
        return result
    waves, interval = SCHEDULES[schedule]
    result["target_waves"] = waves
    path = folder / (schedule + ".json")
    if state["status"] == "complete":
        data = json.loads(path.read_text())
        if not complete(data, waves, interval):
            raise ValueError("final report does not satisfy the requested schedule")
        result.update(verified_day=schedule == "day", saved_branches=data["saved_branches"],
                      available=data["available"], orphan_s=data["orphan_s"])
    else:
        try:
            data = json.loads(path.with_suffix(".json.partial").read_text())
        except FileNotFoundError:
            # Before the first checkpoint, or between final publication and
            # the launcher's completion record. Never infer a pass from time.
            return result
        count = data["completed_waves"]
        if not 1 <= count <= waves or [s["wave"] for s in data["samples"]] != list(range(1, count + 1)):
            raise ValueError("invalid checkpoint sequence")
        commits = data["commits"]
        expected = {f"batch-current-{i}-{j}" for i in range(1, count + 1) for j in range(6)}
        if (set(commits) != expected or len(set(commits.values())) != len(expected)
                or not all(re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", oid) for oid in commits.values())):
            raise ValueError("invalid checkpoint branch map")
        result["checkpoint_commits"] = len(commits)
    rows = data["samples"]
    if any(row["client"] != "current" or len(row["acquire_writers_ms"]) != 6
           or len(row["release_writers_ms"]) != 6 for row in rows):
        raise ValueError("expected six writer observations per wave")
    from lifecycle import summary

    result.update(completed_waves=len(rows), elapsed_s=data["elapsed_s"], interval_s=interval,
                  child_cpu_s=round(sum(row["child_cpu_s"] for row in rows), 3),
                  peak_sampled_rss_kib=max(row["rss_kib"] for row in rows),
                  peak_pool_kib=max(row["pool_allocated_kib"] for row in rows),
                  pressure_samples={key: sum(row["pressure"][key] is True for row in rows)
                                    for key in ("memory", "cpu", "disk")},
                  latency=summary(rows, ["current"])["current"])
    return result


def worker(folder):
    sys.path.insert(0, str(ROOT / "skills/twiggle/scripts"))
    sys.path.insert(0, str(ROOT / "benchmarks"))
    from orchestration import budget
    from provisioning import pressure_issues
    from usage import write_report

    state = folder / "state.json"
    started = folder / "started"
    source = json.loads((folder / "source.json").read_text())
    schedule = source["schedule"]
    if schedule == "five":
        driver = ["fullstack.py", "--sessions", "--large", "--resources", "--trials", "3", "--waves", "3"]
    else:
        waves, interval = SCHEDULES[schedule]
        driver = ["lifecycle.py", "--waves", str(waves), "--interval", str(interval)]
    report = folder / (schedule + ".json")

    def verified():
        if not report.is_file():
            return False
        try:
            data = json.loads(report.read_text())
            return comparison_complete(data) if schedule == "five" else complete(data, waves, interval)
        except (ValueError, KeyError, TypeError):
            return False

    def record(status, **details):
        write_report(state, {**source, "status": status, "updated": time.time(), **details})

    if state.exists() and json.loads(state.read_text())["status"] not in ("waiting", "running"):
        return True
    if started.exists():
        # launchd will not run two instances of a job. A previous process was lost.
        if verified():
            record("complete")
        else:
            record("interrupted")
        return True
    problems = pressure_issues(budget(folder))
    if time.time() >= source["deadline"] or (problems and source["schedule"] == "smoke"):
        record("deferred", issues=problems)
        return True
    if problems:
        record("waiting", issues=problems)
        return False
    started.touch(exist_ok=False)
    record("running")
    command = ["/usr/bin/caffeinate", "-i", sys.executable, "-BS", str(ROOT / "benchmarks" / driver[0]),
               "--offline", *driver[1:], "--json", str(report)]
    result = subprocess.run(command, check=False)
    if result.returncode == 75:
        record("deferred", issues=["pressure during benchmark"])
    elif result.returncode or not verified():
        record("failed", exit_code=result.returncode)
    else:
        record("complete")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--output-parent", type=Path, help="parent for a new private report directory")
    mode.add_argument("--report", type=Path, help="read a launcher's results directory without starting a run")
    schedules = parser.add_mutually_exclusive_group()
    schedules.add_argument("--smoke", action="store_true", help="run just two waves to check the launcher")
    schedules.add_argument("--five", action="store_true", help="run the guarded five-writer comparison instead")
    mode.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.report:
        if args.smoke or args.five:
            parser.error("--report reads the recorded schedule; omit --smoke and --five")
        try:
            print(json.dumps(progress(args.report), indent=2))
        except (OSError, KeyError, ValueError, TypeError) as error:
            raise SystemExit(f"invalid or missing endurance evidence: {error}") from error
        return
    if not args.worker:
        submit(args.output_parent, "five" if args.five else "smoke" if args.smoke else "day")
        return
    folder = ROOT.parent
    if ROOT.name != "snapshot" or not folder.name.startswith("twiggle-endurance-"):
        raise SystemExit("expected a frozen benchmark archive")
    done = True
    try:
        done = worker(folder)
    finally:
        if done:
            # Remove this transient job only. Nothing is installed for the next login.
            subprocess.run(["/bin/launchctl", "bootout", f"gui/{os.getuid()}/{label(folder)}"], check=False)


if __name__ == "__main__":
    main()
