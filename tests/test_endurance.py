"""Offline checks for the session worker's retry and completion boundaries."""

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))
sys.path.insert(0, str(ROOT / "skills/twiggle/scripts"))
import endurance
import orchestration
from lifecycle import write_report


class Endurance(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.source = {"schedule": "day", "revision": "fixture", "deadline": time.time() + 60}
        write_report(self.folder / "source.json", self.source)

    def state(self):
        return json.loads((self.folder / "state.json").read_text())["status"]

    def test_wait_is_bounded_and_never_runs_the_fixture_under_pressure(self):
        with patch.object(orchestration, "budget", return_value={"pressure": {"memory": None}}), \
                patch.object(endurance.subprocess, "run") as launch:
            self.assertFalse(endurance.worker(self.folder))
            self.assertEqual(self.state(), "waiting")
            write_report(self.folder / "source.json", dict(self.source, deadline=0))
            self.assertTrue(endurance.worker(self.folder))
            self.assertEqual(self.state(), "deferred")
            self.assertFalse((self.folder / "started").exists())
            launch.assert_not_called()

    def test_checkpoint_alone_never_triggers_a_restart_or_a_pass(self):
        (self.folder / "started").touch()
        partial = self.folder / "day.json.partial"
        write_report(partial, {"completed_waves": 49})
        with patch.object(endurance.subprocess, "run") as launch:
            self.assertTrue(endurance.worker(self.folder))
            self.assertEqual(self.state(), "interrupted")
            self.assertEqual(json.loads(partial.read_text()), {"completed_waves": 49})
            launch.assert_not_called()

    def test_rehearsal_cannot_count_as_eight_hours(self):
        day = {"samples": [{"wave": i + 1} for i in range(49)], "available": 8, "saved_branches": 294,
               "writers": 6, "elapsed_s": 28801, "interval_s": 600}
        self.assertTrue(endurance.complete(day, 49, 600))
        for field, value in (("elapsed_s", 97), ("interval_s", 2), ("available", 7), ("saved_branches", 293)):
            self.assertFalse(endurance.complete({**day, field: value}, 49, 600))
