#!/usr/bin/env python3
"""Two simultaneous chat-bound routed previews, no Docker, packages or remote services."""

import json
import select
import shutil
import subprocess
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from fullstack import CLI, child_cpu, environment, request, run

FLAGS = ["--level", "preview", "--services", "none", "--routes", "local"]


def exercise(repo):
    env = environment()
    for key in ("OPENCODE_SESSION_ID", "CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID"):
        env.pop(key, None)
    repo.mkdir()
    app = repo / "app.py"
    shutil.copyfile(Path(__file__).with_name("routed_app.py"), app)
    app.chmod(0o700)
    run(repo, env, "git", "init", "-qb", "main")
    run(repo, env, "git", "add", ".")
    run(repo, env, "git", "commit", "-qm", "Routed application")
    sentinel = repo / "developer.db"
    sentinel.write_text("protected")
    env.update(APP_DB=str(sentinel), APP_PORT="8000", PORT="8000", JOBS_NAMESPACE="shared")
    run(repo, env, CLI, "enable")
    run(repo, env, CLI, "routes", "set", "local", "APP_PORT=port", "APP_HOST=host", "APP_DB=sqlite",
        "APP_PORT_FILE=port_file", "APP_CACHE_DIR=cache", "JOBS_NAMESPACE=namespace")

    @contextmanager
    def preview(host, name):
        key = "CLAUDE_CODE_SESSION_ID" if host == "claude" else "CODEX_THREAD_ID"
        chat = {**env, key: str(uuid.uuid4())}
        task = json.loads(run(repo, chat, CLI, "work", host, name, "--compact"))
        lease = task["lease"]
        try:
            plan = json.loads(run(repo, chat, CLI, "preflight", *FLAGS, "--lease", lease, "--json"))
            if plan["decision"] != "ready":
                raise SystemExit("preview deferred: " + ", ".join(plan["issues"]))
            cmd = [CLI, "run", *FLAGS, "--route-check", "./app.py", lease, "--", "./app.py", "serve"]
            with subprocess.Popen(cmd, cwd=repo, env=chat, stdout=subprocess.PIPE, text=True) as proc:
                try:
                    if not select.select([proc.stdout], [], [], 15)[0]:
                        raise RuntimeError("preview startup timeout")
                    url = proc.stdout.readline().strip()
                    live = json.loads(run(repo, chat, CLI, "check", lease))["live"]
                    if not live or live.get("url") != url or live.get("routing") != "checked":
                        raise RuntimeError("missing routed preview or verification")
                    yield url, task["id"]
                finally:
                    if proc.poll() is None:
                        run(repo, chat, CLI, "stop", lease)
                    proc.wait(timeout=15)
                if proc.returncode != 143:
                    raise RuntimeError("expected guardian stop")
        finally:
            run(repo, chat, CLI, "release", lease)

    def verify(url, name=None):
        state = request(url, "/jobs")
        if state["jobs"] != ([name] if name else []) or state["cache"] != name or state["namespace"] == "shared":
            raise RuntimeError("job or cache isolation failed")
        return state["namespace"]

    start, cpu = time.perf_counter(), child_cpu()
    with preview("codex", "peer") as (peer, peer_id):
        with preview("claude", "first") as (first, first_id):
            if first == peer or first_id == peer_id or verify(first) == verify(peer):
                raise RuntimeError("overlapping ports, slots or namespaces")
            request(first, "/jobs", "POST", {"name": "first"})
            verify(peer)
            request(peer, "/jobs", "POST", {"name": "peer"})
            namespace = verify(first, "first")
            verify(peer, "peer")
            state = json.loads(run(repo, env, CLI, "status", "--disk", "--json"))
            if state["live"] != 2 or state["services"]["pools"]:
                raise RuntimeError("unexpected service usage")
        verify(peer, "peer")
        with preview("codex", "replacement") as (replacement, slot):
            if first_id != slot or verify(replacement) == namespace:
                raise RuntimeError("expected reused slot with fresh data")
            verify(peer, "peer")
    final = json.loads(run(repo, env, CLI, "status", "--json"))
    if (final["live"] or final["available"] != 2 or final["usage"]["processes"]
            or any((repo / ".git/twiggle").glob("run-*")) or sentinel.read_text() != "protected"
            or run(repo, env, "git", "status", "--porcelain", "--ignored") != "?? developer.db"):
        raise RuntimeError("cleanup or primary checkout check failed")
    print(json.dumps({"elapsed_s": round(time.perf_counter() - start, 3), "child_cpu_s": round(child_cpu() - cpu, 3),
                      "preview_rss_kib": state["usage"]["rss_kib"], "available": final["available"],
                      "pool_kib": sum(w["allocated_kib"] for w in state["worktrees"] if w["kind"] == "pool")}))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="twiggle-routed-") as directory:
        exercise(Path(directory).resolve() / "primary")
