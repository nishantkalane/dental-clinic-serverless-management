import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "layer" / "python"))
sys.path.insert(0, str(ROOT / "lambdas"))

os.environ.setdefault("DB_HOST", "localhost")
os.environ.setdefault("DB_USER", "test")
os.environ.setdefault("DB_PASS", "test")

from dental_api_handler import time_ranges_overlap


class TimeRangeOverlapTests(unittest.TestCase):
    def test_overlapping_ranges(self):
        self.assertTrue(time_ranges_overlap("09:00", "10:00", "09:30", "09:45"))

    def test_adjacent_ranges_do_not_overlap(self):
        self.assertFalse(time_ranges_overlap("09:00", "09:30", "09:30", "10:00"))

    def test_distinct_ranges_do_not_overlap(self):
        self.assertFalse(time_ranges_overlap("09:00", "09:30", "10:00", "10:30"))


if __name__ == "__main__":
    unittest.main()
