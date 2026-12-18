"""Exercise ./check and its pre-push hook in disposable repositories only."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_twiggle import local_git_variables

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_TEST = '''from test_twiggle import RepoCase


class Fixture(RepoCase):
    def test_fixture_commits_only_into_its_own_repository(self):
        self.assertTrue((self.repo / "README").exists())
        assert {outcome}
'''


class CheckCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.env = {k: v for k, v in os.environ.items() if k not in local_git_variables()}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0",
                        GIT_AUTHOR_NAME="Tester", GIT_AUTHOR_EMAIL="test@example.org",
                        GIT_COMMITTER_NAME="Tester", GIT_COMMITTER_EMAIL="test@example.org")

    def git(self, cwd, *args, check=True):
        return subprocess.run(["git", *args], cwd=cwd, env=self.env, capture_output=True, text=True,
                              check=check)

    def repository(self, name, steps=("whitespace",), outcome="True"):
        """A repository holding a copy of ./check limited to `steps`, a copy of the
        shared test fixture and one test that builds a fixture repository."""
        repo = self.base / name
        (repo / "tests").mkdir(parents=True)
        script = (ROOT / "check").read_text()
        start = script.index("STEPS = (")
        script = script[:start] + f"STEPS = {tuple(steps)!r}" + script[script.index("\n", start):]
        (repo / "check").write_text(script)
        (repo / "check").chmod(0o755)
        fixture = (ROOT / "tests/test_twiggle.py").read_text()
        (repo / "tests/test_twiggle.py").write_text(fixture[:fixture.index("\nclass Workspaces(")])
        (repo / "tests/test_fixture.py").write_text(FIXTURE_TEST.format(outcome=outcome))
        (repo / ".gitignore").write_text("__pycache__/\n")
        self.git(self.base, "init", "-q", "-b", "main", str(repo))
        self.git(repo, "add", ".")
        self.git(repo, "commit", "-qm", "start")
        return repo

    def state(self, repo):
        return [self.git(repo, *args).stdout for args in (("rev-parse", "HEAD"), ("write-tree",),
                                                          ("status", "--porcelain", "--untracked-files=all"))]

    def check(self, repo, *args, timeout=60):
        return subprocess.run([str(repo / "check"), *args], cwd=repo, env=self.env, capture_output=True,
                              text=True, timeout=timeout, check=False)


class Hook(CheckCase):
    def test_a_push_from_a_linked_worktree_never_commits_the_test_fixture(self):
        for outcome, pushed in (("True", True), ("False", False)):
            with self.subTest(tests_pass=pushed):
                primary = self.repository(f"primary-{pushed}", steps=("tests",), outcome=outcome)
                remote = self.base / f"remote-{pushed}.git"
                self.git(self.base, "init", "-q", "--bare", str(remote))
                linked = self.base / f"linked-{pushed}"
                self.git(primary, "worktree", "add", "-q", "-b", "feature", str(linked))
                self.assertEqual(self.check(primary, "--install-hook").returncode, 0)
                before = self.state(linked)
                push = self.git(linked, "push", str(remote), "feature", check=False)
                self.assertEqual(push.returncode == 0, pushed, push.stderr)
                self.assertIn("Ran 1 test", push.stderr)  # The hook really ran the fixture.
                self.assertEqual(self.state(linked), before)
                self.assertEqual(self.git(linked, "log", "--format=%s").stdout.split("\n")[0], "start")

    def test_install_stays_in_this_repository(self):
        repo = self.repository("one")
        self.assertEqual(self.check(repo, "--install-hook").returncode, 0)
        hook = repo / ".git/hooks/pre-push"
        written = hook.stat()
        result = self.check(repo, "--install-hook")
        self.assertEqual((result.returncode, hook.stat().st_mtime_ns), (0, written.st_mtime_ns))
        self.assertIn("already installed", result.stdout)
        hook.chmod(0o644)  # Identical, but Git would skip it.
        result = self.check(repo, "--install-hook")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not executable", result.stderr)
        self.assertIn("chmod +x", result.stderr)
        self.assertEqual(hook.stat().st_mode & 0o777, 0o644)  # Reported, never changed behind the owner's back.
        hook.chmod(0o755)
        hook.write_text("#!/bin/sh\nexit 0\n")
        self.assertIn("not ours", self.check(repo, "--install-hook").stderr)
        self.assertEqual(hook.read_text(), "#!/bin/sh\nexit 0\n")

    def test_an_older_hook_is_updated_and_never_runs_check_from_the_root(self):
        repo = self.repository("upgrade")
        hook = repo / ".git/hooks/pre-push"
        hook.parent.mkdir(exist_ok=True)
        old = ('#!/bin/sh\n# Installed by ./check --install-hook. Remove this file to push without checks.\n'
               'exec "$(git rev-parse --show-toplevel)/check"\n')
        hook.write_text(old)
        hook.chmod(0o755)
        result = self.check(repo, "--install-hook")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("updated", result.stdout)
        self.assertNotEqual(hook.read_text(), old)
        self.assertEqual(hook.stat().st_mode & 0o777, 0o755)
        self.assertEqual(sorted(p.name for p in hook.parent.glob(".pre-push-*")), [])
        # Outside any repository the hook stops; it never falls back to /check.
        outside = self.base / "outside"
        outside.mkdir()
        env = dict(self.env, GIT_CEILING_DIRECTORIES=str(self.base))
        run = subprocess.run([str(hook)], cwd=outside, env=env, capture_output=True, text=True, check=False)
        self.assertEqual(run.returncode, 1)
        self.assertNotIn("/check", run.stderr.replace(str(repo), ""))

    def test_shared_hook_folders_and_links_are_refused(self):
        shared = self.base / "shared hooks"
        settings = self.base / "gitconfig"
        settings.write_text(f"[core]\n\thooksPath = {shared}\n")
        first, second = self.repository("first"), self.repository("second")
        remote = self.base / "remote.git"
        self.git(self.base, "init", "-q", "--bare", str(remote))
        self.env["GIT_CONFIG_GLOBAL"] = str(settings)
        result = self.check(first, "--install-hook")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("core.hooksPath", result.stderr)
        self.assertFalse(shared.exists())
        self.assertEqual(self.git(second, "push", str(remote), "main", check=False).returncode, 0)
        self.env["GIT_CONFIG_GLOBAL"] = os.devnull
        outside = self.base / "outside" / "target"
        hook = first / ".git/hooks/pre-push"
        hook.symlink_to(outside)  # Dangling.
        result = self.check(first, "--install-hook")
        self.assertIn("is a link", result.stderr)
        self.assertFalse(outside.parent.exists())


class UntrackedWhitespace(CheckCase):
    def whitespace(self, repo):
        return self.check(repo, timeout=30)

    def test_only_regular_files_are_read(self):
        repo = self.repository("scan")
        outside = self.base / "outside.txt"
        outside.write_text("trailing \n")
        (repo / "linked.txt").symlink_to(outside)
        (repo / "dangling.txt").symlink_to(self.base / "missing")
        os.mkfifo(repo / "pipe")  # Never opened: reading it would wait for a writer forever.
        result = self.whitespace(repo)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("trailing whitespace", result.stdout)

    def test_regular_files_are_streamed_and_checked(self):
        repo = self.repository("files")
        (repo / "spaces.txt").write_bytes(b"fine\nspace \ntab\t\ncrlf\r\nend ")
        (repo / "long.txt").write_bytes(b"x" * (3 << 16) + b" \n")  # A line longer than one block.
        (repo / "binary.dat").write_bytes(b"\0 \n")
        result = self.whitespace(repo)
        self.assertNotEqual(result.returncode, 0)
        reported = sorted(line for line in result.stdout.splitlines() if "trailing whitespace" in line)
        self.assertEqual(reported, ["long.txt:1: trailing whitespace."]
                         + [f"spaces.txt:{n}: trailing whitespace." for n in (2, 3, 4, 5)])


if __name__ == "__main__":
    unittest.main()
