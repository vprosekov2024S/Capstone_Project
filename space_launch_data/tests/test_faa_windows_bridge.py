"""FAA-notice window bridge: schema, flags and basis of the draft windows.csv rows."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "faa_notam_archive"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_windows_csv as bridge
from launch_periods import WINDOW_COLUMNS, WINDOW_REVIEWS


class FaaWindowsBridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = bridge.build()

    def test_schema_and_checks(self):
        self.assertEqual(list(self.w.columns), WINDOW_COLUMNS)
        self.assertEqual(len(self.w), 23)
        bridge.check(self.w)

    def test_never_marked_reviewed(self):
        for c in WINDOW_REVIEWS + ["projection_reviewed"]:
            self.assertTrue((self.w[c] == "false").all(), c)
        self.assertTrue((self.w.review_source == "").all())
        self.assertEqual(set(self.w.time_basis), {"published_notam"})
        self.assertEqual(set(self.w.kind), {"launch"})

    def test_times_explicit_utc(self):
        self.assertTrue(self.w.start_utc.str.endswith("Z").all() and self.w.end_utc.str.endswith("Z").all())


if __name__ == "__main__":
    unittest.main()
