"""What a person sees: named files, close commands, readable receipts, and no Codex files without Codex."""

import json
import os
import pty
import re
import select
import shlex
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

from test_twiggle import CLI, RepoCase

sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))

from discovery import Refused
from outcome import Partial

SESSIONS = ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "OPENCODE_SESSION_ID", "TWIGGLE_SESSION")


class Messages(RepoCase):
    def setUp(self):
        super().setUp()
        for name in SESSIONS:
            self.env.pop(name, None)

    def terminal(self, *args, env=None):
        master, slave = pty.openpty()
        output = b""
        with subprocess.Popen([CLI, *args], cwd=self.repo, env={**self.env, **(env or {})}, stdin=slave,
                              stdout=slave, stderr=subprocess.PIPE) as process:
            deadline = time.monotonic() + 30
            try:
                # Read while it runs: a terminal holds only a little unread output.
                while (ready := select.select([master], [], [], 0.05)[0]) or process.poll() is None:
                    self.assertLess(time.monotonic(), deadline, output)
                    if ready:
                        output += os.read(master, 8192)
            finally:
                if process.poll() is None:
                    process.kill()
                os.close(master)
                os.close(slave)
            self.assertEqual(process.returncode, 0, process.stderr.read())
        return output.decode().replace("\r\n", "\n")

    def refused(self, *args, env=None, prefix=("-C", ".")):
        result = subprocess.run([CLI, *prefix, *args], cwd=self.repo, env={**self.env, **(env or {})}, text=True,
                                capture_output=True, timeout=30, check=False)
        self.assertEqual((result.returncode, result.stdout), (1, ""), result.stderr)
        message, record = result.stderr.rstrip("\n").rsplit("\n", 1)
        self.assertTrue(message.startswith("twiggle: "), message)
        return json.loads(record.removeprefix("twiggle-error: "))

    def test_a_refusal_gives_an_agent_a_code_and_a_next_command(self):
        self.assertEqual(self.refused("work", "claude", "task/a"),
                         {"code": "not_enabled", "ask_user": "twiggle enable"})
        self.cli("enable")
        task = self.cli("work", "claude", "task/a")
        reserved = self.refused("work", "claude", "task/a")
        self.assertEqual(reserved, {"code": "branch_reserved", "next": "twiggle status"})
        self.assertEqual(self.refused("work", "claude", "main"), {"code": "branch_exists"})
        self.assertEqual(self.refused("check", "nope"), {"code": "unknown_lease", "next": "twiggle current --all"})

        # The suggested commands work as printed, including for a folder with a space.
        link = self.repo.parent / "a repo"
        link.symlink_to(self.repo)
        self.assertEqual(self.refused("check", "nope", prefix=("-C", str(link)))["next"],
                         f"twiggle -C '{link}' current --all")
        (Path(task["path"]) / "README").write_text("edited")
        dirty = self.refused("release", task["lease"])
        self.assertEqual(dirty["code"], "uncommitted_changes")
        self.assertEqual(subprocess.run(shlex.split(dirty["next"]), env=self.env, capture_output=True, text=True,
                                        check=True).stdout, " M README\n")

        # Only a person frees a workspace whose folder is gone.
        shutil.rmtree(task["path"])
        lost = {"code": "needs_recovery", "ask_user": "twiggle recover task/a"}
        self.assertEqual(self.refused("check", task["lease"]), lost)
        self.assertEqual(self.refused("work", "claude", "task/a")["ask_user"], lost["ask_user"])

    def test_a_failing_program_is_not_mistaken_for_a_refusal(self):
        task = self.acquire("a")
        result = subprocess.run([CLI, "run", task["lease"], "--", "sh", "-c", "echo broken >&2; exit 1"], cwd=self.repo,
                                env=self.env, capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual((result.returncode, result.stderr), (1, "broken\n"))

    def test_mcp_clients_get_no_shell_command_for_another_identity(self):
        self.assertEqual(self.refused("check", "nope", env={"TWIGGLE_MCP_IDENTITY": "0" * 64}),
                         {"code": "unknown_lease"})

    def test_only_a_program_or_an_agent_sees_the_error_record(self):
        def ask(**env):
            master, slave = pty.openpty()
            output = b""
            try:
                subprocess.run([CLI, "check", "nope"], cwd=self.repo, env={**self.env, **env}, stderr=slave,
                               timeout=30, check=False)
                # Read before closing: macOS discards what is unread once the terminal closes.
                while select.select([master], [], [], 0.5)[0]:
                    output += os.read(master, 4096)
            finally:
                os.close(master)
                os.close(slave)
            self.assertIn(b"unknown or expired lease", output)
            return output.decode()
        self.assertNotIn("twiggle-error", ask())
        self.assertIn("unknown_lease", ask(CLAUDE_CODE_SESSION_ID="01234567-89ab-cdef-0123-456789abcdef"))

    def test_a_change_that_needs_a_person_never_suggests_a_retry(self):
        cause = Refused("dirty", code="uncommitted_changes", then=("git", "status"))
        self.assertEqual(Partial(cause, "files moved").code, "uncommitted_changes")
        stuck = Partial(Partial(cause, "files moved", retryable=False, ask_user=("twiggle", "recover", "a")), None)
        self.assertEqual((stuck.code, stuck.then, stuck.ask_user), ("needs_recovery", None, ("twiggle", "recover", "a")))

    def test_the_reference_lists_every_error_code(self):
        root = CLI.parent
        used = {code for file in (root / "skills/twiggle/scripts").glob("*.py")
                for code in re.findall(r'\bcode(?:, then)? = "(\w+)"|\bcode="(\w+)"|self\.code, self\.then = "(\w+)"',
                                       file.read_text()) for code in code if code}
        section = (root / "docs/cli.md").read_text().split("### Error codes\n")[1].split("\n### ")[0]
        listed = re.findall(r"^\| `(\w+)` \|", section, re.M)
        self.assertEqual(listed, sorted(used | {"refused", "error"}))

    def test_a_blocked_release_names_the_files(self):
        task = self.acquire("a")
        root = Path(task["path"])
        (root / "__pycache__").mkdir()
        (root / "__pycache__/x.pyc").touch()
        self.cli("release", task["lease"], error="tracked or untracked changes: '__pycache__/' (untracked); preserve")
        (root / "README").write_text("edited")
        for name in ("one", "two", "a\x1b[31mred"):
            (root / name).touch()
        failure = subprocess.run([CLI, "release", task["lease"]], cwd=self.repo, env=self.env, text=True,
                                 capture_output=True, timeout=30, check=False).stderr
        self.assertIn("'README' (uncommitted)", failure)
        self.assertIn(" and 2 more; preserve", failure)
        self.assertNotIn("\x1b", failure)

    def test_an_unknown_command_gets_a_short_answer(self):
        def ask(*args):
            result = subprocess.run([CLI, *args], cwd=self.repo, env=self.env, text=True, capture_output=True,
                                    timeout=30, check=False)
            self.assertEqual((result.returncode, result.stdout), (2, ""))
            return result.stderr

        self.assertEqual(ask("relase", "x"), "twiggle: unknown command 'relase'. Did you mean release?\n"
                                             "See all commands: twiggle --help\n")
        self.assertIn("unknown command 'statsu'. Did you mean status", ask("help", "statsu"))
        self.assertEqual(ask("zzzz"), "twiggle: unknown command 'zzzz'.\nSee all commands: twiggle --help\n")
        self.assertNotIn("\x1b", ask("\x1b[31mred"))
        self.assertIn("argument host: invalid choice: 'claud'", ask("work", "claud", "task/a"))

    def test_a_person_reads_text_and_everything_else_reads_json(self):
        on = self.terminal("enable")
        self.assertEqual(on, f"Twiggle is on for {self.repo}\nOpen a new chat there to use it.\n")
        text = self.terminal("work", "claude", "task/a")
        self.assertIn("Reserved task/a in a new workspace\n", text)
        self.assertRegex(text, r"Base +main \([0-9a-f]{10}\)")
        self.assertIn("node needs setup (missing)", text)
        lease = re.search(r"twiggle release ([0-9a-f]{32})\n", text)[1]
        path = re.search(r"Folder +(.+)", text)[1]
        self.assertEqual(self.cli("check", lease)["path"], path)
        (Path(path) / ".gitignore").write_text(".env\ndist/\n")
        self.git("commit", "-qam", "ignore output", cwd=path)
        (Path(path) / "dist").mkdir()
        (Path(path) / "dist/app.js").touch()
        text = self.terminal("release", lease)
        self.assertRegex(text, r"^Released task/a\nThe branch is kept at [0-9a-f]{10}\. The workspace is free")
        self.assertRegex(text, r"Outputs +/")
        session = {"CLAUDE_CODE_SESSION_ID": "01234567-89ab-cdef-0123-456789abcdef"}
        for args, env in ((("enable", "--json"), {}), (("enable",), session), (("work", "claude", "task/b"), session),
                          (("work", "claude", "task/c", "--explain"), {})):
            with self.subTest(args=args, agent=bool(env)):
                self.assertIsInstance(json.loads(self.terminal(*args, env=env)), dict)
        self.assertTrue(self.cli("enable")["enabled"])  # A pipe.
        self.assertIn("Twiggle is off for", self.terminal("disable"))


class CodexFiles(RepoCase):
    def setUp(self):
        super().setUp()
        self.home = self.repo.parent / "home"
        self.home.mkdir()
        for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "XDG_CONFIG_HOME"):
            self.env.pop(name, None)
        # The system folders plus Git, but not a Codex someone has installed here.
        self.env.update(HOME=str(self.home), PATH=os.pathsep.join(
            folder for folder in os.environ["PATH"].split(os.pathsep) if not (Path(folder) / "codex").exists()))

    def setup_cli(self, *args):
        return subprocess.run([CLI, "setup", *args], env=self.env, cwd=self.home, text=True,
                              capture_output=True, timeout=30, check=True).stdout

    def test_setup_leaves_codex_out_until_it_is_there(self):
        rules = self.home / ".codex/AGENTS.md"
        self.assertIn("Codex not found", self.setup_cli())
        self.assertNotIn(".codex", self.setup_cli("--check"))  # Also: a complete setup, so exit 0.
        self.assertFalse(rules.parent.exists())
        self.assertTrue((self.home / ".claude/CLAUDE.md").exists())
        rules.parent.mkdir()  # Codex creates this on its first run.
        output = self.setup_cli()
        self.assertIn(f"Ready    {rules}", output)
        self.assertNotIn("Codex not found", output)
        self.setup_cli("--remove")
        self.assertEqual(rules.read_bytes(), b"")

    def test_codex_on_the_path_or_with_its_own_folder_counts(self):
        tools = self.home / "tools"
        tools.mkdir()
        (tools / "codex").write_text("#!/bin/sh\n")
        (tools / "codex").chmod(0o755)
        path = self.env["PATH"]
        self.env["PATH"] = f"{tools}{os.pathsep}{path}"
        self.assertIn(str(self.home / ".codex/AGENTS.md"), self.setup_cli())
        self.env.update(PATH=path, CODEX_HOME=str(self.home / "elsewhere"))
        self.assertIn(str(self.home / "elsewhere/AGENTS.md"), self.setup_cli())


if __name__ == "__main__":
    unittest.main()
