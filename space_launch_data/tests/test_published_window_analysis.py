"""Regression checks for descriptive estimands, equal-date weights and exposure proxies."""
from pathlib import Path
import sys
import unittest
import tempfile
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from published_window_analysis import (compare_periods,control_timing_conflicts,
    footprint_intersections,members,timing_variant,regional_comparisons)
import pipeline


class PublishedWindowTests(unittest.TestCase):
    """Test equal-date baseline weighting, fixed-stratum missingness, and half-open footprint checks."""
    def fixtures(self):
        """Build synthetic scope distance rows and weekly launch/control window intervals."""
        t=pd.Timestamp("2026-07-21T14:00Z")
        windows={k:dict(start_utc=t+pd.Timedelta(weeks=i),end_utc=t+pd.Timedelta(weeks=i,hours=1))
                 for k,i in [("target",0),("c1",-1),("c2",-2),("c3",1)]}
        rows=[]
        for wid,distances in [("target",[500]),("c1",[400]),("c2",[600,600,600]),("c3",[800])]:
            for i,distance in enumerate(distances):
                rows.append(dict(flight_key=f"{wid}{i}",association_id=f"{wid}{i}",callsign="TEST1",aircraft_type="B738",
                    scheduled_departure_utc=windows[wid]["start_utc"],distance_km=distance,boundary_missing_seconds=0,
                    start_longitude=-118.4,start_latitude=33.94,end_longitude=-122.37,end_latitude=37.62))
        return pd.DataFrame(rows),windows

    def test_equal_window_weights_not_pooled_flights_and_negative_sign_retained(self):
        """Verify compare_periods applies equal date weights, preserves negative signed differences, and leaves causal flags False."""
        # Equal-date baseline averages c1=400, c2=600, c3=800 -> 600 km (not pooled mean over 5 flights).
        scopes,windows=self.fixtures()
        result,_,flights=compare_periods(scopes,windows,"target",["c1","c2","c3"],[("B738",7)])
        self.assertAlmostEqual(result["signed_mean_difference_km"],-100)
        self.assertAlmostEqual(flights.baseline_mean_km.iloc[0],600)
        self.assertFalse(result["causal_effect_estimated"])
        self.assertFalse(result["actual_activation_verified"])

    def test_unequal_control_populations_dont_change_date_weights(self):
        """Verify adding extra flights to one control date does not alter equal-date baseline weighting."""
        scopes,windows=self.fixtures()
        scopes=pd.concat([scopes,scopes[scopes.flight_key.eq("c10")].assign(flight_key="another",association_id="another")])
        result,_,_=compare_periods(scopes,windows,"target",["c1","c2","c3"],[("B738",7)])
        self.assertAlmostEqual(result["signed_mean_difference_km"],-100)

    def test_missing_fixed_stratum_blocks_aggregate_instead_of_dropping_it(self):
        """Verify missing support for a fixed stratum blocks aggregate totals instead of silently dropping it."""
        scopes,windows=self.fixtures()
        result,groups,_=compare_periods(scopes,windows,"target",["c1","c2","c3"],[("B738",7),("A320",7)])
        self.assertEqual(result["status"],"insufficient_fixed_stratum_support")
        self.assertIsNone(result["signed_total_difference_km"])
        self.assertEqual(len(groups),2)

    def test_endpoint_conflict_blocks_descriptive_total(self):
        """Verify endpoint coordinate conflict withholds signed_total_difference_km."""
        scopes,windows=self.fixtures();scopes.loc[scopes.flight_key.eq("c10"),"start_longitude"]=-110
        result,_,_=compare_periods(scopes,windows,"target",["c1","c2","c3"],[("B738",7)])
        self.assertIsNone(result["signed_total_difference_km"])

    def test_duplicate_control_ids_never_count_as_independent_windows(self):
        """Verify duplicate control window IDs raise ValueError in compare_periods."""
        scopes,windows=self.fixtures()
        with self.assertRaises(ValueError):compare_periods(scopes,windows,"target",["c1","c1"],[("B738",7)])

    def test_target_mix_weights_are_retained(self):
        """Verify compare_periods weights stratum differences by target journey counts."""
        scopes,windows=self.fixtures()
        extra=scopes.copy();extra["aircraft_type"]="A320"
        extra.loc[extra.flight_key.str.startswith("target"),"distance_km"]=650
        extra["flight_key"]+="x";extra["association_id"]+="x"
        # Two target A320 journeys vs one B738: (2*50 + 1*-100)/3 = 0.
        second=extra[extra.flight_key.eq("target0x")].copy();second["flight_key"]+="2";second["association_id"]+="2"
        scopes=pd.concat([scopes,extra,second])
        result,_,_=compare_periods(scopes,windows,"target",["c1","c2","c3"],[("B738",7),("A320",7)])
        self.assertAlmostEqual(result["signed_mean_difference_km"],0)
        self.assertEqual(result["target_journeys"],3)

    def test_half_open_schedule_anchor(self):
        """Verify members excludes a flight scheduled exactly at the window end boundary."""
        scopes,windows=self.fixtures();a,b=windows["target"].values()
        at_end=scopes.iloc[[0]].copy();at_end["scheduled_departure_utc"]=b
        self.assertEqual(len(members(pd.concat([scopes,at_end]),a,b)),1)

    def test_timing_assumption_applies_to_all_windows_and_preserves_originals(self):
        """Verify timing_variant shifts all specified windows without mutating originals and rejects invalid durations."""
        _,windows=self.fixtures();old=windows["target"]["start_utc"]
        altered=timing_variant(windows,list(windows),30,10)
        for key in windows:
            self.assertEqual(altered[key]["start_utc"]-windows[key]["start_utc"],pd.Timedelta(minutes=40))
            self.assertEqual(altered[key]["end_utc"]-windows[key]["end_utc"],pd.Timedelta(minutes=20))
        self.assertEqual(windows["target"]["start_utc"],old)
        with self.assertRaises(ValueError):timing_variant(windows,["target"],0,30)

    def track(self,t=None):
        """Return a minimal three-point synthetic UTC track DataFrame."""
        t=t or pd.Timestamp("2026-07-21T14:00Z")
        return pd.DataFrame(dict(timestamp_utc=[t+pd.Timedelta(seconds=x) for x in [0,60,120]],
            longitude=[0.,.005,.01],latitude=0.,category=1))

    def feature(self,start,end):
        """Return a GeoJSON polygon feature with the given component start and end timestamps."""
        return dict(type="Feature",properties=dict(window_id="block",start_utc=start,end_utc=end),
            geometry=dict(type="Polygon",coordinates=[[[.004,-.01],[.006,-.01],[.006,.01],[.004,.01],[.004,-.01]]]))

    def test_footprint_screen_respects_component_time_and_control_clock_shift(self):
        """Verify footprint_intersections matches active windows and requires explicit clock shifts for control tracks."""
        t=pd.Timestamp("2026-07-21T14:00Z");f=self.feature(t,t+pd.Timedelta(seconds=120))
        self.assertEqual(footprint_intersections(self.track(),[f]),["block"])
        earlier=self.track(t-pd.Timedelta(days=7))
        self.assertEqual(footprint_intersections(earlier,[f]),[])
        self.assertEqual(footprint_intersections(earlier,[f],pd.Timedelta(days=7)),["block"])

    def test_footprint_screen_does_not_use_inactive_published_slice(self):
        """Verify footprint_intersections returns no match when the track passes outside the feature's active time slice."""
        t=pd.Timestamp("2026-07-21T14:00Z")
        f=self.feature(t+pd.Timedelta(seconds=100),t+pd.Timedelta(seconds=120))
        self.assertEqual(footprint_intersections(self.track(),[f]),[])

    def test_footprint_screen_never_bridges_rejected_gap(self):
        """Verify footprint_intersections raises ValueError on a track with a QC time gap."""
        t=pd.Timestamp("2026-07-21T14:00Z");frame=self.track()
        frame.loc[2,"timestamp_utc"]=t+pd.Timedelta(minutes=8)
        with self.assertRaises(ValueError):footprint_intersections(frame,[self.feature(t,t+pd.Timedelta(minutes=9))])

    def test_spatial_touch_only_at_excluded_component_end_is_not_a_hit(self):
        """Verify touching a polygon boundary exactly at the exclusive component end timestamp is not counted."""
        t=pd.Timestamp("2026-07-21T14:00Z")
        # The route reaches the polygon's left boundary at t+48 seconds.
        f=self.feature(t,t+pd.Timedelta(seconds=48))
        self.assertEqual(footprint_intersections(self.track(),[f]),[])

    def test_timing_change_cannot_silently_enter_known_reservation_guard(self):
        """Verify control_timing_conflicts flags shifted control windows that overlap known reservation features."""
        _,windows=self.fixtures();a=windows["c1"]["end_utc"]
        f=self.feature(a+pd.Timedelta(hours=2),a+pd.Timedelta(hours=3))
        self.assertEqual(control_timing_conflicts(windows,["c1"],[f]),[])
        later=timing_variant(windows,["c1"],1,0)
        self.assertEqual(len(control_timing_conflicts(later,["c1"],[f])),1)

    def test_pipeline_dispatch_does_not_call_verified_activation_model(self):
        """Verify the published-analysis CLI subcommand dispatches without loading a verified model config."""
        with patch("published_window_analysis.run",return_value={}) as run,patch("pipeline.load_config") as config:
            result=pipeline.main(["published-analysis","--run","r","--pilot","p","--review","v","--out","o"])
        self.assertEqual(result,0);run.assert_called_once();config.assert_not_called()

    def test_regional_schema_preserves_source_identity_and_candidate_limits(self):
        """Verify regional_comparisons computes descriptive comparisons and labels geographic population basis."""
        scopes,windows=self.fixtures()
        scopes["flight_id"]=scopes.association_id;scopes["candidate_scope_eligible"]=True
        scopes["candidate_origin"],scopes["candidate_destination"]="AAA","BBB"
        for col in ["start_longitude","start_latitude","end_longitude","end_latitude"]:scopes[col+"_y"]=scopes[col]
        w=pd.DataFrame([dict(window_id=k,kind="launch" if k=="target" else "control",event_id="event",
            event_slice_count=1,within_observed_source_bounds=True,**v) for k,v in windows.items()])
        proposals=pd.DataFrame([dict(launch_window_id="target",control_window_id=k,candidate_comparison_eligible=True)
                                for k in ["c1","c2","c3"]])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for frame,name in [(scopes,"flight_scope_review.csv"),(w,"window_candidates.csv"),(proposals,"comparison_candidates.csv")]:frame.to_csv(root/name,index=False)
            state=dict(stages=dict(cohort_candidates=dict(artifact=str(root))))
            result,_=regional_comparisons(state,root)
            self.assertEqual(result.status.iloc[0],"descriptive_comparison")
            self.assertAlmostEqual(result.signed_mean_difference_km.iloc[0],-100)
            self.assertIn("Geographically selected",result.population_basis.iloc[0])


if __name__=="__main__":unittest.main()
