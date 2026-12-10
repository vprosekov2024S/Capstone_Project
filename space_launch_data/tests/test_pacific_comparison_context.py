"""Published traffic programs must preserve dates, status and applicability gaps."""
from pathlib import Path
import sys
import unittest
import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pacific_comparison_context import dated_clock,airport_program,destination_time_candidate
from pacific_review_sources import review_days,selected_title


class TrafficTests(unittest.TestCase):
    """Test suite for FAA traffic advisory parsing, half-open interval matching, and UTC review dates."""

    def record(self):
        """Return a minimal CDM Ground Delay Program advisory metadata fixture."""
        return dict(title='CDM GROUND DELAY PROGRAM',issued_utc='2026-06-21T23:33Z',url='source',path='raw',sha256='hash')
    def text(self):
        """Return a minimal CDM Ground Delay Program advisory text fixture for LAX."""
        return 'CTL ELEMENT: LAX\nCUMULATIVE PROGRAM PERIOD: 22/0400Z - 22/0659Z\nFLT INCL: ALL CONTIGUOUS US DEP\nDEP SCOPE: 1600\nIMPACTING CONDITION: STAFFING / STAFFING\n'
    def test_issue_and_program_dates_are_distinct_and_scope_retained(self):
        """Verify airport_program resolves the program start date independently from issue date and preserves scope."""
        r=airport_program(self.record(),self.text())
        self.assertEqual(r['start_utc'],pd.Timestamp('2026-06-22T04:00Z'))
        self.assertEqual(r['departure_scope'],'1600');self.assertFalse(r['actual_applicability_reviewed'])
    def test_origin_is_not_arrival_destination_and_end_is_exclusive(self):
        """Verify destination_time_candidate matches only destination arrivals inside the half-open [start, end) interval."""
        r=airport_program(self.record(),self.text())
        self.assertFalse(destination_time_candidate(r,dict(Origin='LAX',Dest='HNL',wheels_on_utc_derived='2026-06-22T05:00Z')))
        self.assertTrue(destination_time_candidate(r,dict(Dest='LAX',wheels_on_utc_derived='2026-06-22T04:00Z')))
        # Half-open [04:00Z, 06:59Z) excludes exact end boundary 06:59Z.
        self.assertFalse(destination_time_candidate(r,dict(Dest='LAX',wheels_on_utc_derived='2026-06-22T06:59Z')))
    def test_proposal_and_cancellation_are_not_active_programs(self):
        """Verify proposed and cancelled Ground Delay Program advisories classify as proposed and cancellation."""
        record=self.record();record['title']='CDM PROPOSED GROUND DELAY PROGRAM'
        self.assertEqual(airport_program(record,self.text())['program_kind'],'proposed')
        record['title']='CDM GROUND DELAY PROGRAM CNX'
        self.assertEqual(airport_program(record,self.text().replace('CUMULATIVE PROGRAM PERIOD','GDP CNX PERIOD'))['program_kind'],'cancellation')
    def test_month_rollover_resolved_by_literal_day(self):
        """Verify dated_clock resolves month boundaries forward and backward from literal day numbers."""
        self.assertEqual(dated_clock('01/0300Z','2026-06-30T23:00Z'),pd.Timestamp('2026-07-01T03:00Z'))  # Forward month rollover.
        self.assertEqual(dated_clock('30/2300Z','2026-07-01T01:00Z'),pd.Timestamp('2026-06-30T23:00Z'))  # Backward month rollover.
    def test_missing_period_is_unknown_not_full_day(self):
        """Verify advisories lacking a literal program interval report missing interval status and do not match flights."""
        r=airport_program(self.record(),'CTL ELEMENT: LAX\nPROGRAM POSSIBLE AFTER 0400Z\n')
        self.assertEqual(r['interval_status'],'literal_program_interval_missing')
        self.assertFalse(destination_time_candidate(r,dict(Dest='LAX',wheels_on_utc_derived='2026-06-22T05:00Z')))
    def test_nonpositive_explicit_day_interval_is_not_repaired(self):
        """Verify an explicit same-day interval whose end precedes start raises ValueError."""
        with self.assertRaises(ValueError):airport_program(self.record(),self.text().replace('22/0659Z','22/0300Z'))
    def test_utc_source_index_boundaries_and_title_screen(self):
        """Verify review_days spans UTC spillover dates across June and August and selected_title filters advisory titles."""
        days=review_days(['2026-06','2026-08']);self.assertEqual(len(days),63)  # 30 June + 31 August + 2 UTC spillover days.
        self.assertIn('2026-07-01',days);self.assertIn('2026-09-01',days)
        self.assertTrue(selected_title('OPERATIONS PLAN','ATCSCC'));self.assertFalse(selected_title('CDM PROGRAM','ZNY'))


if __name__=='__main__':unittest.main()
