#!/usr/bin/env python3
"""Opt-in signed-in host smoke test. Runs real model turns against disposable Finch."""

import argparse
import json
import os
import secrets
import signal
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from fullstack import CLI, copy_app, environment, run

HOSTS = ("claude", "codex", "opencode")
READ = ("This is a disposable integration test. Read only ./probe.txt in the current directory "
        "using a file reader or cat. Do not edit files, change directories, or use the network. ")


def answer(host, output):
    """Inspect the final model answer, never a tool's echoed input or result."""
    if host == "claude":
        return json.loads(output)["result"].strip()
    for line in reversed(output.splitlines()):
        item = json.loads(line)
        if host == "codex" and item["type"] == "item.completed" and item["item"]["type"] == "agent_message":
            return item["item"]["text"].strip()
        if host == "opencode" and item["type"] == "text":
            return item["part"]["text"].strip()
    raise RuntimeError("no final text from host")


def turn(repo, env, host, ticket, resume, prompt):
    command = [CLI, "-C", repo, "resume", ticket, "--once",
               "--conversation" if resume else "--hooks", "--prompt", prompt]
    with subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          text=True, start_new_session=True) as process:
        try:
            output, _ = process.communicate(timeout=150)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            # Limit cleanup to this disposable probe's own process group.
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            raise RuntimeError(f"{host} probe timed out or was interrupted") from None
        if process.returncode:
            raise RuntimeError(f"{host} exited with {process.returncode} on turn {1 + int(resume)}")
    return answer(host, output)


def exercise(repo, env, task, *, release=True):
    host = task["host"]
    ticket = task["session"]
    probe = Path(task["path"]) / "probe.txt"
    marker = secrets.token_hex(12)
    report = {"host": host, "workspace": False, "conversation": False}
    for resume in (False, True):
        fresh = secrets.token_hex(12)
        probe.write_text((fresh if resume else marker) + "\n")
        prompt = READ + ("Return only the previous turn's file contents, one space, then the new file contents."
                         if resume else "Return only the exact single line of text in that file.")
        # Avoid printing host output, command arguments, account data or tickets.
        if turn(repo, env, host, ticket, resume, prompt) != (f"{marker} {fresh}" if resume else marker):
            raise RuntimeError(f"{host}: wrong marker on turn {1 + int(resume)}")
        # Some clients return just before their helper closes its inherited lock.
        deadline = time.monotonic() + 10
        while True:
            check = json.loads(run(repo, env, CLI, "check", ticket))
            if check["agent"]["state"] != "attached" or time.monotonic() >= deadline:
                break
            time.sleep(0.1)
        agent = check["agent"]
        if agent["state"] != "paused" or check["branch"] != task["branch"] or check["path"] != task["path"]:
            raise RuntimeError(f"{host}: unexpected workspace state")
        report["workspace"] = True
        report["resume_events" if resume else "events"] = counts = agent.get("events", {})
        expected = {"UserPromptSubmit", "PreToolUse"}
        if host != "opencode":
            expected.add("SessionStart")
        hooks = expected.issubset(counts)
        if not hooks and host == "codex" and agent.get("thread_started"):
            report["binding"] = "thread.started"
        elif not hooks or not agent.get("conversation_verified"):
            break
        report["conversation"] = resume
    probe.unlink()
    if release:
        run(repo, env, CLI, "release", ticket)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hosts", choices=HOSTS, nargs="+", help="one or more clients; repeat for separate writers")
    args = parser.parse_args()
    if len(args.hosts) > 8:
        parser.error("choose up to eight clients")
    env = environment()
    with TemporaryDirectory(prefix="twiggle-hosts-") as lab:
        repo = Path(lab).resolve() / "finch"
        copy_app(repo, False)
        run(repo, env, "git", "init", "-q", "-b", "main")
        run(repo, env, "git", "add", ".")
        run(repo, env, "git", "commit", "-qm", "Finch")
        (repo / "probe.txt").write_text("protected\n")
        tasks = [json.loads(run(repo, env, CLI, "start", host, f"check/{i}", "--reserve-only", "--base", "main"))
                 for i, host in enumerate(args.hosts)]
        if len({t["path"] for t in tasks}) != len(tasks):
            raise RuntimeError("duplicate workspace")
        with ThreadPoolExecutor(max_workers=len(tasks)) as pool:
            jobs = [pool.submit(exercise, repo, env, task) for task in tasks]
            reports = [job.result() for job in jobs]
        print(json.dumps(reports, indent=2))
        status = json.loads(run(repo, env, CLI, "status", "--json"))
        if status["available"] != len(tasks) or any((repo / ".git/twiggle").glob("*.ticket")):
            raise RuntimeError("reservation or ticket leak")
        if (repo / "probe.txt").read_text() != "protected\n" or run(repo, env, "git", "diff", "HEAD"):
            raise RuntimeError("primary checkout changed")
        if not all(report["conversation"] for report in reports):
            parser.exit(1, "Unverified conversation. Check host support and review Codex /hooks.\n")


if __name__ == "__main__":
    main()
