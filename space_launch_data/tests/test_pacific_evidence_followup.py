"""Unit tests for notice passage brackets, QC link screening, and header audits."""
from pathlib import Path
import sys
import gzip
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pacific_evidence_followup import (passage_brackets, consecutive_brackets, screen_memberships,
                                       calendar_lead_review, audit_headers)
from memo_common import identity


class PassageBracketTests(unittest.TestCase):
    """Test half-open notice brackets, non-bridged track QC gaps, membership deduplication, and IFF header audits."""
    def feature(self, start='2026-08-12T02:00Z', end='2026-08-12T03:00Z'):
        """Build a synthetic GeoJSON CARF polygon feature around 120W with configurable UTC bounds."""
        return dict(type='Feature', geometry=dict(type='Polygon', coordinates=[[
            [-120.005,34],[-119.995,34],[-119.995,35],[-120.005,35],[-120.005,34]]]),
            properties=dict(start_utc=start,end_utc=end,window_id='a',mission='17-49',
                            notice_id='CARF example',area='A',source_urls='captured'))
    def track(self, times=None, lons=None):
        """Build a three-point synthetic track DataFrame crossing 120W with configurable timestamps and longitudes."""
        return pd.DataFrame(dict(timestamp_utc=pd.to_datetime(times or [
            '2026-08-12T02:01:00Z','2026-08-12T02:01:10Z','2026-08-12T02:01:20Z'],utc=True,format='ISO8601'),
            longitude=lons or [-120.01,-120.,-119.99], latitude=[34.5]*3, category=[1]*3,
            association_id=['s']*3,variant=['v']*3))
    def test_request_brackets_are_source_intervals_not_exact_entry_times(self):
        """Verify passage_brackets and consecutive_brackets aggregate accepted intersecting links into a single source bracket episode."""
        links,status=passage_brackets(self.track(),self.feature())
        self.assertEqual(len(links),2)
        episodes=consecutive_brackets(links)
        self.assertEqual(len(episodes),1)
        self.assertEqual(episodes[0]['request_start_utc'],pd.Timestamp('2026-08-12T02:01Z'))
        self.assertEqual(episodes[0]['request_end_utc'],pd.Timestamp('2026-08-12T02:01:20Z'))
        self.assertEqual(status,'accepted_links_screened')
    def test_boundary_touch_at_excluded_notice_end_is_not_a_hit(self):
        """Verify passage_brackets excludes links overlapping only at the half-open notice end while accepting links at notice start."""
        # Polygon spans [-120.005, -119.995]; crossing occurs at the second point (02:01:10Z).
        f=self.track(lons=[-120.015,-120.005,-119.995])
        links,_=passage_brackets(f,self.feature(end='2026-08-12T02:01:10Z'))
        self.assertEqual(links,[])
        links,_=passage_brackets(f,self.feature(start='2026-08-12T02:01:10Z'))
        self.assertEqual(len(links),1)
    def test_rejected_gap_is_not_bridged(self):
        """Verify passage_brackets skips gaps exceeding 120 seconds without bridging and notes rejected_links_unassessed in status."""
        # 3-minute gap (02:01Z to 02:04Z) exceeds the 120s QC limit on link 0.
        f=self.track(times=['2026-08-12T02:01Z','2026-08-12T02:04Z','2026-08-12T02:04:10Z'])
        links,status=passage_brackets(f,self.feature())
        self.assertEqual([x['source_link_index'] for x in links],[1])
        self.assertIn('rejected_links_unassessed',status)
    def test_speed_jump_is_not_bridged(self):
        """Verify passage_brackets rejects links exceeding the implied speed threshold and returns no brackets."""
        f=self.track(lons=[-122,-118,-118.001])
        links,_=passage_brackets(f,self.feature())
        self.assertEqual(links,[])
    def test_disjoint_hit_runs_stay_separate(self):
        """Verify consecutive_brackets splits non-contiguous intersecting link indices into separate episodes."""
        t=pd.Timestamp('2026-08-12T02:00Z')
        links=[dict(source_link_index=i,request_start_utc=t+pd.Timedelta(seconds=10*i),
                    request_end_utc=t+pd.Timedelta(seconds=10*(i+1))) for i in [0,1,3]]
        self.assertEqual([r['accepted_hit_links'] for r in consecutive_brackets(links)],[2,1])
    def test_missing_source_retains_membership_with_unknown_count(self):
        """Verify screen_memberships retains memberships with absent track points, leaving hit count NaN and comparison_approved false."""
        m=pd.DataFrame([dict(case_id='c',flight_key='f',association_id='absent',variant='v',role='target')])
        summary,_,_=screen_memberships(m,self.track(),[self.feature()])
        self.assertEqual(len(summary),1)
        self.assertTrue(pd.isna(summary.iloc[0].accepted_component_link_hits))
        self.assertFalse(summary.iloc[0].comparison_approved)
    def test_reused_journey_preserves_memberships_and_duplicate_case_is_rejected(self):
        """Verify screen_memberships preserves separate target and control memberships sharing one journey, deduplicates physical episodes, and rejects duplicate cases."""
        m=pd.DataFrame([dict(case_id=c,flight_key='f',association_id='s',variant='v',role=role)
                        for c,role in [('a','target'),('b','control')]])
        summary,_,episodes=screen_memberships(m,self.track(),[self.feature()])
        self.assertEqual(len(summary),2)
        self.assertEqual(episodes.flight_key.nunique(),1)
        with self.assertRaises(ValueError):screen_memberships(pd.concat([m,m]),self.track(),[self.feature()])
    def test_conflicting_source_is_unknown_not_zero(self):
        """Verify screen_memberships reports NaN hit count rather than zero when source timestamps conflict."""
        f=self.track();f.loc[1,'timestamp_utc']=f.loc[0,'timestamp_utc']
        m=pd.DataFrame([dict(case_id='c',flight_key='f',association_id='s',variant='v',role='target')])
        summary,_,_=screen_memberships(m,f,[self.feature()])
        self.assertTrue(pd.isna(summary.iloc[0].accepted_component_link_hits))
    def test_utc_midnight_notice_is_not_shifted_to_local_service_date(self):
        """Verify passage_brackets evaluates UTC midnight notices strictly against UTC track timestamps without local-date shifting."""
        f=self.track(times=['2026-08-12T23:59:50Z','2026-08-13T00:00Z','2026-08-13T00:00:10Z'])
        links,_=passage_brackets(f,self.feature(start='2026-08-13T00:00Z',end='2026-08-13T00:01Z'))
        self.assertEqual(len(links),1)
        self.assertEqual(links[0]['request_start_utc'],pd.Timestamp('2026-08-13T00:00Z'))
    def test_pipeline_dispatch(self):
        """Verify pipeline.main dispatches pacific-evidence-followup to pacific_evidence_followup.run and returns zero."""
        import pipeline
        with patch('pacific_evidence_followup.run') as run:
            self.assertEqual(pipeline.main(['pacific-evidence-followup','--case','case',
                '--boundaries','boundaries','--faa-manifest','faa.json','--out','fresh']),0)
        run.assert_called_once()
    def test_pacific_announced_lead_crosses_utc_date_without_approval(self):
        """Verify calendar_lead_review converts Pacific announced launch windows across UTC midnight accurately while leaving comparison_approved false."""
        lead=dict(mission='USSF-366',record_kind='announced_launch_window_search_index_lead',
            local_start='2026-08-15T14:52',local_end='2026-08-15T18:52',
            timezone='America/Los_Angeles',source_url='lead',source_class='search_excerpt')
        m=pd.DataFrame([dict(case_id='c',flight_key='f',association_id='s',variant='v',role='control')])
        points=self.track(times=['2026-08-15T11:27Z','2026-08-15T11:28Z','2026-08-15T11:29Z'])
        r=calendar_lead_review(dict(leads=[lead]),m,points).iloc[0]
        self.assertEqual(r.conditional_announced_start_utc,pd.Timestamp('2026-08-15T21:52Z'))
        self.assertEqual(r.conditional_announced_end_utc,pd.Timestamp('2026-08-16T01:52Z'))
        self.assertFalse(r.conditional_clock_overlap)
        self.assertFalse(r.comparison_approved)
    def test_header_audit_rejects_changed_source_metadata(self):
        """Verify audit_headers reads IFF version metadata with accuracy_semantics_verified false and raises ValueError if file size changes."""
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'raw.gz'
            with gzip.open(path,'wt') as stream:
                stream.write('1,IFF,2.15\n5,ATAC Corporation,SkyViewer Flight Processor,4.9.184\n0,a\n0,b\n0,c\n')
            check=dict(source=identity(path,content_hash=False))
            r=audit_headers([check])[0]
            self.assertEqual(r['iff_version'],'2.15')
            self.assertFalse(r['accuracy_semantics_verified'])
            # Mutating recorded byte count must trigger metadata mismatch detection.
            check['source']['bytes']+=1
            with self.assertRaises(ValueError):audit_headers([check])


if __name__=='__main__':unittest.main()
