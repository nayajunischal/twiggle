#!/usr/bin/env python3
"""Submit one offline, eight-hour Finch run to the current macOS login session."""

import argparse
import json
import os
import plistlib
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
            and data["interval_s"] == interval and data["elapsed_s"] >= (waves - 1) * interval)


def worker(folder):
    sys.path.insert(0, str(ROOT / "skills/twiggle/scripts"))
    sys.path.insert(0, str(ROOT / "benchmarks"))
    from lifecycle import write_report
    from orchestration import budget
    from provisioning import pressure_issues

    state = folder / "state.json"
    started = folder / "started"
    source = json.loads((folder / "source.json").read_text())
    waves, interval = SCHEDULES[source["schedule"]]
    report = folder / (source["schedule"] + ".json")

    def record(status, **details):
        write_report(state, {**source, "status": status, "updated": time.time(), **details})

    if state.exists() and json.loads(state.read_text())["status"] not in ("waiting", "running"):
        return True
    if started.exists():
        # launchd will not run two instances of a job. A previous process was lost.
        if report.exists() and complete(json.loads(report.read_text()), waves, interval):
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
    command = ["/usr/bin/caffeinate", "-i", sys.executable, "-BS", str(ROOT / "benchmarks/lifecycle.py"),
               "--offline", "--waves", str(waves), "--interval", str(interval), "--json", str(report)]
    result = subprocess.run(command, check=False)
    if result.returncode or not report.is_file():
        record("failed", exit_code=result.returncode)
    else:
        record("complete" if complete(json.loads(report.read_text()), waves, interval) else "failed")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-parent", type=Path, help="parent for a new private report directory")
    parser.add_argument("--smoke", action="store_true", help="run just two waves to check the launcher")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.worker:
        submit(args.output_parent, "smoke" if args.smoke else "day")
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
