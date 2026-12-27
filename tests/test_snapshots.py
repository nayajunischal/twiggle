"""Exercise the non-reflink path even on filesystems that support cloning."""

import errno
import os
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/twiggle/scripts"))
import snapshots


class SnapshotCopies(unittest.TestCase):
    def setUp(self):
        # materialize keeps snapshots under XDG_STATE_HOME: a fresh one per test.
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        self.state = Path(state.name)
        environment = patch.dict(os.environ, XDG_STATE_HOME=state.name)
        environment.start()
        self.addCleanup(environment.stop)

    def test_unsupported_filesystem_falls_back_to_private_executable_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source, target = root / "original", root / "copy"
            source.mkdir()
            (source / "tool").write_bytes(b"original")
            (source / "tool").chmod(0o755)
            with patch.object(snapshots, "clone_directory", return_value=False), \
                    patch.object(snapshots, "clone_from", side_effect=OSError(errno.ENOTSUP, "unsupported")):
                output = snapshots.copy_modules(source, target)
            self.assertEqual(output, {"cloned": 0, "copied": 1})
            self.assertTrue((target / "tool").stat().st_mode & 0o100)
            (target / "tool").write_bytes(b"edited")
            self.assertEqual((source / "tool").read_bytes(), b"original")

    def swapped(self, root, change):
        """A node_modules whose entries change right after the folder is listed:
        the gap in which a task can swap a listed file or folder for a link."""
        source = root / "node_modules"
        (source / "pkg/lib").mkdir(parents=True)
        (source / "pkg/index.js").write_text("module code")
        (source / "pkg/lib/util.js").write_text("module code")
        secret = root / "secret.txt"
        secret.write_text("TOPSECRET")
        secret.chmod(0o600)
        (root / "elsewhere").mkdir()
        (root / "elsewhere/util.js").write_text("TOPSECRET")
        real_scandir = os.scandir

        class Listed(list):
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        class Entry:
            """A listed entry whose type is fixed at listing time. Some
            platforms (macOS) can leave DirEntry types unknown, so the walk
            would see the swap; pin the types so every platform tests the gap."""

            def __init__(self, entry):
                self.name, self.path = entry.name, entry.path
                self.link = entry.is_symlink()
                self.folder = entry.is_dir(follow_symlinks=False)
                self.file = entry.is_file(follow_symlinks=False)

            def is_symlink(self):
                return self.link

            def is_dir(self, *, follow_symlinks=True):
                assert not follow_symlinks
                return self.folder

            def is_file(self, *, follow_symlinks=True):
                assert not follow_symlinks
                return self.file

        def scandir(target=None):
            with real_scandir(target) as listing:
                entries = [Entry(entry) for entry in listing]
            for entry in entries:
                change(entry.name, source, root)
            return Listed(entries)

        return source, scandir

    def test_entries_swapped_for_links_are_refused_not_followed(self):
        def to_link(name, source, root):
            if name == "index.js":
                (source / "pkg/index.js").unlink()
                (source / "pkg/index.js").symlink_to(root / "secret.txt")
            if name == "lib":
                (source / "pkg/lib").rename(root / "lib-real")
                (source / "pkg/lib").symlink_to(root / "elsewhere")

        for clone in (True, False):
            with self.subTest(clone=clone), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                source, scandir = self.swapped(root, to_link)
                target = root / "copy"
                with ExitStack() as stack:
                    stack.enter_context(patch.object(snapshots, "clone_directory", return_value=False))
                    stack.enter_context(patch.object(snapshots.os, "scandir", scandir))
                    if not clone:
                        stack.enter_context(patch.object(snapshots, "clone_from",
                                                         side_effect=OSError(errno.ENOTSUP, "unsupported")))
                    with self.assertRaises(snapshots.Refused):
                        snapshots.copy_modules(source, target)
                copied = [p.read_bytes() for p in target.rglob("*") if p.is_file() and not p.is_symlink()]
                self.assertNotIn(b"TOPSECRET", copied)

    def test_a_fifo_swapped_in_is_refused_without_waiting(self):
        def to_fifo(name, source, root):
            if name == "index.js":
                (source / "pkg/index.js").unlink()
                os.mkfifo(source / "pkg/index.js")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source, scandir = self.swapped(root, to_fifo)
            with patch.object(snapshots, "clone_directory", return_value=False), \
                    patch.object(snapshots.os, "scandir", scandir), self.assertRaises(snapshots.Refused) as caught:
                snapshots.copy_modules(source, root / "copy")
            self.assertIn("expected a regular dependency file", str(caught.exception))

    def test_a_snapshot_that_cannot_be_saved_does_not_fail_the_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "work").mkdir()
            full = OSError(errno.ENOSPC, "No space left on device")
            with patch.object(snapshots, "publish", side_effect=full):
                result = snapshots.materialize(root, root / "work", "v1",
                                               lambda: (root / "work/node_modules").mkdir())
            self.assertEqual((result["action"], result["unpublished"]), ("installed", "No space left on device"))

    def test_copies_keep_modes_and_times_without_path_based_chmod(self):
        """glibc before 2.32 raises NotImplementedError for chmod(follow_symlinks=False)."""
        def old_glibc(path, mode, **options):
            raise NotImplementedError("chmod: follow_symlinks unavailable on this platform")

        with tempfile.TemporaryDirectory() as tmp:
            source, target = Path(tmp).resolve() / "a", Path(tmp).resolve() / "b"
            (source / "closed").mkdir(parents=True)
            (source / "closed/tool").write_text("x")
            (source / "closed/tool").chmod(0o555)
            os.utime(source / "closed/tool", ns=(1, 2_000_000_000))
            (source / "closed").chmod(0o555)
            try:
                with patch.object(snapshots.os, "chmod", old_glibc), \
                        patch.object(snapshots, "clone_directory", return_value=False):
                    snapshots.copy_modules(source, target)
                self.assertEqual((target / "closed").stat().st_mode & 0o777, 0o555)
                copied = (target / "closed/tool").stat()
                self.assertEqual((copied.st_mode & 0o777, copied.st_mtime_ns), (0o555, 2_000_000_000))
            finally:
                for folder in (source, target):
                    if (folder / "closed").exists():
                        (folder / "closed").chmod(0o755)

    def test_failed_refresh_preserves_last_good_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            first, second, third = [root / name for name in ("first", "second", "third")]
            for path in (first, second, third):
                path.mkdir()

            def install():
                (first / "node_modules").mkdir()
                (first / "node_modules/installed").write_text("good")

            def broken():
                (second / "node_modules").mkdir()
                (second / "node_modules/invalid").symlink_to("../..")

            snapshots.materialize(root, first, "v1", install)
            self.assertTrue(list(self.state.glob("twiggle/npm-snapshots/*/npm-snapshot")))
            with self.assertRaisesRegex(snapshots.Refused, "link leaves"):
                snapshots.materialize(root, second, "v2", broken)
            result = snapshots.materialize(root, third, "v1", self.fail)
            self.assertEqual(result["action"], "restored")
            self.assertEqual((third / "node_modules/installed").read_text(), "good")
