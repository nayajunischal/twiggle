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

    def launch(self, host, branch, *flags):
        return subprocess.Popen(
            [CLI, "-C", self.repo, "start", host, branch, "--base", "main", *flags],
            env=dict(self.env, HOLD_HOST="1"), stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )

    def read_host(self, proc):
        self.assertTrue(select.select([proc.stdout], [], [], 15)[0])
        line = proc.stdout.readline()
        if not line:
            self.fail(proc.stderr.read())
        return json.loads(line)

    def test_only_requested_host_receives_login_and_restricted_mode_drops_it(self):
        self.env.update(OPENAI_API_KEY="fixture", ANTHROPIC_API_KEY="fixture")
        host = self.bin / "codex"
        host.write_text('#!/bin/sh\nprintf \'["%s","%s"]\\n\' "$OPENAI_API_KEY" "$ANTHROPIC_API_KEY"\n')
        ticket = self.cli("start", "codex", "auth", "--reserve-only")["session"]
        self.assertEqual(self.cli("resume", ticket), ["fixture", ""])
        self.assertEqual(self.cli("--restricted-env", "resume", ticket), ["", ""])
        self.cli("release", ticket)

    def test_five_simultaneous_writers_and_desktop_handoff(self):
        (self.repo / "README").write_text("private notes")
        hosts = ("claude", "codex", "opencode", "codex-app", "claude")
        processes = [self.launch(host, f"task/{i}") for i, host in enumerate(hosts)]
        try:
            records = [self.read_host(proc) for proc in processes]
            self.assertEqual(len({row["cwd"] for row in records}), 5)
            report = self.cli("status", "--json")
            self.assertEqual((report["pool"], report["available"], report["live"]), (5, 0, 0))
            listing = json.dumps([report, self.cli("inspect"), self.cli("doctor", "--json")])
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
        self.assertTrue(self.cli("doctor", "--json")["issues"])
        summary = subprocess.check_output([CLI, "doctor"], cwd=self.repo, env=self.env, text=True)
        self.assertIn("Needs attention:", summary)
        self.assertIn("inspect blocked worktrees", summary)

    def test_reports_are_read_only_and_do_not_run_hosts(self):
        self.assertEqual(self.cli("status", "--json")["pool"], 0)
        self.assertEqual(self.cli("doctor", "--json")["host_executables"]["codex-app"], str(self.bin / "codex"))
        summary = subprocess.check_output([CLI, "doctor"], cwd=self.repo, env=self.env, text=True)
        self.assertIn("Twiggle doctor", summary)
        self.assertIn("Codex App", summary)
        self.assertNotIn("fingerprint", summary)
        self.assertFalse((self.repo / ".git/twiggle").exists())

    def test_one_shot_completion_is_explicit_and_requires_preserved_work(self):
        self.cli("start", "codex", "invalid", "--release-on-success", error="requires --once")
        flags = ["--prompt", "Check npm tests", "--once", "--release-on-success"]
        row = self.cli("start", "codex", "finished", *flags)
        self.assertEqual(row["check"]["requested_components"], ["node"])
        self.cli("check", row["session"], error="expired")
        task = self.cli("start", "codex", "draft", "--reserve-only")
        (Path(task["path"]) / "README").write_text("keep")
        self.cli("resume", task["session"], *flags, error="changes")
        self.assertEqual(self.cli("check", task["session"])["agent"]["state"], "paused")
        self.assertEqual((Path(task["path"]) / "README").read_text(), "keep")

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

    def test_native_callbacks_are_scoped_to_one_launch_and_one_conversation(self):
        session = "11223344-1122-3344-5566-778899001122"
        registry = self.repo / ".git/twiggle/registry.json"
        with self.launch("claude", "hooks", "--hooks") as proc:
            try:
                record = self.read_host(proc)
                ticket = record["session"]
                slot_id = record["check"]["id"]
                host_config = json.loads(record["args"][1])["hooks"]
                nonce = json.loads(registry.read_text())["slots"][slot_id]["agent"]["native"]["nonce"]

                def emit(event, *, path=record["cwd"], identity=session, attachment=nonce):
                    command = host_config[event][0]["hooks"][0]["command"]
                    payload = {"session_id": identity, "hook_event_name": event, "cwd": path,
                               "prompt": "private synthetic prompt", "tool_input": "private synthetic tool"}
                    result = subprocess.run(["sh", "-c", command], check=False, text=True, capture_output=True,
                                            input=json.dumps(payload), cwd=record["cwd"],
                                            env=dict(self.env, TWIGGLE_SESSION=ticket,
                                                     TWIGGLE_ATTACHMENT=attachment), timeout=10)
                    self.assertFalse(result.stdout)
                    return result.returncode

                self.assertEqual(emit("PreToolUse"), 2)
                self.assertEqual(emit("SessionStart", path=str(self.repo)), 2)
                self.assertEqual(emit("SessionStart"), 0)
                self.assertEqual(emit("UserPromptSubmit", identity="wrong-session"), 2)
                self.assertEqual(emit("PreToolUse", attachment="stale"), 2)
                self.assertEqual(emit("PreToolUse"), 0)
                self.assertEqual(emit("SessionEnd"), 0)
                self.cli("release", ticket, error="agent attached")
                self.assertNotIn("private synthetic", registry.read_text())
            finally:
                proc.communicate(input="\n", timeout=10)
        self.assertEqual(emit("SessionEnd"), 2)
        check = self.cli("check", ticket)
        self.assertEqual(check["agent"]["events"], {"SessionStart": 1, "PreToolUse": 1, "SessionEnd": 1})
        self.assertTrue(check["agent"]["conversation_verified"])
        listing = json.dumps([check, self.cli("status", "--json"), self.cli("inspect")])
        for secret in (session, nonce, ticket):
            self.assertNotIn(secret, listing)
        self.cli("resume", ticket, "--conversation", "--npm", error="lockfile")
        resumed = self.cli("resume", ticket, "--conversation")
        self.assertEqual(resumed["args"][-2:], ["--resume", session])
        # No callbacks from this new process: the previous binding is not evidence.
        self.cli("resume", ticket, "--conversation", error="no verified conversation")
        self.cli("release", ticket)
        self.assertEqual(emit("PreToolUse"), 2)

    def test_codex_json_stream_binds_only_a_native_first_record(self):
        thread = "01234567-1234-1234-1234-123456789abc"
        binary = self.bin / "codex"
        binary.write_text("""#!/usr/bin/env python3
import json, os, sys
print(json.dumps({"type": os.environ["EVENT"], "thread_id": os.environ["THREAD"], "args": sys.argv[1:]}))
""")
        task = self.cli("start", "codex", "bind", "--reserve-only")
        ticket = task["session"]
        self.env.update(THREAD=thread, EVENT="item.completed")
        self.cli("resume", ticket, "--once", "--prompt", "test", "--hooks")
        self.cli("resume", ticket, "--conversation", error="no verified conversation")
        self.env["EVENT"] = "thread.started"
        self.cli("resume", ticket, "--once", "--prompt", "test", "--hooks")
        info = self.cli("check", ticket)["agent"]
        self.assertTrue(info["thread_started"])
        self.assertFalse(info["events"])
        resumed = self.cli("resume", ticket, "--conversation", "--once", "--prompt", "continue")
        self.assertEqual(resumed["args"][-4:], ["resume", thread, "--", "continue"])
        self.assertNotIn(thread, json.dumps(self.cli("status", "--json")))
        self.env["THREAD"] = "01234567-1234-1234-1234-999999999999"
        self.cli("resume", ticket, "--conversation", "--once", "--prompt", "test", error="different thread")
        self.cli("release", ticket, error="agent attached")

    def test_terminal_only_flags_and_missing_prompt_refused_before_acquire(self):
        self.cli("start", "codex-app", "app", "--hooks", error="desktop windows")
        self.cli("start", "opencode", "empty", "--once", error="nonempty")
        self.cli("start", "claude", "idle", "--reserve-only", "--hooks", error="when resuming")
        self.assertFalse((self.repo / ".git/twiggle").exists())
