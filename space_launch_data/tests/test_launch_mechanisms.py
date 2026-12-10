"""Check conservation, candidate identity and equal-date mechanism decompositions."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from launch_mechanisms import (ZONES,zone_distances,standardized_components,build_cases,
                              partial_footprint_screen,published_envelope_audit)
from plot_footprint_flights import accepted_links,mission_components
import pipeline


class MechanismTests(unittest.TestCase):
    """Test suite for exclusive zone distances, equal-date component attribution, and footprint screening."""

    def track(self):
        """Return a minimal three-point UTC track DataFrame."""
        t=pd.Timestamp("2026-07-21T14:00Z")
        return pd.DataFrame(dict(timestamp_utc=[t+pd.Timedelta(seconds=s) for s in [0,60,120]],
            longitude=[0.,.01,.02],latitude=0.,category=1))

    def test_exclusive_airport_zones_conserve_observed_distance(self):
        """Verify mutually exclusive zone distances sum exactly to observed track distance."""
        r=zone_distances(self.track(),(0,0),(.02,0),2)
        self.assertAlmostEqual(sum(r[z] for z in ZONES),r["distance_km"])
        self.assertGreater(r["origin_terminal_km"],0)
        self.assertGreater(r["destination_terminal_km"],0)
        self.assertEqual(r["other_enroute_km"],0)
        self.assertEqual(r["launch_vicinity_km"],0)

    def test_overlapping_zones_are_not_double_counted_and_destination_breaks_tie(self):
        """Verify overlapping origin and destination zones assign distance to destination without double-counting."""
        # Tie-breaking assigns overlapping terminal zone links to destination without double-counting.
        r=zone_distances(self.track(),(0,0),(0,0),3)
        self.assertEqual(r["origin_terminal_km"],0)
        self.assertAlmostEqual(r["destination_terminal_km"],r["distance_km"])

    def test_terminal_radius_changes_location_not_total_distance(self):
        """Verify changing terminal radius shifts zone breakdown without changing total observed distance."""
        small=zone_distances(self.track(),(0,0),(.02,0),.1)
        large=zone_distances(self.track(),(0,0),(.02,0),2)
        self.assertAlmostEqual(small["distance_km"],large["distance_km"])
        self.assertGreater(small["other_enroute_km"],large["other_enroute_km"])

    def test_invalid_gap_is_never_partitioned_as_contiguous_distance(self):
        """Verify tracks with a QC time gap raise ValueError instead of partitioning distance."""
        f=self.track();f.loc[2,"timestamp_utc"]+=pd.Timedelta(minutes=5)
        with self.assertRaisesRegex(ValueError,"QC"):zone_distances(f,(0,0),(.02,0))

    def test_invalid_terminal_radius_rejected(self):
        """Verify zero, negative, and NaN terminal radii raise ValueError."""
        for radius in [0,-1,np.nan]:
            with self.assertRaises(ValueError):zone_distances(self.track(),(0,0),(.02,0),radius)

    def fixture_components(self):
        """Build a synthetic DataFrame of target and equal-date control zone distance components."""
        rows=[]
        for key,role,parts in [("t","target",[10,50,20,120]),("c1","control",[10,10,20,60]),
                               ("c2","control",[10,30,20,240]),("c2","control",[10,30,20,240])]:
            rows.append(dict(window_id=key,role=role,aircraft_type="B738",pacific_hour=7,
                **dict(zip(ZONES,parts)),distance_km=sum(parts)))
        return pd.DataFrame(rows)

    def test_equal_date_components_preserve_opposing_signs_and_sum_to_total(self):
        """Verify equal-date zone differences preserve offsetting signs and sum to total distance difference."""
        # Equal date weights: c2 has two identical 300 km rows weighted once alongside c1 (100 km) -> mean 200 km.
        result=standardized_components(self.fixture_components(),["c1","c2"])
        self.assertAlmostEqual(result["difference_destination_terminal_km"],30)
        self.assertAlmostEqual(result["difference_other_enroute_km"],-30)
        self.assertAlmostEqual(result["difference_distance_km"],0)

    def test_missing_control_for_fixed_stratum_fails(self):
        """Verify standardized_components raises ValueError when a fixed stratum lacks a control."""
        f=self.fixture_components()
        extra=f.iloc[[0]].copy();extra["aircraft_type"]="A320"
        with self.assertRaisesRegex(ValueError,"Fixed stratum"):
            standardized_components(pd.concat([f,extra]),["c1","c2"])

    def test_duplicate_control_dates_rejected(self):
        """Verify duplicate control window IDs raise ValueError in standardized_components."""
        with self.assertRaises(ValueError):standardized_components(self.fixture_components(),["c1","c1"])

    def test_reconstructing_cases_never_picks_a_different_target_count(self):
        """Verify build_cases reconstructs fixed members and rejects mismatched target journey counts."""
        t=pd.Timestamp("2026-07-21T14:00Z")
        windows={key:dict(start_utc=t+pd.Timedelta(weeks=i),end_utc=t+pd.Timedelta(weeks=i,hours=1))
                 for key,i in [("t",0),("c1",-1),("c2",1),("c3",-2)]}
        scopes=pd.DataFrame([dict(flight_id=k,flight_key=k,callsign="X",candidate_origin="AAA",candidate_destination="BBB",
            aircraft_type="B738",scheduled_departure_utc=w["start_utc"],wheels_off_utc_derived=w["start_utc"],
            wheels_on_utc_derived=w["end_utc"],distance_km=100) for k,w in windows.items()])
        comparisons=pd.DataFrame([dict(launch_window_id="t",control_window_ids="c1;c2;c3",origin="AAA",destination="BBB",target_journeys=1)])
        _,members=build_cases(comparisons,scopes,windows)
        self.assertEqual(len(members),4)
        comparisons["target_journeys"]=2
        with self.assertRaisesRegex(ValueError,"population changed"):build_cases(comparisons,scopes,windows)

    def test_pipeline_dispatch_is_a_separate_descriptive_action(self):
        """Verify the diagnose-routing CLI subcommand dispatches to launch_mechanisms.run without loading a model config."""
        with patch("launch_mechanisms.run",return_value={}) as run,patch("pipeline.load_config") as config:
            result=pipeline.main(["diagnose-routing","--run","r","--analysis","a","--out","o"])
        self.assertEqual(result,0);run.assert_called_once();config.assert_not_called()

    def feature(self):
        """Return a GeoJSON polygon feature intersecting the synthetic track window."""
        t=pd.Timestamp("2026-07-21T14:00Z")
        return dict(type="Feature",properties=dict(window_id="block",start_utc=t,end_utc=t+pd.Timedelta(hours=1)),
            geometry=dict(type="Polygon",coordinates=[[[.004,-.01],[.006,-.01],[.006,.01],[.004,.01],[.004,-.01]]]))

    def test_partial_screen_can_find_a_valid_link_without_full_scope_distance(self):
        """Verify partial_footprint_screen detects polygon hits on valid links despite later rejected gaps."""
        f=self.track();f.loc[2,"timestamp_utc"]+=pd.Timedelta(minutes=5)
        r=partial_footprint_screen(f,[self.feature()])
        self.assertTrue(r["intersection"])
        self.assertEqual(r["rejected_links"],1)
        self.assertEqual(r["observed_valid_link_seconds"],60)

    def test_partial_screen_never_connects_across_rejected_gap(self):
        """Verify partial_footprint_screen does not interpolate polygon hits across a rejected time gap."""
        f=self.track();f["longitude"]=[0.,.003,.01];f.loc[2,"timestamp_utc"]+=pd.Timedelta(minutes=5)
        # Rejected 5-min gap (>120s QC limit) prevents bridging [0.003, 0.01] across the [0.004, 0.006] polygon.
        self.assertFalse(partial_footprint_screen(f,[self.feature()])["intersection"])

    def test_invalid_points_remain_unassessed_not_clear(self):
        """Verify tracks with invalid coordinates leave partial_footprint_screen intersection as None."""
        f=self.track();f.loc[1,"longitude"]=999
        r=partial_footprint_screen(f,[self.feature()])
        self.assertIsNone(r["intersection"])

    def test_empty_scope_is_unknown_not_zero_interaction(self):
        """Verify an empty track returns None intersection and no_usable_links status."""
        r=partial_footprint_screen(self.track().iloc[:0],[self.feature()])
        self.assertIsNone(r["intersection"])
        self.assertEqual(r["status"],"no_usable_links")

    def test_partial_control_clock_alignment_is_explicit(self):
        """Verify partial_footprint_screen evaluates shifted control tracks only with an explicit time offset."""
        f=self.track();f["timestamp_utc"]-=pd.Timedelta(days=7)
        self.assertFalse(partial_footprint_screen(f,[self.feature()])["intersection"])
        self.assertTrue(partial_footprint_screen(f,[self.feature()],pd.Timedelta(days=7))["intersection"])

    def test_dateline_polygon_is_not_silently_treated_as_global(self):
        """Verify a polygon spanning the antimeridian raises ValueError in partial_footprint_screen."""
        f=self.feature();f["geometry"]["coordinates"]=[[[179,-1],[-179,-1],[-179,1],[179,1],[179,-1]]]
        with self.assertRaisesRegex(ValueError,"Dateline"):partial_footprint_screen(self.track(),[f])

    def test_mission_plan_does_not_overwrite_component_end_or_verify_activation(self):
        """Verify published mission plan audits record end deltas without mutating windows or verifying activation."""
        t=pd.Timestamp("2026-07-16T20:22Z");end=pd.Timestamp("2026-07-16T21:07Z")
        windows={"w":dict(kind="launch",event_id="event",start_utc=t,end_utc=end)}
        records=[dict(kind="published_mission_plan",event_id="event",mission="SDA",evidence_id="faa",
            planned_start_utc="2026-07-16T20:22Z",planned_end_utc="2026-07-16T21:27Z")]
        audit=published_envelope_audit(records,windows)
        self.assertEqual(audit.end_difference_minutes.iloc[0],20)
        self.assertEqual(windows["w"]["end_utc"],end)
        self.assertFalse(audit.actual_activation_verified.iloc[0])

    def test_flight_overlay_does_not_draw_across_a_rejected_link(self):
        """Verify accepted_links excludes rejected time-gap segments from flight overlay coordinates."""
        f=self.track();f.loc[2,"timestamp_utc"]+=pd.Timedelta(minutes=5)
        links=accepted_links(f)
        self.assertEqual(links.shape,(1,2,2))
        self.assertEqual(links[-1,-1,0],.01)

    def test_component_geometry_revisions_cannot_be_silently_collapsed(self):
        """Verify mission_components raises ValueError when matching component IDs have differing geometries."""
        a=self.feature();b=self.feature()
        for f in [a,b]:f["properties"].update(component_id="same",area="A",overlaps_catalog_launch_pacific_day=True)
        b["geometry"]["coordinates"][0][0][0]=.003
        with self.assertRaisesRegex(ValueError,"revision"):mission_components([a,b])


if __name__=="__main__":unittest.main()
