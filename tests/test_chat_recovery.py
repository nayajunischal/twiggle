"""Losing a tool response must not strand a chat or grant control of a later occupant."""

import json
import os
import pty
import select
import shutil
import subprocess
import sys
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from test_twiggle import CLI, RepoCase


class Recovery(RepoCase):
    def setUp(self):
        super().setUp()
        for key in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "OPENCODE_SESSION_ID", "TWIGGLE_SESSION"):
            self.env.pop(key, None)
        self.cli("enable")
        self.registry = self.repo / ".git/twiggle/registry.json"

    def test_the_registry_file_holds_no_usable_lease(self):
        """Another chat that reads the registry must not be able to release,
        check or run in a reservation it does not hold."""
        self.env["CLAUDE_CODE_SESSION_ID"] = str(uuid.uuid4())
        victim = self.cli("work", "claude", "task/victim", "--cold")  # Full output: the raw lease too.
        plain = self.cli("acquire", "task/plain", "--owner", "tool:other", "--cold")
        slots = json.loads(self.registry.read_text())["slots"]
        self.env["CLAUDE_CODE_SESSION_ID"] = str(uuid.uuid4())  # A different chat.
        for owned in (victim, plain):
            stored = slots[owned["id"]]["lease"]
            for stolen in (stored, stored.removeprefix("sha256:")):
                for command in (("release", stolen), ("check", stolen),
                                ("run", stolen, "--", sys.executable, "-c", "pass")):
                    self.cli(*command, error="unknown or expired lease")
            self.assertRegex(stored, r"^sha256:[0-9a-f]{64}$")
            self.assertNotIn(owned["lease"], self.registry.read_text())
        self.assertEqual(self.cli("work", "claude", "task/evil", "--compact")["action"], "created")
        self.assertNotIn(self.cli("current")["path"], (victim["path"], plain["path"]))
        for owned in (victim, plain):  # The holders' own leases still work.
            self.assertEqual(self.cli("check", owned["lease"])["branch"], owned["branch"])
            self.assertEqual(self.cli("release", owned["lease"])["action"], "released")

    def test_a_raw_lease_saved_by_an_older_version_still_works_until_released(self):
        task = self.cli("acquire", "task/old", "--owner", "tool:old", "--cold")
        data = json.loads(self.registry.read_text())
        data["slots"][task["id"]]["lease"] = task["lease"]  # As versions before sealing stored it.
        self.registry.write_text(json.dumps(data))
        self.assertEqual(self.cli("check", task["lease"])["branch"], "task/old")
        self.cli("check", "sha256:" + task["lease"], error="unknown or expired lease")
        self.assertEqual(self.cli("release", task["lease"])["action"], "released")
        renewed = self.cli("acquire", "task/new", "--owner", "tool:new")
        self.assertRegex(json.loads(self.registry.read_text())["slots"][renewed["id"]]["lease"], r"^sha256:")

    def test_lost_work_output_followup_and_reuse(self):
        session = self.env["CLAUDE_CODE_SESSION_ID"] = str(uuid.uuid4())
        self.assertIsNone(self.cli("current")["lease"])
        self.assertFalse(self.registry.exists())
        # Discard the entire response, including the generated lease.
        subprocess.run([CLI, "work", "claude", "task/first", "--cold"], cwd=self.repo,
                       env=self.env, stdout=subprocess.DEVNULL, check=True, timeout=20)
        receipt = self.cli("current")
        handle = receipt["lease"]
        self.assertTrue(handle.startswith("@chat-"))
        slot = json.loads(self.registry.read_text())["slots"][receipt["id"]]
        self.assertNotIn(session, self.registry.read_text())
        self.assertNotIn(slot["lease"], json.dumps(receipt))
        self.assertEqual(self.cli("current", cwd=receipt["path"]), receipt)
        self.assertEqual(self.cli("check", handle)["branch"], "task/first")
        self.cli("work", "claude", "task/duplicate", error="twiggle current")
        self.assertFalse(self.git("branch", "--list", "task/duplicate"))
        self.cli("release", receipt["id"], error="expired lease")
        path = Path(receipt["path"])
        self.cli("run", handle, "--", sys.executable, "-c", "open('README', 'w').write('edit')")
        self.cli("release", handle, error="changes")
        self.assertEqual(self.cli("current"), receipt)
        self.assertEqual((self.repo / "README").read_text(), "base")
        self.git("restore", "README", cwd=path)
        self.cli("disable")
        self.cli("release", handle)
        self.assertIsNone(self.cli("current")["lease"])
        self.assertNotIn(slot["chat"], self.registry.read_text())
        self.cli("enable")
        new = self.cli("work", "claude", "task/second", "--compact")
        self.assertEqual(new["path"], receipt["path"])
        self.assertNotEqual(new["lease"], handle)
        self.cli("release", handle, error="expired or different")
        self.assertEqual(self.cli("current")["lease"], new["lease"])
        self.cli("release", new["lease"])

    def test_host_binding_and_public_reports(self):
        cases = [("claude", "CLAUDE_CODE_SESSION_ID"), ("codex", "CODEX_THREAD_ID"),
                 ("codex-app", "CODEX_THREAD_ID"), ("opencode", "OPENCODE_SESSION_ID")]
        entries = []
        for host, var in cases:
            value = "ses_" + uuid.uuid4().hex if host == "opencode" else str(uuid.uuid4())
            self.env[var] = value
            task = self.cli("work", host, f"task/{host}", "--compact")
            self.assertTrue(task["lease"].startswith("@chat-"))
            self.assertEqual(self.cli("current")["lease"], task["lease"])
            entries.append((var, value, task))
            del self.env[var]
        reports = json.dumps([self.cli("status", "--json"), self.cli("inspect"), self.cli("gc")])
        self.assertIsNone(self.cli("current")["lease"])
        for i, (var, value, task) in enumerate(entries):
            self.assertNotIn(value, reports)
            self.assertNotIn(task["lease"], reports)
            self.cli("release", task["lease"], error="expired or different")
            self.env[var] = value
            other = entries[i - 1][2]
            self.cli("check", other["lease"], error="expired or different")
            self.assertEqual(self.cli("current")["path"], task["path"])
            self.cli("release", task["lease"])
            del self.env[var]

    def test_no_guessing_from_missing_malformed_or_conflicting_environment(self):
        self.env["CLAUDE_CODE_SESSION_ID"] = "unknown"
        task = self.cli("work", "claude", "task/no-session", "--compact")
        self.assertRegex(task["lease"], "^[a-f0-9]{32}$")
        self.assertFalse(self.cli("current")["session_available"])
        self.env["CLAUDE_CODE_SESSION_ID"] = str(uuid.uuid4())
        self.assertIsNone(self.cli("current")["lease"])
        self.cli("release", task["lease"])
        task = self.cli("work", "claude", "task/identified", "--compact")
        self.env["CODEX_THREAD_ID"] = str(uuid.uuid4())
        self.assertFalse(self.cli("current")["session_available"])
        self.cli("release", task["lease"], error="expired or different")
        del self.env["CODEX_THREAD_ID"]
        self.git("switch", "-qc", "changed", cwd=task["path"])
        self.cli("current", error="branch changed")
        self.cli("release", task["lease"], error="branch changed")

    def test_same_chat_concurrent_requests_reserve_once(self):
        self.env["CODEX_THREAD_ID"] = str(uuid.uuid4())

        def reserve(index):
            return subprocess.run([CLI, "work", "codex", f"task/{index}", "--compact"],
                                  env=self.env, cwd=self.repo, text=True, capture_output=True,
                                  timeout=20, check=False)

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(reserve, range(4)))
        self.assertEqual(sum(r.returncode == 0 for r in results), 1)
        for result in results:
            if result.returncode:
                self.assertIn("twiggle current", result.stderr)
        self.assertEqual(self.cli("status", "--json")["pool"], 1)
        self.cli("release", self.cli("current")["lease"])

    def test_existing_chat_adds_two_independent_writers_and_releases_separately(self):
        session = self.env["CLAUDE_CODE_SESSION_ID"] = str(uuid.uuid4())
        first = self.cli("work", "claude", "task/one", "--compact")
        self.cli("work", "claude", "task/two", error="--parallel")
        draft = Path(first["path"]) / "README"
        draft.write_text("first draft")
        self.git("commit", "--allow-empty", "-qm", "primary advanced")
        with ThreadPoolExecutor(max_workers=2) as pool:
            peers = list(pool.map(lambda name: self.cli("work", "claude", name, "--parallel",
                                                        "--base", first["base"]), ["task/two", "task/three"]))
        tasks = [first, *peers]
        for field in ("lease", "path", "id"):
            self.assertEqual(len({task[field] for task in tasks}), 3)
        self.cli("current", error="current --all")
        receipts = self.cli("current", "--all")["reservations"]
        self.assertEqual({r["lease"] for r in receipts}, {task["lease"] for task in tasks})
        for task in tasks:
            receipt = self.cli("current", task["branch"])
            self.assertIn(receipt, receipts)
            self.assertTrue(receipt["lease"].startswith("@chat-"))
            self.assertEqual(receipt["base"], first["base"])
            self.assertEqual(self.git("rev-parse", "HEAD", cwd=task["path"]), first["base"])
            self.assertEqual(self.cli("check", task["lease"])["path"], task["path"])
        self.env["CLAUDE_CODE_SESSION_ID"] = str(uuid.uuid4())
        self.assertEqual(self.cli("current", "--all")["reservations"], [])
        self.cli("current", "task/two", error="no matching")
        self.cli("release", peers[0]["lease"], error="different chat")
        self.env["CLAUDE_CODE_SESSION_ID"] = session
        self.cli("release", first["lease"], error="changes")
        self.cli("release", peers[0]["lease"])
        self.cli("current", "task/two", error="no matching")
        self.cli("check", peers[0]["lease"], error="expired")
        self.cli("release", peers[1]["lease"])
        self.assertEqual(self.cli("current")["lease"], first["lease"])
        self.assertEqual(draft.read_text(), "first draft")
        self.assertEqual((self.repo / "README").read_text(), "base")

    def test_repeating_work_returns_the_same_verified_workspace(self):
        session = self.env["CLAUDE_CODE_SESSION_ID"] = str(uuid.uuid4())
        first = self.cli("work", "claude", "task/one", "--compact")
        path = Path(first["path"])
        (path / "README").write_text("draft")
        self.git("commit", "--allow-empty", "-qm", "primary advanced")
        same = {**{k: v for k, v in first.items() if k != "base_ref"}, "action": "existing", "running": False}
        self.assertEqual(self.cli("work", "claude", "task/one", "--compact"), same)
        self.assertEqual(self.cli("work", "claude", "task/one", "--parallel"), same)
        self.assertEqual(self.cli("work", "claude", "task/one", "--compact", cwd=path), same)
        self.assertEqual(self.cli("work", "claude", "task/one", "--compact", "--base", first["base"]), same)
        self.assertIn("not applied", self.cli("work", "claude", "task/one", "--compact", "--base", "HEAD")["base_note"])
        full = self.cli("work", "claude", "task/one")
        self.assertEqual({k: full[k] for k in same}, same)
        self.assertEqual({k: full[k] for k in full if k in self.cli("check", first["lease"]) and k not in same},
                         {k: v for k, v in self.cli("check", first["lease"]).items() if k not in same})
        self.assertEqual((path / "README").read_text(), "draft")
        self.assertEqual(self.cli("status", "--json")["pool"], 1)

        # Neither another branch nor another chat gets this workspace.
        self.cli("work", "claude", "task/two", error="already has a reservation")
        self.env["CLAUDE_CODE_SESSION_ID"] = str(uuid.uuid4())
        self.cli("work", "claude", "task/one", error="already reserved")
        del self.env["CLAUDE_CODE_SESSION_ID"]
        self.cli("work", "claude", "task/one", error="already reserved")
        self.env["CLAUDE_CODE_SESSION_ID"] = session

        self.git("restore", "README", cwd=path)
        self.git("switch", "-qc", "elsewhere", cwd=path)
        self.cli("work", "claude", "task/one", error="branch changed")
        self.git("switch", "-q", "task/one", cwd=path)
        data = json.loads(self.registry.read_text())
        data["slots"][first["id"]]["pending"] = "release"
        self.registry.write_text(json.dumps(data))
        self.cli("work", "claude", "task/one", error="run twiggle recover task/one")
        del data["slots"][first["id"]]["pending"]
        self.registry.write_text(json.dumps(data))
        self.cli("release", first["lease"])
        self.cli("work", "claude", "task/one", error="already exists")

    def test_parallel_requires_identity_and_cannot_duplicate_a_branch_or_nest(self):
        self.cli("work", "claude", "task/one", "--parallel", error="session ID")
        self.env["CODEX_THREAD_ID"] = str(uuid.uuid4())
        self.cli("work", "claude", "task/one", "--parallel", error="session ID")
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda _: subprocess.run(
                [CLI, "work", "codex", "task/one", "--parallel"], cwd=self.repo, env=self.env,
                text=True, capture_output=True, timeout=20, check=False), range(3)))
        # One creates it. Another gets the same workspace if it is finished, or a refusal while it is being made.
        self.assertEqual(sum('"created"' in r.stdout for r in results), 1)
        task = self.cli("current")
        for result in results:
            if result.returncode:
                self.assertRegex(result.stderr, "branch is already reserved|still changing this workspace")
            else:
                self.assertEqual(json.loads(result.stdout)["lease"], task["lease"])
        self.cli("work", "codex", "task/two", "--parallel", cwd=task["path"], error="primary checkout")
        self.assertEqual(self.cli("status", "--json")["pool"], 1)
        self.cli("release", task["lease"])

    def terminal(self, *args, reply=None, before_reply=None, success=False):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        with subprocess.Popen([CLI, "recover", *args], env=self.env, cwd=self.repo, stdin=slave,
                              stderr=slave, stdout=subprocess.PIPE, text=True) as proc:
            output = b""
            try:
                if reply is not None:
                    deadline = time.monotonic() + 8
                    while b"Enter cancels" not in output:
                        self.assertTrue(select.select([master], [], [], max(0, deadline - time.monotonic()))[0])
                        output += os.read(master, 4096)
                    if before_reply:
                        before_reply()
                    os.write(master, (reply + "\n").encode())
                stdout, _ = proc.communicate(timeout=10)
                while select.select([master], [], [], 0)[0]:
                    output += os.read(master, 4096)
            finally:
                if proc.poll() is None:
                    proc.kill()
        self.assertEqual(proc.returncode, 0 if success else 1, output)
        return stdout + output.decode()

    @unittest.skipUnless(shutil.which("lsof"), "terminal recovery requires lsof")
    def test_legacy_terminal_recovery_requires_confirmation_and_clean_checkout(self):
        task = self.cli("work", "claude", "task/legacy")
        data = json.loads(self.registry.read_text())
        slot = data["slots"][task["id"]]
        slot.pop("source")  # Pre-upgrade registry, without host-session binding.
        self.registry.write_text(json.dumps(data))
        owner = slot["owner"]
        result = subprocess.run([CLI, "recover"], input=owner + "\n", capture_output=True, text=True,
                                env=self.env, cwd=self.repo, check=False, timeout=10)
        self.assertIn("interactive terminal", result.stderr)
        self.assertIn("cancelled", self.terminal(reply=""))
        self.assertIn("cancelled", self.terminal(reply=task["id"]))
        path = Path(task["path"])
        (path / "README").write_text("unpreserved")
        self.assertIn("changes", self.terminal(reply=owner))
        self.assertEqual((path / "README").read_text(), "unpreserved")
        self.git("restore", "README", cwd=path)
        output = self.terminal("task/legacy", reply=owner, success=True)
        self.assertIn("released", output)
        self.assertNotIn(task["lease"], output)
        self.assertEqual(self.cli("status", "--json")["available"], 1)
        self.assertEqual(self.git("rev-parse", "task/legacy"), task["base"])

    @unittest.skipUnless(shutil.which("lsof"), "terminal recovery requires lsof")
    def test_lost_mcp_receipt_is_recovered_in_a_terminal(self):
        env = dict(self.env, TWIGGLE_MCP_IDENTITY="ab" * 32)
        result = subprocess.run([CLI, "-C", self.repo, "work", "mcp", "task/mcp", "--parallel"], env=env,
                                capture_output=True, text=True, check=True, timeout=30)
        task = json.loads(result.stdout)
        owner = json.loads(self.registry.read_text())["slots"][task["id"]]["owner"]
        self.assertRegex(owner, r"^mcp:[0-9a-f]{8}$")
        self.env["TWIGGLE_MCP_IDENTITY"] = "ab" * 32
        self.assertIn("outside the agent", self.terminal())
        del self.env["TWIGGLE_MCP_IDENTITY"]
        output = self.terminal("task/mcp", reply=owner, success=True)
        self.assertIn("released", output)
        self.assertNotIn(task["lease"], output)

    @unittest.skipUnless(shutil.which("lsof"), "terminal recovery requires lsof")
    def test_unresolved_mcp_hold_needs_a_person_to_recover(self):
        env = dict(self.env, TWIGGLE_MCP_IDENTITY="cd" * 32)
        result = subprocess.run([CLI, "-C", self.repo, "work", "mcp", "task/relay", "--parallel"], env=env,
                                capture_output=True, text=True, check=True, timeout=30)
        task = json.loads(result.stdout)
        owner = json.loads(self.registry.read_text())["slots"][task["id"]]["owner"]
        holds = self.registry.parent / "holds" / task["id"]
        holds.mkdir(parents=True)
        (holds / "run-0123456789abcdef.hold").touch()  # Its relay stopped without confirming the end.
        output = self.terminal("task/relay", reply="", success=False)
        self.assertIn("relay of an earlier MCP command stopped unexpectedly", output)
        self.assertTrue((holds / "run-0123456789abcdef.hold").exists())  # Cancel changes nothing.
        output = self.terminal("task/relay", reply=owner, success=True)
        self.assertIn("released", output)
        self.assertEqual(list(holds.iterdir()), [])

    @unittest.skipUnless(shutil.which("lsof"), "terminal recovery requires lsof")
    def test_recovery_refuses_host_sessions_and_active_commands(self):
        host = self.cli("start", "claude", "task/host", "--reserve-only", "--base", "main")
        self.assertIn("created by work", self.terminal("task/host"))
        self.cli("release", host["session"])
        task = self.cli("work", "codex", "task/active")
        self.env["CODEX_THREAD_ID"] = str(uuid.uuid4())
        self.assertIn("outside the agent", self.terminal())
        del self.env["CODEX_THREAD_ID"]
        command = "import sys; print('ready', flush=True); sys.stdin.read()"
        with subprocess.Popen([CLI, "run", task["lease"], "--", sys.executable, "-c", command],
                              env=self.env, cwd=self.repo, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True) as proc:
            try:
                self.assertTrue(select.select([proc.stdout], [], [], 10)[0])
                self.assertEqual(proc.stdout.readline().strip(), "ready")
                self.assertIn("busy", self.terminal())
            finally:
                proc.communicate(timeout=10)
        self.cli("release", task["lease"])

    @unittest.skipUnless(shutil.which("lsof"), "terminal recovery requires lsof")
    def test_terminal_cannot_target_ordinary_or_reassigned_leases(self):
        task = self.cli("work", "claude", "task/old")
        other = self.cli("acquire", "task/manual", "--owner", "claude:01234567")
        self.assertIn("expected one reservation", self.terminal())
        self.assertIn("created by work", self.terminal("task/manual"))
        owner = json.loads(self.registry.read_text())["slots"][task["id"]]["owner"]
        replacement = {}

        def reassign():
            self.cli("release", task["lease"])
            replacement.update(self.cli("work", "codex", "task/new"))

        self.assertIn("expired lease", self.terminal("task/old", reply=owner, before_reply=reassign))
        self.assertEqual(replacement["id"], task["id"])
        for item in (replacement, other):
            self.assertEqual(self.cli("check", item["lease"])["branch"], item["branch"])
            self.cli("release", item["lease"])
