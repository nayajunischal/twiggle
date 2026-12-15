"""Exercise real Twiggle and Git processes with deterministic host stand-ins."""

import json
import os
import re
import select
import subprocess
import sys
from pathlib import Path

from test_twiggle import CLI, RepoCase

HOST = """
import json, os, subprocess, sys
from pathlib import Path
session = os.environ["TWIGGLE_SESSION"]
cli = os.environ["TWIGGLE_CLI"]
check = json.loads(subprocess.check_output([sys.executable, cli, "check", session]))
print(json.dumps({"cwd": str(Path.cwd()), "args": sys.argv[1:], "session": session,
                  "host": Path(sys.argv[0]).name, "check": check}), flush=True)
if os.environ.get("HOLD_HOST"):
    sys.stdin.readline()
sys.exit(int(os.environ.get("HOST_EXIT", "0")))
"""


class Agents(RepoCase):
    def setUp(self):
        super().setUp()
        self.bin = self.repo.parent / "test hosts"
        self.bin.mkdir()
        self.env["PATH"] = str(self.bin) + os.pathsep + self.env["PATH"]
        for name in ("claude", "codex", "opencode"):
            binary = self.bin / name
            binary.write_text("#!/usr/bin/env python3\n" + HOST)
            binary.chmod(0o755)

    def launch(self, host, branch):
        return subprocess.Popen(
            [CLI, "-C", self.repo, "start", host, branch, "--base", "main"],
            env=dict(self.env, HOLD_HOST="1"), stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )

    def read_host(self, proc):
        self.assertTrue(select.select([proc.stdout], [], [], 15)[0])
        line = proc.stdout.readline()
        if not line:
            self.fail(proc.stderr.read())
        return json.loads(line)

    def test_five_simultaneous_writers_and_desktop_handoff(self):
        (self.repo / "README").write_text("private notes")
        hosts = ("claude", "codex", "opencode", "codex-app", "claude")
        processes = [self.launch(host, f"task/{i}") for i, host in enumerate(hosts)]
        try:
            records = [self.read_host(proc) for proc in processes]
            self.assertEqual(len({row["cwd"] for row in records}), 5)
            report = self.cli("status", "--json")
            self.assertEqual((report["pool"], report["available"], report["live"]), (5, 0, 0))
            listing = json.dumps([report, self.cli("inspect"), self.cli("doctor")])
            for i, (host, row) in enumerate(zip(hosts, records)):
                path = row["cwd"]
                expected = {"claude": [], "codex": ["--cd", path], "opencode": [path],
                            "codex-app": ["app", path]}
                self.assertEqual(row["args"], expected[host])
                self.assertEqual(row["host"], "codex" if host == "codex-app" else host)
                self.assertEqual(row["check"]["branch"], f"task/{i}")
                self.assertEqual(row["check"]["agent"], {"host": host, "state": "attached"})
                self.assertNotIn(row["session"], listing)
                self.assertNotEqual(path, str(self.repo))
            ticket = records[0]["session"]
            self.cli("resume", ticket, error="already attached")
            self.cli("pause", ticket, "--closed", error="still active")
            self.cli("release", ticket, error="agent attached")
            self.assertEqual(self.cli("run", ticket, "--", sys.executable, "-c", "print(15)"), 15)
        finally:
            for proc in processes:
                proc.communicate(input="\n", timeout=15)
        for host, row in zip(hosts, records):
            ticket = row["session"]
            expected = "external" if host == "codex-app" else "paused"
            self.assertEqual(self.cli("check", ticket)["agent"]["state"], expected)
            if host == "codex-app":
                self.cli("release", ticket, error="agent attached")
                self.cli("pause", ticket, "--closed")
            self.cli("release", ticket)
        self.assertEqual(self.cli("status", "--json")["available"], 5)
        self.assertEqual((self.repo / "README").read_text(), "private notes")

    def test_resume_preserves_edits_and_rejects_stale_or_replaced_tickets(self):
        task = self.cli("start", "codex", "edit", "--reserve-only")
        ticket = task["session"]
        receipt = self.repo / ".git/twiggle" / (ticket[1:] + ".ticket")
        self.assertEqual(receipt.stat().st_mode & 0o777, 0o600)
        secret = receipt.read_text().strip()
        self.assertNotIn(secret, json.dumps(task))
        note = Path(task["path"]) / "README"
        note.write_text("unfinished")
        prompt = "--worktree $(touch unexpected); $PATH"
        row = self.cli("resume", ticket, "--prompt", prompt)
        self.assertEqual(row["args"], ["--cd", task["path"], "--", prompt])
        self.assertEqual(row["cwd"], task["path"])
        self.assertFalse(note.with_name("unexpected").exists())
        self.assertEqual(note.read_text(), "unfinished")
        self.cli("release", ticket, error="changes")
        self.git("commit", "-qam", "preserve edits", cwd=task["path"])
        self.cli("release", ticket)
        self.assertFalse(receipt.exists())
        other = self.cli("start", "opencode", "other", "--reserve-only")
        self.assertEqual(other["id"], task["id"])
        self.cli("resume", ticket, error="expired")
        self.cli("resume", secret, error="expired")
        self.cli("resume", "@../registry.json", error="invalid session")
        other_receipt = receipt.with_name(other["session"][1:] + ".ticket")
        receipt.write_text(other_receipt.read_text())
        receipt.chmod(0o600)
        self.cli("release", ticket, error="does not belong")
        self.cli("resume", other["session"], "--prompt", "check README")
        self.assertEqual(note.read_text(), "base")
        self.assertEqual(self.git("show", "edit:README"), "unfinished")

    def test_interrupted_launcher_keeps_lease_after_inherited_lock_closes(self):
        with self.launch("claude", "lost") as proc:
            ticket = self.read_host(proc)["session"]
            proc.kill()
            proc.wait(timeout=10)
            self.cli("pause", ticket, "--closed", error="still active")
            proc.communicate(input="\n", timeout=10)
        self.assertEqual(self.cli("check", ticket)["agent"]["state"], "interrupted")
        self.cli("release", ticket, error="agent attached")
        self.cli("pause", ticket, "--closed")
        self.assertEqual(self.cli("resume", ticket)["check"]["branch"], "lost")

    def test_failure_and_changed_branch_never_redirect_an_agent(self):
        self.cli("start", "codex-app", "bad", "--prompt", "message", error="enter the prompt")
        self.assertFalse((self.repo / ".git/twiggle").exists())
        task = self.cli("start", "opencode", "inspect", "--reserve-only")
        result = subprocess.run([CLI, "-C", self.repo, "resume", task["session"]],
                                capture_output=True, env=dict(self.env, HOST_EXIT="7"), check=False)
        self.assertEqual(result.returncode, 7)
        self.assertEqual(self.cli("check", task["session"])["agent"]["state"], "paused")
        self.git("switch", "-qc", "other", cwd=task["path"])
        self.cli("resume", task["session"], error="branch changed")
        self.assertTrue(self.cli("doctor")["issues"])

    def test_reports_are_read_only_and_do_not_run_hosts(self):
        self.assertEqual(self.cli("status", "--json")["pool"], 0)
        self.assertEqual(self.cli("doctor")["host_executables"]["codex-app"], str(self.bin / "codex"))
        self.assertFalse((self.repo / ".git/twiggle").exists())

    def test_finishing_deps_preserves_concurrent_desktop_handoff(self):
        (self.repo / "package-lock.json").write_text('{"lockfileVersion":3,"packages":{"":{}}}')
        self.git("commit", "-qam", "eligible root package")
        # Hold the install between its initial lease lookup and final registry update.
        (self.bin / "node").write_text("#!/bin/sh\necho '[]'\n")
        (self.bin / "npm").write_text("""#!/bin/sh
case "$1" in
    config) echo '{"npm-version":"11"}' ;;
    ci) echo ready; read answer; mkdir node_modules ;;
    *) exit 1 ;;
esac
""")
        for name in ("node", "npm"):
            (self.bin / name).chmod(0o755)
        ticket = self.cli("start", "codex-app", "desktop", "--reserve-only")["session"]
        with subprocess.Popen([CLI, "-C", self.repo, "deps", ticket], env=self.env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) as deps:
            try:
                self.assertTrue(select.select([deps.stderr], [], [], 10)[0])
                self.assertEqual(deps.stderr.readline(), "ready\n")
                self.cli("resume", ticket)
                self.assertEqual(self.cli("check", ticket)["agent"]["state"], "external")
            finally:
                output, error = deps.communicate(input="go\n", timeout=10)
        self.assertEqual(deps.returncode, 0, error)
        self.assertEqual(json.loads(output)["action"], "installed")
        check = self.cli("check", ticket)
        self.assertTrue(check["preparation_matches"])
        self.assertEqual(check["agent"]["state"], "external")
        self.cli("release", ticket, error="agent attached")
        self.cli("pause", ticket, "--closed")
        self.cli("release", ticket)

    def test_failed_setup_keeps_a_recoverable_paused_session(self):
        result = subprocess.run([CLI, "-C", self.repo, "start", "claude", "bad-setup", "--npm"],
                                capture_output=True, text=True, env=self.env, check=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn("lockfile", result.stderr)
        self.assertFalse(result.stdout)
        ticket = re.search(r"@[0-9a-f]{16}", result.stderr).group()
        self.assertEqual(self.cli("check", ticket)["agent"]["state"], "paused")
        self.assertEqual(self.cli("resume", ticket)["check"]["branch"], "bad-setup")
        self.cli("release", ticket)
