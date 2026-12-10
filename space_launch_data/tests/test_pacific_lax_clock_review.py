"""Scheduled LAX clocks must not follow actual delay or invent missing passage."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pacific_lax_clock_review import scheduled_lax_anchor,timing_review


class ClockTests(unittest.TestCase):
    """Test scheduled LAX clock anchors, UTC/Pacific date boundaries, and half-open segment overlaps."""
    def fixture(self):
        """Build a two-flight HNL-LAX and LAX-HNL schedule fixture with distinct scheduled and delayed actual departure times."""
        # CRSArrTime is in local destination time (LAX -07:00 for HNL->LAX; HNL -10:00 for LAX->HNL).
        return pd.DataFrame([dict(Origin='HNL',Dest='LAX',scheduled_departure_utc='2026-08-01T17:00Z',CRSElapsedTime=330,
            CRSArrTime=1530,actual_departure_utc_derived='2026-08-01T19:00Z'),
            dict(Origin='LAX',Dest='HNL',scheduled_departure_utc='2026-08-01T17:00Z',CRSElapsedTime=360,
            CRSArrTime=1300,actual_departure_utc_derived='2026-08-01T20:00Z')])

    def test_inbound_scheduled_arrival_outbound_departure_and_delay_independence(self):
        """Verify scheduled_lax_anchor uses scheduled arrival for inbound and scheduled departure for outbound, independent of actual delays, with intended_passage_reviewed false."""
        f=self.fixture();a=scheduled_lax_anchor(f)
        self.assertEqual(a.lax_schedule_anchor_utc.tolist(),[pd.Timestamp('2026-08-01T22:30Z'),pd.Timestamp('2026-08-01T17:00Z')])
        f['actual_departure_utc_derived']='2026-08-02T01:00Z'
        pd.testing.assert_series_equal(a.lax_schedule_anchor_utc,scheduled_lax_anchor(f).lax_schedule_anchor_utc)
        self.assertFalse(a.intended_passage_reviewed.any())

    def test_raw_schedule_mismatch_retains_row_but_cannot_assign_window(self):
        """Verify scheduled_lax_anchor retains rows with mismatched CRSArrTime while marking lax_schedule_anchor_utc as NaT and unavailable."""
        # Overriding CRSArrTime to 1400 creates an unresolvable inconsistency with CRSElapsedTime=330.
        f=self.fixture();f.loc[0,'CRSArrTime']=1400;a=scheduled_lax_anchor(f)
        self.assertEqual(len(a),2);self.assertTrue(pd.isna(a.lax_schedule_anchor_utc.iloc[0]))
        self.assertFalse(a.lax_schedule_anchor_available.iloc[0])

    def test_utc_midnight_arrival_preserves_pacific_date(self):
        """Verify scheduled_lax_anchor preserves the prior Pacific calendar date when a scheduled arrival crosses UTC midnight."""
        f=self.fixture().iloc[[0]].copy();f['scheduled_departure_utc']='2026-08-31T20:00Z';f['CRSArrTime']=1830
        a=scheduled_lax_anchor(f).iloc[0]
        self.assertEqual(a.lax_schedule_anchor_utc,pd.Timestamp('2026-09-01T01:30Z'))
        self.assertEqual(a.lax_schedule_anchor_utc.tz_convert('America/Los_Angeles').day,31)

    def test_segment_overlap_is_half_open_and_missing_is_unknown(self):
        """Verify timing_review treats segment-window overlaps as half-open, preserves missing segments as NaN, and keeps planned_window_overlap_is_exposure_proof false."""
        t=pd.Timestamp('2026-08-08T14:00Z')
        members=pd.DataFrame([dict(flight_key=k,variant='exit_121W',status=status,measurement_candidate_usable=True,
            window_start_utc=t,window_end_utc=t+pd.Timedelta(hours=4)) for k,status in [('touch','observed_coastal_segment'),('inside','observed_coastal_segment'),('missing','insufficient_points')]])
        seg=pd.DataFrame([dict(flight_key=k,variant='exit_121W',start_utc=a,end_utc=b) for k,a,b in [
            ('touch',t-pd.Timedelta(hours=1),t),('inside',t,t+pd.Timedelta(hours=1)),('missing',pd.NaT,pd.NaT)]])
        # 'touch' ends at window start t, so [start, end) overlap must be False.
        r=timing_review(members,seg).set_index('flight_key')
        self.assertFalse(r.loc['touch','measured_segment_overlaps_assigned_plan_clock'])
        self.assertTrue(r.loc['inside','measured_segment_overlaps_assigned_plan_clock'])
        self.assertTrue(pd.isna(r.loc['missing','measured_segment_overlaps_assigned_plan_clock']))
        self.assertFalse(r.planned_window_overlap_is_exposure_proof.any())

    def test_runner_dispatch(self):
        """Verify pipeline.main dispatches pacific-lax-clock-review to pacific_lax_clock_review.run and returns zero."""
        import pipeline
        with patch('pacific_lax_clock_review.run') as run:
            self.assertEqual(pipeline.main(['pacific-lax-clock-review','--review','prior','--sources','sources','--out','fresh']),0)
        run.assert_called_once()


if __name__=='__main__':unittest.main()
