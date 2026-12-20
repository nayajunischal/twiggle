"""Exercise the experimental selectors without downloading any fixtures."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
import sync_replay


class SelectionExperiment(unittest.TestCase):
    def predict(self, changes):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            site = path / ".venv/lib/python3.13/site-packages"
            for name, size in (("big_tool", 800), ("small", 100), ("old", 100)):
                dist = site / f"{name}-1.0.dist-info"
                dist.mkdir(parents=True)
                (dist / "RECORD").write_text(f'"lib/a,b",,{size}\nRECORD,,\n')
            plan = {"sync": {"action": "check", "changes": [
                {"name": name, "action": action} for name, action in changes
            ]}}
            with patch.object(sync_replay, "run", return_value=json.dumps(plan)) as run:
                result = sync_replay.predict_uv(path, {})
            self.assertIn("--dry-run", run.call_args.args)
            self.assertIn("--locked", run.call_args.args)
            return result

    def test_upgrade_counts_once_and_can_outweigh_unchanged_packages(self):
        result = self.predict([("big-tool", "uninstalled"), ("big-tool", "installed")])
        for metric, changed, total, choice in (("packages", 1, 3, "candidate"), ("bytes", 800, 1000, "clean")):
            estimate = result[metric]
            self.assertEqual((estimate["changed"], estimate["total"], estimate["choice"]), (changed, total, choice))

    def test_addition_and_removal_count_separately(self):
        result = self.predict([("old", "uninstalled"), ("new", "installed")])
        self.assertEqual(result["packages"]["total"], 4)
        self.assertEqual(result["packages"]["changed"], 2)
        self.assertEqual(result["packages"]["choice"], "clean")
        self.assertEqual(result["bytes"]["changed"], 100)
        self.assertEqual(result["bytes"]["choice"], "candidate")

    def test_empty_plan_and_inconsistent_plan(self):
        for estimate in self.predict([]).values():
            self.assertEqual(estimate["changed"], 0)
            self.assertEqual(estimate["choice"], "candidate")
        with self.assertRaises(ValueError):
            self.predict([("missing", "uninstalled")])
