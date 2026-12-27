"""A command that fails or is stopped halfway must not cost a slot, a branch or a file."""

import json
import os
import select
import shutil
import signal
import subprocess
import time
import unittest
from pathlib import Path

import test_chat_recovery
from test_twiggle import CLI, RepoCase

FAIL = "#!/bin/sh\nexit 1\n"


@unittest.skipUnless(shutil.which("lsof"), "recovery requires lsof")
class Interrupted(RepoCase):
    def setUp(self):
        super().setUp()
        for name in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "OPENCODE_SESSION_ID", "TWIGGLE_SESSION"):
            self.env.pop(name, None)
        self.cli("enable")
        self.registry = self.repo / ".git/twiggle/registry.json"

    def hook(self, text):
        file = self.repo / ".git/hooks/post-checkout"
        if text is None:
            return file.unlink(missing_ok=True)
        file.write_text(text)
        file.chmod(0o755)

    def slots(self):
        return json.loads(self.registry.read_text())["slots"]

    def state(self):
        """Everything a failed command must put back."""
        return (self.slots() if self.registry.exists() else {}, self.git("worktree", "list", "--porcelain"),
                self.git("for-each-ref"), sorted(path.name for path in self.registry.parent.glob("*.turn")))

    def recover(self, name, reply=None, error=None):
        """Answer the prompt in a real terminal. Returns the JSON result."""
        slot = next(slot for key, slot in self.slots().items() if name in (key, slot.get("branch")))
        output = test_chat_recovery.Recovery.terminal(self, name, reply=reply or slot["owner"], success=not error)
        if error:
            return self.assertIn(error, output)
        return json.JSONDecoder().raw_decode(output)[0]

    def slow_file(self):
        """Commit changes whose checkout can be paused at the last file, z.slow."""
        script = self.repo.parent / "smudge"
        self.git("config", "filter.slow.smudge", f"sh '{script}'")
        script.write_text("cat\n")
        (self.repo / ".gitattributes").write_text("*.slow filter=slow\n")
        (self.repo / "gone").write_text("only in the old commit\n")
        (self.repo / "README").write_text("old\n")
        self.git("add", ".")
        self.git("commit", "-qm", "old")
        yield
        self.git("rm", "-q", "gone")
        (self.repo / "added/deep").mkdir(parents=True)
        (self.repo / "added/deep/file").write_text("only in the new commit\n")
        (self.repo / "README").write_text("new\n")
        (self.repo / "z.slow").write_text("slow\n")
        self.git("add", ".")
        self.git("commit", "-qm", "new")
        yield

    def paused(self, *command, signals, group=False, mid_checkout=False):
        """Stop a real command while Git runs a checkout hook or still writes files."""
        ready, gate = (self.repo.parent / name for name in ("ready", "gate"))
        for fifo in (ready, gate):
            if not fifo.exists():
                os.mkfifo(fifo)
        wait = f'echo ready > "{ready}"\nread answer < "{gate}"\n'
        if mid_checkout:
            (self.repo.parent / "smudge").write_text(wait + "cat\n")
        else:
            self.hook("#!/bin/sh\n" + wait)
        started, hold = (os.open(fifo, os.O_RDWR) for fifo in (ready, gate))
        self.addCleanup(os.close, hold)
        process = subprocess.Popen([CLI, "-C", self.repo, *command], env=self.env, text=True,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        try:
            self.assertTrue(select.select([started], [], [], 20)[0])
            for number in signals:
                (os.killpg if group else os.kill)(process.pid, number)
            if not group:
                yield process
                os.write(hold, b"go\n")
            stdout, stderr = process.communicate(timeout=30)
        finally:
            os.close(started)
            if mid_checkout:
                (self.repo.parent / "smudge").write_text("cat\n")
            else:
                self.hook(None)
        yield process.returncode, stdout, stderr

    def stopped(self, *command, number, group, **options):
        *_, result = self.paused(*command, signals=[number], group=group, **options)
        return result

    # --- undone on the spot ---

    def test_a_failing_hook_costs_no_slot_or_branch(self):
        self.hook(FAIL)
        self.git("config", "twiggle.poolLimit", "2")
        for number in range(3):  # More than the whole pool.
            self.cli("work", "claude", f"task/{number}", "--cold", error="Nothing was reserved.")
        self.assertEqual(self.slots(), {})
        self.assertEqual(self.git("branch", "--format=%(refname:short)"), "main")
        self.assertEqual(self.git("worktree", "list", "--porcelain").count("worktree "), 1)
        self.hook(None)
        self.assertEqual(self.cli("work", "claude", "task/0", "--cold")["action"], "created")

    def test_a_failing_hook_returns_a_reused_slot_to_the_pool(self):
        first = self.acquire("first", "--cold")
        self.cli("release", first["lease"])
        self.git("commit", "--allow-empty", "-qm", "next")
        before = self.state()
        self.hook(FAIL)
        self.acquire("second", "--cold", error="Nothing was reserved.")
        self.assertEqual(self.state(), before)
        self.hook(None)
        self.assertEqual(self.acquire("second", "--cold")["path"], first["path"])

    def test_an_existing_branch_is_refused_before_anything_changes(self):
        self.git("branch", "mine")
        before = self.state()
        self.acquire("mine", "--cold", error="a branch named 'mine' already exists")
        self.assertEqual(self.state(), before)

    def test_a_failing_hook_leaves_a_release_retryable(self):
        task = self.acquire("task", "--cold")
        (Path(task["path"]) / "work.txt").write_text("done")
        self.git("add", ".", cwd=task["path"])
        self.git("commit", "-qm", "work", cwd=task["path"])
        before = self.state()
        self.hook(FAIL)
        self.cli("release", task["lease"], error="post-checkout hook may have failed")
        self.assertEqual(self.state(), before)
        self.assertEqual(self.cli("check", task["lease"])["branch"], "task")
        self.hook(None)
        self.assertEqual(self.cli("release", task["lease"])["action"], "released")

    def test_ctrl_c_and_sigterm_undo_the_step(self):
        released = self.acquire("released", "--cold")
        self.cli("release", released["lease"])
        held = self.acquire("held", "--cold")  # Takes the free slot, so the next one is created.
        for command, group, number in (
                (("work", "claude", "task/new", "--cold"), True, signal.SIGINT),
                (("work", "claude", "task/new", "--cold"), False, signal.SIGTERM),
                (("release", held["lease"]), True, signal.SIGINT)):
            with self.subTest(command=command[0], signal=number):
                before = self.state()
                code, stdout, stderr = self.stopped(*command, number=number, group=group)
                self.assertEqual((code, stdout), (128 + number, ""), stderr)
                self.assertTrue(stderr.startswith("twiggle: interrupted"), stderr)
                self.assertNotIn("Traceback", stderr)
                self.assertEqual(self.state(), before)
        self.cli("release", held["lease"])
        before = self.state()
        self.stopped("work", "claude", "task/reuse", "--cold", number=signal.SIGINT, group=True)
        self.assertEqual(self.state(), before)

    def test_a_failing_hook_during_prewarm_costs_no_slot(self):
        self.hook(FAIL)
        self.cli("prewarm", error="hook may have failed")
        self.assertEqual(self.slots(), {})
        self.assertEqual(self.git("worktree", "list", "--porcelain").count("worktree "), 1)

    def test_an_interrupted_removal_leaves_the_slot_usable(self):
        task = self.acquire("task", "--cold")
        self.cli("release", task["lease"])
        before = self.state()
        shims, marker = self.repo.parent / "shims", self.repo.parent / "checking"
        shims.mkdir()
        (shims / "lsof").write_text(f"#!/bin/sh\ntouch '{marker}'\nexec sleep 30\n")
        (shims / "lsof").chmod(0o755)
        # Linux otherwise checks open files in /proc, too quickly to interrupt.
        env = dict(self.env, PATH=f"{shims}{os.pathsep}{self.env['PATH']}", TWIGGLE_LISTENER_SCAN="lsof")
        for number in (signal.SIGINT, signal.SIGKILL):
            with self.subTest(signal=number):
                process = subprocess.Popen([CLI, "-C", self.repo, "gc", "--remove", task["id"]], env=env,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                deadline = time.monotonic() + 20
                while not marker.exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
                os.killpg(process.pid, number)
                process.wait(timeout=20)
                marker.unlink()
                if number == signal.SIGKILL:
                    self.cli("gc", "--remove", task["id"], error="twiggle recover")
                    self.assertEqual(self.recover(task["id"], reply=task["id"])["workspace"], "available")
                self.assertEqual(self.state(), before)
        self.assertEqual(self.acquire("next", "--cold")["path"], task["path"])

    def test_undo_keeps_files_it_cannot_account_for(self):
        (self.repo / ".git/info").mkdir(exist_ok=True)
        (self.repo / ".git/info/exclude").write_text(".env\n")
        for name, line in (("untracked", "echo keep > notes.txt"), ("ignored", "echo keep > .env"),
                           ("edited", "echo keep >> README")):
            with self.subTest(name):
                self.hook(f"#!/bin/sh\n{line}\nexit 1\n")
                self.cli("work", "claude", name, "--cold", error=f"twiggle recover {name}")
                self.hook(None)
                slot = next(slot for slot in self.slots().values() if slot["branch"] == name)
                file = Path(slot["path"]) / line.rpartition(" ")[2]
                self.assertIn("keep", file.read_text())
                result = self.recover(name)
                self.assertEqual((result["workspace"], result["path"]), ("kept", slot["path"]))
                self.assertIn("keep", file.read_text())
                self.assertEqual(self.git("branch", "--show-current", cwd=slot["path"]), name)
        self.assertEqual(self.slots(), {})

    # --- recovered later, after SIGKILL ---

    def test_recover_frees_a_new_slot_once_everything_has_exited(self):
        before = self.state()
        steps = self.paused("work", "claude", "task/one", "--cold", signals=[signal.SIGKILL])
        next(steps).wait(timeout=30)
        row = next(row for row in self.cli("status", "--json")["worktrees"] if row["state"] == "review")
        self.assertEqual(row["recover"], "task/one")
        self.assertIn("twiggle recover task/one", " ".join(self.cli("doctor", "--json")["issues"]))
        self.cli("work", "claude", "task/one", error="already reserved; run twiggle recover task/one")
        self.recover("task/one", error="still uses this workspace")  # The hook is alive.
        next(steps)
        result = self.recover("task/one")
        self.assertEqual((result["action"], result["workspace"]), ("recovered", "removed"))
        self.assertEqual(self.state(), before)

    def test_recover_returns_a_reused_slot_to_the_pool(self):
        first = self.acquire("first", "--cold")
        self.cli("release", first["lease"])
        self.git("commit", "--allow-empty", "-qm", "next")
        before = self.state()
        list(self.paused("work", "claude", "task/one", "--cold", signals=[signal.SIGKILL]))
        self.assertEqual(self.recover("task/one")["workspace"], "available")
        self.assertEqual(self.state(), before)

    def test_recover_finishes_or_undoes_an_interrupted_release(self):
        chat = self.cli("work", "claude", "chat", "--cold")
        list(self.paused("release", chat["lease"], signals=[signal.SIGKILL]))
        self.cli("release", chat["lease"], error="twiggle recover chat")
        self.assertEqual(self.recover("chat")["action"], "released")
        tool = self.acquire("tool", "--cold")
        list(self.paused("release", tool["lease"], signals=[signal.SIGKILL]))
        self.assertEqual(self.recover("tool")["workspace"], "reserved")
        self.assertEqual(self.cli("release", tool["lease"])["action"], "released")

    def test_recover_keeps_work_added_after_the_interruption(self):
        list(self.paused("work", "claude", "task/one", "--cold", signals=[signal.SIGKILL]))
        path = next(iter(self.slots().values()))["path"]
        self.git("commit", "--allow-empty", "-qm", "found the folder and used it", cwd=path)
        tip = self.git("rev-parse", "task/one")
        self.assertEqual(self.recover("task/one")["workspace"], "kept")
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=path), tip)

    def test_recover_leaves_an_entry_from_an_older_version_in_place(self):
        list(self.paused("work", "claude", "task/one", "--cold", signals=[signal.SIGKILL]))
        data = json.loads(self.registry.read_text())
        slot = next(iter(data["slots"].values()))
        del slot["previous"]
        self.registry.write_text(json.dumps(data))
        self.assertEqual(self.recover("task/one")["workspace"], "kept")
        self.assertTrue(Path(slot["path"]).is_dir())
        self.assertEqual(self.slots(), {})

    def test_recover_clears_a_reservation_whose_folder_is_gone(self):
        task = self.cli("work", "claude", "task/one", "--cold")
        self.git("commit", "--allow-empty", "-qm", "work", cwd=task["path"])
        tip = self.git("rev-parse", "task/one")
        shutil.rmtree(task["path"])
        self.cli("release", task["lease"], error="twiggle recover task/one")
        self.assertEqual(self.recover("task/one")["workspace"], "removed")
        self.assertEqual(self.git("rev-parse", "task/one"), tip)
        self.assertEqual(self.slots(), {})

    def test_recover_accepts_a_workspace_id_and_needs_the_exact_owner(self):
        list(self.paused("work", "claude", "task/one", "--cold", signals=[signal.SIGKILL]))
        key = next(iter(self.slots()))
        before = self.state()
        self.recover(key, reply=key, error="cancelled")
        self.assertEqual(self.state(), before)
        self.assertEqual(self.recover(key)["workspace"], "removed")

    def test_a_half_finished_checkout_is_undone_unless_someone_edited_it(self):
        for _ in self.slow_file():
            pass
        before = self.state()
        work = ("work", "claude", "task/one", "--cold")
        self.stopped(*work, number=signal.SIGINT, group=True, mid_checkout=True)
        self.assertEqual(self.state(), before)
        for edited in (False, True):
            with self.subTest(edited=edited):
                self.stopped(*work, number=signal.SIGKILL, group=True, mid_checkout=True)
                key, slot = next(iter(self.slots().items()))
                readme = Path(slot["path"]) / "README"
                self.assertEqual(readme.read_text(), "new\n")
                self.assertEqual([path.name for path in (self.repo / ".git/worktrees" / key).glob("index*")],
                                 ["index.lock"])
                readme.write_text("new idea" if edited else "ne")  # "ne": cut off while Git wrote it.
                self.assertEqual(self.recover("task/one")["workspace"], "kept" if edited else "removed")
                self.assertEqual(readme.exists(), edited)

    def test_a_half_finished_switch_of_a_reused_slot_is_undone_unless_someone_edited_it(self):
        change = self.slow_file()
        next(change)
        first = self.acquire("first", "--cold")
        self.cli("release", first["lease"])
        next(change)
        path, before = Path(first["path"]), self.state()
        names = sorted(str(file.relative_to(path)) for file in path.rglob("*"))
        work = ("work", "claude", "task/one", "--cold")
        for number in (signal.SIGINT, signal.SIGKILL):
            with self.subTest(signal=number):
                self.stopped(*work, number=number, group=True, mid_checkout=True)
                if number == signal.SIGKILL:
                    self.assertEqual((path / "README").read_text(), "new\n")
                    self.assertTrue((path / "added/deep/file").exists())
                    self.assertEqual(self.recover("task/one")["workspace"], "available")
                self.assertEqual(self.state(), before)
                self.assertEqual(sorted(str(file.relative_to(path)) for file in path.rglob("*")), names)
                self.assertEqual((path / "README").read_text(), "old\n")
                row = next(row for row in self.cli("status", "--json")["worktrees"] if row["kind"] == "pool")
                self.assertEqual(row["state"], "available")
        self.stopped(*work, number=signal.SIGKILL, group=True, mid_checkout=True)
        (path / "notes.txt").write_text("mine")
        self.assertEqual(self.recover("task/one")["workspace"], "kept")
        self.assertEqual((path / "notes.txt").read_text(), "mine")

    def test_recover_undoes_a_folder_git_was_still_registering(self):
        before = self.state()
        list(self.paused("work", "claude", "task/one", "--cold", signals=[signal.SIGKILL]))
        key, slot = next(iter(self.slots().items()))
        admin = self.repo / ".git/worktrees" / key  # The state `git worktree add` leaves if it is killed early.
        (admin / "index").unlink()
        for file in Path(slot["path"]).iterdir():
            if file.name != ".git":
                file.unlink()
        (admin / "HEAD").write_text("0" * 40 + "\n")
        (admin / "locked").write_text("initializing")
        self.assertEqual(self.recover("task/one")["workspace"], "removed")
        self.assertEqual(self.state(), before)

    def test_a_running_transition_cannot_be_recovered(self):
        steps = self.paused("work", "claude", "task/one", "--cold", signals=[])
        next(steps)
        self.assertIn("still changing", test_chat_recovery.Recovery.terminal(self, "task/one"))
        self.assertNotIn("twiggle recover", " ".join(self.cli("doctor", "--json")["issues"]))
        code, stdout, stderr = next(steps)
        self.assertEqual(code, 0, stderr)
        self.cli("release", json.loads(stdout)["lease"])


if __name__ == "__main__":
    unittest.main()
