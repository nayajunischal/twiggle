"""Missing managed directories may free capacity, never ownership or Git history."""

import fcntl
import json
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from test_twiggle import CLI, RepoCase


class MissingSlots(RepoCase):
    def setUp(self):
        super().setUp()
        self.git("config", "twiggle.poolLimit", "1")
        self.home = self.repo / ".git/twiggle"
        self.registry = self.home / "registry.json"

    def slots(self):
        return json.loads(self.registry.read_text())["slots"]

    def missing(self, branch="saved"):
        task = self.acquire(branch, "--fresh")
        self.git("commit", "-qm", branch, "--allow-empty", cwd=task["path"])
        self.cli("release", task["lease"])
        shutil.rmtree(task["path"])
        return task["id"]

    def test_released_tree_switched_back_to_its_branch_then_deleted(self):
        task = self.acquire("fix/approval")
        self.cli("release", task["lease"])
        self.git("switch", task["branch"], cwd=task["path"])
        self.git("commit", "-qm", "later change", "--allow-empty", cwd=task["path"])
        tip = self.git("rev-parse", task["branch"])
        shutil.rmtree(task["path"])
        before = self.registry.read_bytes()
        trees = self.git("worktree", "list", "--porcelain")
        plan = self.cli("preflight", "--json")["workspace"]
        self.assertEqual(plan["action"], "create")
        self.assertEqual(plan["reclaim"], [task["id"]])
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertEqual(self.git("worktree", "list", "--porcelain"), trees)
        new = self.acquire("next", "--explain")
        self.assertEqual(new["selection"]["reclaim"], [task["id"]])
        self.assertNotEqual(new["path"], task["path"])
        self.assertEqual(self.git("rev-parse", task["branch"]), tip)
        self.assertIn(task["path"], self.git("worktree", "list", "--porcelain"))

    def test_missing_attached_tree_requires_original_branch_and_ancestry(self):
        task = self.acquire("saved")
        self.git("commit", "-qm", "save", "--allow-empty", cwd=task["path"])
        self.cli("release", task["lease"])
        self.git("switch", "-c", "other", cwd=task["path"])
        shutil.rmtree(task["path"])
        before = self.registry.read_bytes()
        self.acquire("wrong-branch", error="pool full")
        self.git("branch", "backup", "saved")
        self.git("branch", "-f", "saved", "main")
        admin = Path(self.slots()[task["id"]]["gitdir"])
        self.git("--git-dir", str(admin), "symbolic-ref", "HEAD", "refs/heads/saved")
        self.acquire("rewritten", error="pool full")
        self.assertEqual(self.registry.read_bytes(), before)

    def test_nine_slots_eight_missing_three_released(self):
        self.git("config", "twiggle.poolLimit", "9")
        self.cli("enable")
        peers = [self.acquire(f"peer-{i}", "--fresh") for i in range(6)]
        for peer in peers[1:]:
            shutil.rmtree(peer["path"])
        released = {self.missing(f"saved-{i}") for i in range(3)}
        before = self.slots()
        journal = self.registry.read_bytes()
        trees = self.git("worktree", "list", "--porcelain")
        prediction = self.cli("preflight", "--cold", "--json")["workspace"]
        self.assertEqual(prediction["action"], "create")
        status = self.cli("status", "--json")
        rows = {row["id"]: row["state"] for row in status["worktrees"] if row["kind"] == "pool"}
        self.assertEqual({key for key, state in rows.items() if state == "reclaimable"}, released)
        self.assertEqual((status["pool"], status["pool_limit"], status["available"]), (9, 9, 0))
        self.assertEqual(self.registry.read_bytes(), journal)
        self.assertEqual(self.git("worktree", "list", "--porcelain"), trees)

        task = self.cli("work", "opencode", "task/new", "--compact", "--cold", "--explain")
        self.assertEqual(task["action"], "created")
        self.assertEqual(task["selection"]["reclaim"], prediction["reclaim"])
        old, = prediction["reclaim"]
        self.assertIn(old, released)
        self.assertNotIn(task["id"], before)
        self.assertNotIn("saved-", json.dumps(task["selection"]))
        after = self.slots()
        self.assertEqual(len(after), 9)
        self.assertNotIn("displaced", after.pop(task["id"]))
        before.pop(old)
        self.assertEqual(after, before)
        self.assertEqual(self.cli("check", peers[0]["lease"])["branch"], "peer-0")
        self.assertEqual(self.cli("check", task["lease"])["branch"], "task/new")
        for i in range(3):
            self.assertEqual(self.git("log", "-1", "--format=%s", f"saved-{i}"), f"saved-{i}")
        self.assertEqual(self.git("worktree", "list", "--porcelain").count("prunable "), 8)

    def test_already_pruned_and_concurrent_requests(self):
        key = self.missing()
        self.git("worktree", "prune", "--expire=now")
        self.assertFalse(Path(self.slots()[key]["gitdir"]).exists())

        def attempt(branch):
            return subprocess.run([CLI, "acquire", branch, "--owner", branch, "--fresh"],
                                  cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=30)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, ["left", "right"]))
        winner, loser = sorted(results, key=lambda result: result.returncode)
        self.assertEqual(winner.returncode, 0, winner.stderr)
        self.assertNotEqual(loser.returncode, 0)
        self.assertIn("pool full", loser.stderr)
        self.assertEqual(list(self.slots()), [json.loads(winner.stdout)["id"]])

    def test_no_partial_reclamation_after_limit_lowered(self):
        self.git("config", "twiggle.poolLimit", "2")
        first = self.missing()
        other = self.acquire("other", "--fresh")
        self.assertIn(first, self.slots())  # Room to create without recovery.
        self.git("config", "twiggle.poolLimit", "1")
        before = self.slots()
        self.acquire("over-limit", "--fresh", error="pool full")
        self.assertEqual(self.slots(), before)
        self.cli("release", other["lease"])
        self.assertEqual(self.acquire("reuse")["id"], other["id"])
        self.assertIn(first, self.slots())

    def test_failed_creation_restores_missing_records(self):
        self.git("config", "twiggle.poolLimit", "2")
        keys = {self.missing("one"), self.missing("two")}
        self.git("config", "twiggle.poolLimit", "1")
        before = self.slots()
        self.acquire("one", "--fresh", error="already exists")
        self.assertEqual(self.slots(), before)
        result = self.acquire("next", "--explain", "--fresh")
        self.assertEqual(set(result["selection"]["reclaim"]), keys)
        self.assertEqual(list(self.slots()), [result["id"]])

    def test_partial_checkout_keeps_the_pending_record_and_original_evidence(self):
        self.missing()
        before = self.slots()
        hook = self.repo / ".git/hooks/post-checkout"
        hook.write_text("#!/bin/sh\necho keep > draft\n")
        hook.chmod(0o755)
        self.acquire("partial", error="unexpected checkout")
        hook.unlink()
        pending, = self.slots().values()
        self.assertEqual(pending["pending"], "acquire")
        self.assertEqual(pending["displaced"], before)
        self.acquire("another", error="pool full")
        self.assertEqual((Path(pending["path"]) / "draft").read_text(), "keep\n")

    def test_only_real_local_branch_reachability_counts(self):
        key = self.missing()
        head = self.slots()[key]["head"]
        self.git("tag", "refs/heads/saved", head)
        self.git("update-ref", "refs/remotes/origin/saved", head)
        self.git("branch", "-D", "saved")
        descendant = self.git("commit-tree", "HEAD^{tree}", "-p", head, "-m", "advanced")
        self.git("replace", "main", descendant)
        self.assertEqual(self.git("branch", "--format=%(refname)", "--contains", head), "refs/heads/main")
        self.acquire("unsafe", error="pool full")
        self.assertIn(key, self.slots())
        self.git("replace", "-d", "main")
        self.git("branch", "renamed", descendant)
        self.assertEqual(self.acquire("safe")["action"], "created")

    def test_only_proven_missing_idle_records_qualify(self):
        key = self.missing()
        journal = self.registry.read_bytes()
        for changes in ({"owner": "peer"}, {"lease": "peer"}, {"pending": "sync"}, {"chat": "old"},
                        {"agent": {}}, {"source": "work"}, {"head": "HEAD"}, {"path": str(self.repo / "other")},
                        {"gitdir": str(self.repo / ".git")}, {"head": self.git("rev-parse", "main")}):
            with self.subTest(changes=changes):
                data = json.loads(journal)
                data["slots"][key].update(changes)
                self.registry.write_text(json.dumps(data))
                self.acquire("unsafe", "--fresh", error="pool full")
                self.assertEqual(self.slots(), data["slots"])
        self.registry.write_bytes(journal)
        for name in (f"{key}.run", f"{key}.host", f"wait-{key}.json"):
            with self.subTest(name=name), (self.home / name).open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                self.acquire("unsafe", "--fresh", error="pool full")
        hold = self.home / "holds" / key / "run-0123456789abcdef.hold"
        hold.parent.mkdir(parents=True, exist_ok=True)
        hold.touch()
        self.assertEqual(self.cli("preflight", "--json")["workspace"]["action"], "blocked")
        self.acquire("unsafe", error="pool full")
        self.assertTrue(hold.exists())
        hold.unlink()
        self.assertEqual(self.acquire("safe")["action"], "created")

    def test_linked_missing_or_untrusted_paths_and_git_locks(self):
        key = self.missing()
        slot = self.slots()[key]
        path = Path(slot["path"])
        admin = Path(slot["gitdir"])
        path.symlink_to(self.repo / "nonexistent")
        self.acquire("linked", error="pool full")
        self.assertTrue(path.is_symlink())
        path.unlink()
        parent = path.parent
        moved = parent.rename(parent.with_name("moved"))
        self.acquire("missing-parent", "--fresh", error="pool full")
        self.assertFalse(parent.exists())
        parent.symlink_to(moved)
        self.acquire("linked-parent", "--fresh", error="pool full")
        parent.unlink()
        moved.rename(parent)
        parent.chmod(0o777)
        self.acquire("unsafe-parent", "--fresh", error="pool full")
        parent.chmod(0o700)
        for marker in ("locked", "index.lock", "rebase-merge"):
            with self.subTest(marker=marker):
                (admin / marker).touch()
                self.acquire("locked", error="pool full")
                (admin / marker).unlink()
        (admin / "twiggle-id").write_text("different")
        self.acquire("changed", error="pool full")
        self.assertEqual(self.slots()[key], slot)

    def test_moved_checkout_retains_registration_and_files(self):
        task = self.acquire("saved")
        self.cli("release", task["lease"])
        moved = self.repo.parent / "relocated"
        self.git("worktree", "move", task["path"], moved)
        (moved / "draft").write_text("keep")
        self.acquire("unsafe", error="pool full")
        self.assertIn(task["id"], self.slots())
        self.assertEqual((moved / "draft").read_text(), "keep")
