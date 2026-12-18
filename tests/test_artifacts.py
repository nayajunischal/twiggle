import os
import sys
from pathlib import Path
from unittest.mock import patch

from test_twiggle import CLI, RepoCase

sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))


class OutputRelease(RepoCase):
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
