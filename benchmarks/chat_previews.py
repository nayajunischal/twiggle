#!/usr/bin/env python3
"""Exercise two chat-bound Finch previews and recycle one while the other stays live."""

import json
import subprocess
import tempfile
import uuid
from pathlib import Path

from fullstack import CLI, Task, copy_app, environment, preview, request, run


def chat(repo, env, host, branch):
    # Simulate the host environment only in the disposable fixture.
    name = {"claude": "CLAUDE_CODE_SESSION_ID", "codex": "CODEX_THREAD_ID"}[host]
    settings = {**env, name: str(uuid.uuid4())}
    run(repo, settings, CLI, "work", host, branch, "--compact")  # Discard receipt.
    receipt = json.loads(run(repo, settings, CLI, "current"))
    if receipt["branch"] != branch or not receipt["lease"].startswith("@chat-"):
        raise RuntimeError("Missing or mismatched chat binding")
    task = Task(branch, Path(receipt["path"]), receipt["lease"])
    run(repo, settings, CLI, "deps", task.lease)
    page = task.path / "public/index.html"
    page.write_text(page.read_text().replace("Order rail ·", f"{branch} ·"))
    run(task.path, settings, "git", "commit", "-qam", branch)
    return task, settings


def verify(url, branch, *, empty=False):
    if f"<title>{branch} ·" not in request(url):
        raise RuntimeError("Wrong frontend revision")
    orders = request(url, "/api/orders")["orders"]
    names = [item["name"] for item in orders if item["name"].startswith("pilot-")]
    if names != ([] if empty else [branch]):
        raise RuntimeError("Missing or leaked order")


def exercise(repo):
    env = environment()
    for key in ("OPENCODE_SESSION_ID", "CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID"):
        env.pop(key, None)
    env["npm_config_offline"] = "true"
    copy_app(repo, False)
    run(repo, env, "git", "init", "-qb", "main")
    run(repo, env, "git", "add", ".")
    run(repo, env, "git", "commit", "-qm", "Finch")
    (repo / "notes.txt").write_text("protected")
    run(repo, env, CLI, "enable")

    def inventory(live, available):
        report = json.loads(run(repo, env, CLI, "status", "--json"))
        if (report["pool"], report["live"], report["available"]) != (2, live, available):
            raise RuntimeError("Unexpected workspace or permit count")
        return report

    one, first = chat(repo, env, "claude", "pilot-a")
    two, second = chat(repo, env, "codex", "pilot-b")
    # Managed Finch instances use TWIGGLE_DB_PATH; neither gets a shared database.
    with preview(two, second, None) as url_b:
        with preview(one, first, None) as url_a:
            if one.path == two.path or url_a == url_b:
                raise RuntimeError("Worktree or listener collision")
            inventory(2, 0)
            for task, url in ((one, url_a), (two, url_b)):
                request(url, "/api/orders", "POST", {"name": task.branch, "drink": "Latte", "style": "Hot"})
            wrong = subprocess.run([CLI, "stop", one.lease], env=second, cwd=repo, capture_output=True,
                                   text=True, timeout=10, check=False)
            if wrong.returncode != 1 or "different chat handle" not in wrong.stderr:
                raise RuntimeError("Expected rejection of a cross-chat stop")
            verify(url_a, one.branch)
            verify(url_b, two.branch)
        run(repo, first, CLI, "release", one.lease)
        inventory(1, 1)
        verify(url_b, two.branch)
        replacement, third = chat(repo, env, "codex", "pilot-c")
        if replacement.path != one.path or replacement.lease == one.lease:
            raise RuntimeError("Expected reuse with a new reservation")
        with preview(replacement, third, None) as url_c:
            inventory(2, 0)
            verify(url_c, replacement.branch, empty=True)
            verify(url_b, two.branch)
        run(repo, third, CLI, "release", replacement.lease)
    run(repo, second, CLI, "release", two.lease)
    final = inventory(0, 2)
    if (final["queue"] or final["usage"]["processes"] or any((repo / ".git/twiggle").glob("run-*"))
            or run(repo, env, "git", "status", "--porcelain", "--ignored") != "?? notes.txt"
            or (repo / "notes.txt").read_text() != "protected"):
        raise RuntimeError("Incomplete cleanup or changed primary checkout")
    print("PASS: isolated orders, cross-chat stop refused, peer survived reuse, fresh data, both slots returned.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="twiggle-chat-previews-") as directory:
        exercise(Path(directory).resolve() / "primary")
