"""Exercise ./check and its pre-push hook in disposable repositories only."""

import fcntl
import io
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import shard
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
        (repo / "tests/shard.py").write_bytes((ROOT / "tests/shard.py").read_bytes())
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


class TestShards(CheckCase):
    def test_listener_tests_exclude_scans_only_until_cleanup_finishes(self):
        path = self.base / "listeners"
        with path.open("a") as gate, path.open("a") as peer:
            def expect_exclusive():
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(peer, fcntl.LOCK_SH | fcntl.LOCK_NB)

            def expect_shared():
                fcntl.flock(peer, fcntl.LOCK_SH | fcntl.LOCK_NB)
                fcntl.flock(peer, fcntl.LOCK_UN)
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(peer, fcntl.LOCK_EX | fcntl.LOCK_NB)

            for name, check in (("test_processes.Lifecycle.test_server", expect_exclusive),
                                ("test_twiggle.Workspaces.test_live_limit_and_cleanup_while_running", expect_exclusive),
                                ("test_other.Example.test_status", expect_shared)):
                case = unittest.FunctionTestCase(check)
                case.id = lambda name=name: name
                case.addCleanup(check)
                stream = io.StringIO()
                result = unittest.TextTestRunner(stream=stream, resultclass=shard.guarded_result(gate)).run(case)
                self.assertTrue(result.wasSuccessful(), stream.getvalue())
                fcntl.flock(peer, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(peer, fcntl.LOCK_UN)

    def test_fixture_copies_isolate_files_objects_and_git_state(self):
        repo = self.repository("isolation", steps=("tests",))
        (repo / "tests/test_fixture.py").write_text('''from test_twiggle import RepoCase

class Fixture(RepoCase):
    def test_a(self):
        for path in self.seed.rglob("*"):
            if path.is_file():
                self.assertFalse(path.samefile(self.repo / path.relative_to(self.seed)))
        (self.repo / "README").write_text("changed")
        (self.repo / ".git/hooks/private").touch()
        self.git("config", "twiggle.enabled", "true")
        self.git("switch", "-qc", "private")
        self.git("add", "README")

    def test_b(self):
        self.assertEqual((self.repo / "README").read_text(), "base")
        self.assertFalse((self.repo / ".git/hooks/private").exists())
        self.assertNotIn("twiggle.enabled", self.git("config", "--local", "--list"))
        self.assertEqual(self.git("branch", "--list"), "* main")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.git("remote"), "")
''')
        result = self.check(repo)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Ran 2 tests", result.stdout + result.stderr)

    def test_shard_assignments_are_complete_stable_and_balance_slow_cases(self):
        ids = list(shard.SECONDS) + [f"new.test_{i}" for i in range(100)]

        def case(name):
            test = unittest.FunctionTestCase(lambda: None)
            test.id = lambda: name
            return test

        def plan(names, count):
            suite = unittest.TestSuite(map(case, names))
            return [[t.id() for t in shard.select(suite, i, count)] for i in range(1, count + 1)]

        for count in (3, 4, 6):
            groups = plan(ids, count)
            self.assertCountEqual([name for group in groups for name in group], ids)
            self.assertEqual(list(map(set, groups)), list(map(set, plan(reversed(ids), count))))
            loads = [sum(shard.SECONDS.get(name, 2) for name in group) for group in groups]
            self.assertLessEqual(max(loads) - min(loads), 2)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            plan(["same", "same"], 2)

    def test_parallel_processes_cover_each_test_once_and_replay_a_failure(self):
        repo = self.repository("shards", steps=("tests",))
        # Both workers must reach the barrier before either one can finish.
        (repo / "tests/test_fixture.py").write_text('''import os, time, unittest
from pathlib import Path

class Fixture(unittest.TestCase):
    def record(self):
        with Path(self._testMethodName).open("x") as stream:
            stream.write(os.environ["XDG_STATE_HOME"])

    def test_a(self):
        self.record()
        deadline = time.monotonic() + 30
        while not Path("test_b").exists():
            self.assertLess(time.monotonic(), deadline, "workers did not overlap")
            time.sleep(0.01)

    def test_b(self):
        self.record()
        self.fail("deliberate shard failure")

    def test_c(self):
        self.record()
''')
        result = self.check(repo, "--jobs", "2")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("deliberate shard failure", result.stdout)
        self.assertIn("shard 1/2 (exit 0)", result.stdout)
        self.assertIn("Failed shard: ./check --shard 2/2", result.stdout)
        a, b, c = [(repo / name).read_text() for name in ("test_a", "test_b", "test_c")]
        self.assertEqual(a, c)
        self.assertNotEqual(a, b)
        self.assertFalse(Path(a).exists() or Path(b).exists())
        (repo / "test_b").unlink()
        result = self.check(repo, "--shard", "2/2")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Ran 1 test", result.stdout)
        self.assertIn("deliberate shard failure", result.stdout)

    def test_ranges_run_in_parallel_and_together_cover_each_test_once(self):
        repo = self.repository("ranges", steps=("tests",))
        # Tests a and b share a range, as do c and d: each waits for its partner.
        (repo / "tests/test_fixture.py").write_text('''import time, unittest
from pathlib import Path

class Fixture(unittest.TestCase):
    def meet(self, partner):
        Path(self._testMethodName).open("x").close()
        deadline = time.monotonic() + 30
        while not Path(partner).exists():
            self.assertLess(time.monotonic(), deadline, "shards did not overlap")
            time.sleep(0.01)

    def test_a(self): self.meet("test_b")
    def test_b(self): self.meet("test_a")
    def test_c(self): self.meet("test_d")
    def test_d(self): self.meet("test_c")
''')
        for shards, expected in (("1-2/4", "ab"), ("3-4/4", "abcd")):
            result = self.check(repo, "--shard", shards)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("running 2 of 4 test shards", result.stdout)
            # Files are created exclusively, so a test that ran twice would fail.
            self.assertEqual(sorted(p.name for p in repo.glob("test_?")), [f"test_{c}" for c in expected])

    def test_ci_machines_together_run_every_shard(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        # One machine each for Linux and Apple Silicon, and a matrix of Intel Macs.
        plans = [[part] for part in re.findall(r"^      CHECK_SHARDS: ([\d/-]+)$", workflow, re.M)]
        plans += [plan.split(", ") for plan in re.findall(r"^        shards: \[(.*)\]$", workflow, re.M)]
        self.assertEqual(len(plans), 3, plans)
        for plan in plans:
            ranges = [tuple(map(int, re.fullmatch(r"(\d+)-(\d+)/(\d+)", part).groups())) for part in plan]
            covered = [i for first, last, _ in ranges for i in range(first, last + 1)]
            self.assertEqual({count for *_, count in ranges}, {len(covered)}, plan)
            self.assertEqual(covered, list(range(1, len(covered) + 1)), plan)

    def test_a_missing_apple_silicon_machine_cannot_hold_up_a_pull_request_or_release(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        jobs = dict(re.findall(r"^  ([\w-]+):\n((?:    .*\n|\n)+)", workflow.split("\njobs:\n")[1], re.M))
        self.assertEqual([name for name, job in jobs.items() if "runs-on: macos-26\n" in job], ["apple-silicon"])
        self.assertIn("    if: github.event_name == 'push'\n", jobs["apple-silicon"])
        for name, job in jobs.items():
            self.assertNotRegex(job, r"needs:.*apple-silicon", name)

    def test_invalid_empty_and_broken_shards_cannot_pass(self):
        repo = self.repository("invalid", steps=("tests",))
        for args in (("--jobs", "0"), ("--shard", "2/1"), ("--shard", "bad"),
                     ("--shard", "2-1/4"), ("--shard", "0-2/4"), ("--shard", "3-5/4"), ("--shard", "1-/4"),
                     ("--jobs", "2", "--shard", "1/2")):
            with self.subTest(args=args):
                self.assertEqual(self.check(repo, *args).returncode, 2)
        result = self.check(repo, "--shard", "2/2")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("empty shard", result.stdout)
        (repo / "tests/test_broken.py").write_text("raise ImportError('broken module')\n")
        result = self.check(repo, "--shard", "1/2")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("broken module", result.stdout)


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
