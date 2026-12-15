"""Exercise resource pressure and demand windows without filling a real disk."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/twiggle/scripts"))
import policy


class PoolPolicy(unittest.TestCase):
    def test_low_space_preserves_recent_work_and_all_owned_or_uncertain_slots(self):
        now = 2_000_000
        slots = {
            "active": {"updated": 0, "lease": "occupied"},
            "primary": {"updated": 0, "borrowed": True},
            "crashed": {"updated": 0, "pending": "acquire"},
            "recent": {"updated": now - 60},
            "unused": {"updated": now - 1800},
        }
        with patch.object(policy.time, "time", return_value=now):
            self.assertEqual(policy.retirement(slots, False), {})
            self.assertEqual(list(policy.retirement(slots, True)), ["unused"])
            slots.update({str(i): {"updated": now - 7200} for i in range(4)})
            self.assertEqual(set(policy.retirement(slots, False)), {"0", "1", "2", "3"})

    def test_small_volume_and_large_volume_space_limits(self):
        gib = 1024**3
        disk = SimpleNamespace(total=32 * gib, free=2 * gib)
        with patch.object(policy.shutil, "disk_usage", return_value=disk):
            self.assertFalse(policy.pressure("."))
            disk.total = 1024 * gib
            self.assertTrue(policy.pressure("."))
            disk.free = 6 * gib
            self.assertFalse(policy.pressure("."))

    def test_demand_expires_is_scoped_and_cannot_occupy_the_entire_pool(self):
        with patch.object(policy.time, "time", return_value=100_000):
            history = [[1, "app", 8], [99_999, "other", 8]]
            self.assertEqual(policy.predicted(history, "app"), 1)
            self.assertEqual(policy.predicted(history, "other"), 4)
