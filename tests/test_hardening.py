"""What another user of the clone, or an agent writing in the shared Git
folder, can plant must not run code, rewrite the terminal or redirect files."""

import json
import os
import subprocess
from pathlib import Path

from test_twiggle import CLI, RepoCase


class Hardening(RepoCase):
    def acquire(self, name, *args, error=None):
        return self.cli("acquire", name, "--owner", f"tool:{name}", *(args or ("--cold",)), error=error)

    def plain_status(self):
        result = subprocess.run([CLI, "-C", self.repo, "status"], env=self.env, capture_output=True,
                                text=True, timeout=30, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_a_planted_fsmonitor_never_runs(self):
        marker = self.repo.parent / "fsmonitor-ran"
        monitor = self.repo.parent / "monitor.sh"
        monitor.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 1\n")
        monitor.chmod(0o755)
        task = self.acquire("first")
        self.cli("release", task["lease"])
        self.git("config", "core.fsmonitor", str(monitor))
        self.plain_status()
        self.cli("status", "--json")
        again = self.acquire("second")
        self.cli("check", again["lease"])
        self.cli("release", again["lease"])
        self.assertFalse(marker.exists())

    def test_status_shows_planted_control_characters_as_escapes(self):
        task = self.acquire("shown")
        file = self.repo / ".git/twiggle/registry.json"
        data = json.loads(file.read_text())
        data["slots"][task["id"]]["owner"] = "evil\x1b]0;pwned\x07\x1b[2J\u202e\tcol\nline"
        file.write_text(json.dumps(data))
        output = self.plain_status()
        self.assertNotIn("\x1b", output)
        self.assertNotIn("\x07", output)
        self.assertNotIn("\u202e", output)
        self.assertIn("evil\\x1b]0;pwned\\x07\\x1b[2J\\u202e\\x09col\\x0aline", output)
        self.assertNotIn("\t", output)

    def test_doctor_keeps_its_own_layout(self):
        self.git("config", "twiggle.poolLimit", "1")
        self.acquire("only")
        result = subprocess.run([CLI, "-C", self.repo, "doctor"], env=self.env, capture_output=True,
                                text=True, timeout=60, check=False)
        self.assertIn("\n\nNeeds attention:\n", result.stdout)
        self.assertNotIn("\\x0a", result.stdout)

    def test_owner_must_be_printable(self):
        for owner in ("tool:\x1b[31mred", "tool:\r", "tool:\tcolumn", "", "x" * 1025):
            self.cli("acquire", "bad", "--owner", owner, error="printable characters")
        self.assertEqual(self.cli("acquire", "good", "--owner", "tool:ünïcode ok")["action"], "created")

    def test_a_pool_folder_that_is_not_ours_is_refused(self):
        task = self.acquire("first")
        parent = Path(task["path"]).parent
        self.cli("release", task["lease"])
        parent.chmod(0o777)
        self.acquire("open", "--fresh", error="writable by others")
        parent.chmod(0o700)
        moved = parent.with_name(parent.name + "-real")
        parent.rename(moved)
        parent.symlink_to(moved)
        self.acquire("linked", "--fresh", error="occupied, linked")
        parent.unlink()
        moved.rename(parent)
        self.assertEqual(self.acquire("fine", "--fresh")["action"], "created")

    def test_registry_entries_that_name_other_files_are_refused(self):
        task = self.acquire("first")
        file = self.repo / ".git/twiggle/registry.json"
        good = file.read_text()
        data = json.loads(good)
        data["slots"]["../../outside"] = data["slots"].pop(task["id"])
        file.write_text(json.dumps(data))
        self.cli("status", "--json", error="invalid workspace entry")
        data["slots"] = {task["id"]: "not a slot"}
        file.write_text(json.dumps(data))
        self.cli("status", "--json", error="invalid workspace entry")
        with file.open("w") as stream:
            stream.write(" " * (16 * 1024 * 1024 + 1))
        self.cli("status", "--json", error="too large")
        file.write_text(good)
        self.cli("release", task["lease"])
        self.assertFalse(os.path.lexists(self.repo.parent / "outside.run"))

    def test_a_registry_changed_during_a_switch_stops_it_cleanly(self):
        import sys
        import unittest

        sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
        import processes
        import registry

        if not processes.scanner():
            raise unittest.SkipTest("no listener scanner on this system")
        task = self.acquire("first")
        reg = registry.Registry(str(self.repo))
        good = reg.file.read_bytes()
        bad_key = json.loads(good)
        bad_key["slots"]["../x"] = bad_key["slots"].pop(task["id"])
        for damage, message in ((b" " * (16 * 1024 * 1024 + 1), "too large"), (b"{not json", "not valid JSON"),
                                (json.dumps(bad_key).encode(), "invalid workspace entry")):
            with self.subTest(message):
                switched = []
                reg.file.write_bytes(damage)  # After this process loaded it: the scan reads it again.
                with self.assertRaisesRegex(registry.Refused, message):
                    with processes.guard_switch(reg, Path(task["path"])):
                        pass
                    switched.append(True)  # Never reached: the switch does not happen.
                self.assertEqual(switched, [])
        reg.file.write_bytes(good)
        self.cli("release", task["lease"])

    def test_timings_recognize_every_git_call(self):
        import sys

        sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
        import discovery
        import timings

        self.assertEqual(timings.GIT_PREFIX, (*discovery.SAFE_GIT, "-C"))
