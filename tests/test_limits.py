"""Clone-local capacity comes from Git config, within safe bounds."""

import fcntl
import os
import sys
import unittest

from test_twiggle import CLI, RepoCase


class Limits(RepoCase):
    def test_defaults_are_reported(self):
        report = self.cli("status", "--json")
        self.assertEqual((report["pool_limit"], report["live_limit"]), (8, 3))
        self.assertEqual(report["resources"]["live_limit"], 3)

    def test_pool_limit_caps_new_worktrees(self):
        self.git("config", "twiggle.poolLimit", "1")
        self.git("config", "twiggle.liveLimit", "5")
        first = self.acquire("one", "--cold")
        self.cli("acquire", "two", "--owner", "tool:two", "--cold", error="pool full")
        report = self.cli("status", "--json")
        self.assertEqual((report["pool"], report["pool_limit"], report["live_limit"]), (1, 1, 5))
        self.cli("release", first["lease"])
        self.assertEqual(self.acquire("three", "--cold")["id"], first["id"])

    def test_invalid_limits_are_refused(self):
        for key, value in (("twiggle.poolLimit", "0"), ("twiggle.poolLimit", "lots"), ("twiggle.liveLimit", "99")):
            with self.subTest(key=key, value=value):
                self.git("config", key, value)
                self.cli("status", "--json", error="must be a whole number")
                self.git("config", "--unset", key)

    def test_prewarm_count_follows_the_pool_limit(self):
        self.git("config", "twiggle.poolLimit", "2")
        self.cli("prewarm", "--base", "HEAD", "--count", "3", error="pool limit (2)")

    def test_lowering_the_live_limit_counts_permits_held_above_it(self):
        task = self.acquire("live", "--cold")
        self.git("config", "twiggle.liveLimit", "3")
        quick = ["run", "--live", task["lease"], "--", sys.executable, "-c", "pass"]
        self.cli(*quick)
        with open(self.repo / ".git/twiggle/live-3.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)  # Work admitted under the old limit keeps running.
            self.git("config", "twiggle.liveLimit", "1")
            self.cli(*quick, error="all live slots are busy")
            self.cli("run", "--live", "--wait", "1", task["lease"], "--", sys.executable, "-c", "pass",
                     error="timed out waiting for a live permit")
            self.assertEqual(self.cli("status", "--json")["live_limit"], 1)
        self.cli(*quick)
        self.cli("run", "--live", "--wait", "5", task["lease"], "--", sys.executable, "-c", "pass")

    def test_a_running_scheduler_sees_a_lowered_live_limit(self):
        sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
        from types import SimpleNamespace

        import policy
        import registry
        import runtime
        home = self.repo / ".git/twiggle"
        home.mkdir(parents=True, exist_ok=True)
        reg = SimpleNamespace(root=self.repo, home=home, held=registry.Registry.held)
        env = dict(os.environ)
        os.environ.update(self.env)
        try:
            self.assertEqual(policy.live_limit(self.repo), 3)  # Cached by an earlier read.
            with open(home / "live-3.lock", "a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                free = runtime.permit(reg, 3)
                self.assertIsNotNone(free)
                free[1].close()
                self.git("config", "twiggle.liveLimit", "1")
                self.assertIsNone(runtime.permit(reg, 3))
                self.assertEqual(policy.live_limit(self.repo), 1)
        finally:
            os.environ.clear()
            os.environ.update(env)
            policy._limits.pop(str(self.repo), None)


class IdleBudget(unittest.TestCase):
    def test_pressure_caps_holds_even_when_the_limit_is_already_low(self):
        sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
        from unittest.mock import patch

        import services
        def sweep_limits(memory):
            calls = []
            # A configured limit of one already equals the reduced schedule.
            signals = {"memory": memory, "cpu": False, "disk": False}
            with patch.object(services, "report", return_value={"pools": {"redis": {
                        "users": [], "pending": False, "launches": 3, "idle_s": 30}}}), \
                    patch.object(services, "budget", return_value={"pressure": signals, "scheduled_limit": 1}), \
                    patch.object(services, "incoming_batch", return_value=False), \
                    patch.object(services, "Pool") as pool, patch.object(services, "endpoint"):
                pool.return_value.state = {"launches": 3}
                pool.return_value.sweep.side_effect = lambda idle_limit: calls.append(idle_limit)
                services.expire_idle(type("Reg", (), {"root": "."})(), 60)
            return calls
        self.assertEqual(sweep_limits(True), [5])
        self.assertEqual(sweep_limits(False), [])  # 30 s idle is within the 60 s window.


if __name__ == "__main__":
    unittest.main()
