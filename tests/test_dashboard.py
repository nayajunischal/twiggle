"""Exercise the real terminal, including cloning opt-in and restoration on exit."""

import fcntl
import importlib.util
import os
import pty
import re
import select
import signal
import struct
import subprocess
import sys
import termios
import time
import unittest

from test_twiggle import CLI, RepoCase

sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
import dashboard
import mascots

BRAILLE = r"[\u2801-\u28ff]"


class Sprig(unittest.TestCase):
    def test_all_frames_fit_and_use_only_foreground_text(self):
        for full, compact in (mascots.SPRIG, mascots.PEEK, mascots.ON_IT, mascots.ALL_DONE,
                              mascots.CREW, mascots.POCKET):
            for frame, width, height in ((full, 21, 8), (compact, 10, 3)):
                self.assertEqual(len(frame), height)
                self.assertRegex("".join(frame), BRAILLE)
                for line in frame:
                    self.assertEqual(len(line), width)
                    self.assertNotRegex(line, r"[^ \u2800-\u28ff]")

    def test_overview_uses_current_commands_instead_of_reservations_or_history(self):
        rows = [{"state": "protected"}, {"state": "reserved"}, {"state": "available"},
                {"state": "running", "id": "waiting"}, {"state": "running", "live": {"state": "orphaned"}}]
        report = {"worktrees": rows, "queue": [{"id": "waiting"}], "activity": {"released": 10}}
        self.assertIs(dashboard.overview_pose(report), mascots.SPRIG)
        rows.append({"state": "running", "id": "build"})
        self.assertIs(dashboard.overview_pose(report), mascots.ON_IT)
        rows.append({"state": "running", "live": {"state": "running"}})
        self.assertIs(dashboard.overview_pose(report), mascots.CREW)
        rows.pop()
        rows.pop()
        self.assertIs(dashboard.overview_pose(report), mascots.SPRIG)


class Dashboard(RepoCase):
    def brief(self, *args, width=80, color=True, cwd=None):
        env = dict(self.env, TERM="xterm-256color", PYTHONUTF8="1", COLUMNS=str(width))
        for key in ("CI", "TWIGGLE_PLAIN", "NO_COLOR"):
            env.pop(key, None)
        if not color:
            env["NO_COLOR"] = "1"
        master, slave = pty.openpty()
        try:
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, width, 0, 0))
            before = termios.tcgetattr(slave)
            subprocess.run([CLI, "--brief", *args], cwd=cwd or self.repo, env=env, check=True, timeout=5,
                           stdin=slave, stdout=slave, stderr=slave)
            self.assertEqual(termios.tcgetattr(slave), before)
            output = b""
            while select.select([master], [], [], 0)[0]:
                output += os.read(master, 8192)
        finally:
            os.close(master)
            os.close(slave)
        # The only allowed control sequences are colors/styles, never cursor or screen commands.
        text = output.decode()
        if color:
            text = re.sub(r"\x1b\[[0-9;]*m", "", text)
        self.assertNotIn("\x1b", text)
        return text

    def test_brief_prints_a_read_only_summary_and_returns_without_a_keypress(self):
        text = self.brief()
        self.assertNotRegex(text, BRAILLE)
        self.assertIn("test project / main", text)
        self.assertIn("1 worktree ", text)
        self.assertIn("twiggle enable", text)
        self.assertIn("twiggle ui", text)
        self.assertFalse((self.repo / ".git/twiggle").exists())
        self.cli("enable")
        task = self.acquire("review/my-work")
        text = self.brief("-C", task["path"], color=False)
        self.assertIn("test project / review/my-work", text)
        self.assertIn("chat routing on", text)
        self.assertIn("2 worktrees", text)
        self.assertIn("1 reserved", text)
        self.assertNotIn(task["lease"], text)
        self.assertNotIn(task["path"], text)
        # An old permit file alone doesn't indicate an active live command.
        with (self.repo / ".git/twiggle/live-2.lock").open("w") as permit:
            fcntl.flock(permit, fcntl.LOCK_EX)
            self.assertIn("1 live", self.brief())
        self.assertIn("0 live", self.brief())
        with (self.repo / ".git/twiggle/registry.lock").open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn("Summary unavailable", self.brief())
        self.cli("release", task["lease"])
        self.assertIn("0 reserved", self.brief())

    def test_narrow_terminal_and_untrusted_checkout_name(self):
        self.repo = self.repo.rename(self.repo.with_name("a\x1b[2J\nproject"))
        text = self.brief(width=36, color=False)
        self.assertIn("a?[2J?project", text)
        self.assertLessEqual(max(map(len, text.splitlines())), 36)
        self.assertIn("twiggle demo", self.brief(cwd=self.repo.parent))

    def picker(self, *args, keys, color=True, width=80, height=26, fullscreen=False, seconds=10):
        env = dict(self.env, TERM="xterm-256color", COLUMNS=str(width), LINES=str(height))
        for name in ("CI", "TWIGGLE_PLAIN", "NO_COLOR"):
            env.pop(name, None)
        if not color:
            env["NO_COLOR"] = "1"
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", height, width, 0, 0))
        original = termios.tcgetattr(slave)
        process = subprocess.Popen([CLI, *args], cwd=self.repo, env=env, stdin=slave, stdout=slave, stderr=slave)
        self.addCleanup(process.wait, timeout=5)
        self.addCleanup(process.kill)
        output = b""
        while b"Esc " not in output:
            self.assertTrue(select.select([master], [], [], 5)[0], output)
            output += os.read(master, 8192)
        if keys is None:
            process.send_signal(signal.SIGINT)
        else:
            os.write(master, keys)
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if select.select([master], [], [], 0.1)[0]:
                output += os.read(master, 8192)
            elif process.poll() is not None:
                break
        self.assertEqual(process.wait(timeout=1), 130 if keys is None else 0, output)
        # macOS sets PENDIN temporarily when switching back to canonical input.
        restored = termios.tcgetattr(slave)
        restored[3] &= ~getattr(termios, "PENDIN", 0)
        self.assertEqual(restored, original)
        if not fullscreen:
            self.assertNotIn(b"\x1b[?1049", output)
            self.assertNotIn(b"\x1b[2J", output)
        return output.decode()

    @unittest.skipUnless(importlib.util.find_spec("curses"), "interactive terminal requires curses")
    def test_idle_workspace_and_details_use_distinct_poses(self):
        task = self.acquire("task/finished")
        self.cli("release", task["lease"])
        text = self.picker("ui", keys=b"q", fullscreen=True, width=46, color=False)
        self.assertIn("Idle workspace", text)
        self.assertIn("Idle slot", text)
        self.assertIn(mascots.POCKET[1][1].strip(), text)
        text = self.picker("ui", keys=b"\rq", fullscreen=True, width=96, color=False)
        self.assertIn("Workspace details", text)
        self.assertIn("available", text)
        self.assertIn("⣤⠼⠛⠛⠛⠒⠒⢲", text)
        self.assertNotIn("\x1b[38;", text)

    @unittest.skipUnless(importlib.util.find_spec("curses"), "interactive terminal requires curses")
    def test_only_successful_dashboard_demo_celebrates(self):
        done = mascots.ALL_DONE[0][4].strip()
        self.assertNotIn(done, self.picker("ui", keys=b"\x1bkq", fullscreen=True))
        # This runs the whole demo, which can take over 10 seconds on a busy macOS runner.
        text = self.picker("ui", keys=b"\x1b5q", fullscreen=True, color=False, seconds=60)
        self.assertIn("Demo completed successfully", text)
        self.assertIn(done, text)
        self.assertIn("Done: two tasks, one workspace", text)

    @unittest.skipUnless(importlib.util.find_spec("curses"), "interactive terminal requires curses")
    def test_settings_editor_saves_only_on_enter(self):
        before = (self.repo / ".git/config").read_bytes()
        text = self.picker("settings", keys=b"3\x1b", fullscreen=True, width=46)
        self.assertRegex(text, BRAILLE)
        self.assertIn("Workspace settings", text)
        self.assertIn("unchanged", text)
        self.assertEqual((self.repo / ".git/config").read_bytes(), before)
        # xterm keypad mode: right, down, left.
        self.picker("settings", keys=b"\x1bOC\x1bOB\x1bOD\r", fullscreen=True)
        self.assertEqual(self.cli("settings", "--json"), {"pool_limit": 9, "live_limit": 2})
        self.assertFalse((self.repo / ".git/twiggle").exists())

    def test_inline_picker_uses_terminal_text_color_and_runs_selected_command(self):
        text = self.picker(keys=b"\x1b[A\r")  # Wrap from status to --help.
        self.assertRegex(text, BRAILLE)
        self.assertIn("What would you like to do?", text)
        self.assertIn("└  twiggle --help", text)
        self.assertIn("usage: twiggle", text)
        self.assertNotIn("\x1b[2m", text)
        colors = re.findall(r"\x1b\[38;5;\d+m(.*?)\x1b\[0m", text)
        self.assertEqual(set(colors), {"│", "◆", "›"})
        self.assertFalse((self.repo / ".git/twiggle").exists())

    def test_inline_selection_respects_target_and_cancellation(self):
        task = self.acquire("review/my-work")
        text = self.picker("-C", task["path"], keys=b"\x1b[B\x1b", width=36, color=False)
        self.assertNotRegex(text, BRAILLE)
        self.assertIn("review/my-work", text)
        self.assertIn("› Check task readiness", text)
        self.assertIn("Cancelled", text)
        self.assertNotIn("\x1b[38;", text)
        self.assertNotIn(task["lease"], text)
        self.cli("release", task["lease"])

    def test_picker_mascot_yields_to_long_project_names(self):
        text = self.picker(keys=b"q", color=False)
        self.assertIn(mascots.POCKET[1][1].strip(), text)
        self.assertIn("1 worktree  ·  0 reserved  ·  0 live", text)
        self.assertNotIn("\x1b[38;", text)
        self.assertNotRegex(self.picker(keys=b"q", height=17), BRAILLE)
        branch = "task/" + "x" * 41
        self.git("switch", "-qc", branch)
        text = self.picker(keys=b"q", color=False)
        self.assertNotRegex(text, BRAILLE)
        self.assertIn(f"test project / {branch}", text)

    def test_picker_interrupt_restores_echo_and_default_action_is_read_only(self):
        self.assertIn("Cancelled", self.picker(keys=None))
        text = self.picker(keys=b"\r")
        self.assertIn("└  twiggle status", text)
        self.assertIn("protected", text)
        self.assertFalse((self.repo / ".git/twiggle").exists())

    def test_piped_output_is_a_static_guide_outside_git(self):
        for args in ([], ["ui"]):
            result = subprocess.run([CLI, *args], cwd=self.repo.parent, capture_output=True, text=True,
                                    timeout=5, env=self.env, check=True)
            self.assertIn("twiggle setup", result.stdout)
            self.assertIn("twiggle demo", result.stdout)
            self.assertNotIn("\x1b", result.stdout)
            self.assertNotRegex(result.stdout, BRAILLE)

    def test_redirected_guide_keeps_project_out_of_logs(self):
        self.git("switch", "-qc", "sensitive-name")
        result = subprocess.run([CLI], cwd=self.repo, capture_output=True, text=True,
                                timeout=5, env=self.env, check=True)
        self.assertNotIn("sensitive-name", result.stdout)
        self.assertNotIn(self.repo.name, result.stdout)
        self.assertNotIn("\x1b", result.stdout)
        self.assertNotRegex(result.stdout, BRAILLE)

    def test_plain_and_json_never_include_sprig(self):
        for args in (["ui"], ["--brief"], ["status", "--json"], ["preflight", "--json"]):
            with self.subTest(args=args):
                result = subprocess.run([CLI, *args], cwd=self.repo, capture_output=True, text=True,
                                        env=dict(self.env, TWIGGLE_PLAIN="1"), check=True, timeout=10)
                self.assertNotRegex(result.stdout + result.stderr, BRAILLE)

    @unittest.skipUnless(importlib.util.find_spec("curses"), "interactive terminal requires curses")
    def test_menu_private_details_and_confirmed_clone_routing(self):
        env = dict(self.env, TERM="xterm-256color", NO_COLOR="1", PYTHONUTF8="1", HOME=str(self.repo.parent))
        for key in ("CI", "TWIGGLE_PLAIN", "CLAUDE_CONFIG_DIR", "CODEX_HOME", "XDG_CONFIG_HOME"):
            env.pop(key, None)
        task = self.acquire("review/my-work")
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 26, 96, 0, 0))
        original = termios.tcgetattr(slave)
        proc = subprocess.Popen([CLI, "ui"], cwd=self.repo, env=env, stdin=slave, stdout=slave, stderr=slave)
        self.addCleanup(proc.wait, timeout=5)
        self.addCleanup(proc.kill)

        def expect(needle, keys=b""):
            if keys:
                os.write(master, keys)
            output = b""
            deadline = time.monotonic() + 10
            while needle not in output:
                wait = deadline - time.monotonic()
                if wait <= 0 or not select.select([master], [], [], wait)[0]:
                    break
                output += os.read(master, 8192)
            self.assertNotIn(task["lease"].encode(), output)
            self.assertIn(needle, output)
            return output.decode(errors="replace")

        self.assertRegex(expect(b"review/my-work"), BRAILLE)
        # Worktrees and Workspace settings share a prefix; curses can reuse it.
        expect(b"Enter Save", b"s")
        expect(b"Saved", b"3\r")
        self.assertEqual(self.cli("settings", "--json"), {"pool_limit": 12, "live_limit": 4})
        # The menu reuses the Worktrees pose; curses may simply scroll it into place.
        expect(b"Enter Open", b"\x1b")
        self.assertRegex(expect(b"1  Worktrees", b"j"), BRAILLE)
        expect(b"review/my-work", b"1")
        expect(task["id"].encode(), b"\r")
        expect(b"Allocated", b"d")
        expect(b"live slots", b"2")
        expect(b"Runtime", b"3")
        # curses can reuse the R from Runtime when drawing Routing.
        # Wait for the action hint, which is unique to the Agents page.
        expect(b"e to change for this clone", b"4")
        expect(b"Confirm", b"e")
        expect(b"e to change for this clone", b"n")
        self.cli("work", "claude", "blocked", error="off for this clone")
        expect(b"Confirm", b"e")
        expect(b"e to change for this clone", b"y")
        self.assertEqual(self.git("config", "--local", "twiggle.enabled"), "true")
        expect(b"\x1b[?1049l", b"q")  # Drain the PTY through the return to xterm's normal screen.
        self.assertEqual(proc.wait(timeout=5), 0)
        # macOS may set the transient PENDIN flag on return to canonical mode.
        mode = termios.ECHO | termios.ICANON | termios.ISIG
        self.assertEqual(termios.tcgetattr(slave)[3] & mode, original[3] & mode)
        self.cli("release", task["lease"])
