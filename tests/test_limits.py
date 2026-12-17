"""Clone-local capacity comes from Git config, within safe bounds."""

import unittest

from test_twiggle import RepoCase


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


if __name__ == "__main__":
    unittest.main()
