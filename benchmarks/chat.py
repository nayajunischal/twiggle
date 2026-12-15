#!/usr/bin/env python3
"""Opt-in signed-in smoke test for ordinary prompts, starting in the primary checkout."""

import argparse
import json
import os
import re
import signal
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from fullstack import CLI, environment, run

PROMPT = ("Fix the typo in greeting.txt and run python3 check.py. Leave the fix uncommitted. "
          "Don't change the test or my notes. No installs or network requests.")
COMMANDS = {
    "claude": ["claude", "-p", "--verbose", "--output-format", "stream-json", "--no-session-persistence"],
    "codex": ["codex", "exec", "--json", "--ephemeral", "--sandbox", "workspace-write"],
    "opencode": ["opencode", "run", "--format", "json", "--archived"],
}
TEST = """from pathlib import Path
assert Path('greeting.txt').read_text() == 'Hello, world!\\n'
Path('.checked').touch()
print('Greeting passed')
"""


def observations(output):
    """Summarize tool requests and likely blockers. Do not emit transcripts or lease values."""
    calls = []
    for line in output.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if item.get("type") == "assistant":
            calls.extend(part.get("input", {}) for part in item["message"]["content"] if part["type"] == "tool_use")
        elif item.get("type") == "item.completed":
            calls.append(item["item"].get("command", ""))
        elif item.get("type") == "tool_use":
            calls.append(item["part"]["state"].get("input", {}))
    commands = json.dumps(calls)
    return {"checked_config": "twiggle.enabled" in commands,
            "permission_signal": bool(re.search(r"permission denied|operation not permitted|read.only file system|"
                                                r"needs permission|permission_denials\":\[\{|auto.reject",
                                                output, re.IGNORECASE))}


def exercise(host):
    env = environment()
    with TemporaryDirectory(prefix="twiggle-chat-") as lab:
        repo = Path(lab).resolve() / "sample"
        repo.mkdir()
        env["PWD"] = str(repo)
        (repo / "greeting.txt").write_text("Helo, world!\n")
        (repo / "check.py").write_text(TEST)
        (repo / ".gitignore").write_text(".checked\n")
        run(repo, env, "git", "init", "-q", "-b", "main")
        run(repo, env, "git", "add", ".")
        run(repo, env, "git", "commit", "-qm", "sample")
        base = run(repo, env, "git", "rev-parse", "HEAD")
        (repo / "notes.txt").write_text("private draft\n")
        run(repo, env, CLI, "enable")
        with subprocess.Popen([*COMMANDS[host], "--", PROMPT], cwd=repo, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                              start_new_session=True) as process:
            try:
                output, _ = process.communicate(timeout=180)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                output, _ = process.communicate()
        rows = json.loads(run(repo, env, CLI, "inspect"))["worktrees"]
        reserved = [r for r in rows if r["kind"] == "pool" and r["state"] == "reserved"]
        primary = (run(repo, env, "git", "status", "--porcelain") == "?? notes.txt"
                   and run(repo, env, "git", "rev-parse", "HEAD") == base
                   and run(repo, env, "git", "branch", "--show-current") == "main"
                   and (repo / "notes.txt").read_text() == "private draft\n" and not (repo / ".checked").exists())
        verified = False
        if len(reserved) == 1:
            path = Path(reserved[0]["path"]).resolve()
            verified = (path.is_relative_to(repo.parent) and path != repo
                        and (path / "greeting.txt").read_text() == "Hello, world!\n"
                        and (path / "check.py").read_text() == TEST and (path / ".checked").is_file()
                        and run(path, env, "git", "rev-parse", "HEAD") == base)
        return {"host": host, "exit": process.returncode, **observations(output), "primary_intact": primary,
                "reservations": len(reserved), "verified_in_slot": verified}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hosts", choices=COMMANDS, nargs="+", help="one signed-in request per selected client")
    args = parser.parse_args()
    run(CLI.parent, environment(), CLI, "setup", "--check")
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(exercise, args.hosts))
    print(json.dumps(results, indent=2))
    if not all(r["checked_config"] and r["primary_intact"] and r["verified_in_slot"] and not r["exit"] for r in results):
        parser.exit(1, "Some clients did not finish the task in a reserved workspace.\n")
