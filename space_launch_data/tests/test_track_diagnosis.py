"""Check that diagnostic recovery never bridges rejected observations."""
from pathlib import Path
import sys
import unittest
import numpy as np
import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from diagnose_tracks import diagnose_frame
from memo_tracks import track_metrics


class DiagnosticTests(unittest.TestCase):
    """Test track QC failure classification (gap_only, speed_only, both) and non-bridged contiguous blocks."""
    def frame(self,times,lon):
        """Build a synthetic track DataFrame from epoch-second timestamps and longitudes at fixed latitude."""
        return pd.DataFrame(dict(timestamp_utc=pd.to_datetime(times,unit="s",utc=True),
            longitude=lon,latitude=35.,category=1))

    def test_gap_only_recovery_stops_before_gap(self):
        """Verify diagnose_frame classifies an excessive time gap as gap_only without bridging while track_metrics returns None distance."""
        # 480s gap between t=120 and t=600 (>120s QC limit) splits the track into two 2-minute blocks.
        f=self.frame([0,60,120,600,660,720],[-120,-119.99,-119.98,-119.9,-119.89,-119.88])
        result,blocks,*_=diagnose_frame(f)
        self.assertEqual(result['failure_class'],'gap_only')
        self.assertEqual(len(blocks),2)
        self.assertEqual([b['observed_span_min'] for b in blocks],[2,2])
        self.assertTrue(all(b['distance_km']<3 for b in blocks))
        self.assertIsNone(track_metrics(f)['distance_km'])

    def test_speed_only_retains_later_contiguous_block(self):
        """Verify diagnose_frame classifies an implied-speed violation as speed_only and retains only the trailing contiguous block."""
        # 1 degree longitude in 1s exceeds the 750 kt speed threshold on the initial link.
        f=self.frame([0,1,61,121],[-120,-119,-118.99,-118.98])
        result,blocks,*_=diagnose_frame(f)
        self.assertEqual(result['failure_class'],'speed_only')
        self.assertEqual(result['speed_segments'],1)
        self.assertEqual(len(blocks),1)
        self.assertEqual(blocks[0]['start_longitude'],-119)

    def test_both_counts_distinct_rejection_causes(self):
        """Verify diagnose_frame classifies tracks with both speed and time-gap violations as both and counts each cause separately."""
        f=self.frame([0,1,601,661,721],[-120,-119,-118.99,-118.98,-118.97])
        result,blocks,*_=diagnose_frame(f)
        self.assertEqual(result['failure_class'],'both')
        self.assertEqual(result['gap_segments'],1)
        self.assertEqual(result['speed_segments'],1)
        self.assertEqual(result['rejected_segments'],2)
        self.assertEqual(blocks[0]['points'],3)

    def test_exact_gap_limit_and_original_pass_agree(self):
        """Verify diagnose_frame accepts points at the exact 120-second limit and agrees with track_metrics on pass status and distance."""
        # 120s interval lies right on the inclusive QC threshold (<= 120s passes).
        f=self.frame([0,120,240],[-120,-119.99,-119.98])
        result,blocks,*_=diagnose_frame(f)
        self.assertTrue(result['recomputed_pass'])
        self.assertEqual(track_metrics(f)['track_quality_ok'],result['recomputed_pass'])
        self.assertAlmostEqual(blocks[0]['distance_km'],track_metrics(f)['distance_km'])


if __name__=='__main__':
    unittest.main()
