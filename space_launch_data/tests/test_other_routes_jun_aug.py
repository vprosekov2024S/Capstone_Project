"""Unit tests for multi-corridor classification and launch-date control exclusions."""
from pathlib import Path
import sys
import tempfile
import unittest

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import multi_corridor_vandenberg_review as tor


class MultiRouteVerificationTests(unittest.TestCase):
    """Test suite for multi-corridor airport/fix classification and launch-date exclusion tables."""

    def test_fix_radial_origins_are_not_misclassified_as_non_lax_airports(self):
        """Verify is_true_airport_code and classify_corridor distinguish radial fixes from ICAO airports across Pacific and coastal corridors."""
        self.assertFalse(tor.is_true_airport_code("LAX253017"))
        self.assertFalse(tor.is_true_airport_code("VTU130016"))
        self.assertFalse(tor.is_true_airport_code("?"))
        self.assertTrue(tor.is_true_airport_code("KLAX"))
        self.assertTrue(tor.is_true_airport_code("PHNL"))
        # Outbound with LAX radial fix to PHNL -> Outbound -> Hawaii (All Departures), NOT "Other Mainland-Hawaii"
        self.assertEqual(
            tor.classify_corridor("LAX253017", "PHNL", -119.5, 33.8),
            "Outbound -> Hawaii (All Departures)",
        )
        # Oceanic fix inbound to KLAX -> Pacific/Hawaii Arrival -> LAX
        self.assertEqual(
            tor.classify_corridor("DINTY273114", "KLAX", -122.4, 33.2),
            "Pacific/Hawaii Arrival -> LAX",
        )
        # Overland radial fix AVE245044 -> KSFO -> California North-South / Coastal
        self.assertEqual(
            tor.classify_corridor("AVE245044", "KSFO", -119.8, 35.1),
            "California North-South / Coastal",
        )

    def test_excluded_launch_dates_include_ussf366_from_past_launches(self):
        """Verify build_excluded_launch_dates includes Vandenberg (VSFB) launch dates while excluding non-Vandenberg sites."""
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            pd.DataFrame([
                {"event_id": "u1", "name": "USSF-366", "pacific_date": "2026-08-15", "start_utc": None, "end_utc": None},
            ]).to_csv(p / "inv.csv", index=False)
            pd.DataFrame([
                {"Launch Date and Time (UTC)": "2026 AUG 15 1730", "Launch Site (Abbrv.)": "VSFB"},
                {"Launch Date and Time (UTC)": "2026 AUG 16 1200", "Launch Site (Abbrv.)": "CCSFS"},
            ]).to_csv(p / "past.csv", index=False)
            excl = tor.build_excluded_launch_dates(p / "inv.csv", p / "past.csv")
            self.assertIn("2026-08-15", excl)
            self.assertNotIn("2026-08-16", excl)


if __name__ == "__main__":
    unittest.main()
