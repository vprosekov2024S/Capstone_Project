"""Filed plan evidence must not invent a current or no-launch route."""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from plan_route_review import route_key,snapshot,parse_plan,record_counter,fixed_peer_text,raw_excerpt,expected_cleaned_counter,callsign_messages,window_timing
import pipeline


class PlanRouteTests(unittest.TestCase):
    """Test flight-plan route normalization, pre-cutoff snapshots, raw parsing, and half-open timing overlap."""
    def messages(self,values):
        """Build a synthetic flight-plan message DataFrame from (timestamp, route) pairs."""
        return pd.DataFrame([dict(timestamp_utc=pd.Timestamp(t),route=r) for t,r in values])

    def test_only_destination_eta_is_removed_from_text_key(self):
        """Verify route_key strips only trailing destination ETA suffixes and maps unknown markers to None."""
        self.assertEqual(route_key(' klax..fix..phnl/0521 '),'KLAX..FIX..PHNL')
        self.assertEqual(route_key('KLAX..FIX..PHNL/052100'),'KLAX..FIX..PHNL')
        self.assertEqual(route_key('KLAX..FIX/0521'),'KLAX..FIX/0521')
        self.assertEqual(route_key('KLAX..PHNL/0521..FIX'),'KLAX..PHNL/0521..FIX')
        self.assertIsNone(route_key('?'));self.assertIsNone(route_key(None))

    def test_exact_cutoff_is_excluded_and_utc_instants_preserved(self):
        """Verify snapshot excludes messages at the exact cutoff timestamp while converting offsets to UTC."""
        # 18:15:59-07:00 equals 01:15:59Z (1s before cutoff); 01:16Z equals exact cutoff and is excluded.
        f=self.messages([('2026-07-13T18:15:59-07:00','OLD'),('2026-07-14T01:16Z','NEW')])
        r=snapshot(f,pd.Timestamp('2026-07-14T01:16Z'))
        self.assertEqual(r['messages_before'],1);self.assertEqual(r['last_usable_route'],'OLD')
        self.assertFalse(r['current_clearance_verified'])

    def test_newer_blank_message_does_not_become_current_clearance(self):
        """Verify a newer unknown route message flags unavailability while retaining the prior usable route and age."""
        f=self.messages([('2026-07-14T00:00Z','KLAX..FIX..PHNL'),('2026-07-14T01:00Z','?')])
        r=snapshot(f,pd.Timestamp('2026-07-14T01:16Z'))
        self.assertFalse(r['latest_message_route_available']);self.assertTrue(r['newer_unavailable_route_message'])
        self.assertEqual(r['last_usable_route'],'KLAX..FIX..PHNL');self.assertEqual(r['route_message_age_minutes'],76)

    def test_tied_conflicting_routes_are_not_arbitrarily_selected(self):
        """Verify identical timestamps with differing routes set conflict flags and leave last_usable_route_key as None."""
        f=self.messages([('2026-07-14T01:00Z','ROUTE_A'),('2026-07-14T01:00Z','ROUTE_B')])
        r=snapshot(f,pd.Timestamp('2026-07-14T01:16Z'))
        self.assertTrue(r['last_usable_time_conflict']);self.assertTrue(r['latest_message_route_conflict'])
        self.assertIsNone(r['last_usable_route_key'])

    def test_absent_pre_cutoff_plan_remains_unknown(self):
        """Verify snapshot returns zero pre-cutoff messages and None route key when no earlier message or cutoff exists."""
        r=snapshot(self.messages([('2026-07-14T02:00Z','FUTURE')]),pd.Timestamp('2026-07-14T01:16Z'))
        self.assertEqual(r['messages_before'],0);self.assertIsNone(r['last_usable_route_key'])
        self.assertIsNone(snapshot(self.messages([]),pd.NaT)['last_usable_route_key'])

    def test_raw_plan_fields_and_invalid_record_are_explicit(self):
        """Verify parse_plan extracts raw record fields and fractional seconds while raising ValueError on invalid rows or missing excerpts."""
        # IFF type '4' records store epoch seconds at index 1 and route text at index 17.
        row=['']*36
        for k,v in {0:'4',1:'1783995300.125',2:'1234',5:'ZLA',6:'FH',7:'UAL2390',8:'1',9:'B39M',10:'KLAX',11:'PHNL',17:'KLAX..FIX..PHNL/0521',24:'P',35:'AABBCC'}.items():row[k]=v
        r=parse_plan(row);self.assertEqual(r['source'],'ZLA');self.assertEqual(r['coordination_time_type'],'P')
        self.assertEqual(r['timestamp_utc'].microsecond,125000)
        row[0]='3'
        with self.assertRaises(ValueError):parse_plan(row)
        row[0]='4';row[1]='?'
        with self.assertRaises(ValueError):parse_plan(row)
        with self.assertRaises(ValueError):raw_excerpt(Path('unused'),['1|.*'],Path('unused'))

    def test_multiset_roundtrip_detects_lost_duplicate_and_timestamp_change(self):
        """Verify record_counter preserves duplicate counts and normalizes timezone offsets to matching UTC instants."""
        r=dict(timestamp_utc=pd.Timestamp('2026-07-14T01:00Z'),callsign='UAL1',aircraft_type='B738',origin='KLAX',destination='PHNL',route='KLAX..PHNL',category='1')
        a=pd.DataFrame([r,r]);b=pd.DataFrame([r])
        self.assertNotEqual(record_counter(a),record_counter(b))
        self.assertEqual(record_counter(b),record_counter(pd.DataFrame([dict(r,timestamp_utc=pd.Timestamp('2026-07-13T18:00-07:00'))])))

    def test_documented_unknown_to_null_cleaning_is_separate_from_literal_import(self):
        """Verify expected_cleaned_counter transforms '?' strings to None while keeping literal raw counters distinct."""
        r=dict(flight_id='scope',timestamp_utc=pd.Timestamp('2026-07-14T01:00Z'),callsign='UAL1',aircraft_type='B738',origin='?',destination='?',route='?',category='1')
        clean=dict(r,origin=None,destination=None,route=None)
        self.assertNotEqual(record_counter(pd.DataFrame([r])),record_counter(pd.DataFrame([clean])))
        self.assertEqual(expected_cleaned_counter(pd.DataFrame([r])),record_counter(pd.DataFrame([clean])))

    def test_nonmatching_literal_id_cannot_supply_a_route_snapshot(self):
        """Verify callsign_messages excludes non-matching callsigns so snapshot produces no route key."""
        f=self.messages([('2026-07-14T01:00Z','WRONG')]);f['callsign']='1234'
        f=callsign_messages(f,'UAL2390');self.assertTrue(f.empty)
        self.assertIsNone(snapshot(f,pd.Timestamp('2026-07-14T01:16Z'))['last_usable_route_key'])

    def test_derived_overlap_is_half_open_at_both_boundaries(self):
        """Verify window_timing treats airborne and restriction intervals as half-open and keeps exposure unreviewed."""
        # Touching only at end=b or start=a under [start, end) yields 0 overlap minutes; full window yields 83m.
        a='2026-07-14T01:16Z';b='2026-07-14T02:39Z'
        self.assertEqual(window_timing(b,'2026-07-14T08:00Z',a,b,True)['derived_airborne_overlap_minutes'],0)
        self.assertEqual(window_timing('2026-07-14T00:00Z',a,a,b,True)['derived_airborne_overlap_minutes'],0)
        r=window_timing('2026-07-13T18:15-07:00','2026-07-14T08:00Z',a,b,True)
        self.assertEqual(r['derived_airborne_overlap_minutes'],83);self.assertFalse(r['actual_exposure_reviewed'])

    def test_unresolved_clock_does_not_become_zero_overlap(self):
        """Verify missing, inverted, or inconsistent endpoint clocks return None overlap and unresolved_endpoint_clocks."""
        for off,on,consistent in [(None,'2026-07-14T08:00Z',True),('2026-07-14T03:00Z','2026-07-14T02:00Z',True),('2026-07-14T01:30Z','2026-07-14T08:00Z',False)]:
            r=window_timing(off,on,'2026-07-14T01:16Z','2026-07-14T02:39Z',consistent)
            self.assertIsNone(r['derived_airborne_overlap_minutes']);self.assertEqual(r['timing_status'],'unresolved_endpoint_clocks')

    def test_missing_fixed_date_and_unknown_route_are_retained(self):
        """Verify fixed_peer_text retains missing control dates and unknown route texts while rejecting mismatched expected windows."""
        common=dict(snapshot_basis='before',aircraft_type='B738',pacific_hour=18,newer_unavailable_route_message=False)
        f=pd.DataFrame([dict(common,flight_key='t',role='target',window_id='t',last_usable_route_key=None),
            dict(common,flight_key='c1',role='control',window_id='c1',last_usable_route_key='ROUTE')])
        r=fixed_peer_text(f,['c1','c2','c3']).iloc[0]
        self.assertFalse(r.both_recorded_route_texts_available);self.assertIsNone(r.route_text_equal)
        self.assertEqual(r.missing_fixed_control_windows,'c2;c3');self.assertFalse(r.intended_passage_reviewed)
        with self.assertRaises(ValueError):fixed_peer_text(f,['c1','c2'])

    def test_native_pipeline_dispatch(self):
        """Verify the pipeline CLI dispatches plan-route-review to plan_route_review.run."""
        with patch('plan_route_review.run') as run:
            self.assertEqual(pipeline.main(['plan-route-review','--run','r','--pilot','p','--coastal','c','--evidence','e','--format-reference','f','--out','o']),0)
        run.assert_called_once()


if __name__=='__main__':unittest.main()
