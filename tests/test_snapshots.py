"""Exercise the non-reflink path even on filesystems that support cloning."""

import errno
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/twiggle/scripts"))
import snapshots


class SnapshotCopies(unittest.TestCase):
    def test_unsupported_filesystem_falls_back_to_private_executable_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source, target = root / "original", root / "copy"
            source.mkdir()
            (source / "tool").write_bytes(b"original")
            (source / "tool").chmod(0o755)
            with patch.object(snapshots, "clone_directory", return_value=False), \
                    patch.object(snapshots, "clone_file", side_effect=OSError(errno.ENOTSUP, "unsupported")):
                output = snapshots.copy_modules(source, target)
            self.assertEqual(output, {"cloned": 0, "copied": 1})
            self.assertTrue((target / "tool").stat().st_mode & 0o100)
            (target / "tool").write_bytes(b"edited")
            self.assertEqual((source / "tool").read_bytes(), b"original")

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
            with self.assertRaisesRegex(snapshots.Refused, "link leaves"):
                snapshots.materialize(root, second, "v2", broken)
            result = snapshots.materialize(root, third, "v1", self.fail)
            self.assertEqual(result["action"], "restored")
            self.assertEqual((third / "node_modules/installed").read_text(), "good")
