"""Clone-local capacity comes from Git config, within safe bounds."""

import fcntl
import os
import subprocess
import sys
import unittest

from test_twiggle import CLI, RepoCase


class Limits(RepoCase):
    def settings(self, *args, **kwargs):
        return self.cli("settings", "--json", *args, **kwargs)

    def test_reading_settings_is_noninteractive_and_creates_nothing(self):
        config = self.repo / ".git/config"
        before = config.read_bytes()
        self.assertEqual(self.settings(), {"pool_limit": 8, "live_limit": 3})
        text = subprocess.check_output([CLI, "settings"], cwd=self.repo, env=self.env, text=True,
                                       stdin=subprocess.DEVNULL, timeout=5)
        self.assertIn("Workspace slots: 8", text)
        self.assertIn("Live commands: 3", text)
        self.assertEqual(config.read_bytes(), before)
        self.assertFalse((self.repo / ".git/twiggle").exists())

    def test_settings_are_shared_across_worktrees_and_preserve_active_tasks(self):
        self.git("config", "twiggle.enabled", "true")
        self.git("config", "twiggle.liveLimit", "5")
        first = self.acquire("one", "--cold")
        second = self.acquire("two", "--cold")
        self.assertEqual(self.settings("--slots", "1", cwd=first["path"]), {"pool_limit": 1, "live_limit": 5})
        self.assertEqual(self.settings("--live", "1"), {"pool_limit": 1, "live_limit": 1})
        self.assertEqual(self.cli("status", "--json")["pool"], 2)
        self.acquire("three", "--cold", error="pool full")
        self.assertEqual(self.settings("--slots", "32", "--live", "8"), {"pool_limit": 32, "live_limit": 8})
        self.assertEqual(self.cli("status", "--json")["pool"], 2)
        for task in (first, second):
            self.assertEqual(self.cli("check", task["lease"])["path"], task["path"])
        self.assertEqual(self.settings("--reset", cwd=second["path"]), {"pool_limit": 8, "live_limit": 3})
        self.assertEqual(self.git("config", "--local", "twiggle.enabled"), "true")

    def test_capacity_presets_and_repair_of_invalid_local_values(self):
        self.git("config", "twiggle.poolLimit", "bad")
        self.git("config", "--add", "twiggle.poolLimit", "0")
        self.settings("--live", "2", error="must be a whole number")
        self.assertEqual(self.settings("--reset"), {"pool_limit": 8, "live_limit": 3})
        for name, slots, live in (("light", 4, 2), ("standard", 8, 3), ("power", 12, 4), ("heavy", 16, 6)):
            self.assertEqual(self.settings("--preset", name), {"pool_limit": slots, "live_limit": live})
            self.assertEqual(self.git("config", "--get-all", "twiggle.poolLimit"), str(slots))
            self.assertEqual(self.git("config", "--get-all", "twiggle.liveLimit"), str(live))
        self.assertFalse((self.repo / ".git/twiggle").exists())

    def test_invalid_settings_and_concurrent_config_writers_leave_both_limits_intact(self):
        config = self.repo / ".git/config"
        before = config.read_bytes()
        for args in (("--slots", "0"), ("--slots", "33"), ("--slots", "1", "--live", "9"),
                     ("--live", "0"), ("--live", "lots"), ("--reset", "--slots", "1"),
                     ("--preset", "power", "--live", "2")):
            with self.subTest(args=args):
                self.settings(*args, error="error:")
                self.assertEqual(config.read_bytes(), before)
        lock = config.with_name("config.lock")
        lock.write_text("another writer")
        self.settings("--preset", "power", error="locked")
        self.assertEqual(lock.read_text(), "another writer")
        self.assertEqual(config.read_bytes(), before)

    def test_settings_refuse_conflicting_includes_and_worktree_overrides(self):
        self.git("config", "extensions.worktreeConfig", "true")
        self.git("config", "--worktree", "twiggle.liveLimit", "2")
        self.settings("--preset", "heavy", error="worktree override")
        self.git("config", "include.path", "shared")
        (self.repo / ".git/shared").write_text("[twiggle]\n poolLimit = 5\n")
        self.settings("--slots", "9", error="included Git config")
        self.assertEqual(self.settings(), {"pool_limit": 5, "live_limit": 2})
        self.assertFalse((self.repo / ".git/config.lock").exists())

    def test_stale_editor_and_failed_second_write_preserve_the_original_config(self):
        sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
        self.addCleanup(sys.path.pop, 0)
        from unittest.mock import patch

        import settings
        from discovery import Refused, git
        from registry import Registry

        def interrupt_live(root, *args):
            if args[-2] == "twiggle.liveLimit":
                raise OSError("interrupted second write")
            return git(root, *args)

        config = self.repo / ".git/config"
        self.git("config", "twiggle.poolLimit", "10")
        before = config.read_bytes()
        with patch.dict(os.environ, self.env):
            reg = Registry(self.repo)
            with self.assertRaisesRegex(Refused, "changed while editing"):
                settings.save(reg, {"pool": 9}, expected={"pool": 8, "live": 3})
            with patch.object(settings, "git", interrupt_live), self.assertRaisesRegex(OSError, "second write"):
                settings.save(reg, {"pool": 12, "live": 4})
        self.assertEqual(config.read_bytes(), before)
        self.assertFalse((self.repo / ".git/config.lock").exists())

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
