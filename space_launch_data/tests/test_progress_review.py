"""Missing/comparability failures must not appear as corrected impact estimates."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from progress_review import presentation_comparisons,episode_position,DEFAULT_VARIANT
import pipeline


class ProgressReviewTests(unittest.TestCase):
    """Test endpoint-tolerance gating, string-boolean guards, and episode position classification."""
    def fixture(self):
        """Return a synthetic target comparison DataFrame with passing, endpoint-failed, and incomplete rows."""
        return pd.DataFrame(dict(target_id=['a','b','c'],variant=DEFAULT_VARIANT,
            fixed_membership_complete=[True,True,False],within_existing_10km_endpoint_tolerance=[True,False,False],
            corridor_difference_km=[20,-12,np.nan],signed_difference_km=[-8,-119,3]))

    def test_failed_endpoint_withholds_number_and_preserves_population_and_raw_signs(self):
        """Verify presentation_comparisons withholds display differences for failed endpoints while preserving raw signs and flags."""
        # Only target 'a' passes both fixed-membership and 10 km endpoint checks; 'b' and 'c' keep NaN display values.
        f=self.fixture();before=f.copy(deep=True);out=presentation_comparisons(f)
        self.assertEqual(out.target_id.tolist(),['a','b','c'])
        self.assertEqual(out.presentation_status.tolist(),['exploratory_screen_pass','endpoint_review_required','segment_unavailable'])
        self.assertEqual(out.display_segment_difference_km.iloc[0],20)
        self.assertTrue(out.display_segment_difference_km.iloc[1:].isna().all())
        self.assertEqual(out.signed_difference_km.tolist(),[-8,-119,3])
        self.assertFalse(out.launch_effect_verified.any())
        pd.testing.assert_frame_equal(f,before)

    def test_false_string_is_not_a_pass_and_missing_is_not_zero(self):
        """Verify string false and None tolerance values withhold display differences instead of passing."""
        # Non-empty strings like 'False' are truthy in Python; parser must reject them explicitly.
        f=self.fixture();f['within_existing_10km_endpoint_tolerance']=['False','false',None]
        self.assertTrue(presentation_comparisons(f).display_segment_difference_km.isna().all())

    def test_duplicate_target_and_inconsistent_evidence_fail(self):
        """Verify duplicate target rows and missing corridor differences on passing targets raise ValueError."""
        f=self.fixture()
        with self.assertRaises(ValueError):presentation_comparisons(pd.concat([f,f.iloc[[0]]]))
        f.loc[0,'corridor_difference_km']=np.nan
        with self.assertRaises(ValueError):presentation_comparisons(f)

    def test_episode_boundaries_and_missing_scope(self):
        """Verify episode_position classifies outside, inside, partly overlapping, and unavailable segments."""
        # Ending at 00:00Z when the segment begins at 00:00Z is outside under half-open [start, end).
        self.assertEqual(episode_position('2026-07-31T23:55Z','2026-08-01T00:00Z','2026-08-01T00:00Z','2026-08-01T01:00Z'),'outside_segment')
        self.assertEqual(episode_position('2026-08-01T00:30Z','2026-08-01T00:40Z','2026-08-01T00:00Z','2026-08-01T01:00Z'),'inside_segment')
        self.assertEqual(episode_position('2026-07-31T23:55Z','2026-08-01T00:05Z','2026-08-01T00:00Z','2026-08-01T01:00Z'),'partly_overlaps_segment')
        self.assertEqual(episode_position('2026-08-01T00:30Z','2026-08-01T00:40Z',None,None),'segment_unavailable')

    def test_runner_dispatch(self):
        """Verify the progress-review CLI subcommand dispatches to progress_review.run."""
        with patch('progress_review.run') as run:
            self.assertEqual(pipeline.main(['progress-review','--out','fresh']),0)
        run.assert_called_once()


if __name__=='__main__':unittest.main()
