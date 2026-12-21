import io
import os
import subprocess
import sys
import time
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from test_twiggle import CLI, RepoCase

sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))


class OutputCase(RepoCase):
    def setUp(self):
        super().setUp()
        (self.repo / ".gitignore").write_text("build/\ndist/\ncustom files/\n.env\n")
        self.git("commit", "-qam", "ignore outputs")
        self.task = self.acquire("feature")
        self.root = Path(self.task["path"])
        self.output = self.root / "app/build"
        self.output.mkdir(parents=True)
        (self.output / "result").write_text("original")

    def release(self, **kwargs):
        return self.cli("release", self.task["lease"], **kwargs)


class OutputRelease(OutputCase):
    def test_nested_credentials_are_never_treated_as_build_artifacts(self):
        for name in ("client_secret.json", "CREDENTIALS.JSON", "service-account.yaml", "tls.key", ".netrc"):
            with self.subTest(name=name):
                source = self.output / name
                source.touch()
                self.release(error="build/")
                self.assertTrue(source.exists())
                source.unlink()

    def test_release_isolates_nested_and_root_outputs_without_deleting(self):
        (self.root / "dist").mkdir()
        (self.root / "dist/bundle").write_text("bundle")
        (self.root / "README").write_text("new")
        self.git("commit", "-qam", "feature", cwd=self.root)
        result = self.release()
        saved = Path(result["output_archive"])
        self.assertEqual(saved.stat().st_mode & 0o777, 0o700)
        self.assertEqual((saved / "app/build/result").read_text(), "original")
        self.assertEqual((saved / "dist/bundle").read_text(), "bundle")
        self.assertEqual(self.git("show", "feature:README"), "new")
        next_task = self.acquire("next")
        self.assertEqual(next_task["path"], str(self.root))
        self.assertFalse(self.output.exists())
        self.assertFalse((self.root / "dist").exists())
        self.output.mkdir(parents=True)
        (self.output / "result").write_text("next")
        other = Path(self.cli("release", next_task["lease"])["output_archive"])
        self.assertNotEqual(saved, other)
        self.assertEqual((saved / "app/build/result").read_text(), "original")

    def test_custom_output_requires_exact_local_path_and_all_checks_before_move(self):
        custom = self.root / "app/custom files"
        custom.mkdir()
        (custom / "binary").touch()
        self.git("config", "--local", "--add", "twiggle.outputDirectory", "custom files")
        self.release(error="ignored files")
        self.assertTrue(self.output.exists())
        self.git("config", "--local", "--add", "twiggle.outputDirectory", "app/custom files")
        saved = Path(self.release()["output_archive"])
        self.assertTrue((saved / "app/custom files/binary").is_file())

    def test_refuses_unsafe_contents_and_other_ignored_files_without_moving(self):
        unsafe = self.output / "link"
        unsafe.symlink_to(self.repo)
        self.release(error="ignored files")
        unsafe.unlink()
        os.link(self.repo / "README", unsafe)
        self.release(error="ignored files")
        unsafe.unlink()
        (self.output / ".git").touch()
        self.release(error="ignored files")
        (self.output / ".git").unlink()
        (self.root / ".env").touch()
        self.release(error=".env")
        self.assertEqual((self.output / "result").read_text(), "original")
        self.assertEqual(self.cli("check", self.task["lease"])["path"], str(self.root))

    def test_tracked_output_is_not_archived(self):
        self.git("add", "-f", "app/build/result", cwd=self.root)
        self.git("commit", "-qm", "tracked result", cwd=self.root)
        (self.output / "extra").touch()
        self.release(error="ignored files")
        self.assertEqual((self.output / "result").read_text(), "original")

    def test_a_folder_swapped_for_a_link_never_archives_outside_files(self):
        """Swap app/ for a link to an outside folder after release checked it and
        just before the move: nothing outside the checkout may be archived."""
        import artifacts

        outside = self.repo.parent / "outside"
        (outside / "build").mkdir(parents=True)
        (outside / "build/important.txt").write_text("outside fixture")
        home = self.repo / ".git/twiggle"
        real_mkdir = Path.mkdir

        def mkdir(self_, *args, **kwargs):
            result = real_mkdir(self_, *args, **kwargs)
            if self_.is_relative_to(home) and not (self.root / "app").is_symlink():
                (self.root / "app").rename(self.root / "app-real")  # After the checks, before the move.
                (self.root / "app").symlink_to(outside)
            return result

        with patch.object(Path, "mkdir", mkdir), self.assertRaises(artifacts.Refused) as caught:
            artifacts.archive(home, self.root, [Path("app/build")], "0" * 40)
        self.assertIn("could not move 'app/build'", str(caught.exception))
        self.assertEqual((outside / "build/important.txt").read_text(), "outside fixture")
        archived = [p.read_text() for p in home.glob("outputs-*/**/*") if p.is_file()]
        self.assertNotIn("outside fixture", archived)
        self.assertEqual((self.root / "app-real/build/result").read_text(), "original")

    def test_contents_added_after_the_checks_are_named_in_the_receipt(self):
        import artifacts

        (self.output / "late-link").symlink_to(self.repo)  # As if added after release checked app/build.
        (self.output / "nested/.git").mkdir(parents=True)
        destination, warning = artifacts.archive(self.repo / ".git/twiggle", self.root, [Path("app/build")],
                                                 "0" * 40)
        self.assertTrue((destination / "app/build/result").exists())  # Moved and named, never lost.
        self.assertIn("'app/build'", warning)
        self.assertIn("never run git inside it", warning)
        _, none = artifacts.archive(self.repo / ".git/twiggle", self.root, [], "0" * 40)
        self.assertIsNone(none)

    def release_in_process(self):
        import registry
        import releasing

        stderr = io.StringIO()
        with redirect_stderr(stderr):
            result = releasing.release(registry.Registry(str(self.repo)), self.task["lease"])
        return result, stderr.getvalue()

    def test_a_release_names_the_archive_whatever_its_recheck_meets(self):
        """Once outputs moved, the receipt and stderr name the archive and its
        warning, and the files are there: when the recheck finds something
        added after the checks, and when it cannot finish at all."""
        import artifacts

        real, home = artifacts.unsafe_contents, self.repo / ".git/twiggle"

        def in_archive(fault):
            """Only the recheck of the moved tree meets the fault, not release's own checks."""
            def check(directory, device):
                if Path(directory).is_relative_to(home):
                    fault(Path(directory))
                return real(directory, device)
            return check

        def add_link(directory):
            (directory / "late-link").symlink_to(self.repo)  # Added after release's checks.

        def deny(directory):
            raise PermissionError(13, "Permission denied", str(directory))

        def vanish(directory):
            raise FileNotFoundError(2, "No such file or directory", str(directory / "gone"))

        late_link, unreadable, vanished = in_archive(add_link), in_archive(deny), in_archive(vanish)

        cases = (("added", late_link, "now holds 'app/build': a link"),
                 ("unreadable", unreadable, "could not be verified after the move (Permission denied)"),
                 ("vanished", vanished, "could not be verified after the move (No such file or directory)"))
        for name, recheck, expected in cases:
            with self.subTest(name):
                if name != "added":
                    self.task = self.acquire(f"feature-{name}")
                    self.root = Path(self.task["path"])
                    (self.root / "app/build").mkdir(parents=True)
                    (self.root / "app/build/result").write_text("original")
                with patch.object(artifacts, "unsafe_contents", recheck):
                    result, stderr = self.release_in_process()
                saved = Path(result["output_archive"])
                self.assertIn(expected, result["output_archive_warning"])
                self.assertIn("never run git inside it", result["output_archive_warning"])
                self.assertIn(f"preserved ignored outputs at {str(saved)!a}", stderr)
                self.assertIn(expected, stderr)
                self.assertEqual((saved / "app/build/result").read_text(), "original")  # Recoverable there.
                self.assertFalse((self.root / "app/build").exists())


class OutputArchives(OutputCase):
    """Archives stay until their owner prunes them by age, preview first."""

    def archive(self, branch, files, age_days=0):
        task = self.task if branch == "feature" else self.acquire(branch)
        root = Path(task["path"])
        for name, text in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text)
        saved = Path(self.cli("release", task["lease"])["output_archive"])
        if age_days:
            past = time.time() - age_days * 86400
            os.utime(saved, (past, past))
        return saved

    def test_list_and_prune_by_age_only_with_apply(self):
        old = self.archive("feature", {}, age_days=40)
        outside = self.repo.parent / "outside"
        outside.mkdir()
        (outside / "keep").write_text("keep")
        (old / "dist").mkdir()
        (old / "dist/link").symlink_to(outside, target_is_directory=True)
        os.utime(old, (time.time() - 40 * 86400,) * 2)
        recent = self.archive("next", {"build/out": "recent"})
        listed = self.cli("outputs", "list")
        self.assertEqual([a["id"] for a in listed["archives"]], [old.name, recent.name])
        self.assertGreater(listed["allocated_bytes"], 0)
        preview = self.cli("outputs", "prune", "--older-than", "30")
        self.assertEqual(([a["id"] for a in preview["archives"]], preview["kept"]), ([old.name], 1))
        self.assertTrue(old.exists())  # A preview changes nothing.
        self.cli("outputs", "prune", "--older-than", "0", error="whole number of days")
        result = self.cli("outputs", "prune", "--older-than", "30", "--apply")
        self.assertEqual((result["removed"], result["skipped"]), ([old.name], []))
        self.assertFalse(os.path.lexists(old))
        self.assertEqual((outside / "keep").read_text(), "keep")
        self.assertEqual((recent / "build/out").read_text(), "recent")
        self.assertEqual([a["id"] for a in self.cli("outputs", "list")["archives"]], [recent.name])

    def mounted(self, archives, leftovers, mounted_name):
        """Report another mount for folders opened under `mounted_name`."""
        names, real_open = {}, archives.safepath.open_directory

        def opened(name, dir_fd=None, **kwargs):
            fd = real_open(name, dir_fd, **kwargs)
            names[fd] = name
            return fd

        return opened, lambda fd: 2 if names.get(fd) == mounted_name else 1

    def test_mounts_inside_or_at_an_archive_are_never_entered(self):
        import archives
        import leftovers
        import registry

        home = self.repo / ".git/twiggle"
        saved = self.archive("feature", {}, age_days=40)
        (saved / "app/build/volume").mkdir()
        (saved / "app/build/volume/data").write_text("keep")
        os.utime(saved, (time.time() - 40 * 86400,) * 2)
        lookalikes = [home / name for name in ("outputs-notes", "outputs-a-20260101", "outputs-abc123-20260101")]
        for lookalike in lookalikes:
            lookalike.mkdir()
            (lookalike / "data").write_text("keep")
            os.utime(lookalike, (0, 0))
        reg = registry.Registry(str(self.repo))
        for case, name in (("inside", "volume"), ("at the archive", saved.name)):
            with self.subTest(case):
                opened, mount_id = self.mounted(archives, leftovers, name)
                with patch.object(archives.safepath, "open_directory", opened), \
                        patch.object(leftovers.safepath, "open_directory", opened), \
                        patch.object(leftovers, "mount_id", mount_id):
                    listed = archives.listing(reg)["archives"]
                    result = archives.prune(reg, 30, True)
                self.assertEqual([a["allocated_bytes"] for a in listed], [None])
                self.assertIn("mount point", listed[0]["review"])
                self.assertEqual((result["removed"], result["kept"]), ([], 1))
                self.assertEqual((saved / "app/build/volume/data").read_text(), "keep")
        # A mount that appears after the scan is caught again before anything is removed.
        for case, name in (("inside", "volume"), ("at the archive", saved.name)):
            with self.subTest("after the scan: " + case):
                record = archives.scan(reg)[saved.name]
                opened, mount_id = self.mounted(archives, leftovers, name)
                with archives.safepath.directory(home) as fd, \
                        patch.object(archives.safepath, "open_directory", opened), \
                        patch.object(leftovers.safepath, "open_directory", opened), \
                        patch.object(leftovers, "mount_id", mount_id), \
                        self.assertRaisesRegex(archives.Refused, "mount point"):
                    archives.remove(fd, record)
                self.assertEqual((saved / "app/build/volume/data").read_text(), "keep")
        self.assertEqual([a["id"] for a in archives.listing(reg)["archives"]], [saved.name])
        for lookalike in lookalikes:
            self.assertEqual((lookalike / "data").read_text(), "keep")

    def test_an_archive_replaced_or_updated_after_the_scan_is_left_alone(self):
        import archives
        import registry

        reg = registry.Registry(str(self.repo))
        saved = self.archive("feature", {}, age_days=40)
        real_open = archives.safepath.open_directory

        def replace(name, dir_fd=None, **kwargs):
            if name == saved.name and saved.exists() and not saved.with_name("moved").exists():
                saved.rename(saved.with_name("moved"))
                saved.mkdir()
                (saved / "fresh").write_text("keep")
            return real_open(name, dir_fd, **kwargs)

        with patch.object(archives.safepath, "open_directory", replace):
            result = archives.prune(reg, 30, True)
        self.assertEqual(result["removed"], [])  # The fresh folder is judged by its own age.
        self.assertEqual((saved / "fresh").read_text(), "keep")
        self.assertTrue((saved.with_name("moved") / "app/build/result").exists())
        # Another valid archive name: change the random suffix's last character.
        older = saved.with_name(saved.name[:-1] + ("y" if saved.name.endswith("x") else "x"))
        saved.with_name("moved").rename(older)
        os.utime(older, (time.time() - 40 * 86400,) * 2)
        real_scan = archives.scan

        def update(reg):
            found = real_scan(reg)
            (older / "dist").mkdir()  # A new output written after the scan.
            return found

        with patch.object(archives, "scan", update):
            result = archives.prune(reg, 30, True)
        self.assertEqual(result["removed"], [])
        self.assertIn("changed since it was inspected", result["skipped"][0]["reason"])
        self.assertTrue((older / "app/build/result").exists())

    def test_something_vanishing_inside_an_archive_is_reported(self):
        import archives
        import leftovers
        import registry

        saved = self.archive("feature", {}, age_days=40)
        real_listdir, real_mounts = os.listdir, archives.mounts

        def listdir(fd):
            return [*real_listdir(fd), "vanished"]  # Listed, then gone before it is read.

        def mounts(fd, root):
            # Only while removing: the scan before it saw a complete archive.
            with patch.object(leftovers.os, "listdir", listdir):
                return real_mounts(fd, root)

        with patch.object(archives, "mounts", mounts):
            result = archives.prune(registry.Registry(str(self.repo)), 30, True)
        self.assertEqual(result["removed"], [])
        self.assertEqual([s["id"] for s in result["skipped"]], [saved.name])
        self.assertTrue(saved.exists())

    def test_a_fresh_clone_has_no_archives(self):
        fresh = self.repo.parent / "fresh"
        subprocess.run(["git", "init", "-q", str(fresh)], check=True)
        self.assertEqual(self.cli("outputs", "list", cwd=fresh), {"archives": [], "allocated_bytes": 0})
