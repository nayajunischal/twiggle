import os
from pathlib import Path

from test_twiggle import RepoCase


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
