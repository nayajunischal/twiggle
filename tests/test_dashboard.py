"""Exercise the real terminal, including cloning opt-in and restoration on exit."""

import fcntl
import importlib.util
import os
import pty
import re
import select
import struct
import subprocess
import termios
import time
import unittest

from test_twiggle import CLI, RepoCase


class Dashboard(RepoCase):
    def inline(self, *args, width=80, color=True, cwd=None):
        env = dict(self.env, TERM="xterm-256color", PYTHONUTF8="1", COLUMNS=str(width))
        for key in ("CI", "TWIGGLE_PLAIN", "NO_COLOR"):
            env.pop(key, None)
        if not color:
            env["NO_COLOR"] = "1"
        master, slave = pty.openpty()
        try:
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, width, 0, 0))
            before = termios.tcgetattr(slave)
            subprocess.run([CLI, *args], cwd=cwd or self.repo, env=env, check=True, timeout=5,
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

    def test_default_prints_a_read_only_summary_and_returns_without_a_keypress(self):
        text = self.inline()
        self.assertIn("test project / main", text)
        self.assertIn("1 worktree ", text)
        self.assertIn("twiggle enable", text)
        self.assertIn("twiggle ui", text)
        self.assertFalse((self.repo / ".git/twiggle").exists())
        self.cli("enable")
        task = self.acquire("review/my-work")
        text = self.inline("-C", task["path"], color=False)
        self.assertIn("test project / review/my-work", text)
        self.assertIn("chat routing on", text)
        self.assertIn("2 worktrees", text)
        self.assertIn("1 reserved", text)
        self.assertNotIn(task["lease"], text)
        self.assertNotIn(task["path"], text)
        # An old permit file alone doesn't indicate an active live command.
        with (self.repo / ".git/twiggle/live-2.lock").open("w") as permit:
            fcntl.flock(permit, fcntl.LOCK_EX)
            self.assertIn("1 live", self.inline())
        self.assertIn("0 live", self.inline())
        with (self.repo / ".git/twiggle/registry.lock").open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn("Summary unavailable", self.inline())
        self.cli("release", task["lease"])
        self.assertIn("0 reserved", self.inline())

    def test_narrow_terminal_and_untrusted_checkout_name(self):
        self.repo = self.repo.rename(self.repo.with_name("a\x1b[2J\nproject"))
        text = self.inline(width=36, color=False)
        self.assertIn("a?[2J?project", text)
        self.assertLessEqual(max(map(len, text.splitlines())), 36)
        self.assertIn("twiggle demo", self.inline(cwd=self.repo.parent))

    def test_piped_output_is_a_static_guide_outside_git(self):
        for args in ([], ["ui"]):
            result = subprocess.run([CLI, *args], cwd=self.repo.parent, capture_output=True, text=True,
                                    timeout=5, env=self.env, check=True)
            self.assertIn("twiggle setup", result.stdout)
            self.assertIn("twiggle demo", result.stdout)
            self.assertNotIn("\x1b", result.stdout)

    def test_redirected_guide_keeps_project_out_of_logs(self):
        self.git("switch", "-qc", "sensitive-name")
        result = subprocess.run([CLI], cwd=self.repo, capture_output=True, text=True,
                                timeout=5, env=self.env, check=True)
        self.assertNotIn("sensitive-name", result.stdout)
        self.assertNotIn(self.repo.name, result.stdout)
        self.assertNotIn("\x1b", result.stdout)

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

        expect(b"review/my-work")
        expect(b"choose", b"\x1b")
        expect(b"review/my-work", b"1")
        expect(task["id"].encode(), b"\r")
        expect(b"Allocated", b"d")
        expect(b"live slots", b"2")
        expect(b"Runtime", b"3")
        expect(b"Routing", b"4")
        expect(b"Confirm", b"e")
        expect(b"Routing", b"n")
        self.cli("work", "claude", "blocked", error="off for this clone")
        expect(b"Confirm", b"e")
        expect(b"Routing", b"y")
        self.assertEqual(self.git("config", "--local", "twiggle.enabled"), "true")
        expect(b"\x1b[?1049l", b"q")  # Drain the PTY through the return to xterm's normal screen.
        self.assertEqual(proc.wait(timeout=5), 0)
        # macOS may set the transient PENDIN flag on return to canonical mode.
        mode = termios.ECHO | termios.ICANON | termios.ISIG
        self.assertEqual(termios.tcgetattr(slave)[3] & mode, original[3] & mode)
        self.cli("release", task["lease"])
