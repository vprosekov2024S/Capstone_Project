"""Circling sensitivity preserves QC, observed distances and original control dates."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from circling_analysis import GEOD,checked_track,circle_candidates,corridor_scope,first_radius_crossing,compare_target
import pipeline


def track(lon,lat=None,seconds=30):
    """Build a synthetic UTC track DataFrame along given longitudes and step interval."""
    return pd.DataFrame(dict(longitude=lon,latitude=np.zeros(len(lon)) if lat is None else lat,
        timestamp_utc=pd.date_range("2026-07-31T23:59:00Z",periods=len(lon),freq=f"{seconds}s"),category=1))


class CirclingTests(unittest.TestCase):
    """Test suite for circular track detection, corridor clipping, and peer comparison."""

    def circle(self,turns=1):
        """Generate a synthetic circular track with the requested number of turns."""
        angles=np.linspace(0,360*turns,72*turns+1)
        lon,lat,_=GEOD.fwd(np.zeros(len(angles)),np.zeros(len(angles)),angles,np.full(len(angles),5000.))
        return track(lon,lat,5)

    def test_circle_detected_without_claiming_hold_or_cause(self):
        """Verify circle detection computes turn/excess metrics, preserves input, and leaves hold/cause unverified."""
        f=self.circle();before=f.copy(deep=True);episodes=circle_candidates(f)
        self.assertEqual(len(episodes),1)
        e=episodes[0]
        self.assertGreaterEqual(abs(e["signed_turn_degrees"]),300)
        self.assertGreater(e["loop_excess_proxy_km"],20)
        self.assertFalse(e["confirmed_holding"]);self.assertFalse(e["cause_reviewed"])
        self.assertGreaterEqual(e["duration_min"],2)
        self.assertTrue(e["end_utc"].day==1)  # Preserve the actual UTC month boundary.
        pd.testing.assert_frame_equal(f,before)

    def test_multiple_episodes_do_not_double_count_links(self):
        """Verify multi-turn tracks split into sequential non-overlapping circle episodes."""
        episodes=circle_candidates(self.circle(2))
        self.assertEqual(len(episodes),2)
        self.assertLessEqual(episodes[0]["end_index"],episodes[1]["start_index"])

    def test_straight_route_is_not_a_circle(self):
        """Verify a straight linear track produces no circle candidate episodes."""
        self.assertEqual(circle_candidates(track(np.linspace(0,3,61))),[])

    def test_gap_invalid_hit_and_speed_jump_are_rejected_not_bridged(self):
        """Verify time gaps, NaN coordinates, and speed jumps raise ValueError instead of bridging."""
        clean=track(np.linspace(0,3,61))
        gap=clean.copy();gap.loc[30:,"timestamp_utc"]+=pd.Timedelta(minutes=5)  # Exceeds 120s QC gap threshold.
        invalid=clean.copy();invalid.loc[30,"latitude"]=np.nan
        jump=clean.copy();jump.loc[30,"longitude"]=20  # Exceeds 750kt implied speed QC threshold.
        for f in [gap,invalid,jump]:
            with self.subTest(reason=f.iloc[30].to_dict()):
                with self.assertRaisesRegex(ValueError,"never bridge"):
                    corridor_scope(f,(0,0),(3,0),25,50)
                with self.assertRaises(ValueError):circle_candidates(f)

    def test_clipped_distance_is_observed_link_sum_and_exact_gates(self):
        """Verify corridor clipping matches exact departure/arrival radii, link sums, UTC tz, and unreviewed status."""
        f=track(np.linspace(0,3,61));before=f.copy(deep=True)
        metrics,clipped=corridor_scope(f,(0,0),(3,0),25,50)
        separation=GEOD.inv(0,0,3,0)[2]/1000  # Exact WGS84 geodesic chord minus 25 km + 50 km gate radii.
        self.assertAlmostEqual(metrics["corridor_distance_km"],separation-75,places=7)
        self.assertAlmostEqual(checked_track(clipped)[2].sum(),metrics["corridor_distance_km"],places=7)
        self.assertAlmostEqual(GEOD.inv(0,0,clipped.longitude.iloc[0],clipped.latitude.iloc[0])[2]/1000,25,places=7)
        self.assertAlmostEqual(GEOD.inv(3,0,clipped.longitude.iloc[-1],clipped.latitude.iloc[-1])[2]/1000,50,places=7)
        self.assertFalse(metrics["scope_reviewed"])
        self.assertEqual(str(clipped.timestamp_utc.dt.tz),"UTC")
        pd.testing.assert_frame_equal(f,before)

    def test_missing_and_overlapping_gates_are_unknown_not_zero(self):
        """Verify overlapping gates, missing gate crossings, and non-positive/non-finite radii do not return zero distance."""
        f=track(np.linspace(0,3,61))
        metrics,clip=corridor_scope(f,(0,0),(1,0),75,150)
        self.assertEqual(metrics["status"],"gates_overlap_or_corridor_too_short");self.assertIsNone(clip)
        metrics,clip=corridor_scope(f.iloc[20:],(0,0),(3,0),25,50)
        self.assertEqual(metrics["status"],"departure_gate_start_missing");self.assertIsNone(clip)
        metrics,clip=corridor_scope(f.iloc[:30],(0,0),(3,0),25,50)
        self.assertEqual(metrics["status"],"arrival_crossing_missing");self.assertIsNone(clip)
        for radius in [0,-1,np.nan,np.inf]:
            with self.assertRaisesRegex(ValueError,"finite and positive"):
                corridor_scope(f,(0,0),(3,0),radius,50)

    def test_brief_circle_entry_between_two_outside_hits_is_resolved(self):
        """Verify sub-segment radius entry between two outside track points is interpolated accurately."""
        f=track([-.1,.1,.2],[.01,.01,.01],60)
        cross=first_radius_crossing(f,(0,0),2,False)
        self.assertIsNotNone(cross)
        self.assertLess(cross["position"],.5)
        self.assertAlmostEqual(GEOD.inv(0,0,cross["longitude"],cross["latitude"])[2]/1000,2,places=7)

    def test_first_arrival_entry_is_used_even_if_aircraft_reexits(self):
        """Verify corridor clipping stops at the first arrival gate entry even if the track exits and re-enters."""
        f=track(np.r_[np.linspace(0,2.8,57),np.linspace(2.75,2.3,10),np.linspace(2.35,3,14)])
        metrics,clip=corridor_scope(f,(0,0),(3,0),25,50)
        self.assertEqual(metrics["status"],"observed_gate_segment")
        self.assertLess(metrics["end_utc"],f.timestamp_utc.iloc[57])
        self.assertLess(len(clip),57)

    def test_equal_date_weights_and_missing_peer_prevent_silent_reselection(self):
        """Verify equal-date peer averaging and returning None when any peer or target metric is missing or incomplete."""
        peers=pd.DataFrame(dict(window_id=["a","b","b","b","c"],flight_id=["a","b1","b2","b3","c"]))
        # Equal date weights: date 'b' contributes 100 once despite 3 flights, yielding (80+100+120)/3 = 100.
        metrics={k:dict(distance=v) for k,v in {"t":90,"a":80,"b1":100,"b2":100,"b3":100,"c":120}.items()}
        self.assertEqual(compare_target(dict(flight_id="t"),peers,metrics,"distance"),-10)
        for missing in [None,np.nan,np.inf]:
            metrics["b1"]["distance"]=missing
            self.assertIsNone(compare_target(dict(flight_id="t"),peers,metrics,"distance"))
        metrics["b1"]["distance"]=100
        self.assertIsNone(compare_target(dict(flight_id="t"),peers[peers.window_id.ne("c")],metrics,"distance"))
        metrics["t"]["distance"]=np.inf
        self.assertIsNone(compare_target(dict(flight_id="t"),peers,metrics,"distance"))

    def test_pipeline_dispatches_review_without_requiring_impact_approval(self):
        """Verify the circling-review CLI subcommand dispatches to circling_analysis.run with parsed arguments."""
        with patch("circling_analysis.run") as run:
            result=pipeline.main(["circling-review","--run","prior","--diagnosis","diagnosis","--out","fresh"])
        self.assertEqual(result,0);run.assert_called_once()
        self.assertEqual(run.call_args.args[0].diagnosis,Path("diagnosis"))


if __name__=="__main__":unittest.main()
