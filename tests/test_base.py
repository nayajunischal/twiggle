"""What a task needs before it can start."""

import os
import subprocess
import unittest

from test_twiggle import CLI, RepoCase


class OldGit(RepoCase):
    def test_every_command_names_the_git_version_it_needs(self):
        import shutil

        shim = self.repo.parent / "git"
        shim.write_text(f"""#!/bin/sh
case " $* " in
  *" --version "*) echo "git version 2.35.3"; exit ;;
  *" worktree list --porcelain -z "*) echo "error: unknown switch \\`z'" >&2; exit 129 ;;
esac
exec "{shutil.which("git")}" "$@"
""")
        shim.chmod(0o755)
        self.cli("enable")
        self.env["PATH"] = str(shim.parent) + os.pathsep + self.env["PATH"]
        for command in (("status",), ("doctor",), ("work", "claude", "task/one"), ("acquire", "one", "--owner", "me:1")):
            with self.subTest(command=command[0]):
                result = subprocess.run([CLI, "-C", self.repo, *command], env=self.env, capture_output=True,
                                        text=True, check=False, timeout=30)
                self.assertEqual((result.returncode, result.stderr), (1, "twiggle: Twiggle needs Git 2.36 or newer, but "
                                                                         "found 2.35.3. Update Git, then try again.\n"))

    def test_the_docs_state_the_version_the_code_needs(self):
        import re
        import sys

        root = CLI.parent
        sys.path.insert(0, str(root / "skills/twiggle/scripts"))
        self.addCleanup(sys.path.pop, 0)
        from discovery import MIN_GIT

        stated = {}
        for file in (root / "README.md", root / "packaging/README.md", root / "skills/twiggle/SKILL.md",
                     *(root / "docs").rglob("*.md")):
            for version in re.findall(r"Git (\d+\.\d+)\+", file.read_text()):
                stated.setdefault(version, []).append(file.name)
        self.assertEqual(list(stated), [".".join(map(str, MIN_GIT))], stated)


if __name__ == "__main__":
    unittest.main()
