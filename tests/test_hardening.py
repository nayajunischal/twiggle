"""What another user of the clone, or an agent writing in the shared Git
folder, can plant must not run code, rewrite the terminal or redirect files."""

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path
from unittest.mock import patch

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

    def test_bytecode_is_cached_privately_or_not_at_all(self):
        """The cache folder is set up before the other modules load, so they
        are cached there; one others can write to, or one its owner cannot
        write to, is never reported as in use."""
        cache = self.repo.parent / "cache"
        self.env["XDG_CACHE_HOME"] = str(cache)
        report = self.cli("doctor", "--json")
        # The launcher runs whichever python3 is on PATH, not the test's Python.
        major, minor = report["python"].split(".")[:2]
        folder = cache / "twiggle" / f"pycache-{major}.{minor}"
        self.assertEqual(report["bytecode_cache"], str(folder))
        compiled = {path.name.split(".")[0] for path in folder.rglob("*.pyc")}
        self.assertLessEqual({"agents", "registry", "releasing"}, compiled)

        for mode in (0o777, 0o500):
            with self.subTest(mode=oct(mode)):
                shutil.rmtree(folder)
                folder.mkdir(mode=0o700)
                folder.chmod(mode)
                try:
                    self.assertIsNone(self.cli("doctor", "--json")["bytecode_cache"])
                finally:
                    folder.chmod(0o700)
                self.assertEqual(list(folder.iterdir()), [])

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


class Leftovers(RepoCase):
    """What a killed server or live command leaves in the Twiggle folder."""

    def gc(self, *args, later=0):
        import io
        import sys
        from contextlib import redirect_stdout
        from unittest.mock import patch

        sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
        import leftovers
        import twiggle

        output = io.StringIO()
        with patch.dict(os.environ, self.env, clear=True), \
                patch.object(sys, "argv", ["twiggle", "-C", str(self.repo), "gc", *args]), \
                patch.object(leftovers.time, "time", return_value=__import__("time").time() + later), \
                redirect_stdout(output):
            self.assertEqual(twiggle.main(), 0)
        return json.loads(output.getvalue())

    def scripts(self):
        import sys

        sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
        import leftovers
        import registry

        return leftovers, registry

    def launch(self, name, home=None):
        """A launch folder as runtime.prepare_live leaves it after a crash."""
        leftovers, _ = self.scripts()
        folder = (home or self.repo / ".git/twiggle") / name
        (folder / "cache").mkdir(parents=True)
        leftovers.mark_launch(folder)
        (folder / "stop").touch()
        return folder

    def test_only_unowned_old_leftovers_are_named_and_removed(self):
        import fcntl

        task = self.cli("acquire", "task", "--owner", "tool:task", "--cold")
        key, home = task["id"], self.repo / ".git/twiggle"
        holds = home / "holds"
        (holds / key).mkdir(parents=True, exist_ok=True)
        stem = ["run-" + str(n) * 16 for n in range(5)]
        crashed = [holds / f".{key}-{stem[0]}.hold", holds / f".{key}-{stem[1]}.pgid"]
        for file in crashed:
            file.write_text("4242")
        # Still being published: the draft hold is locked, or the task's hold is.
        drafting = holds / f".{key}-{stem[2]}.hold"
        published = holds / f".{key}-{stem[3]}.pgid"
        running = holds / key / f"{stem[3]}.hold"
        for file in (drafting, published, running):
            file.write_text("")
        for file in (drafting, running):
            stream = file.open("rb")
            fcntl.flock(stream, fcntl.LOCK_EX)
            self.addCleanup(stream.close)
        unrelated = holds / "notes.txt"
        unrelated.write_text("keep")
        # A killed live command's state, and one whose guardian still runs.
        stopped = self.launch("run-abc_1234")
        outside = self.repo.parent / "outside"
        outside.mkdir()
        (outside / "keep").write_text("keep")
        (stopped / "cache/link").symlink_to(outside, target_is_directory=True)
        (stopped / "cache/file-link").symlink_to(outside / "keep")
        guarded = self.launch("run-guarded1")
        stream = (guarded / "guardian.lock").open("w")
        fcntl.flock(stream, fcntl.LOCK_EX)
        self.addCleanup(stream.close)
        (home / "run-linked1").symlink_to(outside, target_is_directory=True)
        # Named like a launch but not marked by Twiggle, or not named like one at all.
        foreign = home / "run-notes123"
        foreign.mkdir()
        (foreign / "data").write_text("keep")
        notes = home / "run-notes"
        notes.mkdir()
        (notes / "data").write_text("keep")

        self.assertNotIn("leftovers", self.gc())  # Too recent to judge.
        expected = {"drafts": [p.name for p in crashed], "launches": [stopped.name], "review": [foreign.name]}
        self.assertEqual(self.gc(later=3600)["leftovers"], expected)
        self.assertTrue(all(p.exists() for p in crashed) and stopped.exists())  # A preview changes nothing.
        result = self.gc("--apply", later=3600)
        self.assertEqual(sorted(result["removed_leftovers"]),
                         sorted(["holds/" + p.name for p in crashed] + [stopped.name]))
        self.assertEqual(result["skipped"], [])
        self.assertFalse(any(os.path.lexists(p) for p in (*crashed, stopped)))
        for kept in (drafting, published, running, unrelated, guarded, home / "run-linked1", outside / "keep",
                     foreign / "data", notes / "data"):
            self.assertTrue(kept.exists(), kept)
        self.assertEqual(self.gc(later=3600)["leftovers"], {"drafts": [], "launches": [], "review": [foreign.name]})

    def test_a_folder_replaced_after_inspection_is_left_alone(self):
        leftovers, registry = self.scripts()
        self.cli("acquire", "task", "--owner", "tool:task", "--cold")
        stopped = self.launch("run-abc_1234")
        real = leftovers.launches

        def swap(reg, now):
            found = real(reg, now)
            stopped.rename(stopped.with_name("moved"))
            replacement = self.launch(stopped.name)
            (replacement / "cache/data").write_text("keep")
            return found

        later = __import__("time").time() + 3600
        with patch.object(leftovers, "launches", swap), patch.object(leftovers.time, "time", return_value=later):
            removed, skipped = leftovers.remove(registry.Registry(str(self.repo)))
        self.assertEqual(removed, [])
        self.assertIn("changed since it was inspected", skipped[0]["reason"])
        self.assertEqual((stopped / "cache/data").read_text(), "keep")
        self.assertTrue((stopped.with_name("moved") / "stop").exists())

    def test_a_fresh_clone_and_a_folder_that_vanishes_mid_scan(self):
        leftovers, registry = self.scripts()
        self.assertFalse((self.repo / ".git/twiggle").exists())
        self.assertNotIn("leftovers", self.cli("gc"))
        self.cli("acquire", "task", "--owner", "tool:task", "--cold")
        first, second = self.launch("run-aaaaaaaa"), self.launch("run-bbbbbbbb")
        real = leftovers.safepath.open_directory

        def vanish(name, dir_fd=None, **kwargs):
            if name == first.name:
                (first / "cache").rmdir()
                for file in first.iterdir():
                    file.unlink()
                first.rmdir()
            return real(name, dir_fd, **kwargs)

        later = __import__("time").time() + 3600
        with patch.object(leftovers.safepath, "open_directory", vanish), \
                patch.object(leftovers.time, "time", return_value=later):
            found = leftovers.find(registry.Registry(str(self.repo)))
        self.assertEqual(found["launches"], [second.name])

    def test_a_mount_point_inside_a_launch_folder_is_never_entered(self):
        leftovers, registry = self.scripts()
        self.cli("acquire", "task", "--owner", "tool:task", "--cold")
        stopped = self.launch("run-abc_1234")
        mounted = stopped / "cache/volume"
        mounted.mkdir()
        (mounted / "data").write_text("keep")
        (stopped / "cache/other").write_text("left too")
        names, real_open, real_fstat = {}, leftovers.safepath.open_directory, leftovers.os.fstat

        def opened(name, dir_fd=None, **kwargs):
            fd = real_open(name, dir_fd, **kwargs)
            names[fd] = name
            return fd

        def fstat(fd):
            info = real_fstat(fd)
            if names.get(fd) != "volume":
                return info
            fields = list(info)
            fields[stat.ST_DEV] += 1  # As a mounted file system reports it.
            return os.stat_result(fields)

        later = __import__("time").time() + 3600
        with patch.object(leftovers.safepath, "open_directory", opened), \
                patch.object(leftovers.os, "fstat", fstat), \
                patch.object(leftovers.time, "time", return_value=later):
            removed, skipped = leftovers.remove(registry.Registry(str(self.repo)))
        self.assertEqual(removed, [])
        self.assertIn("mount points inside", skipped[0]["reason"])
        self.assertIn("cache/volume", skipped[0]["reason"])
        for kept in (mounted / "data", stopped / "cache/other", stopped / leftovers.MARKER):
            self.assertTrue(kept.exists(), kept)

    def test_a_failed_scan_changes_nothing_and_says_so(self):
        leftovers, registry = self.scripts()
        task = self.cli("acquire", "task", "--owner", "tool:task", "--cold")
        holds = self.repo / ".git/twiggle/holds"
        holds.mkdir(exist_ok=True)
        draft = holds / f".{task['id']}-run-{'0' * 16}.hold"
        draft.write_text("")
        later = __import__("time").time() + 3600
        denied = PermissionError(13, "Permission denied")
        with patch.object(leftovers, "launches", side_effect=denied), \
                patch.object(leftovers.time, "time", return_value=later):
            removed, skipped = leftovers.remove(registry.Registry(str(self.repo)))
        self.assertEqual((removed, [entry["leftover"] for entry in skipped]), ([], ["scan"]))
        self.assertTrue(draft.exists())  # The receipt agrees with the disk.
        with patch.object(leftovers.time, "time", return_value=later):
            removed, skipped = leftovers.remove(registry.Registry(str(self.repo)))
        self.assertEqual((removed, skipped), (["holds/" + draft.name], []))
        self.assertFalse(draft.exists())

    def test_a_bind_mount_on_the_same_device_is_never_entered(self):
        leftovers, registry = self.scripts()
        self.cli("acquire", "task", "--owner", "tool:task", "--cold")
        later = __import__("time").time() + 3600
        for case in ("bind mount", "unknown mount"):
            with self.subTest(case):
                stopped = self.launch("run-abc_1234")
                bound = stopped / "cache/bound"
                bound.mkdir()
                (bound / "source").write_text("keep")
                names, real_open = {}, leftovers.safepath.open_directory

                def opened(name, dir_fd=None, names=names, real_open=real_open, **kwargs):
                    fd = real_open(name, dir_fd, **kwargs)
                    names[fd] = name
                    return fd

                def mount_id(fd, case=case, names=names):
                    if case == "unknown mount":
                        raise leftovers.Refused("cannot tell which mount a launch folder is on; left alone")
                    return 2 if names.get(fd) == "bound" else 1  # Same device, another mount.

                with patch.object(leftovers.safepath, "open_directory", opened), \
                        patch.object(leftovers, "mount_id", mount_id), \
                        patch.object(leftovers.time, "time", return_value=later):
                    removed, skipped = leftovers.remove(registry.Registry(str(self.repo)))
                self.assertEqual(removed, [])
                self.assertIn("cache/bound" if case == "bind mount" else "which mount", skipped[0]["reason"])
                self.assertEqual((bound / "source").read_text(), "keep")
                self.assertTrue((stopped / leftovers.MARKER).exists())
                (bound / "source").unlink()
                bound.rmdir()
                with patch.object(leftovers.time, "time", return_value=later):
                    removed, skipped = leftovers.remove(registry.Registry(str(self.repo)))
                self.assertEqual((removed, skipped), ([stopped.name], []))  # The real mount ID matches.
