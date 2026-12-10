"""Unit tests for 121W gate-crossing latitude shift and placebo/permutation logic."""
from pathlib import Path
import sys
import tempfile
import unittest

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pacific_gate_placebo as pgp


class PacificGatePlaceboTests(unittest.TestCase):
    """Test equal-date 121W gate latitude shifts, slot preservation, and placebo runner outputs."""
    def _sample_cohort(self):
        """Build synthetic member evidence and fixed control slot fixtures for 121W gate-crossing tests."""
        slots = pd.DataFrame([
            {"case_id": "c1", "control_window_id": "w1", "control_pacific_date": "2026-06-10"},
            {"case_id": "c1", "control_window_id": "w2", "control_pacific_date": "2026-06-17"},
            {"case_id": "c1", "control_window_id": "w3", "control_pacific_date": "2026-06-24"},
            {"case_id": "c2", "control_window_id": "u1", "control_pacific_date": "2026-06-10"},
            {"case_id": "c2", "control_window_id": "u2", "control_pacific_date": "2026-06-17"},
        ])
        members = pd.DataFrame([
            # c1 outbound LAX->HNL: 121W is end_latitude. w1 has TWO peers (must get equal date weight!)
            {"case_id": "c1", "event_id": "e1", "window_id": "t1", "role": "target", "Origin": "LAX", "Dest": "HNL",
             "coastal_segment_measurable": True, "distance_km": 170.0,
             "start_longitude": -119.2, "start_latitude": 33.8, "end_longitude": -121.0, "end_latitude": 33.0},
            {"case_id": "c1", "event_id": "e1", "window_id": "w1", "role": "control", "Origin": "LAX", "Dest": "HNL",
             "coastal_segment_measurable": True, "distance_km": 168.0,
             "start_longitude": -119.2, "start_latitude": 33.8, "end_longitude": -121.0, "end_latitude": 34.0},
            {"case_id": "c1", "event_id": "e1", "window_id": "w1", "role": "control", "Origin": "LAX", "Dest": "HNL",
             "coastal_segment_measurable": True, "distance_km": 168.0,
             "start_longitude": -119.2, "start_latitude": 33.8, "end_longitude": -121.0, "end_latitude": 34.0},
            {"case_id": "c1", "event_id": "e1", "window_id": "w2", "role": "control", "Origin": "LAX", "Dest": "HNL",
             "coastal_segment_measurable": True, "distance_km": 169.0,
             "start_longitude": -119.2, "start_latitude": 33.8, "end_longitude": -121.0, "end_latitude": 33.5},
            {"case_id": "c1", "event_id": "e1", "window_id": "w3", "role": "control", "Origin": "LAX", "Dest": "HNL",
             "coastal_segment_measurable": True, "distance_km": 170.0,
             "start_longitude": -119.2, "start_latitude": 33.8, "end_longitude": -121.0, "end_latitude": 33.0},
            # c2 inbound HNL->LAX: missing u2 -> must NOT be marked complete!
            {"case_id": "c2", "event_id": "e2", "window_id": "t2", "role": "target", "Origin": "HNL", "Dest": "LAX",
             "coastal_segment_measurable": True, "distance_km": 171.0,
             "start_longitude": -121.0, "start_latitude": 32.5, "end_longitude": -119.2, "end_latitude": 33.8},
            {"case_id": "c2", "event_id": "e2", "window_id": "u1", "role": "control", "Origin": "HNL", "Dest": "LAX",
             "coastal_segment_measurable": True, "distance_km": 171.0,
             "start_longitude": -121.0, "start_latitude": 32.5, "end_longitude": -119.2, "end_latitude": 33.8},
        ])
        members["measurement_candidate_usable"] = True
        return members, slots

    def test_equal_date_weighting_and_missing_control_slot_preservation(self):
        """Verify equal-date 121W averaging, missing slot preservation, unresolved status filtering, and False causal flags."""
        members, slots = self._sample_cohort()
        cases, placebos = pgp.compute_case_gate_comparisons(members, slots)
        c1 = cases[cases.case_id == "c1"].iloc[0]
        c2 = cases[cases.case_id == "c2"].iloc[0]
        self.assertTrue(c1["complete"])
        self.assertFalse(c2["complete"])
        self.assertEqual(c2["status"], "missing_control_date_segment")
        # Equal date weight for c1: (34.0 + 33.5 + 33.0) / 3 = 33.5 (NOT pooled (34+34+33.5+33)/4 = 33.625!)
        self.assertAlmostEqual(c1["control_equal_date_121w_lat"], 33.5, places=6)
        self.assertAlmostEqual(c1["signed_121w_shift_deg"], -0.5, places=6)
        self.assertFalse(c1["actual_activation_verified"])
        self.assertFalse(c1["causal_effect_estimated"])
        self.assertEqual(len(placebos), 3)

        # Verify canonical case_evidence status filter withholds unresolved identity cases
        case_ev = pd.DataFrame([
            {"case_id": "c1", "status": "target_identity_clock_or_route_unresolved"},
            {"case_id": "c2", "status": "endpoint_review_required"},
        ])
        cases_filtered, _ = pgp.compute_case_gate_comparisons(members, slots, case_ev)
        self.assertFalse(cases_filtered[cases_filtered.case_id == "c1"].iloc[0]["complete"])
        self.assertEqual(cases_filtered[cases_filtered.case_id == "c1"].iloc[0]["status"], "target_identity_clock_or_route_unresolved")

    def test_end_to_end_runner_writes_outputs_and_unverified_flags(self):
        """Verify run_gate_placebo writes the placebo figure, counts complete cases, and keeps activation unverified."""
        members, slots = self._sample_cohort()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            in_dir = p / "in"
            in_dir.mkdir()
            members.to_csv(in_dir / "case_member_evidence.csv", index=False)
            slots.to_csv(in_dir / "all_fixed_control_dates.csv", index=False)
            res = pgp.run_gate_placebo(in_dir, p / "out", runs=200, seed=7)
            self.assertFalse(res["actual_activation_verified"])
            self.assertEqual(res["complete_fixed_cases"], 1)
            self.assertTrue((p / "out" / "gate_121w_placebo_test.png").is_file())


if __name__ == "__main__":
    unittest.main()
