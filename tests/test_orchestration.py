"""Exercise scheduled admission, bounded retention and completion through the CLI."""

import json
import subprocess
import sys
import time
from contextlib import ExitStack
from unittest.mock import patch

from test_twiggle import CLI, RepoCase

sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
import orchestration
import runtime
from discovery import Refused
from registry import Registry, reserve


class Scheduling(RepoCase):
    def test_plan_is_read_only_and_receipts_contain_no_prompt(self):
        (self.repo / "pyproject.toml").write_text("[project]\n")
        self.git("add", ".")
        self.git("commit", "-qm", "mixed")
        for hint, tier, needs in [
            ("Update the API runbook", "source", []), ("Typecheck React", "dependencies", ["node"]),
            ("Test API migration", "backend", ["python"]), ("Full stack", "full", ["node", "python"]),
            ("Investigate", "unspecified", []),
        ]:
            plan = self.cli("plan", hint)
            self.assertEqual((plan["tier"], plan["needs"]), (tier, needs))
        self.assertFalse((self.repo / ".git/twiggle").exists())
        task = self.cli("start", "codex", "test", "--reserve-only", "--task", "React secret-hint")
        self.assertEqual(task["requested_components"], ["node"])
        self.assertNotIn("secret-hint", json.dumps(task))
        self.assertNotIn("secret-hint", (self.repo / ".git/twiggle/registry.json").read_text())

    def test_final_check_releases_only_successful_preserved_work(self):
        borrowed = self.acquire("borrowed", "--handoff")
        self.cli("run", "--release-on-success", borrowed["lease"], "--", "touch", "unexpected",
                 error="managed lease")
        self.assertFalse((self.repo / "unexpected").exists())
        self.cli("release", borrowed["lease"])
        task = self.acquire("done")
        cmd = ["run", "--release-on-success", task["lease"], "--"]
        self.cli(*cmd, sys.executable, "-c", "raise SystemExit('fail')", error="fail")
        self.cli(*cmd, sys.executable, "-c", "open('README', 'w').write('edit')", error="changes")
        self.git("commit", "-qam", "finished", cwd=task["path"])
        self.cli(*cmd, "true")
        self.cli("check", task["lease"], error="expired")
        self.assertEqual(self.git("show", "done:README"), "edit")
        self.assertEqual(self.acquire("next")["id"], task["id"])
        counts = self.cli("status", "--json")["activity"]
        self.assertEqual((counts["created"], counts["released"], counts["reused"]), (1, 2, 1))

    def test_pressure_counts_occupied_permits_even_above_new_cap(self):
        reg = Registry(self.repo)
        with reg.locked(), reserve(reg.home / "live-3.lock"), reserve(reg.home / "live-1.lock"):
            for cause in ("memory", "disk", "cpu"):
                with patch.object(orchestration, "memory_pressure", return_value=cause == "memory"), \
                        patch.object(orchestration, "pressure", return_value=cause == "disk"), \
                        patch.object(orchestration.os, "getloadavg", return_value=(1000 if cause == "cpu" else 0, 0, 0)):
                    limit = orchestration.budget(self.repo)["scheduled_limit"]
                    self.assertIsNone(runtime.permit(reg, limit))
            number, lock = runtime.permit(reg, 3)
            lock.close()
            self.assertEqual(number, 2)
        self.assertEqual([orchestration.idle_budget(60, users, busy) for users, busy in
                          [(1, False), (2, False), (2, True)]], [15, 60, 5])

    def test_only_recent_dependency_leases_extend_the_idle_window(self):
        reg = Registry(self.repo)
        self.acquire("writer", "--task", "Fix README")
        first = self.acquire("ui", "--needs", "node")
        self.assertFalse(orchestration.incoming_batch(reg, 60))
        self.acquire("second", "--needs", "node")
        self.assertTrue(orchestration.incoming_batch(reg, 60))
        self.assertEqual(orchestration.idle_budget(12, 1, False, True), 12)
        self.assertEqual(orchestration.idle_budget(60, 2, False, True), 60)
        self.assertEqual(orchestration.idle_budget(12, 1, True, True), 3)
        self.assertEqual(orchestration.idle_budget(90, 2, True, True), 5)
        self.age_slots(first["id"])
        self.assertFalse(orchestration.incoming_batch(reg, 60))

    def test_unknown_pressure_constrains_queue_and_retention(self):
        with patch.object(orchestration.sys, "platform", "darwin"), \
                patch.object(orchestration.subprocess, "check_output", return_value=b"0\n"), \
                patch.object(orchestration.os, "getloadavg", return_value=(0, 0, 0)):
            sample = orchestration.budget(self.repo)
        self.assertIsNone(sample["pressure"]["memory"])
        self.assertEqual(sample["scheduled_limit"], 2)

    def test_waiter_rechecks_expiry_after_slow_pressure_probe(self):
        task = self.acquire("delayed")
        reg = Registry(self.repo)
        clock = [0]

        def slow_probe(_):
            clock[0] += 2
            return {"scheduled_limit": 3}

        with patch.object(runtime.time, "monotonic", side_effect=lambda: clock[0]), \
                patch.object(runtime, "budget", side_effect=slow_probe), ExitStack() as stack, \
                self.assertRaisesRegex(Refused, "timed out"):
            runtime.admit(reg, stack, task["id"], task["lease"], 1, "normal")
        self.assertFalse(list(reg.home.glob("wait-*.json")))
        self.assertFalse(list(reg.home.glob("live-*.lock")))

    def queued(self, count):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            rows = self.cli("status", "--json")["queue"]
            if len(rows) == count:
                return rows
            time.sleep(0.04)
        self.fail("unexpected queue size")

    def test_queue_order_dead_supervisor_timeout_and_branch_revalidation(self):
        tasks = [self.acquire(f"queued-{i}") for i in range(3)]
        reg = Registry(self.repo)
        with ExitStack() as stack:
            locks = [stack.enter_context(reserve(reg.home / f"live-{i}.lock")) for i in range(1, 4)]

            def submit(task, priority):
                proc = stack.enter_context(subprocess.Popen(
                    [CLI, "-C", self.repo, "run", "--live", "--wait", "20", "--priority", priority,
                     task["lease"], "--", sys.executable, "-c", "print('started')"],
                    env=self.env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE))
                stack.callback(proc.kill)
                return proc

            first = submit(tasks[0], "background")
            self.queued(1)
            second = submit(tasks[1], "interactive")
            self.assertEqual([item["id"] for item in self.queued(2)], [tasks[1]["id"], tasks[0]["id"]])
            self.cli("release", tasks[1]["lease"], error="still running")
            first.kill()
            first.wait(timeout=30)
            self.assertEqual(self.queued(1)[0]["id"], tasks[1]["id"])
            self.cli("run", "--live", "--wait", "1", tasks[2]["lease"], "--", "true", error="timed out")
            self.assertFalse(self.cli("check", tasks[2]["lease"])["running"])
            self.git("switch", "-qc", "elsewhere", cwd=tasks[1]["path"])
            third = submit(tasks[2], "normal")
            self.queued(2)
            for lock in locks:
                lock.close()
            output, error = second.communicate(timeout=30)
            self.assertFalse(output)
            self.assertIn("branch changed", error)
            self.assertEqual(third.communicate(timeout=30), ("started\n", ""))
            self.assertEqual(self.cli("status", "--json")["queue"], [])
            self.assertFalse(list(reg.home.glob("wait-*.json")))
