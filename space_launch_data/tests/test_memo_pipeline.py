"""Synthetic research-method checks; no fabricated observations enter real results."""
import json
from contextlib import redirect_stdout
import io
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import launch_periods as lp
import memo_pipeline as pipeline
import memo_tracks as tracks
import scenario_prediction as prediction
from memo_common import utc


def study_fixture(root, control_count=4):
    """Write synthetic windows, comparisons, and observations CSVs into root for launch-period tests."""
    windows, pairs, obs = [], [], []
    for event, date in [("e1", "2026-07-01T12:00Z"), ("e2", "2026-07-02T12:00Z")]:
        start = pd.Timestamp(date)
        for i in range(control_count + 1):
            wid = event + ("_launch" if i == 0 else f"_c{i}")
            at = start - pd.Timedelta(f"{i * 7}d")
            windows.append(dict(window_id=wid, event_id=event if i == 0 else "",
                kind="launch" if i == 0 else "control", start_utc=at.isoformat(),
                end_utc=(at + pd.Timedelta("30min")).isoformat(),
                time_basis="actual_activation" if i == 0 else "reviewed_nonlaunch",
                timing_source="SYNTHETIC timing evidence", review_source="SYNTHETIC complete review",
                projection_reviewed=True, **{c: True for c in lp.WINDOW_REVIEWS}))
            if i:
                pairs.append(dict(launch_window_id=event + "_launch", control_window_id=wid,
                                  comparison_reviewed=True, source="SYNTHETIC matched review"))
            for route, distances in [("A", [150, 170] if i == 0 else [100 + (i-1)*10]),
                                     ("C", [300] if i == 0 else [200 + (i-1)*10]*3)]:
                for n, distance in enumerate(distances):
                    fid = f"{wid}_{route}_{n}"
                    obs.append(dict(window_id=wid, flight_id=fid, physical_flight_id=fid,
                        origin=route, destination="B" if route == "A" else "D", aircraft_category="jet",
                        measurement_scope="full_flight", scope_id="reviewed_full_flight",
                        scope_reviewed=True, cohort_reviewed=True, timing_aligned=True,
                        reference_time_utc=(at + pd.Timedelta("5min")).isoformat(), source="SYNTHETIC cohort",
                        direct_time_min=distance/10, direct_time_reviewed=True, track_quality_ok=True,
                        distance_km=distance, start_longitude=-120, start_latitude=35,
                        end_longitude=-119, end_latitude=35))
    for name, rows in [("windows.csv", windows), ("comparisons.csv", pairs), ("observations.csv", obs)]:
        pd.DataFrame(rows).to_csv(root / name, index=False)


def run_model(root, name="model", **kwargs):
    """Run launch_periods.model against synthetic fixture CSVs under root with 100 bootstrap runs."""
    return lp.model(root / "windows.csv", root / "comparisons.csv", root / "observations.csv",
                    root / name, bootstrap_runs=100, **kwargs)


def scenarios():
    """Return a synthetic three-tier scenario DataFrame for prediction tests."""
    return pd.DataFrame([dict(scenario=name, year=2030, annual_launch_count=n,
        traffic_multiplier=1.2, launch_count_basis="team_assumption", source_or_assumption="SYNTHETIC assumption",
        traffic_basis="team_assumption", traffic_source_or_assumption="SYNTHETIC assumption")
        for name, n in [("low", 0), ("expected", 20), ("high", 40)]])


class TrackTests(unittest.TestCase):
    """Test suite for track QC metrics, microsecond timing, duplicate handling, and preparation."""

    def test_raw_measurement_runs_without_reviewed_cohort(self):
        """Verify tracks.measure computes QC-filtered track metrics without cohort tables and feeds HTML reporting."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f = self.frame()
            f["flight_id"] = "observed_scope"
            gap = self.frame((0, 60, 600))
            gap["flight_id"] = "gapped_scope"
            pd.concat([f, gap]).to_parquet(root / "tracks.parquet", index=False)
            result = tracks.measure([root / "tracks.parquet"], root / "measure")
            self.assertEqual(result["summary"]["scoped_tracks"], 2)
            self.assertEqual(result["summary"]["usable_contiguous_tracks"], 1)
            got = pd.read_parquet(root / "measure" / "track_metrics.parquet").set_index("flight_id")
            self.assertTrue(pd.isna(got.loc["gapped_scope", "distance_km"]))
            self.assertNotIn("window_id", got.columns)
            pipeline.report([root / "measure"], root / "report")
            self.assertIn('"scoped_tracks": 2', (root / "report" / "analysis.html").read_text().replace("&quot;", '"'))

    def frame(self, times=(0, 60, 120), category=1):
        """Build a synthetic track DataFrame for given epoch seconds and point category."""
        return pd.DataFrame(dict(timestamp_utc=pd.to_datetime(times, unit="s", utc=True),
            longitude=np.linspace(-120, -119.9, len(times)), latitude=35, category=category))

    def test_distance_gap_never_becomes_complete_flight(self):
        """Verify a time gap fails track_quality_ok and leaves total distance_km as None despite valid subsegments."""
        m = tracks.track_metrics(self.frame((0, 60, 600)))  # 540s step exceeds 120s QC gap limit.
        self.assertFalse(m["track_quality_ok"])
        self.assertIsNone(m["distance_km"])
        self.assertGreater(m["valid_segment_distance_km"], 0)  # First 60s segment remains valid, not bridged.

    def test_microsecond_timestamps_have_correct_duration(self):
        """Verify microsecond-resolution UTC timestamps produce accurate observed_span_min."""
        f = self.frame()
        f.timestamp_utc = f.timestamp_utc.dt.as_unit("us")
        m = tracks.track_metrics(f)
        self.assertTrue(m["track_quality_ok"])
        self.assertAlmostEqual(m["observed_span_min"], 2)

    def test_predicted_categories_cannot_be_observations(self):
        """Verify non-observed track category values fail track_quality_ok."""
        # Category 2 indicates predicted/extrapolated points, not observed category 1 surveillance.
        self.assertFalse(tracks.track_metrics(self.frame(category=2))["track_quality_ok"])

    def test_conflicts_fail_but_identical_duplicates_are_removed(self):
        """Verify identical duplicate points pass QC while conflicting duplicate timestamps fail QC."""
        f = self.frame()
        self.assertTrue(tracks.track_metrics(pd.concat([f, f.iloc[[0]]]))["track_quality_ok"])
        other = f.iloc[[0]].copy()
        other.longitude -= .1
        self.assertFalse(tracks.track_metrics(pd.concat([f, other]))["track_quality_ok"])

    def test_prepare_joins_only_requested_tracks_and_preserves_missing(self):
        """Verify tracks.prepare joins metrics for requested cohort tracks and keeps missing tracks as NaN distance."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            study_fixture(root)
            cohort = pd.read_csv(root / "observations.csv").iloc[:2][tracks.COHORT_COLUMNS]
            cohort.to_csv(root / "cohort.csv", index=False)
            f = self.frame()
            f["flight_id"] = cohort.iloc[0].flight_id
            f.to_parquet(root / "tracks.parquet", index=False)
            tracks.prepare([root / "tracks.parquet"], root / "cohort.csv", root / "prepare")
            got = pd.read_csv(root / "prepare" / "observations.csv")
            self.assertTrue(got.iloc[0].track_quality_ok)
            self.assertFalse(got.iloc[1].track_quality_ok)
            self.assertTrue(pd.isna(got.iloc[1].distance_km))


class LaunchPeriodTests(unittest.TestCase):
    """Test suite for matched launch-period modeling, control weights, and missingness invariants."""

    def test_route_mix_not_raw_totals_and_window_weighted_baseline(self):
        """Verify lp.model computes route-mix and window-weighted baselines, placebo groups, and confidence intervals."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            study_fixture(root)
            result = run_model(root)
            events = pd.read_csv(root / "model" / "historical_event_impacts.csv")
            # Route A (2 flights, mean 160 vs 115) + route C (1 flight, 300 vs 215) -> equal-window excess 175 km.
            np.testing.assert_allclose(events.additional_distance_km, 175)
            np.testing.assert_allclose(events.additional_time_min, 17.5)
            self.assertEqual(events.potentially_affected_flights.tolist(), [3, 3])
            self.assertTrue(events.projection_eligible.all())
            self.assertEqual(result["coverage"]["evaluated_placebo_groups"], 16)
            self.assertTrue((events.distance_baseline_ci95_low_km >= 130).all())
            self.assertTrue((events.distance_baseline_ci95_high_km <= 220).all())

    def test_three_controls_cannot_provide_three_control_placebos(self):
        """Verify three control windows retain complete events while leaving zero evaluated four-window placebo groups."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            study_fixture(root, control_count=3)
            result = run_model(root)
            self.assertEqual(result["coverage"]["retained_complete_events"], 2)
            self.assertEqual(result["coverage"]["evaluated_placebo_groups"], 0)

    def test_two_windows_are_insufficient_even_with_many_flights(self):
        """Verify having only two control windows yields zero retained complete events and NaN additional distances."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            study_fixture(root, control_count=2)
            result = run_model(root)
            self.assertEqual(result["coverage"]["retained_complete_events"], 0)
            events = pd.read_csv(root / "model" / "historical_event_impacts.csv")
            self.assertTrue(events.additional_distance_km.isna().all())

    def test_one_unreviewed_control_removes_support(self):
        """Verify marking one control window weather_reviewed=False eliminates retained complete events."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            study_fixture(root, control_count=3)
            f = pd.read_csv(root / "windows.csv")
            f.loc[f.window_id.str.endswith("c1"), "weather_reviewed"] = False
            f.to_csv(root / "windows.csv", index=False)
            self.assertEqual(run_model(root)["coverage"]["retained_complete_events"], 0)

    def test_unequal_duration_is_rejected(self):
        """Verify a control window whose duration differs from its launch window is excluded from retained events."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            study_fixture(root, control_count=3)
            f = pd.read_csv(root / "windows.csv")
            for i in f.index[f.window_id.str.endswith("c1")]:
                f.loc[i, "end_utc"] = (pd.Timestamp(f.loc[i, "end_utc"]) + pd.Timedelta("1min")).isoformat()
            f.to_csv(root / "windows.csv", index=False)
            self.assertEqual(run_model(root)["coverage"]["retained_complete_events"], 0)

    def test_missing_tracks_do_not_count_as_zero_impact(self):
        """Verify failing track QC marks the event as partial_cohort_estimate and ineligible for projection."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            study_fixture(root)
            f = pd.read_csv(root / "observations.csv")
            target = (f.window_id == "e1_launch") & (f.origin == "C")
            f.loc[target, "track_quality_ok"] = False
            f.to_csv(root / "observations.csv", index=False)
            run_model(root)
            events = pd.read_csv(root / "model" / "historical_event_impacts.csv").set_index("event_id")
            self.assertEqual(events.loc["e1", "status"], "partial_cohort_estimate")
            self.assertFalse(events.loc["e1", "projection_eligible"])
            self.assertEqual(events.loc["e1", "retained_flights"], 2)

    def test_duplicate_physical_flight_cannot_inflate_launch_count(self):
        """Verify assigning the same physical_flight_id to multiple launch events raises ValueError."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            study_fixture(root)
            f = pd.read_csv(root / "observations.csv")
            f.loc[f.window_id == "e2_launch", "physical_flight_id"] = f.loc[f.window_id == "e1_launch", "physical_flight_id"].to_numpy()
            f.to_csv(root / "observations.csv", index=False)
            with self.assertRaisesRegex(ValueError, "multiple events"):
                run_model(root)

    def test_negative_distance_differences_are_retained(self):
        """Verify shorter launch-window tracks preserve negative additional_distance_km values instead of clamping to zero."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            study_fixture(root)
            f = pd.read_csv(root / "observations.csv")
            f.loc[f.window_id.str.endswith("launch"), "distance_km"] = 50
            f.to_csv(root / "observations.csv", index=False)
            run_model(root)
            e = pd.read_csv(root / "model" / "historical_event_impacts.csv")
            self.assertTrue(e.additional_distance_km.lt(0).all())

    def test_surveillance_span_does_not_become_direct_time(self):
        """Verify observed_span_min is not substituted for direct_time_min when direct_time_reviewed is False."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            study_fixture(root)
            f = pd.read_csv(root / "observations.csv")
            f["direct_time_reviewed"] = False
            f["observed_span_min"] = 100
            f.to_csv(root / "observations.csv", index=False)
            run_model(root)
            self.assertTrue(pd.read_csv(root / "model" / "historical_event_impacts.csv").additional_time_min.isna().all())

    def test_published_schedule_is_not_active_restriction(self):
        """Verify launch windows with time_basis='published_notam' yield zero retained complete events."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            study_fixture(root)
            f = pd.read_csv(root / "windows.csv")
            f.loc[f.kind == "launch", "time_basis"] = "published_notam"  # Published NOTAM is not actual activation.
            f.to_csv(root / "windows.csv", index=False)
            self.assertEqual(run_model(root)["coverage"]["retained_complete_events"], 0)


class PredictionTests(unittest.TestCase):
    """Test suite for joint scenario resampling, validation guards, holdout checks, and secondary costs."""

    def events(self, n=2):
        """Build a synthetic DataFrame of n projection-eligible event impact rows."""
        return pd.DataFrame(dict(event_id=[str(i) for i in range(n)], projection_eligible=True,
            additional_distance_km=np.arange(1, n+1)*100,
            potentially_affected_flights=np.arange(1, n+1)*10,
            excess_flagged_flights=np.arange(1, n+1)*5))

    def test_joint_draws_preserve_distance_count_relationship(self):
        """Verify joint_draws resamples event rows together so per-event ratios remain intact across draws."""
        e, metrics = prediction.historical_sample(self.events())
        a = prediction.joint_draws(e, metrics, 100, 1.3, 500, np.random.default_rng(12))
        np.testing.assert_allclose(a[:, 0], a[:, 1]*10)
        np.testing.assert_allclose(a[:, 1], a[:, 2]*2)

    def test_zero_launches_and_zero_traffic_give_zero(self):
        """Verify joint_draws returns all zeros when either launch count or traffic multiplier is zero."""
        e, metrics = prediction.historical_sample(self.events())
        for launches, traffic in [(0, 1.2), (10, 0)]:
            a = prediction.joint_draws(e, metrics, launches, traffic, 100, np.random.default_rng(12))
            self.assertTrue((a == 0).all())

    def test_invalid_or_national_scenario_basis_is_rejected(self):
        """Verify validate_scenarios rejects national_faa_forecast launch bases and fractional annual launch counts."""
        s = scenarios()
        s.loc[0, "launch_count_basis"] = "national_faa_forecast"
        with self.assertRaises(ValueError):
            prediction.validate_scenarios(s)
        s = scenarios()
        s["annual_launch_count"] = s.annual_launch_count.astype(float)
        s.loc[1, "annual_launch_count"] = 1.2
        with self.assertRaises(ValueError):
            prediction.validate_scenarios(s)

    def test_missing_metric_cannot_be_sampled_from_different_events(self):
        """Verify historical_sample raises ValueError when a core distance metric contains NaN."""
        e = self.events()
        e.loc[0, "additional_distance_km"] = np.nan
        with self.assertRaises(ValueError):
            prediction.historical_sample(e)

    def test_incomplete_optional_time_is_omitted(self):
        """Verify historical_sample drops additional_time_min when any event is missing it."""
        e = self.events()
        e["additional_time_min"] = [1, np.nan]
        _, metrics = prediction.historical_sample(e)
        self.assertNotIn("additional_time_min", metrics)

    def test_holdout_reports_historical_average_tie(self):
        """Verify holdout compares simulation MAE against historical average and returns insufficient_events for small samples."""
        e, metrics = prediction.historical_sample(self.events(8))
        result, rows = prediction.holdout(e, metrics)
        self.assertEqual(result["simulation_expected_mae"], result["historical_average_mae"])
        self.assertFalse(result["outperforms_historical_average"])
        self.assertEqual(len(rows), 24)
        self.assertEqual(prediction.holdout(self.events(), metrics)[0]["status"], "insufficient_events")

    def test_direct_time_preferred_and_fuel_is_not_counted_twice(self):
        """Verify secondary_draws prefers reviewed direct time over speed conversion and preserves signed distance cost fallback."""
        assumption = dict(speed_km_per_min=10, fuel_us_gallons_per_minute=2,
            nonfuel_usd_per_minute=3, fuel_price_usd_per_gallon=4)
        extra, basis = prediction.secondary_draws(np.array([[100., 5.]]),
            ["additional_distance_km", "additional_time_min"], assumption)
        self.assertEqual(basis, "reviewed_direct_time")
        # 5 min * (3 nonfuel + 2 gal/min * $4/gal = $11/min) = $55.
        self.assertEqual(extra["additional_cost_usd"][0], 55)
        extra, basis = prediction.secondary_draws(np.array([[-100.]]), ["additional_distance_km"], assumption)
        self.assertEqual(extra["additional_cost_usd"][0], -110)


class PipelineTests(unittest.TestCase):
    """Test suite for end-to-end memo pipeline commands, DST-safe control proposals, and UTC parsing."""

    def test_templates_are_empty_and_never_overwritten(self):
        """Verify memo_pipeline.initialize writes empty templates and refuses to overwrite an existing directory."""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "inputs"
            pipeline.initialize(out)
            self.assertTrue(pd.read_csv(out / "windows.csv").empty)
            with self.assertRaises(ValueError):
                pipeline.initialize(out)

    def test_end_to_end_model_prediction_sensitivity_report(self):
        """Verify end-to-end model, prediction, sensitivity, and report runs without overwriting existing manifest outputs."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            study_fixture(root)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(pipeline.main(["model", "--windows", str(root / "windows.csv"),
                    "--comparisons", str(root / "comparisons.csv"), "--observations", str(root / "observations.csv"),
                    "--bootstrap-runs", "100", "--out", str(root / "model")]), 0)
            scenarios().to_csv(root / "scenarios.csv", index=False)
            result = prediction.predict(root / "model" / "historical_event_impacts.csv",
                root / "scenarios.csv", root / "predict", runs=100)
            self.assertEqual(result["historical_retained_events"], 2)
            summary = pd.read_csv(root / "predict" / "scenario_summary.csv")
            self.assertEqual(len(summary), 12)
            self.assertTrue(summary.loc[summary.scenario == "low", "median"].eq(0).all())
            pipeline.sensitivity(root / "windows.csv", root / "comparisons.csv", root / "observations.csv",
                root / "sensitivity", bootstrap_runs=100)
            pipeline.report([root / "model", root / "predict"], root / "report")
            self.assertIn("Potentially affected flights", (root / "report" / "analysis.html").read_text())
            before = (root / "predict" / "manifest.json").read_bytes()
            with self.assertRaises(ValueError):
                prediction.predict(root / "model" / "historical_event_impacts.csv",
                    root / "scenarios.csv", root / "predict", runs=100)
            self.assertEqual(before, (root / "predict" / "manifest.json").read_bytes())

    def test_control_proposals_preserve_local_clock_across_dst(self):
        """Verify suggest_controls preserves the Pacific local hour across a DST boundary with weather_reviewed=False."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            study_fixture(root)
            w = pd.read_csv(root / "windows.csv").iloc[[0]].copy()
            w["start_utc"], w["end_utc"] = "2026-11-04T20:00Z", "2026-11-04T20:30Z"
            w.to_csv(root / "launch.csv", index=False)
            pipeline.suggest_controls(root / "launch.csv", root / "proposed", weeks=2)
            c = pd.read_csv(root / "proposed" / "windows.csv")
            starts = c.start_utc.map(lambda x: utc(x).tz_convert("America/Los_Angeles"))
            self.assertTrue(starts.map(lambda x: x.hour).eq(12).all())  # Preserves 12:00 Pacific across fall-back DST.
            self.assertFalse(c.loc[c.kind == "control", "weather_reviewed"].any())

    def test_naive_time_is_not_silently_utc(self):
        """Verify memo_common.utc raises ValueError on timezone-naive timestamp strings."""
        with self.assertRaises(ValueError):
            utc("2026-07-01T12:00")


if __name__ == "__main__":
    unittest.main()
