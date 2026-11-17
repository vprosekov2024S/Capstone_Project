"""Population selection must not condition on proximity, realized delay or distance."""
from pathlib import Path
import sys
import unittest

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pilot_route_review import annotate_identity, header_pairs, scheduled_memberships, comparison_support
from pilot_route_context import common_candidate_sets, scheduled_retention


class PilotRouteTests(unittest.TestCase):
    def header_fixture(self):
        start, end = pd.Timestamp("2026-07-01T12:00Z"), pd.Timestamp("2026-07-02T12:00Z")
        h = pd.DataFrame([dict(flight_id="national", callsign="UAL0123", origin_iata="XXX",
                               destination_iata=None, longitude=-110)])
        b = pd.DataFrame([dict(flight_key="journey", Reporting_Airline="UA",
            Flight_Number_Reporting_Airline=123, completed_nondiverted=True,
            wheels_off_utc_derived=start, wheels_on_utc_derived=end)])
        return h,b,pd.DataFrame([dict(icao="UAL",iata="UA")]),start,end

    def test_far_inland_and_conflicting_header_route_still_enter_audit(self):
        args = self.header_fixture()
        self.assertEqual(len(header_pairs(*args)),1)
        args[0]["longitude"] = -150
        self.assertEqual(len(header_pairs(*args)),1)

    def test_missing_identity_keys_never_match_each_other(self):
        args = self.header_fixture()
        args[0]["callsign"] = "UNKNOWN"
        args[1]["Reporting_Airline"] = "UNKNOWN"
        args[1]["Flight_Number_Reporting_Airline"] = None
        self.assertTrue(header_pairs(*args).empty)

    def test_source_touching_bound_is_not_overlap(self):
        args = list(self.header_fixture())
        args[1]["wheels_on_utc_derived"] = args[3]
        args[1]["wheels_off_utc_derived"] = args[3]-pd.Timedelta(hours=1)
        self.assertTrue(header_pairs(*args).empty)

    def test_duplicate_source_headers_raise(self):
        args = list(self.header_fixture()); args[0] = pd.concat([args[0],args[0]])
        with self.assertRaisesRegex(ValueError,"Duplicate"):
            header_pairs(*args)

    def scope_fixture(self):
        p = pd.DataFrame([dict(association_id=a, flight_id="source", flight_key=k,
            bts_key_unique=True, aircraft_type="B738") for a,k in [("a","j1"),("b","j2")]])
        m = pd.DataFrame([dict(association_id=a, points=10, airborne_scope_screen_pass=True,
            start_after_wheels_off_seconds=0., end_before_wheels_on_seconds=0., distance_km=d)
            for a,d in [("a",600.),("b",800.)]])
        return p,m

    def test_one_source_for_multiple_journeys_rejects_both(self):
        x = annotate_identity(*self.scope_fixture())
        self.assertFalse(x.candidate_eligible.any())
        self.assertFalse(x.physical_identity_reviewed.any())

    def test_scope_choice_uses_boundary_coverage_never_distance(self):
        p,m = self.scope_fixture()
        p["flight_key"]="j1";p.loc[1,"flight_id"]="other"
        m.loc[0,"start_after_wheels_off_seconds"]=30
        x=annotate_identity(p,m)
        self.assertEqual(x.loc[x.candidate_eligible,"association_id"].tolist(),["b"])

    def test_schedule_membership_is_half_open_and_ignores_actual_delay(self):
        t=pd.Timestamp("2026-07-01T12:00Z")
        w=pd.DataFrame([dict(window_id="w",event_id="e",kind="launch",start_utc=t,end_utc=t+pd.Timedelta(hours=1))])
        s=pd.DataFrame([dict(candidate_eligible=True, scheduled_departure_utc=t+pd.Timedelta(minutes=n),
            wheels_off_utc_derived=t+pd.Timedelta(hours=5),flight_key=str(n),association_id=str(n),
            flight_id=str(n),aircraft_type="B738") for n in [-1,0,59,60]])
        x=scheduled_memberships(pd.DataFrame(),s,w)
        self.assertEqual(x.flight_key.tolist(),["0","59"])
        self.assertFalse(x.timing_aligned.any())

    def test_three_flights_on_one_control_date_are_one_control(self):
        w=pd.DataFrame([dict(window_id="l",kind="launch")])
        p=pd.DataFrame([dict(launch_window_id="l",control_window_id="c",candidate_comparison_eligible=True)])
        m=pd.DataFrame([dict(window_id=k,aircraft_type="B738",pacific_weekday=1,pacific_hour=6,
                             flight_key=str(i)) for i,k in enumerate(["l","c","c","c"])])
        x=comparison_support(m,w,p)
        self.assertEqual(x.control_windows.iloc[0],1)
        self.assertFalse(x.three_candidate_controls.iloc[0])

    def test_contaminated_controls_never_count_toward_support(self):
        w=pd.DataFrame([dict(window_id="l",kind="launch")])
        p=pd.DataFrame([dict(launch_window_id="l",control_window_id=c,candidate_comparison_eligible=ok)
                        for c,ok in [("c1",True),("c2",True),("c3",False)]])
        m=pd.DataFrame([dict(window_id=k,aircraft_type="B738",pacific_weekday=1,pacific_hour=6,
                             flight_key=str(i)) for i,k in enumerate(["l","c1","c2","c3"])])
        x=comparison_support(m,w,p)
        self.assertEqual(x.control_windows.iloc[0],2)
        self.assertFalse(x.three_candidate_controls.iloc[0])

    def test_distinct_strata_must_have_common_controls(self):
        s=pd.DataFrame([dict(launch_window_id="l",three_candidate_controls=True,launch_flights=1,
                             control_window_ids=c) for c in ["a;b;c","b;c;d"]])
        w=pd.DataFrame([dict(window_id="l",start_utc=pd.Timestamp("2026-07-01T12:00Z"),
                             event_slice_count=1,within_observed_source_bounds=True)])
        x=common_candidate_sets(s,w)
        self.assertEqual(x.common_control_windows.iloc[0],2)
        self.assertFalse(x.structural_pilot_candidate.iloc[0])

    def test_multiple_intervals_and_missing_source_extent_cannot_select_pilot(self):
        s=pd.DataFrame([dict(launch_window_id="l",three_candidate_controls=True,launch_flights=1,control_window_ids="a;b;c")])
        w=pd.DataFrame([dict(window_id="l",start_utc=pd.Timestamp("2026-07-01T12:00Z"),
                             event_slice_count=2,within_observed_source_bounds=True)])
        self.assertFalse(common_candidate_sets(s,w).structural_pilot_candidate.iloc[0])
        w["event_slice_count"]=1;w["within_observed_source_bounds"]=False
        self.assertFalse(common_candidate_sets(s,w).structural_pilot_candidate.iloc[0])

    def test_population_retention_uses_schedule_for_both_sides(self):
        t=pd.Timestamp("2026-07-01T12:00Z")
        p=pd.DataFrame([dict(flight_key=str(i),scheduled_departure_utc=t+pd.Timedelta(minutes=n),
            wheels_off_utc_derived=t+pd.Timedelta(hours=5),Reporting_Airline="UA",completed_nondiverted=True,
            candidate_scope_eligible=ok) for i,(n,ok) in enumerate([(0,True),(59,False),(60,True)])])
        x=scheduled_retention(p,t,t+pd.Timedelta(hours=1),{"UA"})
        self.assertEqual(x["completed_mapped_journeys"],2)
        self.assertEqual(x["retained_fraction"],.5)


if __name__ == "__main__": unittest.main()
