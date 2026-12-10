"""FAA-notice window bridge: schema, flags and basis of the draft windows.csv rows."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "faa_notam_archive"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_windows_csv as bridge
from launch_periods import WINDOW_COLUMNS, WINDOW_REVIEWS


class FaaWindowsBridge(unittest.TestCase):
    """Tests for the FAA archive to draft windows.csv bridge output."""

    @classmethod
    def setUpClass(cls):
        """Build the draft launch-window DataFrame once for all assertions in this test class."""
        cls.w = bridge.build()

    def test_schema_and_checks(self):
        """Verify draft table matches WINDOW_COLUMNS, covers 23 launches, and passes validation checks."""
        self.assertEqual(list(self.w.columns), WINDOW_COLUMNS)
        self.assertEqual(len(self.w), 23)
        bridge.check(self.w)

    def test_never_marked_reviewed(self):
        """Verify all review flags stay false, review_source stays empty, and time_basis is published_notam."""
        # Draft FAA archive windows must never auto-attest review flags or claim verified release times.
        for c in WINDOW_REVIEWS + ["projection_reviewed"]:
            self.assertTrue((self.w[c] == "false").all(), c)
        self.assertTrue((self.w.review_source == "").all())
        self.assertEqual(set(self.w.time_basis), {"published_notam"})
        self.assertEqual(set(self.w.kind), {"launch"})

    def test_times_explicit_utc(self):
        """Verify both start_utc and end_utc carry explicit UTC 'Z' suffixes."""
        # Explicit 'Z' suffixes guard against naive-timestamp ambiguity in downstream memo_common.utc().
        self.assertTrue(self.w.start_utc.str.endswith("Z").all() and self.w.end_utc.str.endswith("Z").all())


if __name__ == "__main__":
    unittest.main()
