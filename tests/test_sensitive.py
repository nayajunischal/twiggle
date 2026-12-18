"""Exercise private environment file retention with disposable files and homes."""

import json
import os
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_twiggle import CLI, RepoCase

sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))


class SensitiveCase(RepoCase):
    def setUp(self):
        super().setUp()
        self.home = self.repo.parent / "test home"
        self.home.mkdir()
        self.env["HOME"] = str(self.home)
        self.store = self.home / ".twiggle-backups"
        (self.repo / ".gitignore").write_text(".env\n.env.local\nlocal.key\nbuild/\n")
        self.git("commit", "-qam", "ignore environment files")


class SensitiveRelease(SensitiveCase):

    def test_two_existing_chat_tasks_back_up_independently_and_reuse_clean_slots(self):
        for key in ("TWIGGLE_SESSION", "CODEX_THREAD_ID", "OPENCODE_SESSION_ID"):
            self.env.pop(key, None)
        self.env["CLAUDE_CODE_SESSION_ID"] = str(uuid.uuid4())
        self.cli("enable")
        original = self.repo / ".env"
        original.write_text("primary")
        tasks = [self.cli("work", "claude", branch, "--parallel") for branch in ("one", "three")]
        inodes = {}
        for task in tasks:
            source = Path(task["path"]) / ".env"
            source.write_text("fixture-" + task["branch"])
            source.chmod(0o644)
            inodes[task["branch"]] = source.stat().st_ino
            self.cli("release", task["lease"], error="unapproved environment file")
        self.assertFalse(self.store.exists())
        self.cli("sensitive", "set", ".env")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda t: self.cli("release", t["lease"]), tasks))
        ids = [r["sensitive_backups"][0] for r in results]
        self.assertNotEqual(*ids)
        self.assertEqual(self.cli("status", "--json")["available"], 2)
        report = self.cli("sensitive", "list")
        self.assertEqual(report["bytes"], len("fixture-onefixture-three"))
        self.assertEqual({e["id"] for e in report["backups"]}, set(ids))
        self.assertNotIn("fixture-", json.dumps([results, report]))
        self.assertEqual(self.store.stat().st_mode & 0o777, 0o700)
        self.assertEqual(original.read_text(), "primary")
        self.assertEqual(self.cli("current", "--all")["reservations"], [])
        reused = self.acquire("next")
        self.assertIn(reused["path"], {t["path"] for t in tasks})
        self.assertFalse((Path(reused["path"]) / ".env").exists())
        self.cli("sensitive", "disable")
        self.assertEqual(self.cli("sensitive", "show")["paths"], [])
        for backup, task in zip(ids, tasks):
            restored = Path(self.cli("sensitive", "restore", backup)["path"])
            self.assertTrue(restored.is_relative_to(self.store))
            self.assertEqual(restored.stat().st_mode & 0o777, 0o600)
            self.assertEqual(restored.stat().st_ino, inodes[task["branch"]])
            self.assertEqual(restored.read_text(), "fixture-" + task["branch"])
        self.assertEqual(self.cli("sensitive", "list")["backups"], [])

    def test_automatic_releases_at_one_commit_stay_attributable(self):
        self.cli("sensitive", "set", ".env")
        tasks = {branch: self.acquire(branch) for branch in ("left", "right")}
        for branch, task in tasks.items():
            source = Path(task["path"]) / ".env"
            source.write_text(f"fixture-{branch}"[:13].ljust(13, "x"))  # Same size.
            os.utime(source, ns=(1_700_000_000_000_000_000,) * 2)  # Same modification time.

        def run(task):
            return subprocess.run([CLI, "-C", self.repo, "run", "--release-on-success", task["lease"], "--",
                                   sys.executable, "-c", "print('child output')"],
                                  env=self.env, capture_output=True, text=True, timeout=60, check=False)

        with ThreadPoolExecutor(max_workers=2) as pool:
            runs = dict(zip(tasks, pool.map(run, tasks.values())))
        for branch, result in runs.items():
            self.assertEqual((result.returncode, result.stdout), (0, "child output\n"), result.stderr)
            self.assertIn(f"private backups saved for branch '{branch}'", result.stderr)
        report = self.cli("sensitive", "list")
        by_branch = {e["branch"]: e for e in report["backups"]}
        self.assertEqual(set(by_branch), set(tasks))
        for branch, entry in by_branch.items():
            self.assertEqual(entry["workspace"], tasks[branch]["id"])
            self.assertIn(entry["id"], runs[branch].stderr)
            self.assertNotIn("fixture", json.dumps(report))
            restored = self.cli("sensitive", "restore", entry["id"])
            self.assertEqual(restored["branch"], branch)
            self.assertEqual(Path(restored["path"]).read_text(), f"fixture-{branch}"[:13].ljust(13, "x"))
        self.assertEqual(list(self.store.glob("*/*.json")), [])  # Labels leave with their backups.
        self.assertNotIn(".twiggle-backups", json.dumps(self.cli("status", "--json")))

    def test_a_failed_automatic_release_says_the_command_already_succeeded(self):
        task = self.acquire("task")
        (Path(task["path"]) / ".env").write_text("unapproved")
        result = subprocess.run([CLI, "-C", self.repo, "run", "--release-on-success", task["lease"], "--",
                                 sys.executable, "-c", "print('wrote result')"],
                                env=self.env, capture_output=True, text=True, timeout=60, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "wrote result\n")
        for text in ("the command succeeded", "Do not run it again", "twiggle release LEASE",
                     "unapproved environment file"):
            self.assertIn(text, result.stderr)
        self.cli("sensitive", "set", ".env")
        backup, = self.cli("release", task["lease"])["sensitive_backups"]
        self.assertEqual(self.cli("sensitive", "list")["backups"][0]["branch"], "task")
        self.assertEqual(self.cli("sensitive", "list")["review"], [])
        self.assertTrue(backup)

    def test_only_exact_paths_and_only_after_all_checks(self):
        task = self.acquire("task")
        root = Path(task["path"])
        self.cli("sensitive", "set", ".env", cwd=root, error="primary checkout")
        for name in ("../.env", ".env*", "app/../.env", "/.env", "local.key", "node_modules/.env"):
            self.cli("sensitive", "set", name, error="exact relative")
        self.cli("sensitive", "set", ".env")
        (root / "app").mkdir()
        secret = root / ".env"
        secret.touch()
        nested = root / "app/.env.local"
        nested.touch()
        self.cli("release", task["lease"], error="app/.env.local")
        self.assertTrue(secret.exists())
        self.cli("sensitive", "set", ".env", "app/.env.local")
        (root / "local.key").touch()
        self.cli("release", task["lease"], error="local.key")
        self.assertTrue(secret.exists() and nested.exists())
        (root / "local.key").unlink()
        (root / "build").mkdir()
        (root / "build/result").touch()
        (root / "build/.env").touch()
        self.cli("release", task["lease"], error="build/")
        self.assertTrue(secret.exists() and nested.exists())
        (root / "build/.env").unlink()
        result = self.cli("release", task["lease"])
        self.assertEqual(len(result["sensitive_backups"]), 2)
        self.assertTrue((Path(result["output_archive"]) / "build/result").exists())
        self.assertEqual({e["file"] for e in self.cli("sensitive", "list")["backups"]},
                         {".env", "app/.env.local"})

    def test_linked_sources_or_storage_and_dirty_work_block_release(self):
        self.store.symlink_to(self.repo)
        self.cli("sensitive", "set", ".env", error="owner-only")
        self.store.unlink()
        self.cli("sensitive", "set", ".env")
        task = self.acquire("task")
        root = Path(task["path"])
        source = root / ".env"
        source.symlink_to(self.repo / "README")
        self.cli("release", task["lease"], error="without links")
        source.unlink()
        os.link(self.repo / "README", source)
        self.cli("release", task["lease"], error="without links")
        source.unlink()
        source.touch()
        (root / "README").write_text("draft")
        self.cli("release", task["lease"], error="changes")
        self.assertTrue(source.exists())
        self.assertEqual(self.cli("sensitive", "list")["backups"], [])

    def test_policy_never_authorizes_gc_reuse_or_borrowed_checkout_moves(self):
        self.cli("sensitive", "set", ".env")
        original = self.repo / ".env"
        original.touch()
        borrowed = self.acquire("borrowed", "--handoff")
        self.cli("release", borrowed["lease"])
        self.assertTrue(original.exists())
        task = self.acquire("task")
        self.cli("release", task["lease"])
        late = Path(task["path"]) / ".env"
        late.touch()
        self.cli("gc", "--remove", task["id"], error="ignored files")
        self.assertNotEqual(self.acquire("other")["id"], task["id"])
        self.assertTrue(late.exists())
        self.assertEqual(self.cli("sensitive", "list")["backups"], [])

    def test_deletion_is_scoped_confirmed_and_rejects_tampering(self):
        self.cli("sensitive", "set", ".env")
        ids = []
        for name in ("one", "two"):
            task = self.acquire(name)
            (Path(task["path"]) / ".env").touch()
            ids.extend(self.cli("release", task["lease"])["sensitive_backups"])
        self.cli("sensitive", "delete", "../", "--confirm", "../", error="exact ID")
        self.cli("sensitive", "delete", ids[0], "--confirm", ids[1], error="repeat")
        self.assertEqual(len(self.cli("sensitive", "list")["backups"]), 2)
        self.cli("sensitive", "delete", ids[0], "--confirm", ids[0])
        remaining = self.cli("sensitive", "list")["backups"]
        self.assertEqual([e["id"] for e in remaining], ids[1:])
        payload = next(self.store.glob(f"*/{ids[1]}/.env"))
        payload.write_text("modified")
        self.cli("sensitive", "delete", ids[1], "--confirm", ids[1], error="changed")
        self.assertEqual(self.cli("sensitive", "list")["review"], ids[1:])
        self.assertTrue(payload.exists())


class SensitiveFaults(SensitiveCase):
    """Faults injected in-process; retry and recovery go through the CLI."""

    def preserve(self, task, files):
        import registry
        import sensitive

        root = Path(task["path"])
        head = self.git("rev-parse", "HEAD", cwd=root)
        with patch.dict(os.environ, {"HOME": str(self.home)}):
            return sensitive.preserve(registry.Registry(str(self.repo)), root, [Path(f) for f in files], head,
                                      origin={"branch": task["branch"], "workspace": task["id"]})

    def test_a_failed_permission_change_leaves_the_file_where_release_can_retry(self):
        import sensitive

        self.cli("sensitive", "set", ".env")
        task = self.acquire("task")
        source = Path(task["path"]) / ".env"
        source.write_text("original fixture")
        source.chmod(0o644)
        inode = source.stat().st_ino
        denied = PermissionError(1, "Operation not permitted")
        with patch.object(sensitive.os, "fchmod", side_effect=denied), self.assertRaises(PermissionError):
            self.preserve(task, [".env"])
        self.assertEqual(source.read_text(), "original fixture")  # Nothing moved.
        self.assertEqual(self.cli("sensitive", "list"), {"backups": [], "review": [], "bytes": 0,
                                                          "allocated_bytes": 0})
        backup, = self.cli("release", task["lease"])["sensitive_backups"]
        restored = Path(self.cli("sensitive", "restore", backup)["path"])
        self.assertEqual((restored.read_text(), restored.stat().st_ino), ("original fixture", inode))
        self.assertEqual(restored.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.cli("sensitive", "list")["review"], [])

    def test_a_partial_release_names_its_backups_and_leaves_no_empty_entry(self):
        import sensitive

        self.cli("sensitive", "set", ".env", "app/.env.local")
        task = self.acquire("task")
        root = Path(task["path"])
        (root / "app").mkdir()
        (root / ".env").write_text("root fixture")
        (root / "app/.env.local").write_text("nested fixture")
        real_rename = Path.rename

        def stuck(self_, target):
            if self_.name == ".env.local":
                raise PermissionError(13, "Permission denied", str(target))
            return real_rename(self_, target)

        with patch.object(sensitive.Path, "rename", stuck), self.assertRaises(sensitive.Refused) as caught:
            self.preserve(task, [".env", "app/.env.local"])
        report = self.cli("sensitive", "list")
        first, = [e["id"] for e in report["backups"]]
        self.assertIn(f"1 of 2 approved files already moved to private backups ({first})", str(caught.exception))
        self.assertIn("twiggle sensitive list", str(caught.exception))
        self.assertEqual(report["review"], [])  # The failed destination was removed.
        self.assertFalse((root / ".env").exists())
        self.assertEqual((root / "app/.env.local").read_text(), "nested fixture")
        second, = self.cli("release", task["lease"])["sensitive_backups"]
        report = self.cli("sensitive", "list")
        self.assertEqual(({e["id"] for e in report["backups"]}, report["review"]), ({first, second}, []))
        contents = {Path(self.cli("sensitive", "restore", backup)["path"]).read_text() for backup in (first, second)}
        self.assertEqual(contents, {"root fixture", "nested fixture"})
        self.assertEqual(self.cli("sensitive", "list"), {"backups": [], "review": [], "bytes": 0,
                                                          "allocated_bytes": 0})

    def manage(self, *args, **kwargs):
        import registry
        import sensitive

        operation, backup = args
        namespace = SimpleNamespace(operation=operation, id=backup, confirm=kwargs.get("confirm"), paths=None)
        with patch.dict(os.environ, {"HOME": str(self.home)}):
            return sensitive.manage(registry.Registry(str(self.repo)), namespace)

    def test_a_failed_label_write_leaves_no_empty_entry(self):
        import sensitive

        self.cli("sensitive", "set", ".env", "app/.env.local")
        task = self.acquire("task")
        root = Path(task["path"])
        (root / "app").mkdir()
        (root / ".env").write_text("root fixture")
        (root / "app/.env.local").write_text("nested fixture")
        real_label, calls = sensitive.write_label, []

        def full_on_second(folder, data):
            calls.append(folder)
            if len(calls) == 2:  # app/.env.local: its app/ folder is not created yet.
                raise OSError(28, "No space left on device")
            return real_label(folder, data)

        with patch.object(sensitive, "write_label", full_on_second), self.assertRaises(sensitive.Refused):
            self.preserve(task, [".env", "app/.env.local"])
        self.assertFalse(calls[1].exists())
        self.assertEqual(self.cli("sensitive", "list")["review"], [])
        self.assertEqual((root / "app/.env.local").read_text(), "nested fixture")
        self.cli("release", task["lease"])
        report = self.cli("sensitive", "list")
        self.assertEqual((len(report["backups"]), report["review"]), (2, []))
        self.assertEqual(len(list(self.store.glob("*/*.json"))), 2)  # One label per backup, no orphan.

    def test_restore_and_delete_report_what_happened_when_tidying_fails(self):
        self.cli("sensitive", "set", "app/.env")
        ids = {}
        for name in ("kept", "removed", "emptied"):
            task = self.acquire(name)
            (Path(task["path"]) / "app").mkdir(exist_ok=True)
            (Path(task["path"]) / "app/.env").write_text(f"fixture {name}")
            ids[name], = self.cli("release", task["lease"])["sensitive_backups"]
        real_unlink, real_rmdir = Path.unlink, Path.rmdir

        def no_label(self_, *args, **kwargs):
            if self_.suffix == ".json":
                raise PermissionError(1, "Operation not permitted")
            return real_unlink(self_, *args, **kwargs)

        def no_rmdir(self_):
            if self_.name == "app":
                raise PermissionError(1, "Operation not permitted")
            return real_rmdir(self_)

        with patch.object(Path, "unlink", no_label):
            restored = self.manage("restore", ids["kept"])
        self.assertEqual(Path(restored["path"]).read_text(), "fixture kept")
        self.assertEqual(restored["branch"], "kept")
        self.assertIn(f"{ids['kept']}.json", restored["cleanup_warning"])
        with patch.object(Path, "unlink", no_label):
            deleted = self.manage("delete", ids["removed"], confirm=ids["removed"])
        self.assertEqual(deleted["deleted"], ids["removed"])
        self.assertIn(f"{ids['removed']}.json", deleted["cleanup_warning"])
        with patch.object(Path, "rmdir", no_rmdir):
            deleted = self.manage("delete", ids["emptied"], confirm=ids["emptied"])
        self.assertEqual(deleted["deleted"], ids["emptied"])
        self.assertIn("app (Operation not permitted)", deleted["cleanup_warning"])
        self.assertFalse(list(self.store.glob(f"*/{ids['emptied']}/app/.env")))  # The payload is gone.
        report = self.cli("sensitive", "list")
        self.assertEqual(report["backups"], [])
