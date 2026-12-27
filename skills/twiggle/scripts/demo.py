"""Exercise the actual CLI end to end without relying on an existing project."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from discovery import Refused
from outcome import complaint


def demonstrate(cli):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    with tempfile.TemporaryDirectory(prefix="twiggle-demo-") as tmp:
        repo = Path(tmp) / "sample"
        repo.mkdir()

        def run(*args, cwd=repo):
            result = subprocess.run(args, env=env, cwd=cwd, text=True, capture_output=True, check=False)
            if result.returncode:
                raise Refused(complaint(result.stderr)[0] or "demo command failed")
            return result.stdout.strip()

        def command(*args):
            return json.loads(run(sys.executable, "-EBS", cli, *args))

        def commit(path, message):
            run("git", "add", ".", cwd=path)
            run("git", "-c", "user.name=Demo", "-c", "user.email=demo@example.org",
                "commit", "-qm", message, cwd=path)

        run("git", "init", "-q", "-b", "main")
        (repo / ".gitignore").write_text(".venv/\n")
        (repo / "requirements.txt").write_text("# Standard library only\n")
        (repo / "app.py").write_text("name = 'initial'\n")
        commit(repo, "Initial version")
        (repo / "notes.txt").write_text("Developer's unfinished notes")
        print("1. Inspecting a disposable repository with uncommitted notes.", flush=True)
        if command("inspect")["worktrees"][0]["state"] != "protected":
            raise Refused("unexpected primary checkout status")

        first = command("acquire", "task/one", "--owner", "demo:one")
        path = Path(first["path"])
        print(f"2. Created slot {first['id']}. Preparing a local Python environment.", flush=True)
        run(sys.executable, "-EBS", cli, "run", "--prepare", first["lease"], "--",
            sys.executable, "-m", "venv", "--without-pip", ".venv")
        (path / "app.py").write_text("name = 'first task'\n")
        commit(path, "First task")
        result = command("release", first["lease"])
        print(f"3. Released task/one. Commit {result['commit'][:10]} stays on its branch.", flush=True)

        second = command("acquire", "task/two", "--owner", "demo:two")
        if (second["path"] != first["path"] or not second["preparation_matches"]
                or second["lease"] == first["lease"]):
            raise Refused("expected a new lease for the prepared workspace")
        value = run(sys.executable, "-EBS", cli, "run", second["lease"], "--", ".venv/bin/python",
                    "-EB", "-c", "from app import name; print(name)", cwd=second["path"])
        if value != "initial" or run("git", "rev-parse", "task/one") != result["commit"]:
            raise Refused("unexpected branch state")
        print("4. Reused the same environment on task/two. Verified clean main code.", flush=True)
        command("release", second["lease"])
        if (repo / "notes.txt").read_text() != "Developer's unfinished notes":
            raise Refused("developer's notes changed")
    print("Done: two tasks, one workspace, one setup. Notes preserved. Temporary repo removed.")
