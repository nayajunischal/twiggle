"""Offline checks for the session worker's retry and completion boundaries."""

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/twiggle/scripts"))
import endurance
import fullstack
import orchestration
from usage import write_report

ROOT = Path(__file__).resolve().parents[1]


class Endurance(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.source = {"schedule": "day", "revision": "fixture", "deadline": time.time() + 60}
        write_report(self.folder / "source.json", self.source)

    def state(self):
        return json.loads((self.folder / "state.json").read_text())["status"]

    @staticmethod
    def sample(number):
        return {"wave": number, "client": "current", "acquire_ms": 125, "release_ms": 85,
                "acquire_writers_ms": [120] * 6, "release_writers_ms": [80] * 6,
                "pressure": {"cpu": False, "memory": True, "disk": False},
                "child_cpu_s": 2, "wave_s": 1, "rss_kib": 1024, "pool_allocated_kib": 4000}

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
        for field, value in (("elapsed_s", 97), ("elapsed_s", float("inf")), ("interval_s", 2),
                             ("available", 7), ("saved_branches", 293)):
            self.assertFalse(endurance.complete({**day, field: value}, 49, 600))

    def test_report_uses_only_consistent_final_evidence(self):
        data = {"samples": [self.sample(i + 1) for i in range(49)], "available": 8, "saved_branches": 294,
                "writers": 6, "elapsed_s": 97, "interval_s": 2, "orphan_s": 2.3}
        write_report(self.folder / "day.json", data)
        state = self.folder / "state.json"
        write_report(state, dict(self.source, status="complete"))
        with self.assertRaisesRegex(ValueError, "schedule"):
            endurance.progress(self.folder)
        # Model the final file appearing just before the launcher confirms it.
        write_report(self.folder / "day.json", dict(data, elapsed_s=28801, interval_s=600))
        write_report(state, dict(self.source, status="running"))
        self.assertFalse(endurance.progress(self.folder)["verified_day"])
        write_report(state, dict(self.source, status="complete", revision="another"))
        with self.assertRaisesRegex(ValueError, "disagree"):
            endurance.progress(self.folder)
        write_report(state, dict(self.source, status="complete"))
        result = endurance.progress(self.folder)
        self.assertTrue(result["verified_day"])
        self.assertEqual(result["latency"]["wave_s"]["n"], 49)
        self.assertEqual(result["pressure_samples"]["memory"], 49)
        smoke = dict(self.source, schedule="smoke")
        write_report(self.folder / "source.json", smoke)
        write_report(state, dict(smoke, status="complete"))
        write_report(self.folder / "smoke.json", dict(data, samples=data["samples"][:2], saved_branches=12))
        self.assertFalse(endurance.progress(self.folder)["verified_day"])

    def test_report_detects_duplicate_checkpoint_commits_and_keeps_receipts_private(self):
        row = self.sample(1)
        commits = {f"batch-current-1-{i}": f"{i+1:040x}" for i in range(6)}
        write_report(self.folder / "state.json", dict(self.source, status="running"))
        partial = self.folder / "day.json.partial"
        data = {"completed_waves": 1, "samples": [row], "elapsed_s": 1.5, "commits": commits}
        write_report(partial, data)
        result = endurance.progress(self.folder)
        self.assertFalse(result["verified_day"])
        self.assertEqual(result["checkpoint_commits"], 6)
        self.assertNotIn("batch-current", json.dumps(result))
        commits["batch-current-1-0"] = commits["batch-current-1-1"]
        write_report(partial, data)
        with self.assertRaisesRegex(ValueError, "branch map"):
            endurance.progress(self.folder)

    def test_guarded_comparison_never_replays_a_partially_started_run(self):
        write_report(self.folder / "source.json", dict(self.source, schedule="five"))
        with patch.object(orchestration, "budget", return_value={"pressure": {"memory": False}}), \
                patch.object(endurance.subprocess, "run") as launch:
            launch.return_value.returncode = 75
            self.assertTrue(endurance.worker(self.folder))
            self.assertEqual(self.state(), "deferred")
            self.assertIn("--offline", launch.call_args.args[0])
            self.assertIn("--resources", launch.call_args.args[0])
            self.assertTrue(endurance.worker(self.folder))
            launch.assert_called_once()

    def test_five_writer_wait_requires_clear_headroom_and_shares_one_cap(self):
        clear = {"memory": False, "cpu": False, "disk": False}
        samples = [{"pressure": row} for row in (dict(clear, memory=True), clear,
                                                dict(clear, cpu=True), dict(clear, cpu=True))]
        window = fullstack.ResourceBudget(3)
        with patch.object(orchestration, "budget", side_effect=samples), \
                patch.object(time, "sleep") as pause, patch.object(time, "monotonic", side_effect=[0, 2, 7, 8]):
            fullstack.require_headroom(self.folder, window)
            self.assertEqual(window.spent, 2)
            with patch.object(sys, "stderr"), self.assertRaises(SystemExit) as stop:
                fullstack.require_headroom(self.folder, window)
            self.assertEqual(stop.exception.code, 75)
            self.assertEqual([call.args[0] for call in pause.call_args_list], [2, 1])

    def test_no_pause_or_launch_on_unknown_or_low_disk(self):
        for key, value in (("memory", None), ("cpu", None), ("disk", True)):
            signals = {"memory": False, "cpu": False, "disk": False, key: value}
            with patch.object(orchestration, "budget", return_value={"pressure": signals}), \
                    patch.object(time, "sleep") as pause, patch.object(fullstack.subprocess, "Popen") as launch, \
                    patch.object(sys, "stderr"), self.assertRaises(SystemExit), \
                    fullstack.preview(fullstack.Task("one", self.folder), {}, self.folder / "db",
                                      fullstack.ResourceBudget(60)):
                self.fail("unverified preview")
            pause.assert_not_called()
            launch.assert_not_called()

    def test_interrupted_pair_keeps_only_finished_trials_and_cannot_be_overwritten(self):
        path = self.folder / "five.json"
        args = ["fullstack", "--offline", "--sessions", "--large", "--setup-jobs", "2", "--json", str(path)]
        finished = {"mode": "git", "waves": [{"wave": i} for i in range(1, 4)]}
        with patch.object(sys, "argv", args), patch.object(fullstack, "run", return_value="fixture"), \
                patch.object(orchestration, "budget", return_value={"pressure": {"memory": False}}), \
                patch.object(fullstack, "trial", side_effect=[finished, SystemExit(75)]) as trial:
            with self.assertRaises(SystemExit) as stopped:
                fullstack.main()
            self.assertEqual(stopped.exception.code, 75)
            self.assertFalse(path.exists())
            partial = self.folder / "five.json.partial"
            data = json.loads(partial.read_text())
            self.assertEqual(data["runs"], [finished])
            self.assertEqual(data["setup_jobs"], 2)
            self.assertFalse(endurance.comparison_complete(data))
            with patch.object(sys, "stderr"), self.assertRaises(SystemExit):
                fullstack.main()
            self.assertEqual(trial.call_count, 2)
            self.assertEqual(json.loads(partial.read_text()), data)

    def test_source_only_or_incomplete_data_cannot_confirm_live_comparison(self):
        data = json.loads((ROOT / "benchmarks/pilot-source-five-macos.json").read_text())
        self.assertFalse(endurance.comparison_complete(data))
        data.update(workload="guarded", live_per_wave=2)
        self.assertFalse(endurance.comparison_complete(data))
        for run in data["resources"]:
            for row in run["waves"]:
                row["dependency_files"] = 100
        self.assertFalse(endurance.comparison_complete(data))
        for run in data["runs"]:
            for row in run["waves"]:
                row["installed"] = 4
        self.assertTrue(endurance.comparison_complete(data))
        wave = data["runs"][0]["waves"][0]
        wave["pressure_wait_s"] = wave["first_check_s"] / 2
        self.assertFalse(endurance.comparison_complete(data))
        wave["active_s"] = wave["total_s"] - wave["pressure_wait_s"]
        self.assertTrue(endurance.comparison_complete(data))
        self.assertFalse(endurance.comparison_complete(dict(data, status="partial")))
        data["runs"][-1]["waves"].pop()
        self.assertFalse(endurance.comparison_complete(data))
