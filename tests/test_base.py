"""A new chat task starts from the default branch, not from whatever is checked out."""

import os
import subprocess
import time
import unittest

from test_mcp import Client, private_home
from test_twiggle import CLI, RepoCase


class StartingPoint(RepoCase):
    def setUp(self):
        super().setUp()
        for name in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "OPENCODE_SESSION_ID", "TWIGGLE_SESSION"):
            self.env.pop(name, None)
        self.cli("enable")

    def commit(self, message, cwd=None):
        self.git("commit", "--allow-empty", "-qm", message, cwd=cwd)
        return self.git("rev-parse", "HEAD", cwd=cwd)

    def work(self, branch, *args, **options):
        return self.cli("work", "claude", branch, "--compact", *args, **options)

    def subjects(self, branch):
        return self.git("log", "--format=%s", branch).splitlines()

    def remote(self, branch="main"):
        """An origin that has moved on, and a clone's usual refs for it."""
        origin = self.repo.parent / "origin"
        self.git("clone", "-q", self.repo, origin)
        if branch != "main":
            self.git("switch", "-qc", branch, cwd=origin)
        self.git("remote", "add", "origin", origin)
        fetched = self.commit("fetched", cwd=origin)
        self.git("fetch", "-q", "origin")
        self.git("remote", "set-head", "origin", branch)
        self.commit("not fetched", cwd=origin)
        return fetched

    def test_unfinished_commits_stay_out_of_an_unrelated_task(self):
        self.git("switch", "-qc", "feature/checkout")
        wip = self.commit("WIP: half of new checkout")
        task = self.work("task/login")
        self.assertEqual((task["base"], task["base_ref"]), (self.git("rev-parse", "main"), "main"))
        self.assertEqual(self.git("log", "main..task/login"), "")
        self.assertEqual(task["base_note"], "1 commit on feature/checkout is not included; "
                                            "use --base HEAD to start from there")
        follow_up = self.work("task/follow-up", "--base", "HEAD")
        self.assertEqual((follow_up["base"], follow_up["base_ref"]), (wip, "HEAD"))
        self.assertNotIn("base_note", follow_up)
        full = self.cli("work", "claude", "task/full")
        self.assertEqual((full["base_ref"], full["base_note"]), ("main", task["base_note"]))

    def test_local_commits_on_the_default_branch_are_kept(self):
        self.remote()
        self.commit("local only")
        task = self.work("task/one")
        self.assertEqual((task["base"], task["base_ref"]), (self.git("rev-parse", "main"), "main"))
        self.assertNotIn("base_note", task)

    def test_a_newer_copy_of_origin_is_used_without_a_fetch(self):
        fetched = self.remote()
        task = self.work("task/one")
        self.assertEqual((task["base"], task["base_ref"]), (fetched, "origin/main"))
        self.assertNotIn("not fetched", self.subjects("task/one"))
        self.assertEqual(self.git("for-each-ref", "refs/twiggle"), "")

    def test_edits_left_behind_and_an_old_fetch_are_mentioned(self):
        self.remote()
        for file in (self.repo / ".git/logs/refs/remotes/origin").iterdir():
            os.utime(file, (1, 1))
        os.utime(self.repo / ".git/FETCH_HEAD", (time.time() - 3 * 86400 - 60,) * 2)
        (self.repo / "README").write_text("edited")
        (self.repo / "new").write_text("untracked")
        note = "2 uncommitted changes in the current checkout are not included; the task starts from a commit"
        self.assertEqual(self.work("task/one")["base_note"],
                         note + ". origin was last fetched 3 days ago; run git fetch first for newer commits")
        self.assertEqual(self.work("task/two", "--base", "HEAD")["base_note"], note)
        self.git("fetch", "-q", "origin")
        self.assertEqual(self.work("task/three")["base_note"], note)

    def test_a_branch_that_only_origin_has_is_not_started_afresh(self):
        origin = self.repo.parent / "origin"
        self.git("clone", "-q", self.repo, origin)
        self.git("switch", "-qc", "feature/theirs", cwd=origin)
        theirs = self.commit("their work", cwd=origin)
        self.git("remote", "add", "origin", origin)
        self.git("fetch", "-q", "origin")
        self.work("feature/theirs", error="already exists as origin/feature/theirs; to build on its commits, "
                                          "add --base origin/feature/theirs")
        self.assertEqual(self.git("branch", "--list", "feature/theirs"), "")
        self.assertEqual(self.work("feature/theirs", "--base", "origin/feature/theirs")["base"], theirs)

    def test_origin_names_the_default_branch(self):
        fetched = self.remote("develop")
        task = self.work("task/one")
        self.assertEqual((task["base"], task["base_ref"]), (fetched, "origin/develop"))

    def test_an_unknown_default_branch_is_never_guessed(self):
        self.git("branch", "-m", "main", "trunk")
        self.work("task/one", error="--base HEAD")
        self.assertEqual(self.git("branch", "--format=%(refname:short)"), "trunk")
        self.assertEqual(self.work("task/one", "--base", "HEAD")["base"], self.git("rev-parse", "trunk"))

    def test_previews_describe_the_commit_work_would_use(self):
        self.git("switch", "-qc", "feature")
        (self.repo / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "1"\n')
        self.git("add", "pyproject.toml")
        self.commit("add Python")
        hint = "run the python and node tests"
        self.assertEqual(self.cli("plan", hint)["needs"], ["node"])
        self.assertEqual(self.cli("plan", hint, "--base", "HEAD")["needs"], ["node", "python"])
        self.assertNotIn("python", self.cli("preflight", "--json")["components"])
        self.assertIn("python", self.cli("preflight", "--json", "--base", "HEAD")["components"])

    def test_mcp_reports_where_a_task_started(self):
        private_home(self)
        self.git("switch", "-qc", "feature")
        wip = self.commit("WIP")
        client = Client(self)
        task = client.tool("twiggle_acquire", branch="task/one", cold=True)
        self.assertEqual((task["base"], task["base_ref"]), (self.git("rev-parse", "main"), "main"))
        self.assertIn("1 commit on feature", task["base_note"])
        self.assertEqual(client.tool("twiggle_acquire", branch="task/two", cold=True, base="HEAD")["base"], wip)


class OldGit(RepoCase):
    def test_every_command_names_the_git_version_it_needs(self):
        import shutil

        shim = self.repo.parent / "git"
        shim.write_text(f"""#!/bin/sh
case " $* " in
  *" --version "*) echo "git version 2.35.3"; exit ;;
  *" worktree list --porcelain -z "*) echo "error: unknown switch \\`z'" >&2; exit 129 ;;
esac
exec "{shutil.which("git")}" "$@"
""")
        shim.chmod(0o755)
        self.cli("enable")
        self.env["PATH"] = str(shim.parent) + os.pathsep + self.env["PATH"]
        for command in (("status",), ("doctor",), ("work", "claude", "task/one"), ("acquire", "one", "--owner", "me:1")):
            with self.subTest(command=command[0]):
                result = subprocess.run([CLI, "-C", self.repo, *command], env=self.env, capture_output=True,
                                        text=True, check=False, timeout=30)
                self.assertEqual((result.returncode, result.stderr), (1, "twiggle: Twiggle needs Git 2.36 or newer, but "
                                                                         "found 2.35.3. Update Git, then try again.\n"
                                                                         'twiggle-error: {"code": "outdated_git"}\n'))

    def test_the_docs_state_the_version_the_code_needs(self):
        import re
        import sys

        root = CLI.parent
        sys.path.insert(0, str(root / "skills/twiggle/scripts"))
        self.addCleanup(sys.path.pop, 0)
        from discovery import MIN_GIT

        stated = {}
        for file in (root / "README.md", root / "packaging/README.md", root / "skills/twiggle/SKILL.md",
                     *(root / "docs").rglob("*.md")):
            for version in re.findall(r"Git (\d+\.\d+)\+", file.read_text()):
                stated.setdefault(version, []).append(file.name)
        self.assertEqual(list(stated), [".".join(map(str, MIN_GIT))], stated)


if __name__ == "__main__":
    unittest.main()
