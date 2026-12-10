"""Unit tests for launch calendar Pacific-date boundaries, monthly counts, and peer coverage design."""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from expansion_readiness import launch_calendar, month_counts, coverage_design
import pipeline


def records(rows):
    """Build a launch catalog DataFrame from raw row tuples."""
    return pd.DataFrame(rows, columns=['launch_id', 'name', 'status_id', 'net_utc'])


class ExpansionReadinessTests(unittest.TestCase):
    """Test suite for launch calendar deduplication, Pacific date conversion, and peer sampling."""

    def test_august_utc_launch_stays_in_july_pacific(self):
        """Verify an August UTC launch timestamp resolves to July in Pacific date counts."""
        # 2026-08-01T03:08:43Z is 2026-07-31 20:08:43 PDT in America/Los_Angeles.
        f = launch_calendar(records([['a', 'A', 3, '2026-08-01T03:08:43Z']]))
        self.assertEqual(f.iloc[0].pacific_date, '2026-07-31')
        c = month_counts(f, ['2026-07', '2026-08'], True)
        self.assertEqual(c.distinct_pacific_launch_days.tolist(), [1, 0])

    def test_two_launches_one_day_and_repeated_source_row(self):
        """Verify duplicate launch rows deduplicate while distinct launches on one day count separately."""
        f = launch_calendar(records([['a', 'A', 3, '2026-06-15T15:00Z'],
                                     ['a', 'A', 3, '2026-06-15T15:00Z'],  # Duplicate launch_id 'a' row.
                                     ['b', 'B', 4, '2026-06-15T18:00Z'],  # Same Pacific day, distinct launch_id.
                                     ['c', 'C', 1, '2026-06-16T15:00Z']]))  # Status 1 is non-completed.
        c = month_counts(f, ['2026-06'], True).iloc[0]
        self.assertEqual(c.completed_catalog_launches, 2)
        self.assertEqual(c.distinct_pacific_launch_days, 1)

    def test_incomplete_query_is_unknown_not_zero(self):
        """Verify an unqueried month returns None for distinct Pacific launch days rather than zero."""
        f = launch_calendar(records([['a', 'A', 3, '2026-06-15T15:00Z']]))
        self.assertIsNone(month_counts(f, ['2026-08'], False).iloc[0].distinct_pacific_launch_days)

    def test_conflicting_identity_rejected(self):
        """Verify conflicting timestamps for the same launch_id raise ValueError."""
        with self.assertRaises(ValueError):
            launch_calendar(records([['a', 'A', 3, '2026-06-15T15:00Z'], ['a', 'A', 3, '2026-06-16T15:00Z']]))

    def test_missing_completed_launch_time_rejected(self):
        """Verify a completed launch record missing net_utc raises ValueError."""
        with self.assertRaises(ValueError):
            launch_calendar(records([['a', 'A', 3, None]]))

    def test_calendar_context_retains_same_weekday_launch_peer(self):
        """Verify coverage_design retains same-weekday launch dates as flagged peers without claiming verified timing."""
        f = launch_calendar(records([['a', 'A', 3, '2026-06-03T15:00Z'], ['b', 'B', 3, '2026-06-24T15:00Z']]))
        events, peers = coverage_design(f, '2026-06')
        other = peers[peers.launch_id.eq('a') & peers.candidate_date.eq('2026-06-24')].iloc[0]
        self.assertTrue(other.another_completed_launch_on_calendar)
        self.assertFalse(other.comparison_reviewed)
        self.assertFalse(events.restriction_timing_verified.any())

    def test_sample_is_three_nearest_dates_and_keeps_extra_peer(self):
        """Verify coverage_design requests tracks for the three nearest quiet peers while retaining all four."""
        f = launch_calendar(records([['a', 'A', 3, '2026-06-15T15:34:35Z']]))
        events, peers = coverage_design(f, '2026-06')
        self.assertEqual(events.iloc[0].calendar_quiet_peer_dates, 4)
        # All 4 June Mondays around 2026-06-15 are kept, while only the 3 nearest request track extraction.
        self.assertEqual(set(peers.loc[peers.requested_track_sample, 'candidate_date']),
                         {'2026-06-08', '2026-06-22', '2026-06-29'})
        self.assertEqual(len(peers), 4)

    def test_runner_dispatches_without_model_config(self):
        """Verify the expansion-readiness CLI subcommand dispatches with the default month without a model config."""
        with patch('expansion_readiness.run') as run:
            self.assertEqual(pipeline.main(['expansion-readiness', '--launch-run', '/tmp/calendar',
                                            '--out', '/tmp/readiness']), 0)
            self.assertEqual(run.call_args.args[0].month, '2026-06')

    def test_runner_reports_real_configuration_failure(self):
        """Verify a ValueError raised by expansion_readiness.run returns exit code 1 from pipeline.main."""
        with patch('expansion_readiness.run', side_effect=ValueError('unqueried month')):
            self.assertEqual(pipeline.main(['expansion-readiness', '--launch-run', '/tmp/calendar',
                                            '--out', '/tmp/readiness']), 1)


if __name__ == '__main__':
    unittest.main()
