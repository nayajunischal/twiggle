"""Before removal, /proc must find every open file that lsof does."""

import errno
import os
import select
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_twiggle import CLI, RepoCase

sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
import processes
import releasing

LINUX = sys.platform.startswith("linux") and os.path.isfile("/proc/self/mountinfo")
HOLD = "print(flush=True); __import__('sys').stdin.read()"
HOLDERS = {
    "open file": "import os; os.chdir('/'); kept = open(FILE)",
    "open folder": "import os; os.chdir('/'); kept = os.open(ROOT + '/inner', os.O_RDONLY)",
    "working directory": "import os; os.chdir(ROOT + '/inner')",
    "workspace itself": "import os; os.chdir(ROOT)",
    "mapped file": "import mmap, os; os.chdir('/'); fd = os.open(FILE, os.O_RDONLY); "
                   "kept = mmap.mmap(fd, 0, prot=mmap.PROT_READ); os.closerange(3, 100)",
    "named socket": "import os, socket; os.chdir('/'); kept = socket.socket(socket.AF_UNIX); "
                    "kept.bind(ROOT + '/s'); kept.listen()",
}


def separate_mounts():
    """An unprivileged way to give a process mounts of its own, if this host allows it."""
    command = ["unshare", "-rm"]
    try:
        return command if not subprocess.run([*command, "true"], capture_output=True, check=False).returncode else None
    except OSError:
        return None


@unittest.skipUnless(LINUX, "exercises the Linux /proc scan")
class OpenFiles(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir="/tmp")  # Short enough for a socket's name.
        self.addCleanup(temp.cleanup)
        self.top = Path(temp.name).resolve()
        self.root = self.top / "workspace"  # lsof loses a socket whose path has a space.
        (self.root / "inner").mkdir(parents=True)
        self.file = self.root / "inner/file\nname"
        self.file.write_text("text")

    def hold(self, code, *prefix, cwd="/"):
        """Run code in another process, which keeps what it opened until the test ends."""
        process = subprocess.Popen([*prefix, sys.executable, "-c",
                                    f"ROOT, FILE = {str(self.root)!r}, {str(self.file)!r}\n{code}\n{HOLD}"],
                                   cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE)

        def stop():
            process.communicate(timeout=30)

        stop.pid = process.pid
        self.addCleanup(stop)
        self.assertTrue(select.select([process.stdout], [], [], 15)[0])
        self.assertEqual(process.stdout.readline(), b"\n")
        return stop

    def compare(self, expected):
        self.assertIs(processes.proc_uses(self.root), expected)
        if shutil.which("lsof"):
            with patch.dict(os.environ, TWIGGLE_LISTENER_SCAN="lsof"):
                self.assertIs(releasing.open_files(self.root), expected)

    def test_every_kind_of_use_is_found_and_ends_with_the_process(self):
        self.compare(False)
        for name, code in HOLDERS.items():
            with self.subTest(name):
                stop = self.hold(code)
                self.compare(True)
                stop()
                (self.root / "s").unlink(missing_ok=True)
                self.compare(False)

    def test_a_neighbour_with_a_longer_name_is_not_this_workspace(self):
        other = self.top / "workspace 2"
        other.mkdir()
        self.hold("", cwd=other)
        self.compare(False)

    def test_a_workspace_mounted_elsewhere_is_found(self):
        unshare = separate_mounts()
        if not unshare:
            self.skipTest("this host doesn't allow a private mount namespace")
        for name, source, inside in (("whole", self.root, "inner"), ("part", self.root / "inner", ""),
                                     ("parent", self.top, "workspace/inner")):
            with self.subTest(name):
                point = self.top / f"mounted {name}"
                point.mkdir()
                script = 'mount --bind "$1" "$2" && cd "$2/$3" && shift 3 && exec "$@"'
                stop = self.hold("", *unshare, "sh", "-c", script, "sh", str(source), str(point), inside)
                self.compare(True)
                stop()
                self.compare(False)
        # Separate mounts alone don't put a process in the workspace.
        self.hold("", *unshare)
        self.compare(False)

    def test_an_answer_proc_cannot_give_comes_from_lsof(self):
        """Never report a folder as unused on the strength of a scan that failed."""
        real_link, real_list = os.readlink, os.listdir

        def unreachable(path, *args, **kwargs):
            return b"(unreachable)/x" if isinstance(path, bytes) else real_link(path, *args, **kwargs)

        def no_link(path, *args, **kwargs):
            if isinstance(path, bytes):
                raise OSError(36, "File name too long")
            return real_link(path, *args, **kwargs)

        def no_proc(path, *args, **kwargs):
            if path == "/proc":
                raise PermissionError(path)
            return real_list(path, *args, **kwargs)

        cases = {"unreachable": patch.object(processes.os, "readlink", unreachable),
                 "unreadable link": patch.object(processes.os, "readlink", no_link),
                 "unreadable /proc": patch.object(processes.os, "listdir", no_proc),
                 "no mount table": patch.object(processes, "mounts", side_effect=FileNotFoundError),
                 "odd mount table": patch.object(processes, "mounts", return_value=[])}
        for name, broken in cases.items():
            with self.subTest(name), broken:
                self.assertIsNone(processes.proc_uses(self.root))
                for code, output, busy in ((1, "", False), (0, "42\n", True), (1, "42\n", True)):
                    done = subprocess.CompletedProcess([], code, output, "")
                    with patch.object(releasing.shutil, "which", return_value="/usr/bin/lsof"), \
                            patch.object(releasing.subprocess, "run", return_value=done) as run:
                        self.assertIs(releasing.open_files(self.root), busy)
                    self.assertEqual(run.call_args.args[0], ["lsof", "-nP", "-t", "+D", str(self.root)])
                with patch.object(releasing.shutil, "which", return_value=None), \
                        self.assertRaisesRegex(releasing.Refused, "install lsof"):
                    releasing.open_files(self.root)

    def test_a_protected_process_needs_lsof_only_if_lsof_can_see_more(self):
        real_list, real_link, refused = os.listdir, os.readlink, []
        folder = f"/proc/{self.hold('').pid}/fd"

        def refuse(path):
            refused.append(path)
            raise PermissionError(errno.EACCES, "Permission denied", path)

        def no_list(path, *args, **kwargs):
            return refuse(path) if path == folder else real_list(path, *args, **kwargs)

        def no_link(path, *args, **kwargs):
            return (refuse(path) if os.fsdecode(path).startswith(folder + "/")
                    else real_link(path, *args, **kwargs))

        # A process can become protected between the two, for example as it exits.
        cases = {"from the start": ("listdir", no_list), "after its files were listed": ("readlink", no_link)}
        for name, (step, broken) in cases.items():
            with patch.object(processes.os, step, broken):
                for more, expected in ((False, False), (True, None)):
                    with self.subTest(name, more=more), \
                            patch.object(processes, "lsof_sees_more", return_value=more):
                        refused.clear()
                        self.assertIs(processes.proc_uses(self.root), expected)
                        self.assertTrue(refused)
                # A use found elsewhere still counts.
                stop = self.hold(HOLDERS["open file"])
                self.assertIs(processes.proc_uses(self.root), True)
                stop()

    def test_a_process_that_exits_during_the_scan_does_not_spoil_it(self):
        real, exited = processes.mounts, []

        def mounts(pid):
            if pid != "self" and not exited:
                exited.append(pid)
                raise OSError(errno.EINVAL, "Invalid argument")  # What Linux says once it has none.
            return real(pid)

        self.hold("")
        with patch.object(processes, "mounts", mounts), \
                patch.object(processes, "lsof_sees_more", return_value=False):
            self.assertIs(processes.proc_uses(self.root), False)
        self.assertTrue(exited)

    def test_which_lsof_can_see_more(self):
        binary = self.top / "lsof"
        binary.write_text("")
        with patch.object(processes.shutil, "which", return_value=str(binary)), \
                patch.object(processes.os, "listxattr", return_value=[]) as attributes:
            for mode, more in ((0o755, False), (0o4755, True), (0o2755, True)):
                binary.chmod(mode)
                self.assertIs(processes.lsof_sees_more(), more)
            binary.chmod(0o755)
            attributes.return_value = ["security.capability"]
            self.assertTrue(processes.lsof_sees_more())
        with patch.object(processes.shutil, "which", return_value=None):
            self.assertTrue(processes.lsof_sees_more())

    def test_linux_does_not_start_lsof_when_proc_answers(self):
        for found in (True, False):
            with patch.object(processes, "proc_uses", return_value=found), \
                    patch.object(releasing.subprocess, "run", side_effect=AssertionError("ran lsof")):
                self.assertIs(releasing.open_files(self.root), found)


class Removal(RepoCase):
    @unittest.skipUnless(LINUX or shutil.which("lsof"), "needs /proc or lsof")
    def test_an_open_file_keeps_the_workspace_until_it_closes(self):
        task = self.acquire("task", "--cold")
        self.cli("release", task["lease"])
        with open(Path(task["path"]) / "README"):
            self.cli("gc", "--remove", task["id"], error="open files")
            self.assertTrue(Path(task["path"]).is_dir())
        self.assertEqual(self.cli("gc", "--remove", task["id"])["action"], "removed")
        self.assertFalse(Path(task["path"]).exists())
        self.assertFalse([row for row in self.cli("status", "--json")["worktrees"] if row["kind"] == "pool"])


if __name__ == "__main__":
    unittest.main()
