"""The MCP server speaks JSON-RPC over stdio, survives restarts through receipts
bound to a private clone key, and never treats a branch name as ownership."""

import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import textwrap
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from test_twiggle import CLI, RepoCase

sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
import mcp_server


class Client:
    def __init__(self, case, cwd=None, env=None, flags=()):
        self.proc = subprocess.Popen([CLI, *flags, "mcp"], cwd=cwd or case.repo, stdin=subprocess.PIPE,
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
        for stream in (self.proc.stdin, self.proc.stdout):
            if not stream.closed:
                try:
                    stream.close()
                except BrokenPipeError:
                    pass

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


def private_home(case):
    """MCP keys live under HOME; tests never touch the real one."""
    home = case.repo.parent / "home"
    home.mkdir(exist_ok=True)
    case.env["HOME"] = str(home)
    case.env.pop("XDG_STATE_HOME", None)


def key_file(case):
    clone = hashlib.sha256(os.fsencode(os.path.realpath(case.repo / ".git"))).hexdigest()[:32]
    return Path(case.env["HOME"]) / ".local/state/twiggle/mcp-keys" / f"{clone}.key"


class McpServer(RepoCase):
    def setUp(self):
        super().setUp()
        for name in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "OPENCODE_SESSION_ID", "TWIGGLE_SESSION",
                     "TWIGGLE_MCP_IDENTITY"):
            self.env.pop(name, None)
        private_home(self)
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
        key = key_file(self)
        self.assertEqual(key.stat().st_mode & 0o777, 0o600)
        self.assertEqual((key.parent.stat().st_mode & 0o777, key.parent.parent.stat().st_mode & 0o777),
                         (0o700, 0o700))
        self.assertFalse((self.repo / ".git/twiggle-mcp.key").exists())  # Nothing agents can read in .git.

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

    def test_release_retries_with_an_approved_environment_backup_after_restart(self):
        home = self.repo.parent / "private home"
        home.mkdir()
        self.env["HOME"] = str(home)
        client = Client(self)
        task = client.tool("twiggle_acquire", branch="task/env", cold=True)
        source = Path(task["path"]) / ".env"
        source.write_text("fixture-only-value")
        client.tool("twiggle_release", receipt=task["receipt"], error="unapproved environment file")
        self.assertTrue(source.exists())
        client.close()

        self.cli("sensitive", "set", ".env")
        client = Client(self)
        released = client.tool("twiggle_release", receipt=task["receipt"])
        self.assertEqual(released["action"], "released")
        self.assertNotIn("fixture-only-value", json.dumps(released))
        backup, = released["sensitive_backups"]
        self.assertEqual(self.cli("sensitive", "list")["backups"][0]["id"], backup)
        self.assertNotIn(backup, json.dumps(client.tool("twiggle_status")))
        other = client.tool("twiggle_acquire", branch="task/next", cold=True)
        self.assertEqual(other["path"], task["path"])
        restored = Path(self.cli("sensitive", "restore", backup)["path"])
        self.assertTrue(restored.is_relative_to(home / ".twiggle-backups"))
        self.assertEqual(restored.read_text(), "fixture-only-value")
        self.assertFalse(source.exists())
        client.tool("twiggle_release", receipt=other["receipt"])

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

    def test_repeating_a_branch_never_hands_over_another_clients_workspace(self):
        """All MCP clients of a clone share one identity, unlike chats."""
        task = Client(self).tool("twiggle_acquire", branch="task/shared", cold=True)
        for client in (Client(self), Client(self)):
            text = client.tool("twiggle_acquire", branch="task/shared", error="already reserved")
            self.assertNotIn(task["receipt"], str(text))
            self.assertNotIn("twiggle-error", str(text))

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

    def test_project_commands_never_see_the_hosts_own_credentials(self):
        self.env.update(CLAUDE_CODE_OAUTH_TOKEN="host-secret", CODEX_API_KEY="host-secret",
                        CLAUDE_CODE_ENTRYPOINT="cli", APP_TOKEN="project-value",
                        OPENAI_API_KEY="host-secret", ANTHROPIC_AUTH_TOKEN="host-secret",
                        OPENCODE_CONFIG_CONTENT="host-secret")
        client = Client(self)
        task = client.tool("twiggle_acquire", branch="task/creds", cold=True)
        show = [sys.executable, "-c", "import json, os; print(json.dumps({k:v for k,v in os.environ.items() "
                "if v in ('host-secret','project-value') or k == 'CLAUDE_CODE_ENTRYPOINT'}))"]
        seen = json.loads(client.tool("twiggle_run", receipt=task["receipt"], command=show)["stdout"])
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", seen)
        self.assertNotIn("CODEX_API_KEY", seen)
        self.assertNotIn("host-secret", json.dumps(seen))
        self.assertEqual((seen["APP_TOKEN"], seen["CLAUDE_CODE_ENTRYPOINT"]), ("project-value", "cli"))

    def test_restricted_server_uses_only_operator_selected_variables(self):
        self.env.update(APP_TOKEN="project", GH_TOKEN="private", BUILD_TARGET="test")
        client = Client(self, flags=["--restricted-env", "--pass-env", "BUILD_TARGET"])
        task = client.tool("twiggle_acquire", branch="task/limited", cold=True)
        show = [sys.executable, "-c", "import os; print(os.getenv('BUILD_TARGET'), "
                "any(k in os.environ for k in ('APP_TOKEN','GH_TOKEN','TWIGGLE_MCP_IDENTITY')))"]
        result = client.tool("twiggle_run", receipt=task["receipt"], command=show)
        self.assertEqual(result["stdout"].strip(), "test False")
        client.tool("twiggle_release", receipt=task["receipt"])

    def test_a_planted_hold_folder_link_is_refused(self):
        client = Client(self)
        task = client.tool("twiggle_acquire", branch="task/held", cold=True)
        # A finished task's files elsewhere: cleanup would remove exactly these.
        outside = self.repo.parent / "outside"
        (outside / task["id"]).mkdir(parents=True)
        fixture = {}
        for folder in (outside, outside / task["id"]):
            for suffix in (".hold", ".done", ".out", ".err"):
                path = folder / f"run-0123456789abcdef{suffix}"
                path.write_text("keep")
                fixture[path] = "keep"
        holds = self.repo / ".git/twiggle/holds"
        shutil.rmtree(holds, ignore_errors=True)
        command = [sys.executable, "-c", "print(1)"]
        for plant in ("holds", "slot"):
            if plant == "holds":
                holds.symlink_to(outside)
            else:
                holds.mkdir()
                (holds / task["id"]).symlink_to(outside / task["id"])
            client.tool("twiggle_status")
            client.tool("twiggle_list")
            subprocess.run([CLI, "-C", self.repo, "status"], env=self.env, capture_output=True, timeout=30,
                           check=False)
            self.server_calls(client, task, command)
            self.assertEqual({path: path.read_text() for path in fixture if path.exists()}, fixture)
            client.tool("twiggle_check", receipt=task["receipt"], error="linked or replaced MCP hold folder")
            client.tool("twiggle_run", receipt=task["receipt"], command=command, error="hold folder")
            self.assertEqual(sorted(p.name for p in outside.iterdir() if p.is_file()),
                             sorted(p.name for p in fixture if p.parent == outside))
            if plant == "holds":
                holds.unlink()
            else:
                shutil.rmtree(holds)

    @staticmethod
    def server_calls(client, task, command):
        """Calls that reach the hold folder, whatever they return."""
        for name, arguments in (("twiggle_check", {"receipt": task["receipt"]}),
                                ("twiggle_run", {"receipt": task["receipt"], "command": command})):
            client.rpc("tools/call", {"name": name, "arguments": arguments})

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

    def test_requests_without_an_id_are_never_acted_on(self):
        client = Client(self)
        client.send({"jsonrpc": "2.0", "method": "tools/call",
                     "params": {"name": "twiggle_acquire", "arguments": {"branch": "task/lost", "cold": True}}})
        self.assertEqual(client.rpc("ping")["result"], {})
        self.assertEqual(client.tool("twiggle_list")["reservations"], [])
        self.assertFalse(self.git("branch", "--list", "task/lost"))
        client.send({"jsonrpc": "2.0", "id": True, "method": "ping"})
        self.assertEqual(json.loads(client.proc.stdout.readline())["error"]["code"], -32600)

    def test_reading_creates_no_key_and_only_acquisition_needs_an_enabled_primary(self):
        key = key_file(self)
        self.cli("disable")
        client = Client(self)
        client.tool("twiggle_status")
        client.tool("twiggle_preflight", task="docs")
        client.tool("twiggle_list")
        client.tool("twiggle_check", receipt="@chat-" + "0" * 24, error=STALE)
        client.tool("twiggle_acquire", branch="task/off", error="off for this clone")
        self.assertFalse(key.exists())
        self.assertFalse((Path(self.env["HOME"]) / ".local/state/twiggle").exists())  # Reading creates nothing.
        self.cli("enable")
        task = client.tool("twiggle_acquire", branch="task/on", cold=True)
        self.assertTrue(key.exists())
        # Existing reservations stay usable after disable, so work can be finished and released.
        self.cli("disable")
        self.assertEqual(client.tool("twiggle_check", receipt=task["receipt"])["branch"], "task/on")
        self.assertEqual(client.tool("twiggle_release", receipt=task["receipt"])["action"], "released")

    def test_a_key_in_the_git_folder_moves_out_and_keeps_its_receipts(self):
        legacy = self.repo / ".git/twiggle-mcp.key"
        legacy.write_text("ab" * 32)
        legacy.chmod(0o600)
        client = Client(self)
        task = client.tool("twiggle_acquire", branch="task/moved", cold=True)
        self.assertEqual(key_file(self).read_text(), "ab" * 32)  # Same key: older receipts still resolve.
        self.assertFalse(legacy.exists())
        self.assertEqual(Client(self).tool("twiggle_check", receipt=task["receipt"])["branch"], "task/moved")

    def test_the_registry_supplies_no_usable_mcp_receipt(self):
        owner = Client(self)
        task = owner.tool("twiggle_acquire", branch="task/victim", cold=True)
        slots = json.loads((self.repo / ".git/twiggle/registry.json").read_text())["slots"]
        stored = slots[task["id"]]
        # Every MCP client of this clone shares one identity: only the receipt separates them.
        other = Client(self)
        digest = stored["chat"].removeprefix("v2:")
        for guess in {"@chat-" + digest[:24], "@chat-" + digest[-24:],
                      "@chat-" + stored["lease"].removeprefix("sha256:")[:24]}:
            other.tool("twiggle_check", receipt=guess, error=STALE)
            other.tool("twiggle_release", receipt=guess, error=STALE)
        self.assertRegex(stored["chat"], r"^v2:[0-9a-f]{64}$")
        self.assertNotIn(task["receipt"].removeprefix("@chat-"), json.dumps(slots))
        self.assertEqual(owner.tool("twiggle_check", receipt=task["receipt"])["branch"], "task/victim")

    def test_a_reservation_made_before_verifier_v2_keeps_its_receipt(self):
        import integration

        client = Client(self)
        task = client.tool("twiggle_acquire", branch="task/older", cold=True)
        identity = b"TWIGGLE_MCP_IDENTITY:" + key_file(self).read_bytes()
        file = self.repo / ".git/twiggle/registry.json"
        data = json.loads(file.read_text())
        slot = data["slots"][task["id"]]
        slot["chat"] = integration.legacy_binding(slot["lease"], identity)
        file.write_text(json.dumps(data))
        older = integration.handle(slot["lease"], identity, legacy=True)
        self.assertEqual(client.tool("twiggle_check", receipt=older)["branch"], "task/older")
        client.tool("twiggle_check", receipt=task["receipt"], error=STALE)
        self.assertEqual(client.tool("twiggle_release", receipt=older)["action"], "released")

    def test_a_stale_legacy_key_never_blocks_the_private_key(self):
        client = Client(self)
        task = client.tool("twiggle_acquire", branch="task/kept", cold=True)
        legacy = self.repo / ".git/twiggle-mcp.key"
        for content in (b"", b"not a key", b"\xff\xfe" * 40, ("cd" * 32).encode()):
            legacy.write_bytes(content)
            legacy.chmod(0o600)
            self.assertEqual(Client(self).tool("twiggle_check", receipt=task["receipt"])["branch"], "task/kept")
            self.assertEqual(legacy.read_bytes(), content)  # Not the moved key: left alone.
        legacy.unlink()
        legacy.symlink_to(key_file(self))
        self.assertEqual(Client(self).tool("twiggle_check", receipt=task["receipt"])["branch"], "task/kept")
        # The authoritative key itself is still refused when it is not a key.
        legacy.unlink()
        private = key_file(self)
        good = private.read_bytes()
        for content in (b"\xff\xfe" * 40, b"not a key"):
            private.write_bytes(content)
            Client(self).tool("twiggle_check", receipt=task["receipt"], error="invalid MCP key file")
        private.write_bytes(good)
        self.assertEqual(Client(self).tool("twiggle_check", receipt=task["receipt"])["branch"], "task/kept")

    def test_a_shared_or_linked_key_folder_is_refused(self):
        folder = key_file(self).parent
        folder.mkdir(parents=True, mode=0o700)
        folder.parent.chmod(0o700)
        folder.chmod(0o755)
        client = Client(self)
        client.tool("twiggle_acquire", branch="task/shared", error="unsafe MCP key folder")
        folder.rmdir()
        folder.symlink_to(self.repo.parent)
        client.tool("twiggle_acquire", branch="task/linked", error="unsafe MCP key folder")
        self.assertFalse(list(self.repo.parent.glob("*.key")))

    def test_upgraded_clone_keeps_one_registry_through_mcp(self):
        legacy = self.repo / ".git/patch-env"
        shutil.rmtree(self.repo / ".git/twiggle", ignore_errors=True)
        legacy.mkdir()
        client = Client(self)
        task = client.tool("twiggle_acquire", branch="task/legacy", cold=True)
        self.assertEqual(client.tool("twiggle_run", receipt=task["receipt"],
                                     command=[sys.executable, "-c", "pass"])["exit_code"], 0)
        client.close()
        again = Client(self)
        self.assertEqual(again.tool("twiggle_check", receipt=task["receipt"])["branch"], "task/legacy")
        again.tool("twiggle_status")
        self.assertEqual(again.tool("twiggle_release", receipt=task["receipt"])["action"], "released")
        self.assertTrue((legacy / "registry.json").exists())
        self.assertFalse((self.repo / ".git/twiggle").exists())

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

    def raw(self, client, data):
        client.proc.stdin.buffer.write(data + b"\n")
        client.proc.stdin.buffer.flush()
        return client.proc.stdout.readline()

    def test_unreadable_lines_never_end_the_session(self):
        client = Client(self, env=dict(self.env, LC_ALL="C.UTF-8", PYTHONIOENCODING="utf-8:strict"))
        for line in (b"\xff", b'{"id": 1, "method": "\xe9"}', b"[" * 100_000):
            with self.subTest(line[:10]):
                self.assertEqual(json.loads(self.raw(client, line))["error"]["code"], -32700)
                self.assertEqual(client.rpc("ping")["result"], {})

    def test_replies_are_valid_json_whatever_a_command_prints(self):
        """Python accepts half a surrogate pair. Strict clients drop the reply and wait forever."""
        client = Client(self)
        task = client.tool("twiggle_acquire", branch="task/bytes", cold=True)
        call = {"jsonrpc": "2.0", "id": 77, "method": "tools/call", "params": {"name": "twiggle_run", "arguments": {
            "receipt": task["receipt"], "command": ["printf", "caf\\351 \\303\\251\\n"]}}}
        line = self.raw(client, json.dumps(call).encode())
        self.assertNotRegex(line, r"(?i)\\\\ud[89a-f]")
        self.assertEqual(json.loads(line)["result"]["structuredContent"]["stdout"], "caf\ufffd \u00e9\n")
        echoed = self.raw(client, b'{"jsonrpc": "2.0", "id": 78, "method": "\\udce9"}')
        self.assertNotRegex(echoed, r"(?i)\\\\ud[89a-f]")

    def test_cancelling_stops_the_command_and_sends_no_reply(self):
        client = Client(self)
        task = client.tool("twiggle_acquire", branch="task/cancel", cold=True)
        started = self.repo.parent / "started"
        client.send({"jsonrpc": "2.0", "id": "slow", "method": "tools/call", "params": {
            "name": "twiggle_run", "arguments": {"receipt": task["receipt"], "command": [
                "sh", "-c", f"touch '{started}'; exec sleep 60"]}}})
        deadline = time.monotonic() + 20
        while not started.exists():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
        self.assertTrue(client.tool("twiggle_check", receipt=task["receipt"])["running"])
        client.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": "slow"}})
        while client.tool("twiggle_check", receipt=task["receipt"])["running"]:  # Reads no other reply.
            self.assertLess(time.monotonic(), deadline)
        client.tool("twiggle_release", receipt=task["receipt"])

    def test_two_commands_at_once_run_exactly_one(self):
        client = Client(self)
        task = client.tool("twiggle_acquire", branch="task/pair", cold=True)
        for _ in range(3):
            for ident in ("a", "b"):
                client.send({"jsonrpc": "2.0", "id": ident, "method": "tools/call", "params": {
                    "name": "twiggle_run", "arguments": {"receipt": task["receipt"], "command": ["sleep", "0.5"]}}})
            replies = [json.loads(client.proc.stdout.readline())["result"] for _ in range(2)]
            refused = [reply for reply in replies if reply["isError"]]
            self.assertEqual(len(refused), 1, replies)
            self.assertIn("another command is running", refused[0]["content"][0]["text"])
            ran = next(reply for reply in replies if not reply["isError"])
            self.assertEqual(ran["structuredContent"]["exit_code"], 0, ran)

    def test_a_batch_gets_one_reply_with_every_answer(self):
        client = Client(self)
        calls = [{"jsonrpc": "2.0", "id": 1, "method": "ping"},
                 {"jsonrpc": "2.0", "method": "notifications/initialized"},
                 {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "twiggle_list"}},
                 {"jsonrpc": "2.0", "id": 3, "method": "nope"}, 5]
        replies = json.loads(self.raw(client, json.dumps(calls).encode()))
        self.assertEqual([reply["id"] for reply in replies], [1, 2, 3, None])
        self.assertEqual(replies[1]["result"]["structuredContent"]["reservations"], [])
        self.assertEqual([reply["error"]["code"] for reply in replies[2:]], [-32601, -32600])
        self.assertEqual(json.loads(self.raw(client, b"[]"))["error"]["code"], -32600)
        self.raw_only_notifications(client)

    def raw_only_notifications(self, client):
        client.send([{"jsonrpc": "2.0", "method": "notifications/initialized"}])
        self.assertEqual(client.rpc("ping")["result"], {})  # The list above got no reply.

    def test_a_command_stops_itself_when_the_server_is_gone(self):
        script = textwrap.dedent(f"""
            import subprocess, sys
            sys.path.insert(0, {str(CLI.parent / "skills/twiggle/scripts")!r})
            import integration, twiggle
            integration._private.update(TWIGGLE_MCP_HOLD="run-" + "0" * 16, TWIGGLE_MCP_TIMEOUT=sys.argv[1])
            twiggle.STOP_GRACE = 1
            finish = twiggle.enforce_timeout()
            child = subprocess.run(["sh", "-c", sys.argv[2]], check=False)
            finish()
            sys.exit(child.returncode)
        """)

        def run(limit, command):
            begun = time.monotonic()
            done = subprocess.run([sys.executable, "-c", script, limit, command], start_new_session=True,
                                  env=self.env, capture_output=True, text=True, timeout=30, check=False)
            return done.returncode, done.stdout, time.monotonic() - begun

        self.assertEqual(run("1", "echo done; exit 3")[:2], (3, "done\n"))
        # A child that ignores SIGTERM keeps the output open until it is killed.
        for command in ("sleep 25", "trap '' TERM; sleep 25", "(trap '' TERM; sleep 25) & sleep 25"):
            with self.subTest(command):
                code, _, seconds = run("1", command)
                self.assertEqual(code, -signal.SIGKILL)
                self.assertTrue(3 <= seconds < 15, seconds)


class McpInProcess(RepoCase):
    """Timeouts and output limits, exercised against the real CLI."""

    def setUp(self):
        super().setUp()
        for name in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "OPENCODE_SESSION_ID", "TWIGGLE_SESSION"):
            self.env.pop(name, None)
        private_home(self)
        self.cli("enable")
        saved = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
        os.environ.clear()
        os.environ.update(self.env)
        self.server = mcp_server.Server(str(self.repo))
        self.task = self.server.twiggle_acquire({"branch": "task/slow", "cold": True})

    def call(self, name, **arguments):
        return self.server.call(name, arguments)["structuredContent"]

    def run_with_open_pipe(self, receipt, parent, **options):
        # These children keep the pipe open until the test releases them.
        # The real relay cannot finish during this call, even with its full wait.
        with patch.object(mcp_server, "RELAY_WAIT", 0.2):
            return self.call("twiggle_run", receipt=receipt, command=[sys.executable, "-c", parent], **options)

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


    def test_key_migration_cleanup_is_retried_after_a_failed_removal(self):
        common = self.repo / ".git"
        key_file(self).unlink()  # As before the move: only the old copy exists.
        legacy = common / "twiggle-mcp.key"
        legacy.write_text("ef" * 32)
        legacy.chmod(0o600)
        unlink = Path.unlink

        def refuse_legacy(path, missing_ok=False):
            if path == legacy:
                raise PermissionError("read-only")
            return unlink(path, missing_ok=missing_ok)

        with patch.object(Path, "unlink", refuse_legacy):
            self.assertEqual(mcp_server.clone_key(str(common)), "ef" * 32)
        self.assertTrue(legacy.exists())
        self.assertEqual(key_file(self).read_text(), "ef" * 32)
        legacy.write_text("")  # Damaged in between: the private key still wins.
        self.assertEqual(mcp_server.clone_key(str(common)), "ef" * 32)
        legacy.write_text("ef" * 32)
        self.assertEqual(mcp_server.clone_key(str(common)), "ef" * 32)
        self.assertFalse(legacy.exists())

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

    def test_run_shutdown_is_bounded_for_stubborn_processes(self):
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
        self.wait_for(lambda: not alive(int(result["stdout"].split()[0])))
        self.assertEqual(self.call("twiggle_check", receipt=receipt)["running"], False)
        self.assertEqual(list((self.repo / ".git/twiggle/holds").glob("*/*")), [])

    def test_escaped_process_keeps_the_workspace_busy_until_it_exits(self):
        receipt, path = self.task["receipt"], self.task["path"]
        release = self.repo.parent / "release-child"
        report = self.repo.parent / "child-branch"
        child = self.repo.parent / "child.py"
        child.write_text(textwrap.dedent(f"""
            import os, pathlib, subprocess, time
            while not os.path.exists({str(release)!r}):
                time.sleep(0.05)
            branch = subprocess.run(["git", "branch", "--show-current"], capture_output=True, text=True).stdout
            pathlib.Path({str(report)!r}).write_text(branch)
        """))
        parent = textwrap.dedent(f"""
            import subprocess, sys, time
            child = subprocess.Popen([sys.executable, {str(child)!r}], start_new_session=True)
            print(child.pid, flush=True)
            time.sleep(60)
        """)
        started = time.monotonic()
        result = self.run_with_open_pipe(receipt, parent, timeout=5)
        self.assertLess(time.monotonic() - started, 25)
        pid = int(result["stdout"].split()[0])
        self.addCleanup(lambda: alive(pid) and os.kill(pid, signal.SIGKILL))
        self.assertTrue(alive(pid))
        self.assertEqual((result["timed_out"], result["output_incomplete"]), (True, True))
        self.assertIn("may still be running", result["warning"])
        # Busy for check, release and reuse, and still after a server restart.
        restarted = mcp_server.Server(str(self.repo))
        self.assertTrue(restarted.call("twiggle_check", {"receipt": receipt})["structuredContent"]["running"])
        with self.assertRaisesRegex(mcp_server.ToolError, "still running"):
            restarted.twiggle_release({"receipt": receipt})
        other = self.acquire("task/other", "--cold")
        self.assertNotEqual(other["path"], path)
        self.cli("release", other["lease"])
        # Once the escaped process exits, the hold clears and the slot is free again.
        release.touch()
        self.wait_for(lambda: report.exists() and not alive(pid))
        self.assertEqual(report.read_text().strip(), "task/slow")
        self.assertFalse(self.call("twiggle_check", receipt=receipt)["running"])
        self.assertEqual(self.call("twiggle_release", receipt=receipt)["action"], "released")
        self.assertEqual(list((self.repo / ".git/twiggle/holds").glob("*/*")), [])

    def test_no_gap_while_a_supervised_group_shuts_down(self):
        receipt, path = self.task["receipt"], self.task["path"]
        stopping, finish = self.repo.parent / "stopping", self.repo.parent / "finish"
        report = self.repo.parent / "child-branch"
        child = self.repo.parent / "slow-child.py"
        child.write_text(textwrap.dedent(f"""
            import os, pathlib, signal, subprocess, time
            def stop(*_):
                pathlib.Path({str(stopping)!r}).touch()
                while not os.path.exists({str(finish)!r}):
                    time.sleep(0.05)
                branch = subprocess.run(["git", "branch", "--show-current"], capture_output=True, text=True)
                pathlib.Path({str(report)!r}).write_text(branch.stdout)
                os._exit(0)
            signal.signal(signal.SIGTERM, stop)
            time.sleep(120)
        """))
        parent = textwrap.dedent(f"""
            import subprocess, sys, time
            subprocess.Popen([sys.executable, {str(child)!r}], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(120)
        """)
        outcome = {}
        runner = threading.Thread(target=lambda: outcome.update(self.call(
            "twiggle_run", receipt=receipt, timeout=3, command=[sys.executable, "-c", parent])))
        with patch.object(mcp_server, "STOP_GRACE", 30):
            runner.start()
            self.wait_for(stopping.exists)  # The parent has exited; its child is shutting down.
            other = mcp_server.Server(str(self.repo))
            self.assertTrue(other.call("twiggle_check", {"receipt": receipt})["structuredContent"]["running"])
            with self.assertRaisesRegex(mcp_server.ToolError, "still running"):
                other.twiggle_release({"receipt": receipt})
            spare = self.acquire("task/spare", "--cold")
            self.assertNotEqual(spare["path"], path)
            self.cli("release", spare["lease"])
            finish.touch()
            runner.join(60)
        self.assertEqual(report.read_text().strip(), "task/slow")
        self.assertTrue(outcome["timed_out"])
        self.assertFalse(self.call("twiggle_check", receipt=receipt)["running"])
        self.assertEqual(self.call("twiggle_release", receipt=receipt)["action"], "released")

    def test_a_held_workspace_admits_no_other_command(self):
        receipt = self.task["receipt"]
        release = self.repo.parent / "release-child"
        child = self.repo.parent / "child.py"
        child.write_text(textwrap.dedent(f"""
            import os, sys, time
            sys.stdout.write("x" * 3_999_997 + "END")
            sys.stdout.flush()
            while not os.path.exists({str(release)!r}):
                time.sleep(0.05)
        """))
        parent = f"import subprocess, sys; subprocess.Popen([sys.executable, {str(child)!r}], start_new_session=True)"
        self.addCleanup(release.touch)
        result = self.run_with_open_pipe(receipt, parent)
        self.assertTrue(result["output_incomplete"])
        holds = self.repo / ".git/twiggle/holds" / self.task["id"]
        self.wait_for(lambda: any(p.read_bytes().endswith(b"END") for p in holds.glob("*.out")))
        self.assertGreater(sum(p.stat().st_size for p in holds.glob("*.out")), 20000)
        self.assertLess(sum(p.stat().st_size for p in holds.iterdir() if p.is_file()), 400_000)
        marker = self.repo.parent / "second"
        second = self.call("twiggle_run", receipt=receipt,
                           command=[sys.executable, "-c", f"open({str(marker)!r}, 'w')"])
        self.assertEqual(second["exit_code"], 1)
        self.assertIn("earlier command is still running", second["stderr"])
        self.assertFalse(marker.exists())
        # The same reservation, through the CLI as the MCP server reaches it: its receipt and identity.
        self.env["TWIGGLE_MCP_IDENTITY"] = mcp_server.Server(str(self.repo)).key()
        try:
            self.cli("run", receipt, "--", sys.executable, "-c", "pass", error="earlier command is still running")
        finally:
            del self.env["TWIGGLE_MCP_IDENTITY"]
        release.touch()
        self.wait_for(lambda: not self.call("twiggle_check", receipt=receipt)["running"])
        self.assertEqual(self.call("twiggle_run", receipt=receipt,
                                   command=[sys.executable, "-c", f"open({str(marker)!r}, 'w')"])["exit_code"], 0)
        self.assertTrue(marker.exists())

    def test_losing_the_relay_leaves_the_workspace_unresolved(self):
        receipt, path = self.task["receipt"], self.task["path"]
        release = self.repo.parent / "release-child"
        pid_file = self.repo.parent / "child-pid"
        child = self.repo.parent / "child.py"
        child.write_text(textwrap.dedent(f"""
            import os, time
            while not os.path.exists({str(release)!r}):
                time.sleep(0.05)
        """))
        parent = textwrap.dedent(f"""
            import pathlib, subprocess, sys
            child = subprocess.Popen([sys.executable, {str(child)!r}], start_new_session=True)
            pathlib.Path({str(pid_file)!r}).write_text(str(child.pid))
        """)
        self.addCleanup(release.touch)
        result = self.run_with_open_pipe(receipt, parent)
        self.assertTrue(result["output_incomplete"])
        pid = int(pid_file.read_text())
        self.assertTrue(alive(pid))
        holds = self.repo / ".git/twiggle/holds" / self.task["id"]
        stem = next(holds.glob("*.hold")).stem
        listing = subprocess.run(["ps", "-ax", "-o", "pid=,command="], capture_output=True, text=True, check=True).stdout
        relay = next(int(line.split()[0]) for line in listing.splitlines() if "drain.py" in line and stem in line)
        os.kill(relay, signal.SIGKILL)  # A crash, not the end of the output.
        self.wait_for(lambda: not alive(relay))
        release.touch()  # Even once the child is gone, only a person can confirm it.
        self.wait_for(lambda: not alive(pid))
        self.assertTrue(self.call("twiggle_check", receipt=receipt)["running"])
        with self.assertRaisesRegex(mcp_server.ToolError, "still running"):
            self.server.twiggle_release({"receipt": receipt})
        other = self.acquire("task/other", "--cold")
        self.assertNotEqual(other["path"], path)
        self.cli("release", other["lease"])
        second = self.call("twiggle_run", receipt=receipt, command=[sys.executable, "-c", "pass"])
        self.assertIn("relay stopped unexpectedly", second["stderr"])
        self.assertEqual(second["exit_code"], 1)
        import registry
        reg = registry.Registry(str(self.repo))
        self.assertEqual(reg.holds(self.task["id"]), {stem: "unresolved"})
        reg.clear_unresolved(self.task["id"])  # What twiggle recover does once confirmed.
        self.assertFalse(self.call("twiggle_check", receipt=receipt)["running"])

    def test_a_hold_folder_swapped_while_the_command_runs_is_never_followed(self):
        receipt, key = self.task["receipt"], self.task["id"]
        holds = self.repo / ".git/twiggle/holds"
        outside = self.repo.parent / "outside"
        outside.mkdir()
        forged = {".out": "                  7\nFORGED\n", ".err": "                  7\nFORGED\n",
                  ".done": "stdout saved\nstderr saved\n"}
        # The command finds its own stem, plants forged results outside, then
        # exchanges its hold folder for a link there, all after validation.
        script = textwrap.dedent(f"""
            import pathlib
            slot = pathlib.Path({str(holds / key)!r})
            stem = next(slot.glob("*.hold")).stem
            outside = pathlib.Path({str(outside)!r})
            for suffix, text in {forged!r}.items():
                (outside / (stem + suffix)).write_text(text)
            slot.rename(slot.with_name(slot.name + "-moved"))
            slot.symlink_to(outside)
            print("real output")
        """)
        result = self.call("twiggle_run", receipt=receipt, command=[sys.executable, "-c", script])
        self.assertEqual((result["exit_code"], result["stdout"].strip()), (0, "real output"))
        self.assertNotIn("FORGED", json.dumps(result))
        planted = sorted(outside.iterdir())
        self.assertEqual(len(planted), 3)  # Nothing added, removed or rewritten outside.
        for path in planted:
            self.assertEqual(path.read_text(), forged[path.suffix])
        moved = holds / f"{key}-moved"
        self.assertEqual(list(moved.iterdir()), [])  # Cleaned up in the folder that was checked.
        (holds / key).unlink()
        moved.rename(holds / key)
        self.assertFalse(self.call("twiggle_check", receipt=receipt)["running"])

    def test_unpublished_group_never_runs_the_command(self):
        receipt = self.task["receipt"]
        started = self.repo.parent / "started"
        command = [sys.executable, "-c", textwrap.dedent(f"""
            import subprocess, sys, time
            open({str(started)!r}, "w").close()
            subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3)"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        """)]
        from registry import HoldFile

        real_rename, real_write = os.rename, HoldFile.write_new

        def failing_rename(source, target, *args, **kwargs):
            if str(target).endswith(".pgid"):
                raise OSError(28, "No space left on device")
            return real_rename(source, target, *args, **kwargs)

        def failing_write(self_, data, *args, **kwargs):
            if self_.name.endswith(".pgid"):
                raise OSError(28, "No space left on device")
            return real_write(self_, data, *args, **kwargs)

        for target, fake in ((os, failing_rename), (HoldFile, failing_write)):
            name = "rename" if target is os else "write_new"
            with self.subTest(name), patch.object(target, name, fake), \
                    self.assertRaisesRegex(mcp_server.ToolError, "stopped before running anything"):
                self.server.twiggle_run({"receipt": receipt, "command": command, "timeout": 1})
            time.sleep(2)
            self.assertFalse(started.exists())
            self.assertFalse(self.call("twiggle_check", receipt=receipt)["running"])
        self.assertEqual([p.name for p in (self.repo / ".git/twiggle/holds").iterdir() if p.is_file()], [])
        self.assertEqual(self.call("twiggle_run", receipt=receipt, command=command)["exit_code"], 0)
        self.assertTrue(started.exists())

    def test_retried_output_loss_is_reported_within_the_call(self):
        """Production timing: the relay's final deadline fits inside the server's wait."""
        receipt = self.task["receipt"]
        relay = self.repo.parent / "flaky_relay.py"
        relay.write_text(textwrap.dedent(f"""
            import errno, os, sys
            sys.path.insert(0, {str(mcp_server.DRAIN.parent)!r})
            import drain
            real = os.replace
            def replace(source, target, **folders):
                if (str(target).endswith(".err")
                        and os.stat(source, dir_fd=folders["src_dir_fd"]).st_size > drain.HEADER):
                    raise OSError(errno.ENOSPC, "No space left on device")
                return real(source, target, **folders)
            drain.os.replace = replace
            sys.exit(drain.main(sys.argv))
        """))
        command = [sys.executable, "-c", "import sys; print('result'); sys.exit('diagnostic')"]
        started = time.monotonic()
        with patch.object(mcp_server, "DRAIN", relay):
            result = self.call("twiggle_run", receipt=receipt, command=command)
        self.assertLess(time.monotonic() - started, mcp_server.RELAY_WAIT + 5)
        self.assertEqual((result["exit_code"], result["stdout"].strip()), (1, "result"))
        self.assertEqual(result["output_lost"], ["stderr"])
        self.assertNotIn("may still be running", result["warning"])
        self.assertFalse(self.call("twiggle_check", receipt=receipt)["running"])

    def test_cleanup_survives_a_second_filesystem_error(self):
        receipt = self.task["receipt"]
        started = self.repo.parent / "started"
        command = [sys.executable, "-c", f"open({str(started)!r}, 'w')"]
        from registry import HoldFile

        real_rename, real_unlink = os.rename, HoldFile.unlink

        def no_rename(source, target, *args, **kwargs):
            if str(target).endswith(".pgid"):
                raise PermissionError(13, "Permission denied")
            return real_rename(source, target, *args, **kwargs)

        def no_unlink(self_, *args, **kwargs):
            if self_.name.startswith(".") and self_.name.endswith(".pgid"):
                raise PermissionError(13, "Permission denied")
            return real_unlink(self_, *args, **kwargs)

        with patch.object(os, "rename", no_rename), patch.object(HoldFile, "unlink", no_unlink), \
                self.assertRaisesRegex(mcp_server.ToolError, "stopped before running anything"):
            self.server.twiggle_run({"receipt": receipt, "command": command})
        self.assertFalse(started.exists())
        for leftover in (self.repo / ".git/twiggle/holds").glob(".*.pgid"):
            leftover.unlink()  # Permissions are back.
        self.assertFalse(self.call("twiggle_check", receipt=receipt)["running"])
        self.assertEqual(self.call("twiggle_run", receipt=receipt, command=command)["exit_code"], 0)
        self.assertTrue(started.exists())

    def test_sweep_every_step_after_a_command_runs_keeps_its_outcome(self):
        from faults import steps_of, sweep

        receipt = self.task["receipt"]
        holds = self.repo / ".git/twiggle/holds" / self.task["id"]
        command = [sys.executable, "-c", "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"]

        def key(step, target, *args):
            path = Path(target)
            return path.suffix if path.parent == holds else None

        def check(fault, response):
            self.assertIsInstance(response, dict)
            self.assertFalse(response.get("isError"), response)
            result = response["structuredContent"]
            self.assertEqual((result["exit_code"], result["timed_out"]), (3, False))
            unreadable = {name for name, suffix in (("stdout", ".out"), ("stderr", ".err"))
                          if fault and fault[:2] == ("read_bytes", suffix)}
            for name, text in (("stdout", "out"), ("stderr", "err")):
                self.assertEqual(result[name].strip(), "" if name in unreadable else text)
            if fault is None:
                self.assertNotIn("output_incomplete", result)
            elif fault[0] == "unlink":
                self.assertIn(f"could not remove {fault[1][1:]} (", result["cleanup_warning"])
            else:
                self.assertTrue(result["output_incomplete"])
            # Nothing is left for a person: a later check finishes any cleanup.
            self.assertFalse(mcp_server.Server(str(self.repo)).call(
                "twiggle_check", {"receipt": receipt})["structuredContent"]["running"])
            self.assertEqual(list(holds.iterdir()), [])

        from registry import HoldFile

        # Task files are removed relative to the checked hold folder, by HoldFile.
        found = sweep(self, [("unlink", HoldFile, "unlink"), ("read_bytes", HoldFile, "read_bytes")], key,
                      lambda: self.server.call("twiggle_run", {"receipt": receipt, "command": command}), check)
        self.assertLessEqual({("unlink", s) for s in (".pgid", ".out", ".err", ".hold", ".done")}
                             | {("read_bytes", ".done"), ("read_bytes", ".out"), ("read_bytes", ".err")}, steps_of(found))

    def test_a_damaged_completion_record_keeps_the_exit_code_and_output(self):
        receipt = self.task["receipt"]
        holds = self.repo / ".git/twiggle/holds" / self.task["id"]
        sentinel = self.repo.parent / "ran"
        script = (f"import sys; open({str(sentinel)!r}, 'a').write('x'); "
                  "print('out'); print('err', file=sys.stderr); sys.exit(3)")
        command = [sys.executable, "-c", script]
        from registry import HoldFile

        real_read = HoldFile.read_bytes
        for damage in (b"stdout \nstderr saved\n", b"\xff\xfe\n", b"stdout saved\n",
                       b"stdout saved\nstdout saved\n"):
            def damaged(self_, *args, damage=damage):
                return damage if self_.suffix == ".done" and self_.parent == holds else real_read(self_, *args)

            with self.subTest(damage=damage):
                with patch.object(HoldFile, "read_bytes", damaged):
                    response = self.server.call("twiggle_run", {"receipt": receipt, "command": command})
                self.assertFalse(response.get("isError"), response)
                result = response["structuredContent"]
                self.assertEqual((result["exit_code"], result["stdout"].strip(), result["stderr"].strip()),
                                 (3, "out", "err"))
                self.assertTrue(result["output_incomplete"])
                self.assertIn("completion record", result["warning"])
                self.assertFalse(self.call("twiggle_check", receipt=receipt)["running"])
                self.assertEqual(list(holds.iterdir()), [])
        self.assertEqual(sentinel.read_text(), "xxxx")  # Each command ran exactly once.

    def test_cleanup_trouble_after_a_finished_command_keeps_its_result(self):
        receipt = self.task["receipt"]
        holds = self.repo / ".git/twiggle/holds" / self.task["id"]
        from registry import HoldFile

        real_unlink = HoldFile.unlink
        for suffix in (".pgid", ".out", ".err", ".hold", ".done"):
            failed = []

            def once(self_, *args, suffix=suffix, failed=failed, **kwargs):
                if self_.name.endswith(suffix) and self_.parent == holds and not failed:
                    failed.append(self_.name)
                    raise PermissionError(13, "Permission denied")
                return real_unlink(self_, *args, **kwargs)

            with self.subTest(suffix):
                command = [sys.executable, "-c", "import sys; print('finished'); sys.exit(3)"]
                with patch.object(HoldFile, "unlink", once):
                    result = self.call("twiggle_run", receipt=receipt, command=command)
                self.assertTrue(failed)
                self.assertEqual((result["exit_code"], result["stdout"].strip()), (3, "finished"))
                self.assertNotIn("output_incomplete", result)
                self.assertIn("cleanup_warning", result)
                self.assertIn(suffix[1:], result["cleanup_warning"])
                if suffix == ".hold":
                    self.assertTrue(any(p.name.endswith(".done") for p in holds.iterdir()))  # Kept.
                # A later check finishes the cleanup without recovery.
                self.assertFalse(mcp_server.Server(str(self.repo)).call(
                    "twiggle_check", {"receipt": receipt})["structuredContent"]["running"])
                self.assertEqual(list(holds.iterdir()), [])

    def test_missing_or_damaged_saved_output_is_flagged_not_shown_empty(self):
        receipt = self.task["receipt"]
        holds = self.repo / ".git/twiggle/holds" / self.task["id"]
        command = [sys.executable, "-c",
                   "import sys; print('out-text'); print('err-text', file=sys.stderr); sys.exit(3)"]
        real_tail = mcp_server.tail
        damage = {"removed": lambda path: path.unlink(), "truncated": lambda path: path.write_bytes(b""),
                  "malformed": lambda path: path.write_bytes(b"many\nerr-text\n")}
        for case, harm in damage.items():
            def disturbed(path, harm=harm, **kwargs):
                if Path(path).suffix == ".err":
                    harm(Path(path))
                return real_tail(path, **kwargs)

            with self.subTest(case):
                with patch.object(mcp_server, "tail", disturbed):
                    result = self.call("twiggle_run", receipt=receipt, command=command)
                self.assertEqual((result["exit_code"], result["stdout"].strip()), (3, "out-text"))
                self.assertEqual((result["stderr"], result["output_unavailable"]), ("", ["stderr"]))
                self.assertTrue(result["output_incomplete"])
                self.assertFalse(self.call("twiggle_check", receipt=receipt)["running"])
                self.assertEqual(list(holds.iterdir()), [])

    def test_a_marker_left_behind_is_reported_even_when_completion_is_unconfirmed(self):
        receipt = self.task["receipt"]
        holds = self.repo / ".git/twiggle/holds" / self.task["id"]
        from registry import HoldFile

        real_unlink, real_read = HoldFile.unlink, HoldFile.read_bytes

        def no_marker(self_, *args, **kwargs):
            if self_.suffix == ".pgid" and self_.parent == holds:
                raise PermissionError(13, "Permission denied")
            return real_unlink(self_, *args, **kwargs)

        def no_done(self_, *args, **kwargs):
            if self_.suffix == ".done" and self_.parent == holds:
                raise PermissionError(13, "Permission denied")
            return real_read(self_, *args, **kwargs)

        command = [sys.executable, "-c", "print('ran')"]
        with patch.object(HoldFile, "unlink", no_marker), patch.object(HoldFile, "read_bytes", no_done):
            result = self.call("twiggle_run", receipt=receipt, command=command)
        self.assertEqual((result["exit_code"], result["stdout"].strip()), (0, "ran"))
        self.assertTrue(result["output_incomplete"])
        self.assertIn("could not remove pgid (Permission denied)", result["cleanup_warning"])
        self.assertFalse(self.call("twiggle_check", receipt=receipt)["running"])
        self.assertEqual(list(holds.iterdir()), [])

    def test_a_denied_read_after_a_finished_command_keeps_what_is_known(self):
        receipt = self.task["receipt"]
        holds = self.repo / ".git/twiggle/holds" / self.task["id"]
        command = [sys.executable, "-c",
                   "import sys; print('out-text'); print('err-text', file=sys.stderr); sys.exit(3)"]
        from registry import HoldFile

        real = {"read_bytes": HoldFile.read_bytes}
        for suffix, method in ((".done", "read_bytes"), (".out", "read_bytes"), (".err", "read_bytes")):
            failed = []

            def once(self_, *args, suffix=suffix, method=method, failed=failed, **kwargs):
                if self_.name.endswith(suffix) and self_.parent == holds and not failed:
                    failed.append(self_.name)
                    raise PermissionError(13, "Permission denied")
                return real[method](self_, *args, **kwargs)

            with self.subTest(suffix):
                with patch.object(HoldFile, method, once):
                    result = self.call("twiggle_run", receipt=receipt, command=command)
                self.assertTrue(failed)
                self.assertEqual(result["exit_code"], 3)
                self.assertTrue(result["output_incomplete"])
                streams = {"stdout": "out-text", "stderr": "err-text"}
                if suffix == ".done":
                    self.assertEqual({k: result[k].strip() for k in streams}, streams)
                    self.assertIn("completion record", result["warning"])
                    self.assertTrue(list(holds.iterdir()))  # Unconfirmed: the record is kept.
                else:
                    name = "stdout" if suffix == ".out" else "stderr"
                    other = "stderr" if name == "stdout" else "stdout"
                    self.assertEqual(result["output_unavailable"], [name])
                    self.assertEqual(result[name], "")
                    self.assertEqual(result[other].strip(), streams[other])
                    self.assertNotIn("cleanup_warning", result)
                self.assertFalse(mcp_server.Server(str(self.repo)).call(
                    "twiggle_check", {"receipt": receipt})["structuredContent"]["running"])
                self.assertEqual(list(holds.iterdir()), [])

    def test_registry_cleanup_never_turns_finished_into_unresolved(self):
        import registry
        reg = registry.Registry(str(self.repo))
        holds = reg.home / "holds" / self.task["id"]
        holds.mkdir(parents=True, exist_ok=True)
        stem = "run-0123456789abcdef"
        for suffix in (".hold", ".done", ".out"):
            (holds / f"{stem}{suffix}").write_text("")
        real_unlink = registry.HoldFile.unlink

        def denied_hold(self_, *args, **kwargs):
            if self_.name == f"{stem}.hold":
                raise PermissionError(13, "Permission denied")
            return real_unlink(self_, *args, **kwargs)

        with patch.object(registry.HoldFile, "unlink", denied_hold):
            self.assertEqual(reg.holds(self.task["id"]), {})
        self.assertEqual(sorted(p.name for p in holds.iterdir()), [f"{stem}.done", f"{stem}.hold"])
        self.assertEqual(reg.holds(self.task["id"]), {})  # Still finished, never unresolved.
        self.assertEqual(list(holds.iterdir()), [])

    def test_unsaved_output_is_reported_without_claiming_a_live_process(self):
        receipt = self.task["receipt"]
        holds = self.repo / ".git/twiggle/holds" / self.task["id"]
        holds.mkdir(parents=True, exist_ok=True)
        blocker = holds / "run-0123456789abcdef.err-new"
        blocker.mkdir()  # The relay can never save stderr.
        self.addCleanup(blocker.rmdir)
        command = [sys.executable, "-c", "import sys; print('result'); sys.exit('diagnostic')"]
        with patch.object(mcp_server.secrets, "token_hex", return_value="0123456789abcdef"):
            result = self.call("twiggle_run", receipt=receipt, command=command)
        self.assertEqual((result["exit_code"], result["stdout"].strip()), (1, "result"))
        self.assertEqual((result["output_incomplete"], result["output_lost"]), (True, ["stderr"]))
        self.assertIn("could not save the command's stderr", result["warning"])
        self.assertNotIn("may still be running", result["warning"])
        self.assertFalse(self.call("twiggle_check", receipt=receipt)["running"])

    def test_output_survives_concurrent_cleanup_and_foreign_files_stay(self):
        receipt = self.task["receipt"]
        holds = self.repo / ".git/twiggle/holds" / self.task["id"]
        holds.mkdir(parents=True, exist_ok=True)
        (holds / "notes.txt").write_text("not Twiggle's")
        real_tail = mcp_server.tail

        def status_first(path, **kwargs):
            self.server.cli("status", "--json")  # Another client cleans up meanwhile.
            return real_tail(path, **kwargs)

        command = [sys.executable, "-c", "import sys; print('diagnostic'); sys.exit(2)"]
        with patch.object(mcp_server, "tail", status_first):
            result = self.call("twiggle_run", receipt=receipt, command=command)
        self.assertEqual((result["exit_code"], result["stdout"].strip()), (2, "diagnostic"))
        self.assertNotIn("output_incomplete", result)
        self.assertEqual((holds / "notes.txt").read_text(), "not Twiggle's")
        self.assertEqual(sorted(p.name for p in holds.iterdir()), ["notes.txt"])

    def test_locked_output_files_from_the_earlier_format_still_count(self):
        receipt = self.task["receipt"]
        holds = self.repo / ".git/twiggle/holds" / self.task["id"]
        holds.mkdir(parents=True, exist_ok=True)
        with open(holds / "run-0123456789abcdef.out", "w") as writer:
            fcntl.flock(writer, fcntl.LOCK_EX)  # A child of the earlier revision still holds it.
            self.assertTrue(self.call("twiggle_check", receipt=receipt)["running"])
            with self.assertRaisesRegex(mcp_server.ToolError, "still running"):
                self.server.twiggle_release({"receipt": receipt})
        self.assertFalse(self.call("twiggle_check", receipt=receipt)["running"])
        self.assertEqual(list(holds.iterdir()), [])

    def test_a_group_that_could_not_be_stopped_stays_recorded(self):
        import registry
        key = self.task["id"]
        holds = self.repo / ".git/twiggle/holds" / key
        holds.mkdir(parents=True)
        group = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
        self.addCleanup(lambda: group.poll() is None and group.kill())
        (holds / "run-0123456789abcdef.pgid").write_text(str(group.pid))
        reg = registry.Registry.__new__(registry.Registry)
        reg.home = self.repo / ".git/twiggle"
        self.assertTrue(reg.lingering(key))
        self.assertTrue(self.call("twiggle_check", receipt=self.task["receipt"])["running"])
        group.kill()
        group.wait()
        self.assertFalse(reg.lingering(key))
        self.assertFalse((holds / "run-0123456789abcdef.pgid").exists())

    def test_malformed_calls_change_nothing(self):
        receipt = self.task["receipt"]
        before = self.call("twiggle_check", receipt=receipt)
        marker = self.repo.parent / "ran"
        touch = [sys.executable, "-c", f"open({str(marker)!r}, 'w')"]
        for arguments, error in (({"prepare": "false"}, "prepare must be a boolean"),
                                 ({"timeout": 0}, "timeout must be from 1 to 3600"),
                                 ({"timeout": True}, "timeout must be an integer"),
                                 ({"timeout": "5"}, "timeout must be an integer"),
                                 ({"shell": True}, "unknown argument 'shell'")):
            with self.subTest(arguments), self.assertRaisesRegex(mcp_server.ToolError, error):
                self.server.call("twiggle_run", dict(receipt=receipt, command=touch, **arguments))
        with self.assertRaisesRegex(mcp_server.ToolError, "command must be a nonempty list"):
            self.server.call("twiggle_run", {"receipt": receipt, "command": []})
        with self.assertRaisesRegex(mcp_server.ToolError, "cold must be a boolean"):
            self.server.call("twiggle_acquire", {"branch": "task/x", "cold": "yes"})
        self.assertFalse(marker.exists())
        self.assertEqual(self.call("twiggle_check", receipt=receipt), before)

    def test_control_replies_are_never_cut_short(self):
        big = self.repo.parent / "big.py"
        big.write_text("import json\nprint(json.dumps({'rows': ['x' * 100] * 700}))\n")  # About 75 KB.
        with patch.object(mcp_server, "CLI", big):
            self.assertEqual(len(self.server.cli("check")["rows"]), 700)
            with patch.object(mcp_server, "CONTROL_LIMIT", 1000), \
                    self.assertRaisesRegex(mcp_server.ToolError, "more than 1000 bytes"):
                self.server.cli("check")


def alive(pid):
    """Running, not just a zombie. Only a procfs system can tell a zombie apart."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    if os.path.isdir("/proc/self"):
        try:
            with open(f"/proc/{pid}/stat") as stream:
                return stream.read().rsplit(")", 1)[1].split()[0] != "Z"
        except FileNotFoundError:
            return False
    return True


if __name__ == "__main__":
    unittest.main()
