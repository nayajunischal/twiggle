"""Real CLI, shell, and terminal navigation in disposable checkouts."""

import fcntl
import importlib.util
import os
import pty
import select
import shutil
import signal
import struct
import subprocess
import termios
import time
import unittest

from test_twiggle import CLI, RepoCase


class Navigation(RepoCase):
    def setUp(self):
        super().setUp()
        self.home = self.repo.parent
        self.env.update(HOME=str(self.home), ZDOTDIR=str(self.home), SHELL="/bin/bash",
                        PATH=f"{self.home}:{CLI.parent}:{self.env['PATH']}", TERM="xterm-256color")
        for name in ("TWIGGLE_PLAIN", "CI", "BASH_ENV", "ENV"):
            self.env.pop(name, None)

    def invoke(self, *args, fail=False, cwd=None):
        result = subprocess.run([CLI, *args], cwd=cwd or self.repo, env=self.env, capture_output=True,
                                text=True, timeout=30)
        self.assertEqual(result.returncode, int(fail), result.stderr)
        if fail:
            if "--check" in args:
                return result.stdout
            self.assertEqual(result.stdout, "")
            return result.stderr
        return result.stdout.removesuffix("\n")

    def test_paths_and_ambiguity_without_branch_or_registry_changes(self):
        other = self.home / "external"
        self.git("worktree", "add", "-qb", "login", other)
        self.git("switch", "-qc", "trunk")
        self.assertEqual(self.invoke("path", "main", cwd=other), str(self.repo))
        self.assertEqual(self.invoke("path", cwd=other), str(other))
        self.assertFalse((self.repo / ".git/twiggle").exists())
        task = self.acquire("task/login-fix")
        registry = self.repo / ".git/twiggle/registry.json"
        before = registry.read_bytes()
        self.assertEqual(self.invoke("path", "login"), str(other))
        self.assertEqual(self.invoke("cd", "fix"), task["path"])
        self.assertEqual(self.invoke("-C", other, "path", "task/login-fix"), task["path"])
        self.assertIn("ambiguous", self.invoke("cd", "log", fail=True))
        self.assertIn("no matching", self.invoke("path", "unknown", fail=True))
        self.assertIn("interactive", self.invoke("cd", fail=True))
        self.assertEqual(self.git("branch", "--show-current"), "trunk")
        self.assertEqual(registry.read_bytes(), before)
        self.cli("release", task["lease"])
        self.assertIn("released", self.invoke("path", "fix", fail=True))

    def test_paths_with_controls_or_missing_directories_are_refused(self):
        other = self.home / "evil\x1b[2J\nline"
        self.git("worktree", "add", "-qb", "unsafe", other)
        self.assertNotIn("\x1b", self.invoke("path", "unsafe", fail=True))
        other.rename(self.home / "moved")
        self.assertIn("missing", self.invoke("cd", "unsafe", fail=True))

    def test_switched_branch_navigation_keeps_the_original_reservation(self):
        task = self.acquire("fix/dialog")
        registry = self.repo / ".git/twiggle/registry.json"
        before = registry.read_bytes()
        self.git("switch", "-qc", "fix/dialog-new", cwd=task["path"])
        self.assertEqual(self.invoke("path", "fix/dialog-new"), task["path"])
        self.assertEqual(self.invoke("cd", "dialog-new"), task["path"])
        self.assertEqual(self.invoke("path", cwd=task["path"]), task["path"])
        # The original name is also a substring of the new one. Don't silently
        # resolve it as a partial match or return the wrong branch to a script.
        self.assertIn("fix/dialog-new", self.invoke("path", "fix/dialog", fail=True))
        self.assertIn("fix/dialog-new", self.invoke("cd", "refs/heads/fix/dialog", fail=True))
        result = subprocess.run([CLI, "cd", "fix/dialog"], cwd=self.repo, env=self.env,
                                capture_output=True, text=True, check=True, timeout=30)
        self.assertEqual(result.stdout, task["path"] + "\n")
        self.assertIn("fix/dialog-new", result.stderr)
        row = next(r for r in self.cli("status", "--json")["worktrees"] if r.get("id") == task["id"])
        self.assertEqual((row["branch"], row["checked_out_branch"], row["state"]),
                         ("fix/dialog", "fix/dialog-new", "review"))
        self.assertEqual(registry.read_bytes(), before)
        self.cli("check", task["lease"], error="branch changed")
        self.cli("run", task["lease"], "--", "true", error="branch changed")
        self.cli("release", task["lease"], error="branch changed")
        self.assertEqual(self.git("branch", "--show-current", cwd=task["path"]), "fix/dialog-new")
        other = self.home / "original"
        self.git("worktree", "add", "-q", other, "fix/dialog")
        self.assertEqual(self.invoke("cd", "fix/dialog"), str(other))
        self.assertEqual(self.invoke("path", "fix/dialog"), str(other))

    def test_switched_branch_still_requires_a_verified_worktree(self):
        task = self.acquire("fix/old")
        self.git("switch", "-qc", "fix/current", cwd=task["path"])
        self.git("worktree", "lock", task["path"])
        self.invoke("cd", "fix/current", fail=True)
        self.git("worktree", "unlock", task["path"])
        self.git("switch", "-q", "--detach", cwd=task["path"])
        self.invoke("cd", "fix/old", fail=True)
        self.git("switch", "-q", "fix/current", cwd=task["path"])
        marker = self.repo / ".git/worktrees" / task["id"] / "twiggle-id"
        marker.write_text("wrong")
        self.invoke("cd", "fix/old", fail=True)
        self.invoke("path", "fix/current", fail=True)

    def test_profile_setup_is_isolated_reversible_and_refuses_edits_or_links(self):
        rc = self.home / ".bashrc"
        original = b"# personal settings"
        rc.write_bytes(original)
        rc.chmod(0o640)
        self.assertIn("Absent", self.invoke("setup", "--shell", "--check", fail=True))
        self.invoke("setup", "--shell")
        self.invoke("setup", "--shell", "bash")
        self.assertIn("Ready", self.invoke("setup", "--shell", "--check"))
        self.assertEqual(rc.read_bytes().count(b"twiggle:begin"), 1)
        self.assertFalse((self.home / ".agents").exists())
        self.invoke("setup", "--shell", "--remove")
        self.assertEqual(rc.read_bytes(), original)
        self.assertEqual(rc.stat().st_mode & 0o777, 0o640)
        self.invoke("setup", "--shell")
        rc.write_text(rc.read_text().replace("builtin cd", "custom cd"))
        self.assertIn("edited", self.invoke("setup", "--shell", "--remove", fail=True))
        (self.home / ".zshrc").symlink_to(rc)
        self.assertIn("regular", self.invoke("setup", "--shell", "zsh", fail=True))

    def test_shell_jump_preserves_literal_paths_and_command_output(self):
        other = self.home / "quote ' $(touch surprise) [dir] "
        self.git("worktree", "add", "-qb", "task/branch", other)
        for shell in ("bash", "zsh"):
            if not shutil.which(shell):
                continue
            with self.subTest(shell=shell):
                self.invoke("setup", "--shell", shell)
                script = f"""set -eu
                    source "$HOME/.{shell}rc"
                    twiggle cd branch
                    pwd
                    twiggle --restricted-env -C "$PWD" cd main
                    pwd
                    twiggle cd - >/dev/null
                    if twiggle cd missing; then exit 2; fi
                    pwd
                    twiggle path main
                    twiggle --version
                    twiggle cd --help
                """
                output = subprocess.run([shell, "-c", script], env=self.env, cwd=self.repo,
                                        timeout=15, check=True, capture_output=True, text=True)
                self.assertEqual(output.stdout.splitlines()[:4], [str(other), str(self.repo)] * 2)
                self.assertIn("usage: twiggle cd", output.stdout)
                self.assertFalse((self.repo / "surprise").exists())

    def terminal(self, command, *, size=(24, 84)):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", *size, 0, 0))
        process = subprocess.Popen(command, cwd=self.repo, env=self.env, stdin=slave, stdout=slave, stderr=slave)
        self.addCleanup(process.wait, timeout=30)
        self.addCleanup(process.kill)

        def expect(needle, keys=b"", resize=None):
            if resize:
                fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", *resize, 0, 0))
                process.send_signal(signal.SIGWINCH)
            if keys:
                os.write(master, keys)
            output = b""
            end = time.monotonic() + 30
            while needle not in output:
                self.assertTrue(select.select([master], [], [], max(0, end - time.monotonic()))[0], output)
                output += os.read(master, 8192)
            return output

        def finish(needle, keys):
            expect(needle, keys)
            # macOS can block terminal restoration until the parent reads
            # the reset sequences following the alternate-screen exit.
            end = time.monotonic() + 30
            while process.poll() is None:
                self.assertLess(time.monotonic(), end, "terminal did not exit")
                if select.select([master], [], [], 0.05)[0]:
                    os.read(master, 8192)
            self.assertEqual(process.returncode, 0)

        return expect, finish

    @unittest.skipUnless(importlib.util.find_spec("curses"), "requires curses")
    def test_picker_resize_and_clear_empty_search(self):
        for name in ("LINES", "COLUMNS"):
            self.env.pop(name, None)
        expect, finish = self.terminal([CLI, "cd"], size=(6, 28))
        self.assertNotRegex(expect(b"Esc Back").decode(), r"[\u2801-\u28ff]")
        # "No matches" can arrive in an earlier PTY read while curses is still
        # drawing the compact view. Wait for its last line before SIGWINCH.
        compact = expect(b"Ctrl+U clears the search", b"~")
        self.assertIn(b"No matches", compact)
        # A SIGWINCH delivered between refresh and the blocking input read
        # can leave ncurses waiting for input on this PTY. Tab wakes it
        # without changing an empty result set or clearing the query.
        output = expect(b"Ctrl+U Clear", b"\t", resize=(24, 84))
        self.assertRegex(output.decode(errors="replace"), r"[\u2801-\u28ff]")
        expect(b"main", b"\x15")
        finish(b"\x1b[?1049l", b"\x1b")

    @unittest.skipUnless(importlib.util.find_spec("curses"), "requires curses")
    def test_picker_dashboard_and_cancel_in_shell(self):
        task = self.acquire("task/searchable")
        for shell in ("bash", "zsh"):
            if not shutil.which(shell):
                continue
            self.invoke("setup", "--shell", shell)
            for command, keys, path in (("cd", b"searchable\r", task["path"]), ("cd", b"\x1b", self.repo),
                                        ("ui", b"\rg", task["path"])):
                with self.subTest(shell=shell, command=command, keys=keys):
                    script = f'source "$HOME/.{shell}rc"; twiggle {command} && echo "RESULT:$PWD"'
                    expect, finish = self.terminal([shell, "-c", script])
                    self.assertNotIn(task["lease"].encode(), expect(b"Esc "))
                    finish(os.fsencode(f"RESULT:{path}"), keys)

    @unittest.skipUnless(importlib.util.find_spec("curses"), "requires curses")
    def test_switched_branch_picker_and_dashboard_recheck_selection(self):
        task = self.acquire("fix/old")
        self.git("switch", "-qc", "fix/current", cwd=task["path"])
        expect, finish = self.terminal([CLI, "cd"])
        self.assertIn(b"fix/current", expect(b"Ctrl+U Clear"))
        expect(b"Reserved for fix/old", b"fix/old")
        finish(os.fsencode(task["path"]), b"\r")
        expect, finish = self.terminal([CLI, "ui"])
        text = expect(b"g Go")
        self.assertIn(b"fix/current", text)
        self.assertIn(b"Reserved for fix/old", text)
        self.git("switch", "-qc", "fix/another", cwd=task["path"])
        expect(b"changed", b"g")
        expect(b"another", b"r")
        finish(os.fsencode(task["path"]), b"\rg")

    @unittest.skipUnless(importlib.util.find_spec("curses"), "requires curses")
    def test_dashboard_shortcuts_and_stale_selection(self):
        task = self.acquire("task/old")
        for tool in ("wl-copy", "pbcopy", "open", "xdg-open", "code"):
            stub = self.home / tool
            stub.write_text('#!/bin/sh\nif [ "$#" = 0 ]; then cat; else printf %s "$1"; fi > "$HOME/target"\n')
            stub.chmod(0o700)
        expect, finish = self.terminal([CLI, "ui"])
        expect(b"g Go")
        for key, message in ((b"c", b"Path copied"), (b"o", b"file manager"), (b"v", b"VS Code")):
            expect(message, key)
            self.assertEqual((self.home / "target").read_text(), task["path"])
            (self.home / "target").unlink()
        self.cli("release", task["lease"])
        self.acquire("task/new")
        expect(b"released or changed", b"g")
        finish(b"\x1b[?1049l", b"q")
