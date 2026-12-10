"""Unit tests for Pacific endpoint review, route snapshots, and common 120W-121W segments."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pacific_endpoint_review import (route_key,route_snapshot,common_section,endpoint_pair,
                                     common_feasibility,diagnose,load_routes)


class EndpointReviewTests(unittest.TestCase):
    """Test route snapshot cutoffs, 120W-121W common-section clipping, and fixed-peer feasibility."""
    def track(self,outbound=True):
        """Return a synthetic coastal track DataFrame spanning -119.8 to -121.0 longitude."""
        longitudes=[-119.8,-119.9,-120.,-120.2,-120.4,-120.6,-120.8,-121.]
        if not outbound:longitudes=longitudes[::-1]
        return pd.DataFrame(dict(timestamp_utc=pd.date_range('2026-08-12T02:00Z',periods=8,freq='min'),
            longitude=longitudes,latitude=[34.]*8,category=[1]*8))

    def messages(self,values):
        """Build a flight-plan message DataFrame from (timestamp, route) pairs for HNL->LAX."""
        return pd.DataFrame([dict(timestamp_utc=pd.Timestamp(t),route=route,origin_iata='HNL',
            destination_iata='LAX') for t,route in values],columns=['timestamp_utc','route','origin_iata','destination_iata'])

    def test_destination_specific_eta_normalization_preserves_interior_coordinates(self):
        """Verify route_key strips trailing destination ETA suffixes while preserving interior coordinates and missing tokens."""
        self.assertEqual(route_key(' phnl./.3354N/12501W..SERCO.RYDRR2.KLAX/0405 ','LAX'),
            'PHNL./.3354N/12501W..SERCO.RYDRR2.KLAX')
        self.assertEqual(route_key('KLAX..PHNL/040512','HNL'),'KLAX..PHNL')
        self.assertEqual(route_key('KLAX/0405..PHNL','HNL'),'KLAX/0405..PHNL')
        self.assertIsNone(route_key('?','LAX'))

    def test_message_at_cutoff_is_not_used(self):
        """Verify route_snapshot considers only messages strictly before the cutoff timestamp."""
        # Message at exact 02:00Z cutoff must be excluded (strictly-before semantics).
        messages=self.messages([('2026-08-12T01:00Z','PHNL..SERCO.RYDRR2.KLAX/0405'),
            ('2026-08-12T02:00Z','PHNL..FUTURE.KLAX')])
        r=route_snapshot(messages,pd.Timestamp('2026-08-12T02:00Z'),'HNL','LAX')
        self.assertEqual(r['messages_strictly_before'],1)
        self.assertEqual(r['arrival_procedure_token'],'RYDRR2')
        self.assertFalse(r['current_clearance_verified'])

    def test_newer_missing_route_does_not_promote_stale_plan(self):
        """Verify a newer '?' message invalidates current route context instead of promoting an older plan."""
        messages=self.messages([('2026-08-12T00:00Z','PHNL..RYDRR2.KLAX'),('2026-08-12T01:00Z','?')])
        r=route_snapshot(messages,pd.Timestamp('2026-08-12T02:00Z'),'HNL','LAX')
        self.assertFalse(r['route_context_available']);self.assertTrue(r['latest_route_missing'])
        self.assertEqual(r['last_usable_route_key'],'PHNL..RYDRR2.KLAX')
        self.assertIsNone(r['arrival_procedure_token'])

    def test_pacific_calendar_date_does_not_override_exact_utc_cutoff(self):
        """Verify route_snapshot compares timezone-aware offsets against the exact UTC cutoff."""
        messages=self.messages([('2026-08-11T18:59:00-07:00','PHNL..OLD.KLAX'),
            ('2026-08-11T19:00:00-07:00','PHNL..FUTURE.KLAX')])
        r=route_snapshot(messages,pd.Timestamp('2026-08-12T02:00Z'),'HNL','LAX')
        self.assertEqual(r['messages_strictly_before'],1)
        self.assertEqual(r['last_usable_route_key'],'PHNL..OLD.KLAX')

    def test_route_source_and_callsign_conflicts_are_retained_but_not_used(self):
        """Verify load_routes retains all rows while marking only matching callsign and source_file messages eligible."""
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'flight_plans.parquet'
            rows=[dict(flight_id='fileset|1',timestamp_utc=pd.Timestamp('2026-08-12T01:00Z'),
                callsign=call,source_file=source,route='PHNL..KLAX',category='1',
                origin_iata='HNL',destination_iata='LAX') for call,source in [
                    ('DAL1','raw.gz'),('DAL2','raw.gz'),('DAL1','other.gz')]]
            pd.DataFrame(rows).to_parquet(path,index=False)
            selected=pd.DataFrame([dict(plan_path=str(path),original_flight_id='fileset|1',
                association_id='s',callsign='DAL1',source_file='raw.gz')])
            messages,_=load_routes(selected)
            self.assertEqual(len(messages),3)
            self.assertEqual(messages.eligible_snapshot_message.sum(),1)

    def test_tied_conflicts_and_missing_context_remain_unknown(self):
        """Verify tied conflicting routes and empty message histories leave route context unavailable."""
        messages=self.messages([('2026-08-12T01:00Z','PHNL..A.KLAX'),('2026-08-12T01:00Z','PHNL..B.KLAX')])
        r=route_snapshot(messages,pd.Timestamp('2026-08-12T02:00Z'),'HNL','LAX')
        self.assertTrue(r['latest_route_conflict']);self.assertFalse(r['route_context_available'])
        self.assertIsNone(r['last_usable_route_key'])
        r=route_snapshot(self.messages([]),pd.Timestamp('2026-08-12T02:00Z'),'HNL','LAX')
        self.assertFalse(r['route_context_available']);self.assertIsNone(r['last_usable_route_key'])

    def test_eta_only_ties_do_not_create_a_false_route_change(self):
        """Verify simultaneous messages differing only in destination ETA suffix do not flag a route conflict."""
        messages=self.messages([('2026-08-12T01:00Z','PHNL..RYDRR2.KLAX/0405'),
            ('2026-08-12T01:00Z','PHNL..RYDRR2.KLAX/0410')])
        r=route_snapshot(messages,pd.Timestamp('2026-08-12T02:00Z'),'HNL','LAX')
        self.assertTrue(r['route_context_available']);self.assertFalse(r['latest_route_conflict'])

    def test_outbound_section_reuses_original_121W_gate(self):
        """Verify outbound common_section spans -120W to the original -121W gate without mutating input."""
        original=self.track();metric,clip=common_section(original,True)
        self.assertTrue(metric['common_section_measurable'])
        self.assertAlmostEqual(metric['start_longitude'],-120.)
        self.assertEqual(metric['end_utc'],original.timestamp_utc.iloc[-1])
        self.assertEqual(metric['end_longitude'],original.longitude.iloc[-1])
        pd.testing.assert_frame_equal(original,self.track())
        self.assertFalse(metric['original_distance_replaced'])

    def test_inbound_section_reuses_original_121W_gate(self):
        """Verify inbound common_section preserves the original -121W start and ends at -120W."""
        original=self.track(False);metric,clip=common_section(original,False)
        self.assertTrue(metric['common_section_measurable'])
        self.assertEqual(metric['start_utc'],original.timestamp_utc.iloc[0])
        self.assertEqual(metric['start_longitude'],original.longitude.iloc[0])
        self.assertAlmostEqual(metric['end_longitude'],-120.)

    def test_rejected_link_is_not_bridged_or_replaced_by_later_block(self):
        """Verify common_section marks a track with a QC time gap unmeasurable instead of bridging."""
        # Adding 3 minutes creates a >120s gap between points 2 and 3 inside the section.
        f=self.track();f.loc[3:,'timestamp_utc']+=pd.Timedelta(minutes=3)
        metric,clip=common_section(f,True)
        self.assertFalse(metric['common_section_measurable']);self.assertIsNone(clip)

    def test_wrong_original_meridian_and_missing_crossing_are_not_repaired(self):
        """Verify common_section raises ValueError on an invalid endpoint meridian and returns unmeasurable when 120W is uncrossed."""
        f=self.track();f.loc[7,'longitude']=-120.9
        with self.assertRaises(ValueError):common_section(f,True)
        f=self.track();f['longitude']=[-120.1,-120.2,-120.3,-120.4,-120.5,-120.6,-120.8,-121.]
        metric,clip=common_section(f,True)
        self.assertFalse(metric['common_section_measurable']);self.assertIsNone(clip)

    def test_direction_maps_airport_and_offshore_gates_consistently(self):
        """Verify endpoint_pair swaps airport and offshore gate roles based on LAX versus HNL origin."""
        t=dict(Origin='LAX',start_longitude=-119.,start_latitude=34.,end_longitude=-121.,end_latitude=34.)
        p=dict(t,start_latitude=34.2)
        r=endpoint_pair(t,p)
        self.assertGreater(r['airport_gate_separation_km'],10)
        self.assertEqual(r['offshore_gate_separation_km'],0)
        t['Origin']='HNL';r=endpoint_pair(t,p)
        self.assertEqual(r['airport_gate_separation_km'],0)
        self.assertGreater(r['offshore_gate_separation_km'],10)

    def test_common_feasibility_preserves_a_missing_fixed_date(self):
        """Verify common_feasibility preserves missing fixed-date status and keeps approval and estimate flags False."""
        case=pd.DataFrame([dict(case_id='c',event_id='e',flight_key='t',status='missing_fixed_aircraft_hour_control')])
        rows=[]
        for key,role,w in [('t','target','t'),('p1','control','c1'),('p2','control','c2')]:
            rows.append(dict(case_id='c',association_id=key,role=role,window_id=w,Origin='LAX',
                coastal_segment_measurable=True,start_longitude=-119.,start_latitude=34.,end_longitude=-121.,end_latitude=34.))
        metrics=pd.DataFrame([dict(association_id=k,common_section_measurable=True,start_longitude=-120.,
            start_latitude=34.,end_longitude=-121.,end_latitude=34.) for k in ['t','p1','p2']])
        # Fixed control slot c3 is absent; status must block comparison rather than dropping c3.
        dates=pd.DataFrame([dict(case_id='c',control_window_id=c) for c in ['c1','c2','c3']])
        r=common_feasibility(case,pd.DataFrame(rows),dates,metrics).iloc[0]
        self.assertEqual(r.status,'fixed_metadata_peers_missing')
        self.assertFalse(r.comparison_approved);self.assertFalse(r.new_signed_distance_difference_estimated)

    def test_pipeline_dispatch(self):
        """Verify the pacific-endpoint-review CLI subcommand dispatches to pacific_endpoint_review.run."""
        import pipeline
        with patch('pacific_endpoint_review.run') as run:
            self.assertEqual(pipeline.main(['pacific-endpoint-review','--cohort','c','--tracks','t',
                '--declaration','d.json','--out','fresh']),0)
        run.assert_called_once()


if __name__=='__main__':unittest.main()
