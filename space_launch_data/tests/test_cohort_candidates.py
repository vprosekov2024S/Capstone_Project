"""Regression checks for identity ambiguity, airborne clipping and control contamination."""
from pathlib import Path
import sys
import unittest

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_cohort_candidates import (associate, choose_scopes, memberships, scope_evidence,
                                      raw_clock_checks, raw_clock_minutes, support_table, union_slices,
                                      window_candidates, within_source_bounds)
from memo_tracks import track_metrics


class CandidateTests(unittest.TestCase):
    """Test suite for BTS-track association, airborne clipping, and candidate control windows."""

    def fixtures(self):
        """Construct synthetic header, diagnosis, block, BTS, and carrier-code DataFrames for association tests."""
        header=pd.DataFrame([dict(flight_id="a",callsign="SWA0012",origin_iata=None,estimated_origin_iata="AAA",
            destination_iata="BBB",estimated_destination_iata="BBB",aircraft_type="B738")])
        diagnosis=pd.DataFrame([dict(flight_id="a",route_origin=None,recomputed_pass=False,
            start_longitude=0.,start_latitude=0.,end_longitude=.01,end_latitude=0.)])
        blocks=pd.DataFrame([dict(flight_id="a",start_utc="2026-07-01T10:00Z",end_utc="2026-07-01T11:00Z")])
        bts=pd.DataFrame([dict(flight_key="2026-07-01|WN|12|AAA|BBB",Reporting_Airline="WN",
            Flight_Number_Reporting_Airline="12",Origin="AAA",Dest="BBB",completed_nondiverted=True,
            scheduled_departure_utc="2026-07-01T10:00Z",wheels_off_utc_derived="2026-07-01T10:00Z",
            wheels_on_utc_derived="2026-07-01T11:00Z",AirTime=60.,Tail_Number="N1")])
        codes=pd.DataFrame([dict(icao="SWA",iata="WN",source_url="official-code-source")])
        return header,diagnosis,blocks,bts,codes

    def test_estimated_route_requires_independent_time_overlapping_match(self):
        """Verify estimated origin associations succeed on strict time overlap and reject boundary-touching intervals."""
        audit,pairs,matches=associate(*self.fixtures())
        self.assertEqual(len(matches),1)
        self.assertEqual(matches.iloc[0].origin_evidence,"estimated")
        self.assertEqual(matches.iloc[0].flight_number,12)
        self.assertEqual(audit.iloc[0].identity_status,"unique_bts_association")
        args=list(self.fixtures());args[3]["wheels_on_utc_derived"]="2026-07-01T10:00Z"
        args[3]["wheels_off_utc_derived"]="2026-07-01T09:00Z"
        self.assertEqual(len(associate(*args)[2]),0)  # Exact end/start is not overlap.

    def test_two_matching_records_are_not_resolved_arbitrarily(self):
        """Verify multiple matching BTS rows produce ambiguous_bts_records and zero selected matches."""
        args=list(self.fixtures());args[3]=pd.concat([args[3],args[3]],ignore_index=True)
        audit,pairs,matches=associate(*args)
        self.assertEqual(len(matches),0)
        self.assertEqual(len(pairs),2)
        self.assertEqual(audit.iloc[0].identity_status,"ambiguous_bts_records")

    def test_callsign_suffix_letters_are_not_silently_stripped(self):
        """Verify callsigns with trailing letters do not match numeric BTS flight numbers."""
        args=list(self.fixtures());args[0]["callsign"]="SWA12A"
        self.assertEqual(len(associate(*args)[2]),0)

    def test_raw_bts_clocks_check_derived_utc_in_airport_timezone(self):
        """Verify raw_clock_checks validates derived UTC times against airport timezones and rejects invalid clocks."""
        match=dict(candidate_origin="AAA",candidate_destination="BBB",WheelsOff="2400",WheelsOn="0100",
            wheels_off_utc_derived=pd.Timestamp("2026-07-02T07:00Z"),wheels_on_utc_derived=pd.Timestamp("2026-07-02T08:00Z"))
        airports={"AAA":dict(tz="America/Los_Angeles"),"BBB":dict(tz="America/Los_Angeles")}
        self.assertTrue(raw_clock_checks(match,airports)["bts_time_consistent"])
        match["WheelsOn"]="0200"
        self.assertFalse(raw_clock_checks(match,airports)["bts_time_consistent"])
        self.assertFalse(raw_clock_checks(match,{})["bts_time_consistent"])
        self.assertIsNone(raw_clock_minutes("1260"))

    def test_airborne_trimming_removes_only_independently_bounded_ground_gap(self):
        """Verify clipping to the airborne window passes QC when pre-takeoff gaps are excluded and fails on airborne gaps."""
        t=pd.Timestamp("2026-07-01T10:00Z")
        frame=pd.DataFrame(dict(timestamp_utc=[t+pd.Timedelta(seconds=s) for s in [-600,0,60,120]],
            longitude=[0.,0.,.005,.01],latitude=0.,category=1))
        self.assertFalse(track_metrics(frame)["track_quality_ok"])  # Pre-takeoff 600s ground gap fails full-track QC.
        clipped=frame[frame.timestamp_utc.ge(t)]
        match=dict(wheels_off_utc_derived=t,wheels_on_utc_derived=t+pd.Timedelta(seconds=120),
            candidate_origin="AAA",candidate_destination="BBB",bts_time_consistent=True,bts_key_unique=True,
            origin_metadata_disagreement=False,destination_metadata_disagreement=False)
        result=scope_evidence(clipped,track_metrics(clipped),match,{"AAA":dict(lon=0,lat=0),"BBB":dict(lon=.01,lat=0)})
        self.assertTrue(result["airborne_scope_screen_pass"])
        broken=clipped.copy();broken.loc[broken.index[-1],"timestamp_utc"]=t+pd.Timedelta(seconds=400)
        self.assertFalse(track_metrics(broken)["track_quality_ok"])

    def test_partial_boundary_coverage_fails_even_when_distance_passes(self):
        """Verify scope_evidence fails the airborne scope screen when track coverage starts too late after wheels-off."""
        t=pd.Timestamp("2026-07-01T10:00Z")
        frame=pd.DataFrame(dict(timestamp_utc=pd.date_range(t,periods=3,freq="60s"),longitude=[0.,.005,.01],latitude=0.,category=1))
        match=dict(wheels_off_utc_derived=t-pd.Timedelta(seconds=121),wheels_on_utc_derived=frame.timestamp_utc.max(),
            candidate_origin="AAA",candidate_destination="BBB",bts_time_consistent=True,bts_key_unique=True,
            origin_metadata_disagreement=False,destination_metadata_disagreement=False)  # 121s start offset exceeds 120s airborne boundary screen.
        self.assertFalse(scope_evidence(frame,track_metrics(frame),match,{"AAA":dict(lon=0,lat=0),"BBB":dict(lon=.01,lat=0)})["airborne_scope_screen_pass"])

    def feature(self,start,end,event="event",identifier="block",launch_day=True):
        """Build a synthetic archived notice feature dictionary for window candidate tests."""
        return dict(properties=dict(start_utc=start,end_utc=end,event_id=event,window_id=identifier,
            overlaps_catalog_launch_pacific_day=launch_day,source="archived-notice"))

    def spans(self):
        """Return a single-row DataFrame covering the full synthetic study source bounds."""
        return pd.DataFrame([dict(start_utc=pd.Timestamp("2026-05-01T00:00Z"),end_utc=pd.Timestamp("2026-10-01T00:00Z"))])

    def test_disjoint_blocks_never_become_one_envelope(self):
        """Verify union_slices preserves disjoint notice blocks as separate non-overlapping intervals."""
        f=[self.feature("2026-07-07T06:08Z","2026-07-07T08:31Z"),
           self.feature("2026-07-07T10:01Z","2026-07-07T11:10Z",identifier="remote")]
        slices=union_slices(f)
        self.assertEqual(len(slices),2)
        self.assertLess(slices[0][1],slices[1][0])

    def test_backup_notice_excludes_control_and_does_not_shift_dates(self):
        """Verify overlapping backup notices mark control candidates ineligible without shifting dates or verifying timing."""
        features=[self.feature("2026-07-07T06:08Z","2026-07-07T08:31Z"),
            self.feature("2026-07-14T08:40Z","2026-07-14T09:00Z",event="other",identifier="backup",launch_day=False)]
        windows,proposals=window_candidates(features,self.spans(),weeks=1)
        target=proposals[proposals.week_offset.eq(1)].iloc[0]
        self.assertFalse(target.candidate_comparison_eligible)
        self.assertIn("backup",target.known_restriction_conflicts)
        self.assertEqual(target.start_utc,pd.Timestamp("2026-07-14T06:08Z"))
        self.assertEqual(target.start_utc.tz_convert("America/Los_Angeles").day,13)
        self.assertTrue((windows.timing_verified==False).all())

    def test_source_bounds_do_not_bridge_missing_day(self):
        """Verify within_source_bounds returns False when an interval spans a missing day between source spans."""
        spans=pd.DataFrame([dict(start_utc=pd.Timestamp("2026-07-01T05:00Z"),end_utc=pd.Timestamp("2026-07-02T05:00Z")),
            dict(start_utc=pd.Timestamp("2026-07-03T05:00Z"),end_utc=pd.Timestamp("2026-07-04T05:00Z"))])
        self.assertFalse(within_source_bounds(pd.Timestamp("2026-07-02T04:00Z"),pd.Timestamp("2026-07-03T06:00Z"),spans))

    def test_duplicate_scope_selection_uses_coverage_not_distance(self):
        """Verify choose_scopes selects the scope with tighter airborne endpoint coverage rather than shorter distance."""
        _,_,matches=associate(*self.fixtures())
        matches=pd.concat([matches,matches.assign(flight_id="b")],ignore_index=True)
        metrics=pd.DataFrame([dict(flight_id="a",airborne_scope_screen_pass=True,start_after_wheels_off_seconds=10.,
            end_before_wheels_on_seconds=10.,distance_km=900.),dict(flight_id="b",airborne_scope_screen_pass=True,
            start_after_wheels_off_seconds=20.,end_before_wheels_on_seconds=20.,distance_km=100.)])
        selected=choose_scopes(matches,metrics)
        self.assertEqual(selected.loc[selected.selected_scope_for_bts_key,"flight_id"].tolist(),["a"])

    def test_time_strata_do_not_count_different_hours_as_supported_controls(self):
        """Verify support_table requires observed source bounds and drops mismatched-hour controls when time_strata is enabled."""
        rows=[];windows=[];links=[]
        for i,day in enumerate([1,8,15,22]):
            wid="w"+str(i)
            start=pd.Timestamp(f"2026-07-{day:02d}T14:00Z")
            windows.append(dict(window_id=wid,event_id="event" if i==0 else "",kind="launch" if i==0 else "control",start_utc=start,end_utc=start+pd.Timedelta(hours=8)))
            rows.append(dict(window_id=wid,origin="AAA",destination="BBB",aircraft_category="B738",scope_id="same-gates",
                physical_flight_id="f"+str(i),reference_time_utc=start+pd.Timedelta(hours=1 if i==0 else 5)))
            if i: links.append(dict(launch_window_id="w0",control_window_id=wid,candidate_comparison_eligible=True))
        cohort=pd.DataFrame(rows);windows=pd.DataFrame(windows);links=pd.DataFrame(links)
        self.assertEqual(support_table(cohort,windows,links).iloc[0].candidate_control_dates,3)
        self.assertFalse(support_table(cohort,windows,links).iloc[0].planning_support_candidate)
        windows["within_observed_source_bounds"]=True
        self.assertTrue(support_table(cohort,windows,links).iloc[0].planning_support_candidate)
        self.assertEqual(support_table(cohort,windows,links,time_strata=True).iloc[0].candidate_control_dates,0)

    def test_membership_is_broad_airborne_overlap_and_approves_no_review(self):
        """Verify memberships includes overlapping airborne scopes using window start as reference time with all review flags false."""
        t=pd.Timestamp("2026-07-01T14:00Z")
        scope=pd.DataFrame([dict(candidate_scope_eligible=True,flight_id="a",flight_key="physical-a",candidate_origin="AAA",
            candidate_destination="BBB",aircraft_type="B738",airborne_observed_start_utc=t-pd.Timedelta(minutes=10),
            airborne_observed_end_utc=t+pd.Timedelta(minutes=10),AirTime=20.,recomputed_pass=False,track_quality_ok=True,
            distance_km=100.,start_longitude_y=0.,start_latitude_y=0.,end_longitude_y=1.,end_latitude_y=0.)])
        windows=pd.DataFrame([dict(window_id="launch",kind="launch",start_utc=t,end_utc=t+pd.Timedelta(hours=1))])
        links=pd.DataFrame(columns=["control_window_id","candidate_comparison_eligible"]).astype({"candidate_comparison_eligible":bool})
        cohort=memberships(scope,windows,links)
        self.assertEqual(len(cohort),1)  # Geometry/realized polygon entry is not a selection gate.
        self.assertEqual(cohort.iloc[0].reference_time_utc,t)
        self.assertFalse(cohort[["scope_reviewed","cohort_reviewed","timing_aligned","direct_time_reviewed"]].any().any())


if __name__ == "__main__":
    unittest.main()
