"""Tests for past-launch accuracy audit and 1/3/5-year literature-based scenarios."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import literature_scenarios as lit


class LiteratureScenariosTests(unittest.TestCase):
    """Test suite for external literature-based 1/3/5-year scenario matrices and past-launch audits."""

    def test_multiyear_inputs_produce_1_3_5yr_horizons_and_unapproved_causal_flag(self):
        """Verify estimate_from_literature outputs 1/3/5-year scenario matrices, figures, and unapproved Vandenberg causal flags."""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "lit_out"
            result = lit.estimate_from_literature(lit.DEFAULT_BLOCKS, lit.DEFAULT_SCENARIOS, out)
            self.assertEqual(result["estimate_basis"], "external_literature_estimate")
            self.assertFalse(result["observed_vandenberg_causal_approval"])
            matrix = pd.read_csv(out / "scenario_matrix.csv")
            horizons = pd.read_csv(out / "horizon_summary_1_3_5yr.csv")
            self.assertEqual(len(matrix), 45)  # 5 years x 3 cadences x 3 impact tiers
            self.assertEqual(len(horizons), 27)  # 3 horizons (1,3,5) x 3 cadences x 3 tiers
            self.assertTrue((horizons["estimate_basis"] == "external_literature_estimate").all())
            self.assertFalse(horizons["observed_vandenberg_causal_approval"].any())
            # Verify BOTH annual snapshot IN year 5 (2031: 100 launches) and 5-year cumulative (491 launches)
            row5 = horizons[
                (horizons.horizon_years == 5)
                & (horizons.launch_scenario == "expected")
                & (horizons.impact_tier == "medium")
            ].iloc[0]
            self.assertEqual(int(row5["target_year"]), 2031)
            self.assertEqual(int(row5["annual_launch_count"]), 100)
            self.assertAlmostEqual(row5["annual_affected_flights"], round(14 * 100 * 1.0933, 1), places=1)
            self.assertEqual(int(row5["cumulative_launches"]), 491)
            expected_5yr_flights = sum(
                round(14 * cnt * mult, 1)
                for cnt, mult in [(91, 1.018), (100, 1.0363), (100, 1.055), (100, 1.074), (100, 1.0933)]
            )
            self.assertAlmostEqual(row5["cumulative_affected_flights"], round(expected_5yr_flights, 1), places=1)
            self.assertTrue((out / "annual_in_1_3_5yr_estimates.png").is_file())
            self.assertTrue((out / "cumulative_1_3_5yr_estimates.png").is_file())
            self.assertTrue((out / "report_summary.md").is_file())
            summary = json.loads((out / "summary.json").read_text())
            self.assertEqual(summary["horizons_years"], [1, 3, 5])

    def test_past_launch_accuracy_audit_on_synthetic_records(self):
        """Verify analyze_past_launches tallies VSFB launches, checks NET containment in FAA plans, and leaves activation unverified."""
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            pd.DataFrame([
                {"Launch Date and Time (UTC)": "2025 JAN 10 1200", "Launch Site (Abbrv.)": "VSFB", "Launch Vehicle": "Falcon 9 Block 5"},
                {"Launch Date and Time (UTC)": "2026 JAN 10 1200", "Launch Site (Abbrv.)": "VSFB", "Launch Vehicle": "Falcon 9 Block 5"},
                {"Launch Date and Time (UTC)": "2026 FEB 10 1200", "Launch Site (Abbrv.)": "VSFB", "Launch Vehicle": "Falcon 9 Block 5"},
                {"Launch Date and Time (UTC)": "2026 FEB 15 1200", "Launch Site (Abbrv.)": "CCSFS", "Launch Vehicle": "Falcon 9 Block 5"},
            ]).to_csv(p / "past.csv", index=False)
            pd.DataFrame([
                {"event_id": "e1", "name": "Falcon 9 | Test", "pacific_date": "2026-06-03", "status": "ok",
                 "start_utc": "2026-06-03T14:00:00Z", "end_utc": "2026-06-03T18:00:00Z"},
            ]).to_csv(p / "inv.csv", index=False)
            pd.DataFrame([
                {"launch_id": "e1", "net_utc": "2026-06-03T15:00:00Z"},
            ]).to_csv(p / "cal.csv", index=False)
            acc, _, _ = lit.analyze_past_launches(p / "past.csv", p / "inv.csv", p / "cal.csv")
            self.assertEqual(acc["actual_2025_total"], 1)
            self.assertEqual(acc["actual_2026_ytd_total"], 2)
            self.assertEqual(acc["faa_plans_net_inside"], 1)
            self.assertAlmostEqual(acc["faa_post_net_buffer_share_pct"], 75.0, places=1)
            self.assertFalse(acc["actual_activation_verified"])

    def test_rejects_non_monotonic_impact_tiers(self):
        """Verify validate_impact_blocks raises ValueError when medium affected flights exceed high tier values."""
        blocks = pd.read_csv(lit.DEFAULT_BLOCKS)
        blocks.loc[blocks.impact_tier == "medium", "affected_flights_per_launch"] = 50
        with self.assertRaisesRegex(ValueError, "must increase from low to medium to high"):
            lit.validate_impact_blocks(blocks)

    def test_rejects_missing_citation(self):
        """Verify validate_impact_blocks raises ValueError when a tier citation is blank."""
        blocks = pd.read_csv(lit.DEFAULT_BLOCKS)
        blocks.loc[blocks.impact_tier == "low", "citation"] = "   "
        with self.assertRaisesRegex(ValueError, "requires citation"):
            lit.validate_impact_blocks(blocks)

    def test_rejects_nm_km_mismatch(self):
        """Verify validate_impact_blocks raises ValueError when kilometer and nautical-mile distance fields disagree."""
        blocks = pd.read_csv(lit.DEFAULT_BLOCKS)
        blocks.loc[blocks.impact_tier == "high", "extra_distance_km_per_flight"] = 200.0
        with self.assertRaisesRegex(ValueError, "Distance km/NM mismatch"):
            lit.validate_impact_blocks(blocks)


if __name__ == "__main__":
    unittest.main()
