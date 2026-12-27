"""Exercise sensitive file retention with disposable files and homes."""

import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, redirect_stderr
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
        # In-process calls read the same private policy as the CLI.
        state = patch.dict(os.environ, XDG_STATE_HOME=self.env["XDG_STATE_HOME"])
        state.start()
        self.addCleanup(state.stop)
        self.store = self.home / ".twiggle-backups"
        (self.repo / ".gitignore").write_text(".env\n.env.local\nlocal.key\nbuild/\n")
        self.git("commit", "-qam", "ignore environment files")


class SensitiveCopies(SensitiveCase):
    """`sensitive copy`: a new task gets its own copy of files Git ignores."""

    def test_a_task_gets_a_copy_and_only_a_changed_one_is_backed_up(self):
        for name in (".env", ".env.local"):
            (self.repo / name).write_text(f"{name} fixture")
        self.assertNotIn("copied", self.acquire("before"))
        policy = self.cli("sensitive", "copy", "--", ".env", ".env.local")
        self.assertEqual((policy["paths"], policy["copies"]), ([".env", ".env.local"],) * 2)
        task = self.acquire("one")
        root = Path(task["path"])
        self.assertEqual(task["copied"], [".env", ".env.local"])
        self.assertEqual((root / ".env").read_text(), ".env fixture")
        self.assertEqual((root / ".env").stat().st_mode & 0o777, 0o600)
        self.assertNotIn("fixture", json.dumps(task))
        (root / ".env.local").write_text("changed by the task")
        self.assertEqual(len(self.cli("release", task["lease"])["sensitive_backups"]), 1)
        saved, = self.cli("sensitive", "list")["backups"]
        self.assertEqual(saved["file"], ".env.local")
        self.assertFalse((root / ".env").exists() or (root / ".env.local").exists())
        self.assertEqual((self.repo / ".env").read_text(), ".env fixture")
        (self.repo / ".env").write_text("rotated")
        again = self.acquire("two")
        self.assertEqual((again["id"], (root / ".env").read_text()), (task["id"], "rotated"))
        self.assertNotIn("copies", self.cli("sensitive", "disable"))
        self.assertNotIn("copied", self.acquire("three"))

    def test_a_copy_that_cannot_be_made_is_reported_and_the_task_still_starts(self):
        self.git("switch", "-qc", "older")
        (self.repo / ".gitignore").write_text("local.key\n")
        self.git("commit", "-qam", "before the ignore rule")
        self.git("switch", "-q", "main")
        self.cli("sensitive", "copy", "--", ".env", error="no such file in the primary checkout: '.env'")
        (self.repo / ".env").write_text("fixture")
        self.cli("sensitive", "copy", "--", ".env")
        old = self.acquire("old", "--base", "older")
        self.assertEqual(old["not_copied"], {".env": "Git does not ignore it in this task's commit"})
        self.assertFalse((Path(old["path"]) / ".env").exists())
        (self.repo / ".env").unlink()
        os.symlink("/etc/hostname", self.repo / ".env")
        self.assertIn("linked", self.acquire("linked")["not_copied"][".env"])


class SensitiveRelease(SensitiveCase):

    def test_one_suggestion_for_credentials_and_explicit_approval_for_custom_files(self):
        directory = "my team's $app"
        known = [".env", f"{directory}/client_secret.json", f"{directory}/server.key"]
        custom = ["production-config.json", "my-google-oauth.json", "company-auth.dat", "no-extension",
                  "--local", "company,service:prod"]
        (self.repo / ".gitignore").write_text(".env\nclient_secret.json\nserver.key\n" + "\n".join(custom) + "\n")
        self.git("commit", "-qam", "ignore private files")
        for branch in ("first", "later"):
            task = self.acquire(branch)
            root = Path(task["path"])
            (root / directory).mkdir(exist_ok=True)
            for path in known + custom:
                (root / path).write_bytes(b"\x00private fixture\xff")
            if branch == "first":
                blocked = subprocess.run([CLI, "-C", self.repo, "release", task["lease"]], env=self.env,
                                         text=True, capture_output=True, timeout=30)
                self.assertNotEqual(blocked.returncode, 0)
                self.assertNotIn("private fixture", blocked.stdout + blocked.stderr)
                self.assertNotIn(task["lease"], blocked.stderr)
                command, = [line for line in blocked.stderr.splitlines() if line.startswith("twiggle sensitive add")]
                self.assertEqual(shlex.split(command), ["twiggle", "sensitive", "add", "--", *known])
                for path in custom:
                    self.assertIn(path, blocked.stderr)
                self.assertFalse(self.store.exists())
                self.assertEqual(self.cli("sensitive", "show")["paths"], [])
                self.cli(*shlex.split(command)[1:])
                self.cli("release", task["lease"], error="Other ignored files")
                self.assertTrue(all((root / path).exists() for path in known + custom))
                self.cli("sensitive", "add", "--", *custom)
            result = self.cli("release", task["lease"])
            self.assertEqual(len(result["sensitive_backups"]), len(known + custom))
            self.assertTrue(all(not (root / path).exists() for path in known + custom))
        self.cli("sensitive", "disable")
        report = self.cli("sensitive", "list")
        self.assertEqual(report["review"], [])
        self.assertEqual(len(report["backups"]), 2 * len(known + custom))
        entry = next(row for row in report["backups"] if row["file"] == "company-auth.dat")
        restored = Path(self.cli("sensitive", "restore", entry["id"])["path"])
        self.assertEqual(restored.read_bytes(), b"\x00private fixture\xff")

    def test_approved_custom_file_cannot_be_archived_when_the_parent_becomes_ignored(self):
        self.cli("sensitive", "add", "build/config.dat", ".env")
        task = self.acquire("custom")
        root = Path(task["path"])
        (root / "build").mkdir()
        file = root / "build/config.dat"
        file.touch()
        (root / ".env").touch()
        self.cli("release", task["lease"], error="whole ignored output directory")
        self.assertTrue(file.exists())
        self.assertTrue((root / ".env").exists())
        self.assertEqual(self.cli("sensitive", "list")["backups"], [])

    def test_late_custom_file_in_an_archive_is_reported(self):
        import artifacts
        import registry
        import releasing

        self.cli("sensitive", "add", "build/custom.dat")
        task = self.acquire("late")
        root = Path(task["path"])
        (root / "build").mkdir()
        (root / "build/result").touch()
        rename = artifacts.safepath.rename_at

        def add_before_rename(*args):
            (root / "build/custom.dat").touch()
            rename(*args)

        with patch.object(artifacts.safepath, "rename_at", add_before_rename), redirect_stderr(io.StringIO()):
            result = releasing.release(registry.Registry(str(self.repo)), task["lease"])
        self.assertIn("approved sensitive file", result["output_archive_warning"])
        self.assertTrue((Path(result["output_archive"]) / "build/custom.dat").is_file())

    def test_custom_approval_does_not_move_files_committed_on_a_task_branch(self):
        self.cli("sensitive", "add", "custom.dat")
        task = self.acquire("tracked")
        root = Path(task["path"])
        (root / "custom.dat").write_text("tracked")
        self.git("add", "custom.dat", cwd=root)
        self.git("commit", "-qm", "record file", cwd=root)
        self.assertNotIn("sensitive_backups", self.cli("release", task["lease"]))
        self.assertEqual(self.git("show", "tracked:custom.dat"), "tracked")
        self.assertEqual(self.cli("sensitive", "list")["backups"], [])

    def test_existing_task_can_add_one_credential_path_without_replacing_env_approval(self):
        relative = "backend/example/api/client_secret.json"
        (self.repo / ".gitignore").write_text(".env\nclient_secret.json\n")
        self.git("commit", "-qam", "ignore local credentials")
        self.cli("sensitive", "set", ".env")
        task = self.acquire("oauth")
        root = Path(task["path"])
        source = root / relative
        source.parent.mkdir(parents=True)
        source.write_bytes(b"private fixture\xff")  # No parsing or reserialization.
        source.chmod(0o644)
        inode = source.stat().st_ino
        (root / ".env").write_text("also private")
        self.cli("release", task["lease"], error="unapproved credential file")
        self.cli("sensitive", "add", relative, cwd=root, error="primary checkout")
        self.cli("sensitive", "add", "other/client_secret.json")
        self.cli("release", task["lease"], error=relative)
        self.assertTrue((root / ".env").is_file())
        self.assertEqual(source.stat().st_mode & 0o777, 0o644)
        self.assertEqual(self.cli("sensitive", "list")["backups"], [])
        expected = [".env", relative, "other/client_secret.json"]
        self.assertEqual(self.cli("sensitive", "add", relative, ".env")["paths"], expected)
        self.assertEqual(self.cli("sensitive", "add", relative)["paths"], expected)
        result = self.cli("release", task["lease"])
        report = self.cli("sensitive", "list")
        self.assertNotIn("private fixture", json.dumps([result, report]))
        self.assertEqual(report["review"], [])
        backups = {row["file"]: row["id"] for row in report["backups"]}
        self.assertEqual(set(backups), {".env", relative})
        self.assertEqual(set(result["sensitive_backups"]), set(backups.values()))
        reused = self.acquire("next")
        self.assertEqual(reused["path"], task["path"])
        self.assertFalse(source.exists())
        self.cli("sensitive", "disable")
        restored = Path(self.cli("sensitive", "restore", backups[relative])["path"])
        self.assertTrue(restored.is_relative_to(self.store))
        self.assertEqual(restored.stat().st_ino, inode)
        self.assertEqual(restored.stat().st_mode & 0o777, 0o600)
        self.assertEqual(restored.read_bytes(), b"private fixture\xff")
        self.assertFalse(source.exists())

    def test_key_and_json_links_block_all_moves_and_unignored_files_still_block_release(self):
        self.cli("sensitive", "add", "local.key", "credentials.json")
        task = self.acquire("credentials")
        root = Path(task["path"])
        source = root / "local.key"
        source.write_bytes(b"\x00fixture")
        other = root / "credentials.json"
        other.touch()
        self.cli("release", task["lease"], error="changes")
        other.unlink()
        self.assertTrue(source.is_file())
        source.unlink()
        source.symlink_to(self.repo / "README")
        self.cli("release", task["lease"], error="without links")
        source.unlink()
        os.link(self.repo / "README", source)
        self.cli("release", task["lease"], error="without links")
        source.unlink()
        source.write_bytes(b"\x00fixture")
        backup, = self.cli("release", task["lease"])["sensitive_backups"]
        self.assertEqual(self.cli("sensitive", "list")["backups"][0]["file"], "local.key")
        self.cli("sensitive", "delete", backup, "--confirm", backup)
        self.assertEqual(self.cli("sensitive", "list")["backups"], [])

    @unittest.skipUnless(shutil.which("gpg"), "encrypted export requires GnuPG")
    def test_encrypted_export_requires_full_local_fingerprint_and_preserves_original(self):
        with tempfile.TemporaryDirectory() as keys:
            self.env["GNUPGHOME"] = keys

            def gpg(*args):
                return subprocess.check_output(["gpg", "--no-options", "--batch", *args], env=self.env,
                                               stderr=subprocess.DEVNULL, timeout=30)

            custom = "app/config/company-auth.dat"
            (self.repo / ".gitignore").write_text(".env\ncompany-auth.dat\n")
            self.git("commit", "-qam", "ignore custom credential")
            self.cli("sensitive", "set", "app/config/.env", custom)
            task = self.acquire("export")
            source = Path(task["path"]) / custom
            source.parent.mkdir(parents=True)
            source.write_bytes(b"\x00private fixture\xff")
            source.with_name(".env").write_bytes(b"private fixture\n")
            self.cli("release", task["lease"])
            backups = self.cli("sensitive", "list")["backups"]
            self.assertEqual({b["file"] for b in backups}, {"app/config/.env", custom})
            backup = backups[0]["id"]
            args = ("sensitive", "export", backup, "--recipient")
            self.cli(*args, "short", error="full verified")
            self.cli(*args, "1" * 40, error="GPG export failed")
            self.assertFalse(list(self.store.glob("export-*")))
            gpg("--pinentry-mode", "loopback", "--passphrase", "", "--quick-gen-key",
                "Fixture <fixture@example.org>", "rsa2048", "encr", "1d")
            fingerprint = next(row.split(":")[9] for row in gpg("--with-colons", "--list-keys").decode().splitlines()
                               if row.startswith("fpr:"))
            for entry in backups:
                result = self.cli("sensitive", "export", entry["id"], "--recipient", fingerprint)
                self.assertTrue(result["plaintext_retained"])
                output = Path(result["path"])
                self.assertEqual(output.stat().st_mode & 0o777, 0o600)
                self.assertNotIn(b"private fixture", output.read_bytes())
                restored = Path(self.cli("sensitive", "restore", entry["id"])["path"])
                self.assertEqual(restored.parent.parent.stat().st_mode & 0o777, 0o700)
                self.assertEqual(gpg("--decrypt", output), restored.read_bytes())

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
        for name in ("../.env", ".env*", "app/../.env", "/.env", "local/", "node_modules/.env"):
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

    def test_backups_survive_a_new_device_number_and_older_ids_still_work(self):
        import sensitive

        self.cli("sensitive", "set", ".env")
        task = self.acquire("one")
        (Path(task["path"]) / ".env").write_text("SECRET=1")
        [ident] = self.cli("release", task["lease"])["sensitive_backups"]
        payload = next(self.store.glob(f"*/{ident}/.env"))
        info = payload.stat()
        self.assertEqual(ident[-16:], sensitive.stamp(".env", info))
        # Up to 0.1.0b3 the ID included the device number of the day.
        for device in (os.makedev(259, 3), os.makedev(0, 41), os.makedev(8, 1)):
            older = ident[:-16] + sensitive.stamp(".env", info, device)
            folder = next(self.store.glob(f"*/{ident}"))
            os.rename(folder, folder.with_name(older))
            os.rename(folder.with_name(ident + ".json"), folder.with_name(older + ".json"))
            ident = older
            self.assertEqual([e["id"] for e in self.cli("sensitive", "list")["backups"]], [ident])
        payload = next(self.store.glob(f"*/{ident}/.env"))
        payload.write_text("SECRET=2")
        self.assertEqual(self.cli("sensitive", "list")["review"], [ident])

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


class SensitivePrune(SensitiveCase):
    """Old backups go only when their owner asks, by recorded release time."""

    def backup(self, branch, released_days_ago=None, label=True):
        task = self.acquire(branch)
        (Path(task["path"]) / ".env").write_text("fixture-" + branch)
        backup, = self.cli("release", task["lease"])["sensitive_backups"]
        label_file = next(self.store.glob(f"*/{backup}.json"))
        if not label:
            label_file.unlink()  # As backups made before labels existed.
        elif released_days_ago:
            data = json.loads(label_file.read_text())
            data["released"] = int(time.time()) - released_days_ago * 86400
            label_file.write_text(json.dumps(data))
        return backup

    def test_prune_previews_then_deletes_only_labelled_old_backups(self):
        self.cli("sensitive", "set", ".env")
        old = self.backup("old", released_days_ago=40)
        recent = self.backup("recent", released_days_ago=2)
        unlabelled = self.backup("unknown", label=False)
        changed = self.backup("changed", released_days_ago=40)
        next(self.store.glob(f"*/{changed}/.env")).write_text("modified")  # In review: never pruned.
        preview = self.cli("sensitive", "prune", "--older-than", "30")
        self.assertTrue(preview["dry_run"])
        self.assertEqual([b["id"] for b in preview["backups"]], [old])
        self.assertEqual(preview["backups"][0]["branch"], "old")
        self.assertEqual((preview["kept"], preview["bytes"]), (2, len("fixture-old")))
        self.assertNotIn("fixture-", json.dumps(preview))
        self.assertEqual(len(self.cli("sensitive", "list")["backups"]), 3)  # A preview changes nothing.
        self.cli("sensitive", "prune", "--older-than", "-1", error="whole number of days")
        result = self.cli("sensitive", "prune", "--older-than", "30", "--apply")
        self.assertEqual((result["deleted"], result["skipped"]), ([old], []))
        report = self.cli("sensitive", "list")
        self.assertEqual(sorted(e["id"] for e in report["backups"]), sorted([recent, unlabelled]))
        self.assertEqual(report["review"], [changed])
        self.assertEqual(list(self.store.glob(f"*/{old}*")), [])

    def test_a_label_changed_during_prune_keeps_the_backup(self):
        import registry
        import sensitive

        self.cli("sensitive", "set", ".env")
        corrected = self.backup("corrected", released_days_ago=40)
        removed = self.backup("removed", released_days_ago=40)
        real_entry, seen = sensitive.entry, set()

        def entry(folder):
            if folder.name in seen:  # The second read, just before deletion.
                label = sensitive.label_path(folder)
                if folder.name == corrected:
                    data = json.loads(label.read_text())
                    data["released"] = int(time.time())
                    label.write_text(json.dumps(data))
                else:
                    label.unlink()
            seen.add(folder.name)
            return real_entry(folder)

        args = SimpleNamespace(operation="prune", older_than=30, apply=True)
        with patch.object(sensitive, "entry", entry), patch.dict(os.environ, {"HOME": str(self.home)}):
            result = sensitive.manage(registry.Registry(str(self.repo)), args)
        self.assertEqual(result["deleted"], [])
        self.assertEqual(sorted(s["id"] for s in result["skipped"]), sorted([corrected, removed]))
        self.assertTrue(all("release record" in s["reason"] for s in result["skipped"]))
        self.assertEqual(len(self.cli("sensitive", "list")["backups"]), 2)

    def test_prune_with_apply_needs_the_primary_checkout(self):
        self.cli("sensitive", "set", ".env")
        self.backup("old", released_days_ago=40)
        task = self.acquire("elsewhere")
        self.cli("sensitive", "prune", "--older-than", "30", cwd=task["path"])
        self.cli("sensitive", "prune", "--older-than", "30", "--apply", cwd=task["path"], error="primary checkout")
        self.assertEqual(len(self.cli("sensitive", "list")["backups"]), 1)


class SensitivePolicy(SensitiveCase):
    """The approved list is kept outside .git, where agents can write."""

    def test_supported_credentials_and_rejected_additions(self):
        from discovery import sensitive_name

        paths = ["client_secret_123-abc.apps.googleusercontent.com.json", "api/client-secrets.json",
                 "service_account.json", "service-account-prod.json", "credentials.json",
                 "secrets.local.yaml", "secrets.yml", ".secrets.toml", "token.json", ".netrc",
                 ".pypirc", ".npmrc", "id_ed25519", "id_rsa", "id_ecdsa", "tls/server.pem",
                 "private.key", "bundle.p12", "signing.pfx"]
        for path in paths:
            self.assertTrue(sensitive_name(Path(path).name), path)
        self.assertEqual(self.cli("sensitive", "add", *paths)["paths"], sorted(paths))
        for bad in ("*.json", "api/*/credentials.json", "/private.key", ".git/credentials.json",
                    "app/../secrets.yml", "node_modules/client_secret.json", ".venv/client_secret.json",
                    "C:/private", "a\\file", "a//file", ".GiT/objects/file", "app/.NEXT/other", "a\nfile"):
            with self.subTest(bad=bad):
                self.cli("sensitive", "add", ".env", bad, error="exact relative")
        self.assertEqual(self.cli("sensitive", "show")["paths"], sorted(paths))
        self.assertEqual(self.cli("sensitive", "set", ".env")["paths"], [".env"])

    def test_primary_approval_rejects_unsafe_files_as_a_batch(self):
        (self.repo / "untracked").touch()
        (self.repo / "build").mkdir()
        (self.repo / "build/hidden.dat").touch()
        (self.repo / "folder").mkdir()
        (self.repo / "link").symlink_to(self.repo / "folder")
        (self.repo / "local.key").symlink_to(self.repo / "README")
        os.mkfifo(self.repo / "pipe")
        self.cli("sensitive", "add", ".env")
        for path, error in (("package.json", "tracked"), ("untracked", "non-ignored"),
                            ("build/hidden.dat", "whole ignored directory"),
                            ("folder", "regular"), ("local.key", "without links"),
                            ("link/new.dat", "linked"), ("pipe", "regular")):
            with self.subTest(path=path):
                self.cli("sensitive", "add", "safe.dat", path, error=error)
        self.assertEqual(self.cli("sensitive", "show")["paths"], [".env"])

    def test_existing_ignored_file_and_task_only_path_can_be_approved_together(self):
        (self.repo / "config").mkdir()
        primary = self.repo / "config/local.key"
        primary.write_bytes(b"primary fixture")
        paths = ["config/local.key", "task-only.dat"]
        self.assertEqual(self.cli("sensitive", "add", *paths)["paths"], paths)
        self.assertEqual(primary.read_bytes(), b"primary fixture")
        (self.repo / "package.json").unlink()
        self.cli("sensitive", "add", "package.json", error="tracked file")
        self.assertEqual(self.cli("sensitive", "show")["paths"], paths)

    def test_add_respects_total_limit_and_does_not_adopt_a_shared_policy(self):
        self.legacy([".env"])
        paths = [f"service{i}/client_secret.json" for i in range(64)]
        self.assertEqual(self.cli("sensitive", "add", *paths)["paths"], sorted(paths))
        self.assertEqual(self.cli("sensitive", "add", paths[0])["paths"], sorted(paths))
        self.cli("sensitive", "add", ".env", error="64 exact")
        self.assertEqual(self.cli("sensitive", "show")["paths"], sorted(paths))

    def legacy(self, paths, vault="0" * 32):
        file = self.repo / ".git/twiggle/sensitive.json"
        file.parent.mkdir(exist_ok=True)
        file.write_text(json.dumps({"vault": vault, "paths": paths}))
        file.chmod(0o600)
        return file

    def policies(self):
        return list((Path(self.env["XDG_STATE_HOME"]) / "twiggle/sensitive-policies").glob("*.json"))

    def test_a_list_written_into_the_git_folder_approves_nothing(self):
        planted = self.legacy([".env"])
        task = self.acquire("task")
        (Path(task["path"]) / ".env").write_text("task fixture")
        self.cli("release", task["lease"], error="older version's list is no longer used")
        self.assertFalse(self.store.exists())
        shown = self.cli("sensitive", "show")
        self.assertEqual((shown["paths"], shown["previous_paths"]), ([], [".env"]))
        self.assertIn("not used", shown["note"])
        self.assertTrue(planted.exists())  # Kept for review until a decision is made.
        self.assertEqual(self.policies(), [])

    def test_set_stores_a_private_policy_and_keeps_older_backups(self):
        self.cli("sensitive", "set", ".env")
        task = self.acquire("task")
        (Path(task["path"]) / ".env").write_text("task fixture")
        backup, = self.cli("release", task["lease"])["sensitive_backups"]
        policy, = self.policies()
        vault = json.loads(policy.read_text())["vault"]
        self.assertEqual(policy.stat().st_mode & 0o777, 0o600)
        self.assertEqual(policy.parent.stat().st_mode & 0o777, 0o700)
        # As an older version left it: the list in .git, the backups private.
        policy.rename(self.repo / ".git/twiggle/sensitive.json")
        self.assertEqual([e["id"] for e in self.cli("sensitive", "list")["backups"]], [backup])
        self.assertEqual(self.cli("sensitive", "show")["previous_paths"], [".env"])
        self.cli("sensitive", "set", ".env")
        self.assertFalse((self.repo / ".git/twiggle/sensitive.json").exists())
        self.assertEqual(json.loads(self.policies()[0].read_text())["vault"], vault)
        self.assertEqual([e["id"] for e in self.cli("sensitive", "list")["backups"]], [backup])
        self.assertNotIn("previous_paths", self.cli("sensitive", "show"))

    def test_a_list_planted_after_set_changes_nothing(self):
        self.cli("sensitive", "set", ".env")
        planted = self.legacy([".env", ".env.local"])
        task = self.acquire("task")
        (Path(task["path"]) / ".env.local").write_text("task fixture")
        self.cli("release", task["lease"], error="unapproved environment file: '.env.local'")
        self.assertEqual(self.cli("sensitive", "show"), {"scope": "clone", "paths": [".env"]})
        self.cli("sensitive", "list")
        self.assertFalse(planted.exists())

    def test_disable_retires_a_list_awaiting_review(self):
        planted = self.legacy([".env"])
        self.assertEqual(self.cli("sensitive", "disable"), {"scope": "clone", "paths": []})
        self.assertFalse(planted.exists())
        self.assertEqual(json.loads(self.policies()[0].read_text())["paths"], [])

    def test_a_linked_policy_folder_is_refused(self):
        state = Path(self.env["XDG_STATE_HOME"]) / "twiggle"
        state.mkdir(parents=True, mode=0o700)
        elsewhere = self.repo.parent / "elsewhere"
        elsewhere.mkdir(mode=0o700)
        (state / "sensitive-policies").symlink_to(elsewhere)
        self.cli("sensitive", "set", ".env", error="unsafe sensitive file policy folder")
        self.assertEqual(list(elsewhere.iterdir()), [])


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
        import safepath

        real_rename = safepath.rename_at

        def stuck(src_fd, name, dst_fd, target):
            if name == ".env.local":
                raise PermissionError(13, "Permission denied", target)
            return real_rename(src_fd, name, dst_fd, target)

        with patch.object(safepath, "rename_at", stuck), self.assertRaises(sensitive.Refused) as caught:
            self.preserve(task, [".env", "app/.env.local"])
        report = self.cli("sensitive", "list")
        first, = [e["id"] for e in report["backups"]]
        message = str(caught.exception)
        self.assertTrue(message.startswith(f"Already done: 1 of 2 approved files moved to private backups ({first})"))
        self.assertIn("\nThen failed: could not back up 'app/.env.local'", message)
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

    def test_a_failed_rollback_keeps_the_backup_receipt(self):
        """A disk that stays full from the second backup label onwards: the
        release cannot even clear its own transition record. The error still
        names every backup made and never advises a retry that is refused."""
        import errno

        import registry
        import releasing
        import sensitive
        from outcome import Partial

        self.cli("sensitive", "set", ".env", "app/.env.local")
        real_label, real_save, real_git = sensitive.write_label, registry.Registry.save, releasing.git
        state = {}

        def disk_full():
            raise OSError(errno.ENOSPC, "No space left on device")

        def label(folder, data):
            state["labels"] += 1
            if state["case"] != "switch" and state["labels"] == 2:
                state["full"] = True
            return disk_full() if state["full"] else real_label(folder, data)

        def save(self_):
            return disk_full() if state["full"] else real_save(self_)

        def git(path, *args):
            if args[:1] == ("switch",):
                state["full"] = True
                raise sensitive.Refused("switch failed")
            return real_git(path, *args)

        for case in ("manual", "automatic", "switch"):
            with self.subTest(case):
                task = self.acquire(f"full-{case}")
                root = Path(task["path"])
                (root / "app").mkdir()
                (root / ".env").write_text("root fixture")
                (root / "app/.env.local").write_text("nested fixture")
                state.update(case=case, labels=0, full=False)
                with ExitStack() as stack:
                    for context in (patch.object(sensitive, "write_label", label),
                                    patch.object(registry.Registry, "save", save), patch.object(releasing, "git", git),
                                    patch.dict(os.environ, {"HOME": str(self.home)}), redirect_stderr(io.StringIO())):
                        stack.enter_context(context)
                    caught = stack.enter_context(self.assertRaises(Partial))
                    reg = registry.Registry(str(self.repo))
                    if case == "automatic":
                        releasing.automatic_release(reg, task["lease"], "the command succeeded")
                    else:
                        releasing.release(reg, task["lease"])
                error, message = caught.exception, str(caught.exception)
                mine = [e for e in self.cli("sensitive", "list")["backups"] if e.get("branch") == task["branch"]]
                self.assertEqual(len(mine), 2 if case == "switch" else 1)
                self.assertTrue(message.startswith("Already done: "), message)
                for entry in mine:
                    self.assertIn(entry["id"], message.split("\n")[0])
                self.assertFalse(error.retryable)
                self.assertIn("Do not retry release yet", message)
                self.assertNotIn("Retry twiggle release", message)
                if case == "switch":
                    self.assertIn("switch failed; then Twiggle could not clear the transition record "
                                  "(No space left on device)", message)
                else:
                    self.assertIn("could not back up 'app/.env.local'", message)
                    self.assertIn("then Twiggle could not clear the release in progress (No space left on device)",
                                  message)
                if case == "automatic":
                    self.assertIn("the command succeeded; the workspace stays reserved", message)
                    self.assertIn("Do not run it again.", message)
                    self.assertNotIn("retry only", message)
                self.cli("release", task["lease"], error="interrupted transition")  # The advice was right.
                for entry in mine:  # And every backup it named comes back.
                    expected = "root fixture" if entry["file"] == ".env" else "nested fixture"
                    self.assertEqual(Path(self.cli("sensitive", "restore", entry["id"])["path"]).read_text(), expected)

    def manage(self, *args, **kwargs):
        import registry
        import sensitive

        operation, backup = args
        namespace = SimpleNamespace(operation=operation, id=backup, confirm=kwargs.get("confirm"), paths=None)
        with patch.dict(os.environ, {"HOME": str(self.home)}):
            return sensitive.manage(registry.Registry(str(self.repo)), namespace)

    def test_a_folder_swapped_for_a_link_never_moves_a_file_outside_the_checkout(self):
        """Swap app/ for a link to an outside folder after its checks and just
        before the move: the move must stay in the checked folder."""
        import sensitive

        self.cli("sensitive", "set", "app/.env")
        outside = self.repo.parent / "outside"
        (outside / "app").mkdir(parents=True)
        victim = outside / "app/.env"
        victim.write_text("outside fixture")
        victim.chmod(0o644)
        real_stamp, state = sensitive.stamp, {}

        def swap():
            (state["root"] / "app").rename(state["root"] / "app-real")
            (state["root"] / "app").symlink_to(outside / "app")

        def stamp(relative, info):
            state["calls"] += 1
            if state["when"] == "before move" and state["calls"] == 2:  # After the checks, before the rename.
                swap()
            return real_stamp(relative, info)

        for when in ("before checks", "before move"):
            with self.subTest(when):
                task = self.acquire(f"swap-{when.split()[1]}")
                root = Path(task["path"])
                (root / "app").mkdir()
                (root / "app/.env").write_text("task fixture")
                (root / "app/.env").chmod(0o600)
                state.update(root=root, when=when, calls=0)
                if when == "before checks":
                    swap()
                with patch.object(sensitive, "stamp", stamp):
                    try:
                        saved = self.preserve(task, ["app/.env"])
                    except sensitive.Refused as error:
                        saved = error
                self.assertEqual((victim.read_text(), victim.stat().st_mode & 0o777), ("outside fixture", 0o644))
                backups = [p.read_text() for p in self.store.rglob(".env")]
                self.assertNotIn("outside fixture", backups)
                if when == "before checks":
                    self.assertIn("linked or replaced sensitive file parent", str(saved))
                else:  # The checked folder's own file moved, through its descriptor.
                    self.assertFalse((root / "app-real/.env").exists())
                    self.assertIn("task fixture", backups)
                (root / "app").unlink()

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
        self.assertEqual((report["backups"], report["review"], report["leftovers"]), ([], [], [ids["emptied"]]))
        link = next(self.store.glob(f"*/{ids['emptied']}")) / "elsewhere"
        link.symlink_to(self.home)
        self.assertEqual(self.cli("sensitive", "list")["review"], [ids["emptied"]])  # A link needs a person.
        link.unlink()
        self.cli("sensitive", "set", ".env")
        task = self.acquire("later")
        (Path(task["path"]) / ".env").write_text("later")
        later, = self.cli("release", task["lease"])["sensitive_backups"]
        self.cli("sensitive", "delete", later, "--confirm", later)
        self.assertEqual(self.cli("sensitive", "list"),
                         {"backups": [], "review": [], "bytes": 0, "allocated_bytes": 0})  # Leftovers cleared.

    def release_in_process(self, lease):
        import registry
        import releasing

        with patch.dict(os.environ, {"HOME": str(self.home)}), redirect_stderr(io.StringIO()):
            return releasing.release(registry.Registry(str(self.repo)), lease)

    def backup_key(self, current):
        """Name a step by what it touches, with random IDs collapsed, or None."""
        def key(step, target, *args):
            if current.get("setup"):
                return None
            if step == "fchmod":
                return "approved file"
            path = Path(target)
            if path.is_relative_to(self.store):
                parts = list(path.relative_to(self.store).parts)
                parts[:2] = ["<vault>", *(["<backup>" + Path(parts[1]).suffix] if len(parts) > 1 else [])]
                return "store/" + "/".join(parts)
            if current.get("root") and path.is_relative_to(current["root"]):
                return "task/" + str(path.relative_to(current["root"]))
            return None
        return key

    def test_sweep_every_backup_step_keeps_both_files_recoverable(self):
        import registry
        import releasing
        import safepath
        import sensitive
        from faults import steps_of, sweep
        from outcome import Partial

        self.cli("sensitive", "set", ".env", "app/.env.local")
        current, runs = {}, iter(range(100))

        def action():
            current.update(setup=True)
            task = self.acquire(f"sweep-{next(runs)}")
            root = Path(task["path"])
            (root / "app").mkdir(exist_ok=True)
            files = {".env": f"root {task['branch']}", "app/.env.local": f"nested {task['branch']}"}
            for name, text in files.items():
                (root / name).write_text(text)
                (root / name).chmod(0o644)
            (root / "build").mkdir(exist_ok=True)
            (root / "build/result").write_text("built")  # Archived on release.
            current.update(setup=False, root=root, task=task, files=files)
            return self.release_in_process(task["lease"])

        def check(fault, outcome):
            if current["setup"] and isinstance(outcome, Exception):
                raise outcome  # Setup failed before the release under test.
            current["setup"] = True  # Steps below are the check's own.
            task, files = current["task"], current["files"]
            if isinstance(outcome, Exception):
                self.assertIsInstance(outcome, (sensitive.Refused, OSError), repr(outcome))
                mine = [e for e in self.manage("list", None)["backups"] if e.get("branch") == task["branch"]]
                if mine:  # Something already moved: the error must say so first.
                    self.assertIsInstance(outcome, Partial)
                    self.assertTrue(str(outcome).startswith("Already done: "), str(outcome))
                    for entry in mine:
                        self.assertIn(entry["id"], str(outcome))
                    if fault[0] in ("git", "save"):  # After everything was preserved.
                        self.assertIn("ignored build outputs archived at", str(outcome))
                if isinstance(outcome, Partial) and not outcome.retryable:
                    # Git may have moved: say so, and a retry is refused rather than guessed.
                    self.assertIn("Do not retry release yet", str(outcome))
                    self.cli("release", task["lease"], error="interrupted transition")
                    current["inspect"] = current.get("inspect", 0) + 1
                else:
                    self.cli("release", task["lease"])  # The fault cleared: a plain retry finishes.
            else:
                self.assertEqual(len(outcome["sensitive_backups"]), 2)
            # Keep the retry across a process boundary. For the repeated checks
            # reopen the on-disk registry via the same handlers as the CLI.
            report = self.manage("list", None)
            self.assertEqual(report["review"], [], f"empty or broken entry after {fault}")
            recovered = {}
            for entry in report["backups"]:
                if entry.get("branch") == task["branch"]:
                    path = Path(self.manage("restore", entry["id"])["path"])
                    recovered[entry["file"]] = path.read_text()
            self.assertEqual(recovered, files, f"not every file came back after {fault}")

        backup_key = self.backup_key(current)

        def key(step, target, *args):
            if current.get("setup"):
                return None
            if step == "git":
                return "switch" if args[:1] == ("switch",) else None
            if step == "rename_at":  # (source folder descriptor, name, ...): the name says which file.
                return "task/" + args[0]
            return "registry" if step == "save" else backup_key(step, target)

        steps = ["mkdir", "rename", "unlink", "rmdir", "fchmod", ("rename_at", safepath, "rename_at"),
                 ("git", releasing, "git"), ("save", registry.Registry, "save")]
        found = sweep(self, steps, key, action, check)
        self.assertLessEqual({("fchmod", "approved file"), ("rename_at", "task/.env"),
                              ("rename_at", "task/.env.local"), ("rename_at", "task/build"), ("git", "switch"),
                              ("save", "registry")},
                             steps_of(found))
        self.assertEqual(current.get("inspect"), 1)  # The save after Git switched.

    def test_sweep_restore_and_delete_never_hide_what_happened(self):
        from faults import sweep

        self.cli("sensitive", "set", "app/.env")
        current, runs = {}, iter(range(100))

        def backup():
            current.update(setup=True)
            task = self.acquire(f"kept-{next(runs)}")
            (Path(task["path"]) / "app").mkdir(exist_ok=True)
            (Path(task["path"]) / "app/.env").write_text(f"fixture {task['branch']}")
            backup_id, = self.cli("release", task["lease"])["sensitive_backups"]
            current.update(setup=False, id=backup_id, text=f"fixture {task['branch']}")
            return backup_id

        for operation in ("restore", "delete"):
            def action(operation=operation):
                backup_id = backup()
                confirm = {"confirm": backup_id} if operation == "delete" else {}
                return self.manage(operation, backup_id, **confirm)

            def check(fault, outcome, operation=operation):
                if current["setup"] and isinstance(outcome, Exception):
                    raise outcome  # No backup was created for this iteration.
                current["setup"] = True
                backup_id = current["id"]
                if isinstance(outcome, Exception):
                    # Not done: the backup is still listed and intact, and a retry does it.
                    listing = self.manage("list", None)
                    self.assertIn(backup_id, {e["id"] for e in listing["backups"]},
                                  f"{operation} failed at {fault} but lost the backup")
                    outcome = self.manage(operation, backup_id,
                                          **({"confirm": backup_id} if operation == "delete" else {}))
                report = self.cli("sensitive", "list")
                self.assertNotIn(backup_id, {e["id"] for e in report["backups"]})
                self.assertEqual(report["review"], [])
                if operation == "restore":
                    self.assertEqual(Path(outcome["path"]).read_text(), current["text"])
                else:
                    self.assertEqual(outcome["deleted"], backup_id)
                if fault and fault[0] in ("rmdir", "unlink") and fault[1] != "store/<vault>/<backup>/app/.env":
                    self.assertIn("cleanup_warning", outcome)

            with self.subTest(operation):
                found = sweep(self, ["rename", "unlink", "rmdir"], self.backup_key(current), action, check)
                self.assertTrue(found)

    def snapshot(self):
        """Every path in private storage, with file contents and link targets."""
        tree = {}
        for path in sorted(self.store.rglob("*")):
            relative = str(path.relative_to(self.store))
            tree[relative] = (os.readlink(path) if path.is_symlink()
                              else path.read_bytes() if path.is_file() else "dir")
        return tree

    def released(self, name, relative=".env"):
        task = self.acquire(name)
        source = Path(task["path"]) / relative
        source.parent.mkdir(exist_ok=True)
        source.write_text(f"fixture {name}")
        backup, = self.cli("release", task["lease"])["sensitive_backups"]
        return backup

    def test_a_folder_that_cannot_be_read_stays_in_review(self):
        self.cli("sensitive", "set", "app/.env")
        backup = self.released("kept", "app/.env")
        hidden = next(self.store.glob(f"*/{backup}/app"))
        real_scandir, real_listdir = os.scandir, os.listdir

        def deny(path="."):
            if Path(os.fsdecode(path)) == hidden:
                raise PermissionError(13, "Permission denied", str(path))

        real_iterdir = Path.iterdir  # Bound to os.listdir at import on Python 3.9, so deny it directly too.
        with patch.object(os, "scandir", lambda path=".": deny(path) or real_scandir(path)), \
                patch.object(os, "listdir", lambda path=".": deny(path) or real_listdir(path)), \
                patch.object(Path, "iterdir", lambda self_: deny(self_) or real_iterdir(self_)):
            report = self.manage("list", None)
        self.assertEqual((report["backups"], report["review"], report.get("leftovers")), ([], [backup], None))
        self.assertEqual(report["bytes"], 0)
        self.assertEqual([e["id"] for e in self.cli("sensitive", "list")["backups"]], [backup])  # Readable again.

    def test_a_linked_backup_folder_is_never_followed(self):
        self.cli("sensitive", "set", ".env")
        self.released("first")
        outside = self.base_outside = self.repo.parent / "outside"
        (outside / "child").mkdir(parents=True)
        vault = next(p for p in self.store.iterdir() if not p.name.startswith("recovered-"))
        linked = vault / "0123456789ab-0123456789abcdef-0123456789abcdef"
        linked.symlink_to(outside)
        scanned, real_scandir = [], os.scandir

        def record(path="."):
            scanned.append(Path(os.fsdecode(path)).resolve())
            return real_scandir(path)

        with patch.object(os, "scandir", record):
            report = self.manage("list", None)
        self.assertIn(linked.name, report["review"])
        self.assertNotIn(outside.resolve(), scanned)
        self.assertNotIn((outside / "child").resolve(), scanned)

    def test_a_rejected_delete_changes_nothing_and_unknown_files_stay(self):
        self.cli("sensitive", "set", ".env")
        first, second = self.released("first"), self.released("second")
        self.cli("sensitive", "restore", first)
        vault = next(self.store.glob(f"*/{second}")).parent
        stranger = vault / f"{first}.json"
        stranger.write_text("not a label")  # Named like an orphan label, but not one.
        stranger.chmod(0o600)
        before = self.snapshot()
        self.cli("sensitive", "delete", second, "--confirm", "incorrect", error="repeat")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.cli("sensitive", "delete", second, "--confirm", second)["deleted"], second)
        self.assertEqual(stranger.read_text(), "not a label")  # Never removed by name alone.
        self.assertEqual(self.cli("sensitive", "list")["review"], [stranger.name])

    def test_only_a_complete_label_is_ever_removed(self):
        self.cli("sensitive", "set", ".env")
        real, other = self.released("real"), self.released("other")
        vault = next(self.store.glob(f"*/{real}")).parent
        genuine = json.loads((vault / f"{real}.json").read_text())
        self.assertEqual(set(genuine), {"branch", "workspace", "released"})
        variants = [
            '{"branch": "keep my note"}',
            '{"released": 0}',
            '{"branch": 42, "workspace": 9, "released": "unknown"}',
            json.dumps({**genuine, "branch": "keep my note"}),
            json.dumps({**genuine, "workspace": "not a workspace"}),
            json.dumps({**genuine, "released": True}),
            json.dumps({**genuine, "released": -1}),
            json.dumps({**genuine, "note": "mine"}),
            json.dumps(genuine)[:-1] + f', "branch": {json.dumps(genuine["branch"])}}}',  # A duplicate key.
            *(json.dumps({**genuine, "branch": branch})  # Branch names Git refuses, so Twiggle never wrote.
              for branch in ("task/..", "task//broken", "task/.hidden", "task/foo.lock", "task/ends.",
                             "task/@{old}", "HEAD", "-task")),
        ]
        strangers = {}
        for number, text in enumerate(variants):
            path = vault / f"{'a' * 12}-{number:016x}-{'b' * 16}.json"  # Named like an orphan label.
            path.write_text(text)
            path.chmod(0o600)
            strangers[path] = text
        linked = vault / f"{'c' * 12}-{0:016x}-{'d' * 16}.json"
        os.link(vault / f"{real}.json", linked)  # Genuine content, but a second name for another file.
        orphan = vault / f"{'e' * 12}-{0:016x}-{'f' * 16}.json"
        orphan.write_text(json.dumps(genuine))
        orphan.chmod(0o600)
        report = self.cli("sensitive", "list")
        self.assertEqual(report["leftovers"], [orphan.name])
        self.assertEqual(set(report["review"]), {*(p.name for p in strangers), linked.name, f"{real}.json"})
        restored = self.cli("sensitive", "restore", other)
        self.assertEqual(Path(restored["path"]).read_text(), "fixture other")
        self.assertEqual({p: p.read_text() for p in strangers}, strangers)  # Never removed.
        self.assertTrue(linked.exists())
        self.assertFalse(orphan.exists())  # Only the complete label went.
        self.assertNotIn("leftovers", self.cli("sensitive", "list"))

    def test_an_attached_label_twiggle_did_not_write_is_neither_trusted_nor_removed(self):
        self.cli("sensitive", "set", ".env")
        for name, change in (("partial", lambda genuine: {"branch": "keep my note"}),
                             ("structure", lambda genuine: {**genuine, "branch": "task//broken"})):
            with self.subTest(name):
                backup = self.released(name)
                label = next(self.store.glob(f"*/{backup}.json"))
                text = json.dumps(change(json.loads(label.read_text())))
                label.write_text(text)  # Only the content changes: still the owner's 0600 file.
                self.assertEqual(label.stat().st_mode & 0o777, 0o600)
                report = self.cli("sensitive", "list")
                entry, = [e for e in report["backups"] if e["id"] == backup]
                self.assertNotIn("branch", entry)
                self.assertIn(label.name, report["review"])
                restored = self.cli("sensitive", "restore", backup)
                self.assertEqual(Path(restored["path"]).read_text(), f"fixture {name}")
                self.assertNotIn("branch", restored)
                self.assertIn(f"{label.name} (not a label Twiggle wrote; kept for review)",
                              restored["cleanup_warning"])
                self.assertEqual(label.read_text(), text)
                self.assertIn(label.name, self.cli("sensitive", "list")["review"])

    def test_a_long_branch_git_accepts_keeps_its_label(self):
        self.cli("sensitive", "set", ".env")
        branch = "task/" + "x" * 130 + "/" + "y" * 130  # Longer than 255 in all; each part is not.
        task = self.acquire(branch)
        (Path(task["path"]) / ".env").write_text("long fixture")
        backup, = self.cli("release", task["lease"])["sensitive_backups"]
        report = self.cli("sensitive", "list")
        self.assertEqual((report["backups"][0]["branch"], report["review"]), (branch, []))
        restored = self.cli("sensitive", "restore", backup)
        self.assertEqual((restored["branch"], Path(restored["path"]).read_text()), (branch, "long fixture"))
        self.assertNotIn("cleanup_warning", restored)
        self.assertEqual(list(self.store.glob("*/*.json")), [])  # Its own label went with it.

    def test_label_branches_follow_git_branch_rules(self):
        """valid_branch must agree with `git check-ref-format --branch`, which
        acquisition uses, on every name: generated ones and the reviewed cases."""
        import random

        from sensitive import valid_branch

        atoms = ["a", "x", "é", ".", "..", "/", "//", "-", "@", "{", "}", "@{", ".lock", "lock", "~", "^", " ",
                 "\\", "*", "?", "[", ":", "\t", "\x7f", "_"]
        names = {"@", "-a", "a/b", "task//broken", "task/..", "task/.hidden", "task/foo.lock", "task/ends.",
                 "task/@{old}", "task/" + "x" * 130 + "/" + "y" * 130, "a.lock/b", "x@", "{a}", "/a", "a/"}
        rng = random.Random(4)
        while len(names) < 400:
            names.add("".join(rng.choice(atoms) for _ in range(rng.randint(1, 6))))
        for name in sorted(names):
            result = subprocess.run(["git", "check-ref-format", "--branch", name], cwd=self.repo,
                                    capture_output=True, text=True, check=False)
            git_accepts = result.returncode == 0 and result.stdout.rstrip("\n") == name
            self.assertEqual(valid_branch(name), git_accepts, repr(name))
        self.assertFalse(valid_branch("HEAD"))  # Older Git allowed it; never trusted here.

    def test_restore_succeeds_when_other_leftovers_cannot_be_listed(self):
        self.cli("sensitive", "set", ".env")
        backup = self.released("kept")
        vault = next(self.store.glob(f"*/{backup}")).parent
        real_iterdir = Path.iterdir

        def deny(self_):
            if self_ == vault:
                raise PermissionError(13, "Permission denied", str(self_))
            return real_iterdir(self_)

        with patch.object(Path, "iterdir", deny):
            result = self.manage("restore", backup)
        self.assertEqual(Path(result["path"]).read_text(), "fixture kept")
        self.assertIn("other leftovers (could not list private storage", result["cleanup_warning"])

    def test_an_orphan_label_that_cannot_be_removed_is_listed(self):
        self.cli("sensitive", "set", ".env")
        backup = self.released("kept")
        real_unlink = Path.unlink

        def stuck(self_, *args, **kwargs):
            if self_.name == f"{backup}.json":
                raise PermissionError(1, "Operation not permitted", str(self_))
            return real_unlink(self_, *args, **kwargs)

        with patch.object(Path, "unlink", stuck):
            result = self.manage("restore", backup)
        self.assertIn(f"{backup}.json (Operation not permitted)", result["cleanup_warning"])
        self.assertIn("sensitive list shows them under leftovers or review", result["cleanup_warning"])
        self.assertEqual(self.cli("sensitive", "list")["leftovers"], [f"{backup}.json"])
        self.released("later")
        later = self.cli("sensitive", "list")["backups"][0]["id"]
        self.cli("sensitive", "delete", later, "--confirm", later)
        self.assertNotIn("leftovers", self.cli("sensitive", "list"))  # Cleared by the next delete.
