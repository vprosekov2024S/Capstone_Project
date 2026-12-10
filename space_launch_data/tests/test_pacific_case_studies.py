"""Unit tests for Pacific case-study selection, native component windows, timelines, and track validation."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pacific_case_studies import select_cases,native_components,target_components,timeline_rows,validated_tracks


class CaseStudyTests(unittest.TestCase):
    """Test suite for case-study flight selection, native component filtering, and QC validation."""

    def feature(self,name,mission,start,end):
        """Build a synthetic GeoJSON polygon feature with window ID, mission identifier, and UTC bounds."""
        return dict(type='Feature',geometry=dict(type='Polygon',coordinates=[[[-121,33],[-120,33],[-120,34],[-121,33]]]),
            properties=dict(window_id=name,mission=mission,start_utc=start,end_utc=end))

    def fixture(self):
        """Build a synthetic case-study fixture linking a target case, a reused control membership, fixed control dates, and a passage request."""
        cases=pd.DataFrame([dict(case_id='own',event_id='event_own',flight_key='journey',status='endpoint_review_required')])
        members=pd.DataFrame([dict(case_id='own',event_id='event_own',window_id='target',flight_key='journey',association_id='source',
            role='target',coastal_segment_measurable=True),dict(case_id='other',event_id='other',window_id='reused_control',
            flight_key='journey',association_id='source',role='control',coastal_segment_measurable=True)])
        dates=pd.DataFrame([dict(case_id='own',control_window_id=day) for day in ['d1','d2','d3']])
        requests=pd.DataFrame([dict(event_id='other',role='control',flight_key='journey',association_id='source',
            component_window_id='component',request_start_utc='2026-08-19T03:00Z',request_end_utc='2026-08-19T03:01Z')])
        return requests,cases,members,dates

    def test_reused_control_request_selects_its_actual_target_case(self):
        """Verify select_cases resolves a flight's actual target case while recording the triggering control-event context ID."""
        selected,members,dates=select_cases(*self.fixture())
        self.assertEqual(selected.iloc[0].event_id,'event_own')
        self.assertEqual(selected.iloc[0].request_first_context_event_ids,'other')
        self.assertEqual(len(members),1);self.assertEqual(len(dates),3)

    def test_independent_components_do_not_become_additional_journey_pages(self):
        """Verify select_cases keeps one case row and increments passage_request_records across multiple component requests."""
        args=list(self.fixture());extra=args[0].copy();extra['component_window_id']='second'
        args[0]=pd.concat([args[0],extra],ignore_index=True)
        selected,_,_=select_cases(*args)
        self.assertEqual(len(selected),1);self.assertEqual(selected.iloc[0].passage_request_records,2)

    def test_ambiguous_target_or_missing_fixed_slot_is_rejected(self):
        """Verify select_cases raises ValueError when a case has fewer than three fixed control slots or duplicate target memberships."""
        args=list(self.fixture());args[3]=args[3].iloc[:2]
        with self.assertRaises(ValueError):select_cases(*args)
        args=list(self.fixture());args[2]=pd.concat([args[2],args[2].iloc[:1]],ignore_index=True)
        with self.assertRaises(ValueError):select_cases(*args)

    def test_target_notices_are_not_shifted_to_control_dates(self):
        """Verify native_components selects only components overlapping the query date window without shifting target notices onto control dates."""
        target=self.feature('target','17-49','2026-08-12T02:00Z','2026-08-12T06:23Z')
        control=self.feature('control','17-50','2026-08-19T02:00Z','2026-08-19T06:23Z')
        result=native_components([target,control],'2026-08-19T02:00Z','2026-08-19T06:43Z')
        self.assertEqual([f['properties']['window_id'] for f in result],['control'])
        self.assertEqual(target['properties']['start_utc'],'2026-08-12T02:00Z')

    def test_end_boundary_is_excluded_and_late_observation_keeps_its_native_context(self):
        """Verify native_components treats component end boundaries as exclusive and matches late observations against the late segment window."""
        block=self.feature('late','17-50','2026-08-19T12:00Z','2026-08-19T13:00Z')
        # Half-open [start, end) query ending at 12:00Z does not overlap block starting at 12:00Z.
        self.assertEqual(native_components([block],'2026-08-19T02:00Z','2026-08-19T12:00Z'),[])
        self.assertEqual(len(native_components([block],'2026-08-19T02:00Z','2026-08-19T06:43Z',
            '2026-08-19T12:10Z','2026-08-19T12:20Z')),1)

    def test_target_inventory_retains_remote_components_and_separate_clocks(self):
        """Verify target_components retains matching-mission local and remote components with their distinct clocks while excluding other missions."""
        a=self.feature('A','17-49','2026-08-12T02:00Z','2026-08-12T06:23Z')
        remote=self.feature('remote','17-49','2026-08-12T03:43Z','2026-08-12T08:29Z')
        other=self.feature('other','17-50','2026-08-12T02:00Z','2026-08-12T06:23Z')
        result=target_components([a,remote,other],{'17-49'},'2026-08-12T02:00Z','2026-08-12T06:43Z')
        self.assertEqual([f['properties']['window_id'] for f in result],['A','remote'])
        self.assertEqual(result[1]['properties']['end_utc'],'2026-08-12T08:29Z')

    def test_missing_peer_date_has_an_explicit_timeline_row(self):
        """Verify timeline_rows emits an explicit Missing fixed peer row for every absent fixed control date."""
        members=pd.DataFrame([dict(role='target',flight_key='target',window_id='t',coastal_segment_measurable=True)])
        fixed=pd.DataFrame([dict(control_window_id='d'+str(i),start_utc='2026-08-12T02:00Z',end_utc='2026-08-12T06:43Z') for i in range(3)])
        rows=timeline_rows(members,fixed)
        self.assertEqual(len(rows),4)  # 1 target row + 3 explicit missing fixed peer rows.
        self.assertEqual(sum(r['display_role']=='Missing fixed peer' for r in rows),3)

    def test_an_observed_clip_with_a_gap_is_not_drawn_as_a_continuous_track(self):
        """Verify validated_tracks raises ValueError when a track marked measurable contains an inter-point time gap exceeding QC limits."""
        points=pd.DataFrame(dict(association_id=['s']*3,timestamp_utc=pd.to_datetime([
            '2026-08-12T02:00:00Z','2026-08-12T02:00:10Z','2026-08-12T02:04:00Z']),  # 230s gap exceeds 120s QC limit.
            longitude=[-120.,-120.01,-120.02],latitude=[34.]*3,category=[1]*3))
        members=pd.DataFrame([dict(association_id='s',coastal_segment_measurable=True,distance_km=2.)])
        with self.assertRaises(ValueError):validated_tracks(points,members)

    def test_dispatch_uses_the_same_registered_arguments(self):
        """Verify pipeline.main dispatches pacific-case-studies to pacific_case_studies.run and returns zero."""
        import pipeline
        with patch('pacific_case_studies.run') as run:
            self.assertEqual(pipeline.main(['pacific-case-studies','--cohort','c','--tracks','t',
                '--boundaries','b','--out','fresh']),0)
        run.assert_called_once()


if __name__=='__main__':unittest.main()
