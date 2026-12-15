"""Exercise the real terminal, including cloning opt-in and restoration on exit."""

import fcntl
import importlib.util
import os
import pty
import select
import struct
import subprocess
import termios
import time
import unittest

from test_twiggle import CLI, RepoCase


class Dashboard(RepoCase):
    def test_piped_output_is_a_static_guide_outside_git(self):
        for args in ([], ["ui"]):
            result = subprocess.run([CLI, *args], cwd=self.repo.parent, capture_output=True, text=True,
                                    timeout=5, env=self.env, check=True)
            self.assertIn("twiggle setup", result.stdout)
            self.assertIn("twiggle demo", result.stdout)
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
        proc = subprocess.Popen([CLI], cwd=self.repo, env=env, stdin=slave, stdout=slave, stderr=slave)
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

        expect(b"Worktrees")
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
