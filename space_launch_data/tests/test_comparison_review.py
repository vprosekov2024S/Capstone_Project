"""Prevent missing weather, ambiguous schedules and empty strata from clearing controls."""
from pathlib import Path
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from review_comparisons import advisory_hits,common_controls,surface_comparison,traffic_sample,weather_sample


class ComparisonReviewTests(unittest.TestCase):
    """Test suite for surface weather bracketing, advisory interval hits, and traffic retention checks."""

    def weather(self,station="SFO",direction=350):
        """Build a synthetic hourly METAR-like weather DataFrame for a given station and wind direction."""
        rows=[]
        for t in ["2026-07-02T09:56Z","2026-07-02T10:56Z","2026-07-02T11:56Z"]:
            r=dict(station=station,observed_utc=pd.Timestamp(t),sknt=10.,drct=direction,vsby=10.,gust=np.nan,wxcodes="")
            for n in range(1,5):r.update({f"skyc{n}":"CLR" if n==1 else None,f"skyl{n}":np.nan})
            rows.append(r)
        return pd.DataFrame(rows)

    def sample(self,frame,station="SFO"):
        """Return a weather_sample summary over the fixed 10:00Z to 11:00Z window for the given station."""
        return weather_sample(frame,station,pd.Timestamp("2026-07-02T10:00Z"),pd.Timestamp("2026-07-02T11:00Z"))

    def test_wind_vector_wraparound_and_clear_ceiling_are_comparable(self):
        """Verify surface_comparison handles 350/10-degree wind wraparound and marks CLR observations as having no ceiling."""
        a=self.sample(self.weather(direction=350));b=self.sample(self.weather(direction=10))
        # Circular 350 deg vs 10 deg wraps across north (20 deg difference, < 4 kt vector diff at 10 kt).
        r=surface_comparison(a,b,wind_limit=5)
        self.assertTrue(r["surface_pattern_candidate"])
        self.assertLess(r["wind_vector_difference_knots"],4)
        self.assertTrue(a["clouds_complete"])
        self.assertTrue(np.isinf(a["minimum_reported_ceiling_ft"]))
        self.assertEqual(a["minimum_ceiling_basis"],"no_ceiling_in_complete_reports")

    def test_second_cloud_layer_and_missing_ceiling_height_are_not_clear(self):
        """Verify broken upper cloud layers set minimum ceiling and missing layer heights mark clouds incomplete."""
        f=self.weather();f["skyc1"]="FEW";f["skyc2"]="BKN";f["skyl2"]=500.
        low=self.sample(f);clear=self.sample(self.weather())
        self.assertEqual(low["minimum_reported_ceiling_ft"],500)
        self.assertFalse(surface_comparison(low,clear)["surface_pattern_candidate"])
        f["skyl2"]=np.nan
        self.assertFalse(self.sample(f)["clouds_complete"])

    def test_missing_station_and_missing_boundary_do_not_pass(self):
        """Verify absent stations fail surface_comparison and missing boundary reports break bracketing."""
        clear=self.sample(self.weather())
        missing=self.sample(self.weather(),"MRY")
        self.assertFalse(missing["station_in_sample"])
        self.assertFalse(surface_comparison(clear,missing)["surface_pattern_candidate"])
        self.assertFalse(self.sample(self.weather().iloc[1:])["bracketed_without_large_gap"])

    def test_internal_weather_gap_and_convection_remain_visible(self):
        """Verify internal observation gaps fail bracketing and convective weather flags block surface comparability."""
        f=self.weather().iloc[[0,2]]
        self.assertFalse(self.sample(f)["bracketed_without_large_gap"])
        f=self.weather();f.loc[1,"wxcodes"]="-TSRA"
        self.assertTrue(self.sample(f)["convective_weather_observed"])
        self.assertFalse(surface_comparison(self.sample(f),self.sample(f))["surface_pattern_candidate"])

    def evidence(self):
        """Return a synthetic destination-airport GDP advisory evidence record."""
        return [dict(evidence_id="gdp",scope_kind="airport",airport="SFO",route_role="destination",
            time_basis="published_gdp_program_period",start_utc="2026-07-02T15:00Z",end_utc="2026-07-02T20:00Z")]

    def test_arrival_advisory_uses_exact_half_open_period_and_direction(self):
        """Verify advisory_hits enforces destination airport direction and half-open UTC interval boundaries."""
        a,b=pd.Timestamp("2026-07-02T15:00Z"),pd.Timestamp("2026-07-02T16:00Z")
        self.assertEqual(advisory_hits(self.evidence(),"SAN","SFO",a,b),["gdp"])
        self.assertEqual(advisory_hits(self.evidence(),"SFO","SAN",a,b),[])
        # Half-open [15:00Z, 20:00Z) program window does not overlap [14:00Z, 15:00Z).
        self.assertEqual(advisory_hits(self.evidence(),"SAN","SFO",pd.Timestamp("2026-07-02T14:00Z"),a),[])
        self.assertEqual(advisory_hits(self.evidence(),"SAN","SFO",pd.Timestamp("2026-07-02T02:00Z"),pd.Timestamp("2026-07-02T06:00Z")),[])

    def test_regional_unknown_schedule_stays_day_flag_and_snapshot_stays_point(self):
        """Verify unresolved regional schedules match their UTC date while half-open intervals exclude point snapshots at the end."""
        records=[dict(evidence_id="regional",scope_kind="study_region",time_basis="regional_schedule_day_unresolved",review_date_utc="2026-07-16"),
            dict(evidence_id="point",scope_kind="airport",airport="SFO",route_role="destination",time_basis="snapshot",evidence_time_utc="2026-07-16T14:12Z")]
        self.assertEqual(advisory_hits(records,"SAN","SFO",pd.Timestamp("2026-07-16T14:00Z"),pd.Timestamp("2026-07-16T14:12Z")),["regional"])
        self.assertEqual(advisory_hits(records,"SAN","SFO",pd.Timestamp("2026-07-17T14:00Z"),pd.Timestamp("2026-07-17T15:00Z")),[])

    def test_empty_group_is_not_dropped_from_common_controls(self):
        """Verify a failing group prevents a control window from counting as common across groups."""
        groups=pd.DataFrame([dict(group_id="g1",launch_window_id="event"),dict(group_id="g2",launch_window_id="event")])
        pairs=pd.DataFrame([dict(group_id="g1",control_window_id="c1",pass_available=True),
            dict(group_id="g2",control_window_id="c1",pass_available=False)])
        result=common_controls(groups,pairs,"pass_available")
        self.assertEqual(result.iloc[0].common_control_windows,0)
        self.assertFalse(result.iloc[0].scientifically_eligible)

    def test_retention_denominator_keeps_unmapped_carriers_and_missing_bounds_separate(self):
        """Verify traffic_sample separates unmapped carriers, missing airborne bounds, and zero-duration rows from retained fractions."""
        a,b=pd.Timestamp("2026-07-02T15:00Z"),pd.Timestamp("2026-07-02T16:00Z")
        traffic=pd.DataFrame([dict(flight_key=key,Origin="SAN",Dest="SFO",Reporting_Airline=carrier,completed_nondiverted=True,
            wheels_off_utc_derived=a,wheels_on_utc_derived=b,scheduled_departure_utc=a,Cancelled=False,Diverted=False)
            for key,carrier in [("one","WN"),("two","ZZ"),("three","WN"),("zero_duration","WN")]])
        traffic.loc[2,"wheels_on_utc_derived"]=pd.NaT
        traffic.loc[3,"wheels_on_utc_derived"]=traffic.loc[3,"wheels_off_utc_derived"]  # Zero-duration airborne interval.
        scopes=pd.DataFrame([dict(flight_key="one",candidate_origin="SAN",candidate_destination="SFO",candidate_scope_eligible=True,
            airborne_observed_start_utc=a,airborne_observed_end_utc=b)])
        r=traffic_sample(traffic,scopes,"SAN","SFO",a,b,{"WN"})
        self.assertEqual(r["bts_overlap_records_all_available_carriers"],2)
        self.assertEqual(r["bts_overlap_records_mapped_subset"],1)
        self.assertEqual(r["bts_overlap_records_unmapped_carriers"],1)
        self.assertEqual(r["completed_route_records_with_missing_airborne_bounds"],1)
        self.assertEqual(r["completed_route_records_with_nonpositive_airborne_interval"],1)
        self.assertEqual(r["retained_fraction_mapped_subset"],1.)
        self.assertFalse(r["traffic_reviewed"])


if __name__=="__main__":unittest.main()
