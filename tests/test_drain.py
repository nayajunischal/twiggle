"""The MCP output relay confirms the end of output only when it can, says which
streams it could not keep, and never runs forever on a failure that persists."""

import errno
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_twiggle import CLI

sys.path.insert(0, str(CLI.parent / "skills/twiggle/scripts"))
import drain


class Relay(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.out, self.err, self.done = (self.folder / name for name in ("run.out", "run.err", "run.done"))
        for name, value in (("RETRY_DELAY", 0.01), ("FINAL_BUDGET", 0.5)):
            patcher = patch.object(drain, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def relay(self, stdout=b"", stderr=b"", done=None):
        """Run the relay over finished streams; return its exit code."""
        hold = os.open(self.folder / "run.hold", os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(lambda: os.close(hold) if _open(hold) else None)
        streams = []
        for data in (stdout, stderr):
            read, write = os.pipe()
            os.write(write, data)
            os.close(write)
            streams.append(read)
        # The relay gets the folder's descriptor and file names inside it.
        folder = os.open(self.folder, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, folder)
        return drain.main(["drain", str(hold), *map(str, streams), str(folder), self.out.name, self.err.name,
                           done or self.done.name])

    def test_confirms_and_records_both_streams(self):
        self.assertEqual(self.relay(b"result\n", b"warning\n"), 0)
        self.assertEqual(self.done.read_text(), "stdout saved\nstderr saved\n")
        self.assertTrue(self.err.read_bytes().endswith(b"warning\n"))

    def test_transient_failures_are_retried(self):
        real = os.open
        failures = {"done": 2}

        def flaky(path, *args, **kwargs):
            if str(path) == f"{self.done.name}-new" and failures["done"]:
                failures["done"] -= 1
                raise OSError(errno.ENOSPC, "No space left on device")
            return real(path, *args, **kwargs)

        with patch.object(drain.os, "open", flaky):
            self.assertEqual(self.relay(b"ok\n"), 0)
        self.assertEqual(failures["done"], 0)
        self.assertTrue(self.done.exists())

    def test_persistent_failure_exits_without_confirming(self):
        real = os.open

        def full(path, *args, **kwargs):
            if str(path) == f"{self.done.name}-new":
                raise OSError(errno.ENOSPC, "No space left on device")
            return real(path, *args, **kwargs)

        with patch.object(drain.os, "open", full):
            self.assertEqual(self.relay(b"ok\n"), 1)  # Bounded: the hold is left unresolved.
        self.assertFalse(self.done.exists())
        missing = "moved/run.done"
        with patch.object(drain, "RETRY_DELAY", 60):  # A path that cannot return fails at once.
            self.assertEqual(self.relay(b"ok\n", done=missing), 1)

    def test_lost_stream_is_recorded_not_hidden(self):
        real = os.open

        def no_stderr(path, *args, **kwargs):
            if str(path) == f"{self.err.name}-new" and args and args[0] & os.O_CREAT:
                raise OSError(errno.ENOSPC, "No space left on device")
            return real(path, *args, **kwargs)

        with patch.object(drain.os, "open", no_stderr):
            self.assertEqual(self.relay(b"result\n", b"diagnostic\n"), 0)
        self.assertEqual(self.done.read_text(), "stdout saved\nstderr lost\n")


def _open(fd):
    try:
        os.fstat(fd)
    except OSError:
        return False
    return True


if __name__ == "__main__":
    unittest.main()
