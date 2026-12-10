"""Regression tests for prediction_eligibility.py and prediction_sensitivity.py."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prediction_eligibility import build_tracker
from prediction_sensitivity import run, sample_sensitivity, traffic_summary
from scenario_prediction import PRIMARY_METRICS, predict
from test_memo_pipeline import run_model, study_fixture

SCENARIOS = Path(__file__).resolve().parents[1] / "memo_inputs/forecast_scenarios.csv"


class TrackerTests(TestCase):
    """Tests for archive notice parsing, native crosswalk matching, and eligibility invariants."""

    def setUp(self):
        """Create temporary primary and next-day backup CARF notice fixtures with matching timeline."""
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        primary_start, primary_end = "2026-07-14 01:16", "2026-07-14 02:38"
        backup_start, backup_end = "2026-07-15 01:02", "2026-07-15 02:38"
        mission = "STARLINK G15-14 26-42"
        self.net = "2026-07-14 01:28:17"
        vertices = "340000N1200000W TO 330000N1210000W TO 330000N1200000W"
        notice = (f"!CARF 07/173 ZLA AIRSPACE DCC SX {mission} AREA A STNR ALT RESERVATION "
                  f"WI AN AREA DEFINED AS {vertices} TO POINT OF ORIGIN SFC-UNL")
        common = dict(mission=mission, ll2_net_utc=self.net, facility="ZLA", notam_number="07/173",
                      area="A", status="Cancelled", archive_search_date_utc="2026-07-14",
                      issue_utc="2026-07-13 13:50")
        self.notices = self.root / "notices.csv"
        pd.DataFrame([
            dict(**common, attempt_role="primary", start_utc=primary_start, end_utc=primary_end,
                 notice_text=f"{notice} 2607140116-2607140238", cancel_utc="2026-07-14 01:33"),
            dict(**common, attempt_role="next-day backup", start_utc=backup_start, end_utc=backup_end,
                 notice_text=f"{notice} 2607150102-2607150238", cancel_utc="2026-07-14 01:35"),
        ]).to_csv(self.notices, index=False)
        self.timelines = self.root / "timelines.csv"
        pd.DataFrame([dict(ll2_net_utc=self.net, mission="Starlink 15-14", vehicle="Falcon 9 Block 5",
                           landing_type="ASDS", landing_site="fixture", ll2_status="test", source_note="fixture")]
                     ).to_csv(self.timelines, index=False)

    def test_distinct_notice_dates_and_cancellations_do_not_fill_operational_times(self):
        """Verify separate notice dates remain distinct and NOTAM cancellations leave operational times empty."""
        result = build_tracker(self.notices, self.timelines, self.root / "out")
        row = result.iloc[0]
        # 2026-07-14 01:28 UTC converts to Pacific evening date 2026-07-13.
        self.assertEqual(row.launch_pacific_date, "2026-07-13")
        self.assertEqual(row.archive_notice_count, 2)
        self.assertFalse(row.projection_eligible)
        self.assertEqual(row.component_activation_utc, "")
        self.assertEqual(row.component_reopening_utc, "")
        properties = [f["properties"] for f in json.loads(
            (self.root / "out/archive_notice_intervals.geojson").read_text())["features"]]
        backup = next(p for p in properties if p["attempt_role"] == "next-day backup")
        self.assertTrue(backup["published_start_pacific"].startswith("2026-07-14"))
        # Backup notice was cancelled the prior day before its own published start.
        self.assertLess(backup["notice_cancel_utc"], backup["published_start_utc"])

    def test_native_crosswalk_requires_mission_and_pacific_date(self):
        """Verify native event matching requires both mission name and Pacific date, plus finite metrics."""
        coverage = self.root / "coverage.csv"
        pd.DataFrame([
            ["correct", "Falcon 9 | Starlink Group 15-14", "2026-07-13", 4, "fixture"],
            ["wrong_day", "Falcon 9 | Starlink Group 15-14", "2026-07-14", 4, "fixture"],
            ["wrong_mission", "Falcon 9 | Starlink Group 15-15", "2026-07-13", 4, "fixture"],
        ], columns=["launch_id", "launch_name", "launch_pacific_date",
                    "unique_component_blocks", "source_url"]).to_csv(coverage, index=False)
        model = self.root / "historical_event_impacts.csv"
        eligible = dict(event_id="wrong_day", status="retained", projection_eligible=True,
                        **dict(zip(PRIMARY_METRICS, [1, 4, -1])))
        pd.DataFrame([eligible]).to_csv(model, index=False)
        row = build_tracker(self.notices, self.timelines, self.root / "out", coverage_path=coverage,
                            events_path=model).iloc[0]
        self.assertEqual(row.event_id, "correct")
        self.assertFalse(row.projection_eligible)
        pd.DataFrame([dict(eligible, event_id="correct")]).to_csv(model, index=False)
        matched = build_tracker(self.notices, self.timelines, self.root / "matched", coverage_path=coverage,
                                events_path=model).iloc[0]
        self.assertTrue(matched.projection_eligible)
        self.assertEqual(matched.component_reopening_utc, "")
        # Missing primary metric on an eligible row must fail before creating the output directory.
        pd.DataFrame([dict(eligible, event_id="correct", additional_distance_km="")]).to_csv(model, index=False)
        with self.assertRaisesRegex(ValueError, "finite number"):
            build_tracker(self.notices, self.timelines, self.root / "invalid", coverage_path=coverage,
                          events_path=model)
        self.assertFalse((self.root / "invalid").exists())

    def test_notice_text_must_match_archive_mission_and_serial(self):
        """Verify notice text mission or serial mismatches reject the run without writing outputs."""
        notes = pd.read_csv(self.notices)
        for mismatched in ("STARLINK G15-141 26-42", "STARLINK G15-14 26-142"):
            with self.subTest(mismatched=mismatched):
                wrong = notes.copy()
                wrong.loc[0, "notice_text"] = notes.loc[0, "notice_text"].replace("STARLINK G15-14 26-42", mismatched)
                wrong.to_csv(self.notices, index=False)
                with self.assertRaisesRegex(ValueError, "mission or serial"):
                    build_tracker(self.notices, self.timelines, self.root / "invalid")
                self.assertFalse((self.root / "invalid").exists())


class SensitivityTests(TestCase):
    """Tests for paired traffic scaling, leave-one-out sensitivity, and production parity."""

    def test_multipliers_scale_same_percentiles_and_preserve_signed_results(self):
        """Verify multiplier changes scale paired quantiles proportionally while preserving negative tails."""
        rows = traffic_summary(np.array([[-6], [-3], [1], [5]]), [PRIMARY_METRICS[0]], [1.016, 1.021])
        for metric in ("mean", "median", "p05", "p95"):
            self.assertAlmostEqual(rows[1][metric], rows[0][metric] * 1.021 / 1.016)
        self.assertLess(rows[1]["p05"], 0)

    def test_sample_sensitivity_omits_whole_events_and_respects_minimum(self):
        """Verify leave-one-out sensitivity requires >=3 events and removes each event cleanly."""
        events = pd.DataFrame(dict(event_id=["a", "b", "c"], distance=[-4, 2, 8]))
        self.assertEqual(sample_sensitivity(events.iloc[:2], ["distance"], 10, 1.1), [])
        rows = sample_sensitivity(events, ["distance"], 10, 1.1)
        self.assertAlmostEqual(rows[-1]["all_events_expected"], 22)
        self.assertAlmostEqual(rows[-1]["without_event_expected"], -11)

    def test_real_preview_rejects_unreviewed_events_before_writing(self):
        """Verify prediction sensitivity refuses unreviewed historical events before creating output."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            events = root / "events.csv"
            pd.DataFrame([dict(event_id="research_only", projection_eligible=False,
                               **dict(zip(PRIMARY_METRICS, [3, 2, 1])))]).to_csv(events, index=False)
            with self.assertRaisesRegex(ValueError, "at least two"):
                run(SCENARIOS, root / "out", events_path=events)
            self.assertFalse((root / "out").exists())

    @patch("prediction_sensitivity.plot_year")
    @patch("prediction_sensitivity.plot_traffic")
    def test_fixed_seed_baseline_matches_production_and_exports_stay_out_of_its_inputs(self, _traffic, _year):
        """Verify fixed-seed baseline matches predict() and synthetic exports cannot be fed into predict()."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            study_fixture(root)
            observations = pd.read_csv(root / "observations.csv")
            target = observations.window_id.eq("e2_launch")
            observations.loc[target, "distance_km"] += 45
            observations.loc[target, "direct_time_min"] += 4.5
            observations.to_csv(root / "observations.csv", index=False)
            run_model(root)
            events = root / "model/historical_event_impacts.csv"
            predict(events, SCENARIOS, root / "prediction", runs=100, seed=18)
            run(SCENARIOS, root / "sensitivity", events_path=events, runs=100, seed=18)
            columns = ["year", "scenario", "metric", "traffic_multiplier", "mean", "median", "p05", "p95"]
            production = pd.read_csv(root / "prediction/scenario_summary.csv")[columns]
            sensitivity = pd.read_csv(root / "sensitivity/sensitivity_scenario_summary.csv")[columns]
            pd.testing.assert_frame_equal(sensitivity, production)

            # Synthetic CSVs lack historical event schema columns so predict() must reject them.
            run(SCENARIOS, root / "synthetic", synthetic=True, runs=100, seed=18)
            exports = list((root / "synthetic").glob("*.csv"))
            self.assertEqual(len(exports), 3)
            for path in exports:
                with self.subTest(path=path.name), self.assertRaisesRegex(ValueError, "missing columns"):
                    predict(path, SCENARIOS, root / "invalid", runs=100)
                self.assertFalse((root / "invalid").exists())
