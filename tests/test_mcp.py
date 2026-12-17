"""The MCP server speaks JSON-RPC over stdio, survives restarts through receipts
bound to a private clone key, and never treats a branch name as ownership."""

import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import textwrap
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from test_twiggle import CLI, RepoCase

sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
import mcp_server


class Client:
    def __init__(self, case, cwd=None, env=None):
        self.proc = subprocess.Popen([CLI, "mcp"], cwd=cwd or case.repo, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, env=env or case.env, text=True)
        self.case = case
        self.next_id = 0
        case.addCleanup(self.close)
        reply = self.rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                        "clientInfo": {"name": "test", "version": "0"}})
        case.assertEqual(reply["result"]["protocolVersion"], "2025-03-26")
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def close(self):
        if self.proc.poll() is None:
            self.proc.stdin.close()
            self.proc.wait(timeout=30)
        self.proc.stdout.close()

    def kill(self):
        self.proc.kill()
        self.proc.wait()

    def send(self, message):
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()

    def rpc(self, method, params=None):
        self.next_id += 1
        self.send({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params or {}})
        reply = json.loads(self.proc.stdout.readline())
        self.case.assertEqual(reply["id"], self.next_id)
        return reply

    def tool(self, name, error=None, **arguments):
        result = self.rpc("tools/call", {"name": name, "arguments": arguments})["result"]
        text = result["content"][0]["text"]
        if error:
            self.case.assertTrue(result["isError"], text)
            self.case.assertIn(error, text)
            return None
        self.case.assertFalse(result["isError"], text)
        return result["structuredContent"]


STALE = "does not name a current reservation"


class McpServer(RepoCase):
    def setUp(self):
        super().setUp()
        for name in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "OPENCODE_SESSION_ID", "TWIGGLE_SESSION",
                     "TWIGGLE_MCP_IDENTITY"):
            self.env.pop(name, None)
        self.cli("enable")

    def lease_of(self, slot_id):
        return json.loads((self.repo / ".git/twiggle/registry.json").read_text())["slots"][slot_id]["lease"]

    def test_lifecycle_by_receipt_without_exposing_the_lease(self):
        client = Client(self)
        names = [tool["name"] for tool in client.rpc("tools/list")["result"]["tools"]]
        self.assertIn("twiggle_acquire", names)
        task = client.tool("twiggle_acquire", branch="task/one", cold=True)
        receipt = task["receipt"]
        lease = self.lease_of(task["id"])
        self.assertRegex(receipt, r"^@chat-[0-9a-f]{24}$")
        self.assertNotIn(lease, json.dumps(task))
        self.assertEqual(client.tool("twiggle_check", receipt=receipt)["path"], task["path"])
        self.assertNotIn(lease, json.dumps(client.tool("twiggle_status")))
        key = self.repo / ".git/twiggle-mcp.key"
        self.assertEqual(key.stat().st_mode & 0o777, 0o600)

        (self.repo.parent / "outside").write_text("x")
        with open(f"{task['path']}/new.txt", "w") as stream:
            stream.write("draft\n")
        client.tool("twiggle_release", receipt=receipt, error="still reserved")
        ran = client.tool("twiggle_run", receipt=receipt, command=["git", "status", "--porcelain"])
        self.assertEqual((ran["exit_code"], ran["stdout"], ran["timed_out"]), (0, "?? new.txt\n", False))
        client.tool("twiggle_run", receipt=receipt, command=["git", "add", "new.txt"])
        client.tool("twiggle_run", receipt=receipt, command=["git", "commit", "-qm", "draft"])
        listed = client.tool("twiggle_list")
        self.assertEqual([row["branch"] for row in listed["reservations"]], ["task/one"])
        self.assertNotIn(receipt, json.dumps(listed))
        self.assertEqual(client.tool("twiggle_release", receipt=receipt)["action"], "released")
        self.assertEqual(self.git("show", "task/one:new.txt"), "draft")
        client.tool("twiggle_check", receipt=receipt, error=STALE)

    def test_restart_and_abrupt_exit_keep_drafts_reachable_by_receipt(self):
        first = Client(self)
        task = first.tool("twiggle_acquire", branch="task/draft", cold=True)
        first.close()
        second = Client(self)  # Normal restart.
        self.assertEqual(second.tool("twiggle_check", receipt=task["receipt"])["branch"], "task/draft")
        with open(f"{task['path']}/draft.txt", "w") as stream:
            stream.write("keep me\n")
        second.kill()  # Abrupt exit with a retained draft.
        third = Client(self)
        third.tool("twiggle_release", receipt=task["receipt"], error="changes")
        self.assertEqual(Path(task['path'], 'draft.txt').read_text(), "keep me\n")
        os.remove(f"{task['path']}/draft.txt")
        self.assertEqual(third.tool("twiggle_release", receipt=task["receipt"])["action"], "released")

    def test_branch_names_and_stale_or_foreign_receipts_confer_nothing(self):
        client = Client(self)
        other = self.acquire("task/other")
        client.tool("twiggle_release", branch="task/other", error="missing argument")
        for receipt in ("@chat-" + "0" * 24, other["lease"], "task/other"):
            client.tool("twiggle_release", receipt=receipt, error="receipt")
        self.assertEqual(self.cli("check", other["lease"])["branch"], "task/other")
        self.cli("release", other["lease"])
        # A chat's own session cannot use an MCP receipt, and vice versa.
        task = client.tool("twiggle_acquire", branch="task/mine", cold=True)
        env = dict(self.env, CLAUDE_CODE_SESSION_ID="11111111-2222-3333-4444-555555555555")
        result = subprocess.run([CLI, "-C", self.repo, "check", task["receipt"]], env=env,
                                capture_output=True, text=True, check=False)
        self.assertIn("different chat handle", result.stderr)
        # Stale after release and reuse of the same slot.
        client.tool("twiggle_release", receipt=task["receipt"])
        again = client.tool("twiggle_acquire", branch="task/again", cold=True)
        self.assertEqual(again["id"], task["id"])
        client.tool("twiggle_check", receipt=task["receipt"], error=STALE)
        client.tool("twiggle_acquire", branch="--upload-pack=x", error="start with '-'")

    def test_another_clone_cannot_use_a_receipt(self):
        task = Client(self).tool("twiggle_acquire", branch="task/here", cold=True)
        other = self.repo.parent / "other clone"
        subprocess.run(["git", "clone", "-q", self.repo, other], env=self.env, check=True)
        subprocess.run([CLI, "-C", other, "enable"], env=self.env, check=True, capture_output=True)
        Client(self, cwd=other).tool("twiggle_check", receipt=task["receipt"], error=STALE)

    def test_boundaries_match_the_chat_path(self):
        self.cli("disable")
        Client(self).tool("twiggle_acquire", branch="task/off", error="off for this clone")
        self.cli("enable")
        linked = self.repo.parent / "linked"
        self.git("worktree", "add", "-q", "-b", "linked", linked)
        Client(self, cwd=linked).tool("twiggle_acquire", branch="task/linked", error="primary checkout")
        nested = Client(self, env=dict(self.env, TWIGGLE_SESSION="@0123456789abcdef"))
        nested.tool("twiggle_acquire", branch="task/nested", error="already launched")

    def test_project_commands_and_hooks_never_see_the_private_identity(self):
        seen = self.repo.parent / "hook env"
        hook = self.repo / ".git/hooks/post-checkout"
        hook.write_text(f"#!/bin/sh\nenv >> '{seen}'\n")
        hook.chmod(0o755)
        client = Client(self)
        task = client.tool("twiggle_acquire", branch="task/env", cold=True)
        show = [sys.executable, "-c", "import os; print(sorted(k for k in os.environ if 'TWIGGLE_MCP' in k))"]
        self.assertEqual(client.tool("twiggle_run", receipt=task["receipt"], command=show)["stdout"].strip(), "[]")
        self.assertTrue(seen.exists())
        self.assertNotIn("TWIGGLE_MCP", seen.read_text())
        client.close()
        again = Client(self)  # The identity still resolves receipts after a restart.
        self.assertEqual(again.tool("twiggle_check", receipt=task["receipt"])["branch"], "task/env")
        self.assertEqual(again.tool("twiggle_release", receipt=task["receipt"])["action"], "released")

    def test_protocol_errors_keep_the_session_alive(self):
        client = Client(self)
        client.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {}})
        self.assertEqual(client.rpc("nope")["error"]["code"], -32601)
        client.proc.stdin.write("not json\n")
        client.proc.stdin.flush()
        self.assertEqual(json.loads(client.proc.stdout.readline())["error"]["code"], -32700)
        self.assertEqual(client.rpc("ping")["result"], {})
        client.tool("missing_tool", error="unknown tool")
        client.tool("twiggle_check", receipt="../registry", error="receipt must be")


class McpInProcess(RepoCase):
    """Timeouts and output limits, exercised against the real CLI."""

    def setUp(self):
        super().setUp()
        for name in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "OPENCODE_SESSION_ID", "TWIGGLE_SESSION"):
            self.env.pop(name, None)
        self.cli("enable")
        saved = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
        os.environ.clear()
        os.environ.update(self.env)
        self.server = mcp_server.Server(str(self.repo))
        self.task = self.server.twiggle_acquire({"branch": "task/slow", "cold": True})

    def call(self, name, **arguments):
        return self.server.call(name, arguments)["structuredContent"]

    def hold_registry(self):
        stream = open(self.repo / ".git/twiggle/registry.lock", "a")  # noqa: SIM115 -- the caller releases it.
        self.addCleanup(stream.close)
        fcntl.flock(stream, fcntl.LOCK_EX)
        return stream

    def wait_for(self, predicate):
        deadline = time.monotonic() + 20
        while not predicate():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.1)

    def test_timeout_before_release_keeps_the_receipt_valid(self):
        receipt = self.task["receipt"]
        with open(f"{self.task['path']}/draft.txt", "w") as stream:
            stream.write("x")
        lock = self.hold_registry()
        with self.assertRaisesRegex(mcp_server.ToolError, "did not finish within 1 s"):
            self.server.cli("release", receipt, timeout=1)
        lock.close()  # The background release now proceeds and refuses the draft.
        time.sleep(2)
        self.assertEqual(self.call("twiggle_check", receipt=receipt)["branch"], "task/slow")

    def test_timeout_after_which_release_completes_is_reported_not_assumed(self):
        receipt = self.task["receipt"]
        lock = self.hold_registry()
        with self.assertRaisesRegex(mcp_server.ToolError, "call twiggle_check before retrying"):
            self.server.cli("release", receipt, timeout=1)
        lock.close()

        def released():
            try:
                self.server.cli("check", receipt)
            except mcp_server.ToolError as error:
                return STALE in str(error)  # Mid-transition reports are transient.
            return False
        self.wait_for(released)
        self.assertEqual(self.cli("status", "--json")["available"], 1)

    def test_run_timeout_stops_the_command_and_output_is_bounded(self):
        receipt = self.task["receipt"]
        noisy = self.call("twiggle_run", receipt=receipt,
                          command=[sys.executable, "-c", "import sys; sys.stdout.write('x' * 3_000_000 + 'END')"])
        self.assertEqual(noisy["exit_code"], 0)
        self.assertTrue(noisy["stdout"].endswith("END"))
        self.assertLessEqual(len(noisy["stdout"]), mcp_server.OUTPUT_LIMIT + 1)
        slow = self.call("twiggle_run", receipt=receipt, timeout=1,
                         command=[sys.executable, "-c", "import time; time.sleep(60)"])
        self.assertEqual((slow["exit_code"], slow["timed_out"]), (None, True))
        self.assertEqual(self.call("twiggle_check", receipt=receipt)["running"], False)

    def test_acquire_timeout_still_names_the_receipt(self):
        lock = self.hold_registry()
        cli = self.server.cli

        def quick(*args, **kwargs):
            return cli(*args, **dict(kwargs, timeout=1))
        with patch.object(self.server, "cli", side_effect=quick), \
                self.assertRaises(mcp_server.ToolError) as caught:
            self.server.twiggle_acquire({"branch": "task/late", "cold": True})
        lock.close()  # The reservation now completes after the call gave up.
        receipt = re.search(r"@chat-[0-9a-f]{24}", str(caught.exception)).group()

        def reserved():
            try:
                return self.server.cli("check", receipt)["branch"] == "task/late"
            except mcp_server.ToolError:
                return False
        self.wait_for(reserved)
        self.assertEqual(self.call("twiggle_release", receipt=receipt)["action"], "released")

    def test_run_shutdown_is_bounded_for_stubborn_and_escaped_processes(self):
        receipt = self.task["receipt"]
        stubborn = textwrap.dedent("""
            import os, signal, time
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            print(os.getpid(), flush=True)
            time.sleep(60)
        """)
        with patch.object(mcp_server, "STOP_GRACE", 1):
            started = time.monotonic()
            result = self.call("twiggle_run", receipt=receipt, timeout=5, command=[sys.executable, "-c", stubborn])
        self.assertLess(time.monotonic() - started, 20)
        self.assertTrue(result["timed_out"])
        self.assertNotIn("warning", result)
        self.assertFalse(alive(int(result["stdout"].split()[0])))
        # A descendant that leaves the process group can keep the output pipe open.
        escaped = textwrap.dedent("""
            import subprocess, sys, time
            child = subprocess.Popen([sys.executable, "-c", "import os, time; os.setsid(); time.sleep(60)"])
            print(child.pid, flush=True)
            time.sleep(60)
        """)
        started = time.monotonic()
        result = self.call("twiggle_run", receipt=receipt, timeout=5, command=[sys.executable, "-c", escaped])
        pid = int(result["stdout"].split()[0])
        self.addCleanup(lambda: alive(pid) and os.kill(pid, signal.SIGKILL))
        self.assertLess(time.monotonic() - started, 25)
        self.assertEqual((result["timed_out"], result.get("output_incomplete")), (True, True))

    def test_control_replies_are_never_cut_short(self):
        big = self.repo.parent / "big.py"
        big.write_text("import json\nprint(json.dumps({'rows': ['x' * 100] * 700}))\n")  # About 75 KB.
        with patch.object(mcp_server, "CLI", big):
            self.assertEqual(len(self.server.cli("check")["rows"]), 700)
            with patch.object(mcp_server, "CONTROL_LIMIT", 1000), \
                    self.assertRaisesRegex(mcp_server.ToolError, "more than 1000 bytes"):
                self.server.cli("check")


def alive(pid):
    try:
        with open(f"/proc/{pid}/stat") as stream:
            return stream.read().rsplit(")", 1)[1].split()[0] != "Z"
    except FileNotFoundError:
        return False
    except OSError:
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


if __name__ == "__main__":
    unittest.main()
