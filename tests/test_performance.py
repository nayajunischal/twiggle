"""Performance shortcuts must preserve fresh Git, listener and lease checks."""

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from test_twiggle import CLI, RepoCase

sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
import processes
from discovery import Refused
from registry import Registry


class Performance(RepoCase):
    def test_long_timing_trace_is_bounded_and_reports_truncation(self):
        sample = """
import fcntl, sys
sys.path.insert(0, sys.argv[1])
import timings
timings.enable('run')
with open('README') as stream:
    for _ in range(timings.MAX_EVENTS + 10):
        fcntl.flock(stream, fcntl.LOCK_SH)
"""
        proc = subprocess.run([sys.executable, "-IBS", "-c", sample, CLI.parent / "skills/twiggle/scripts"],
                              cwd=self.repo, env=self.env, text=True, capture_output=True, check=True)
        trace = json.loads(proc.stderr.removeprefix("twiggle-timing: "))
        self.assertEqual(len(trace["events"]), 4096)
        self.assertEqual(trace["dropped_events"], 10)

    def measured(self, *args):
        result = subprocess.run([CLI, "--timings", *args], cwd=self.repo, env=self.env,
                                text=True, capture_output=True, timeout=30, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        traces = [json.loads(line.removeprefix("twiggle-timing: ")) for line in result.stderr.splitlines()]
        return result.stdout, traces

    def test_timings_preserve_output_and_keep_credentials_out_of_launch_traces(self):
        task = self.acquire("private-branch")
        self.env["PRIVATE_SETTING"] = "private-value"
        output, traces = self.measured("run", "--live", task["lease"], "--", sys.executable,
                                       "-c", "print('private-output')", "private-argument")
        self.assertEqual(output, "private-output\n")
        self.assertEqual([t["action"] for t in traces], ["guardian", "run"])
        for trace in traces:
            self.assertGreater(trace["elapsed_ms"], 0)
            names = {e[0] for e in trace["events"]}
            self.assertTrue({"flock", "git.worktree", "program"} <= names)
        for value in ("private-", task["lease"], task["path"], str(self.repo)):
            self.assertNotIn(value, json.dumps(traces))

    def test_pinned_cache_observes_edits_new_commits_and_corruption(self):
        task = self.acquire("one", "--base", "main")
        cache = self.repo / ".git/twiggle/inputs.json"
        original = cache.read_bytes()
        manifest = self.repo / "package.json"
        manifest.write_text('{"scripts":{"build":"new script"}}')
        output, traces = self.measured("inspect")
        self.assertNotIn("git.ls-tree", {e[0] for e in traces[0]["events"]})
        self.assertEqual(json.loads(output)["profile"], {**task["profile"], "modified_inputs": ["package.json"]})
        self.git("commit", "-qam", "move main")
        self.assertEqual(self.cli("inspect")["profile"]["scripts"], {"package.json": ["build"]})
        self.assertEqual(cache.read_bytes(), original)  # inspection did not publish
        stale = json.loads(original)
        stale["profile"]["inputs"] = []
        cache.write_text(json.dumps(stale))
        self.assertEqual(self.cli("check", task["lease"])["profile"], task["profile"])
        self.cli("release", task["lease"])
        second = self.acquire("two", "--base", "main")
        self.assertEqual(second["base"], self.git("rev-parse", "main"))
        self.assertNotEqual(second["profile"]["fingerprint"], task["profile"]["fingerprint"])

    def test_replacement_refs_bypass_immutable_commit_cache(self):
        task = self.acquire("cached", "--base", "HEAD")
        (self.repo / "package.json").write_text('{"scripts":{"start":"replacement"}}')
        self.git("commit", "-qam", "replace manifest")
        replacement = self.git("rev-parse", "HEAD")
        self.git("replace", task["base"], replacement)
        replaced = self.cli("check", task["lease"])["profile"]
        self.assertEqual(replaced["scripts"], {"package.json": ["start"]})
        self.git("pack-refs", "--all")
        self.assertEqual(self.cli("check", task["lease"])["profile"], replaced)
        self.git("replace", "-d", task["base"])
        self.assertEqual(self.cli("check", task["lease"])["profile"], task["profile"])
        self.env["GIT_REPLACE_REF_BASE"] = "refs/custom/"
        self.git("update-ref", "refs/custom/" + task["base"], replacement)
        self.assertEqual(self.cli("check", task["lease"])["profile"], replaced)

    def test_branch_collisions_preserve_both_pooled_and_primary_checkouts(self):
        self.git("branch", "already")
        head = self.git("rev-parse", "already")
        for args in (["--fresh"], ["--handoff"]):
            self.cli("acquire", "already", "--owner", "collision", *args, error="already exists")
        task = self.acquire("warm")
        self.cli("release", task["lease"])
        self.cli("acquire", "already", "--owner", "collision", error="already exists")
        self.assertEqual(self.git("rev-parse", "already"), head)
        self.assertEqual(self.git("branch", "--show-current"), "main")
        self.assertEqual(self.acquire("next")["id"], task["id"])

    def test_idle_commit_must_remain_on_a_branch_even_after_a_tip_moves(self):
        task = self.acquire("feature/check")
        path = Path(task["path"])
        (path / "work").write_text("saved")
        self.git("add", "work", cwd=path)
        self.git("commit", "-qm", "keep", cwd=path)
        saved = self.cli("release", task["lease"])["commit"]

        def state():
            rows = self.cli("inspect")["worktrees"]
            return next(row["state"] for row in rows if row.get("id") == task["id"])

        self.assertEqual(state(), "available")
        self.git("pack-refs", "--all")
        self.assertEqual(state(), "available")
        self.git("tag", "refs/heads/feature/check", saved)
        self.assertEqual(state(), "available")  # Ambiguous spelling, but the real branch still exists.
        self.git("branch", "-D", "feature/check")
        self.assertEqual(state(), "available")  # Twiggle's own ref still holds the commit.
        self.git("update-ref", "-d", f"refs/twiggle/kept/{saved}")
        self.assertEqual(state(), "review")
        self.cli("gc", "--remove", task["id"], error="no branch preserves")
        self.assertEqual((path / "work").read_text(), "saved")
        self.git("tag", "-d", "refs/heads/feature/check")
        self.assertEqual(state(), "review")

        # A remote branch at a descendant still protects the released commit.
        tip = self.git("commit-tree", f"{saved}^{{tree}}", "-p", saved, "-m", "advance")
        self.git("update-ref", "refs/remotes/origin/saved", tip)
        self.assertEqual(state(), "available")
        self.assertEqual(self.acquire("again")["path"], task["path"])

    def test_only_preexisting_waiters_share_results_and_failure_is_not_clearance(self):
        reg = Registry(self.repo)
        other = Path(self.repo.parent / "neighbor")
        with reg.locked():
            for key, root in (("0" * 16, self.repo), ("1" * 16, other)):  # Real IDs: 16 hex digits.
                reg.begin(key, {"path": str(root)}, "release")

        # Open the follower's own descriptor before the leader unlinks the
        # rendezvous, then let the follower run after completion without a timer.
        real_open = os.open
        waiting = []

        def open_pair(*args):
            leader = real_open(*args)
            waiting.append(real_open(*args))
            return leader

        def follower():
            with patch("processes.os.open", return_value=waiting.pop()):
                return processes.switch_scan(reg, other, "lsof")

        seen = ({42: {("127.0.0.1", 4310)}}, {42: other / "nested"})
        with patch.object(processes, "listeners", side_effect=[seen, ({}, {}), Refused("failed")]) as scan:
            with patch("processes.os.open", side_effect=open_pair):
                self.assertIsNone(processes.switch_scan(reg, self.repo, "lsof"))
            self.assertIn("4310", follower())
            self.assertEqual(scan.call_count, 1)
            self.assertIsNone(processes.switch_scan(reg, other, "lsof"))
            with patch("processes.os.open", side_effect=open_pair), self.assertRaises(Refused):
                processes.switch_scan(reg, self.repo, "lsof")
            with self.assertRaisesRegex(Refused, "incomplete"):
                follower()
        self.assertFalse(list(reg.home.glob("*.join")))
