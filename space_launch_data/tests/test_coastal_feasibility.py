"""A partial flight can supply a coastal segment, but missing links/peers cannot."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from coastal_feasibility import coastal_segment,fixed_comparison,GEOD
import pipeline


def track():
    """Build a synthetic westbound coastal track DataFrame crossing -121 degrees longitude."""
    return pd.DataFrame(dict(longitude=np.linspace(-118,-124,121),latitude=33.,category=1,
        timestamp_utc=pd.date_range('2026-07-31T23:50Z',periods=121,freq='30s')))


class CoastalTests(unittest.TestCase):
    """Test suite for coastal -121W segment extraction and fixed equal-date comparison."""

    def test_segment_is_conserved_observed_distance_and_preserves_source(self):
        """Verify coastal_segment preserves input tracks, matches checked_track distance, and leaves review flags false."""
        from circling_analysis import checked_track
        f=track();old=f.copy(deep=True);m,c=coastal_segment(f,(-118,33))
        self.assertEqual(m['status'],'observed_coastal_segment')
        self.assertAlmostEqual(c.longitude.iloc[-1],-121,places=8)  # Exit boundary at -121 deg longitude.
        self.assertAlmostEqual(GEOD.inv(-118,33,c.longitude.iloc[0],c.latitude.iloc[0])[2]/1000,75,places=8)  # 75 km WGS84 departure radius.
        self.assertAlmostEqual(checked_track(c)[2].sum(),m['distance_km'],places=8)
        self.assertEqual(m['end_utc'].day,1)
        self.assertFalse(m['scope_reviewed']);self.assertFalse(m['actual_activation_verified'])
        pd.testing.assert_frame_equal(f,old)

    def test_gap_after_exit_does_not_destroy_complete_coastal_segment(self):
        """Verify a time gap occurring after the -121 exit gate still yields a valid observed coastal segment."""
        f=track();f['timestamp_utc']=f.timestamp_utc.where(f.index<90,f.timestamp_utc+pd.Timedelta(minutes=10))
        m,c=coastal_segment(f,(-118,33))
        self.assertEqual(m['status'],'observed_coastal_segment');self.assertEqual(m['source_rejected_links'],1)
        self.assertEqual(m['first_rejected_reason'],'gap')
        self.assertLess(m['end_utc'],f.timestamp_utc.iloc[89])

    def test_gap_before_exit_cannot_be_bridged_or_replaced_by_later_block(self):
        """Verify a time gap before the exit gate is rejected rather than bridged across later points."""
        f=track();f['timestamp_utc']=f.timestamp_utc.where(f.index<40,f.timestamp_utc+pd.Timedelta(minutes=10))
        m,c=coastal_segment(f,(-118,33))
        self.assertEqual(m['status'],'exit_gate_not_observed_in_prefix');self.assertIsNone(c)

    def test_speed_jump_and_invalid_points_remain_unavailable(self):
        """Verify tracks with excessive implied speed or NaN coordinates fail QC and return no segment."""
        f=track();f.loc[40,'longitude']=-140  # Forces >750kt implied speed jump before -121W exit.
        m,c=coastal_segment(f,(-118,33));self.assertEqual(m['status'],'exit_gate_not_observed_in_prefix');self.assertIsNone(c)
        self.assertEqual(m['first_rejected_reason'],'speed');self.assertGreater(m['first_rejected_speed_knots'],750)
        f=track();f.loc[40,'latitude']=np.nan
        self.assertEqual(coastal_segment(f,(-118,33))[0]['status'],'invalid_or_conflicting_source_points')

    def test_missing_departure_prefix_is_not_a_common_segment(self):
        """Verify tracks missing the departure prefix near the origin return departure_prefix_missing."""
        m,c=coastal_segment(track().iloc[30:],(-118,33))
        self.assertEqual(m['status'],'departure_prefix_missing');self.assertIsNone(c)

    def fixture(self):
        """Create a synthetic target coastal segment and matched fixed-window peer DataFrame."""
        t=dict(flight_key='t',aircraft_type='A21N',pacific_hour=18,status='observed_coastal_segment',distance_km=200,
            start_longitude=-119,start_latitude=33,end_longitude=-121,end_latitude=33)
        peers=pd.DataFrame([dict(t,flight_key=f'{w}{i}',window_id=w,distance_km=d) for w,i,d in [('a',0,100),('b',0,200),('b',1,200),('c',0,300)]])
        return t,peers

    def test_equal_date_weights_preserved(self):
        """Verify fixed_comparison weights control dates equally across unequal peer counts without claiming a causal effect."""
        # Date 'b' has 2 peers of 200 km, weighted equally with 'a' (100) and 'c' (300) for mean 200.
        t,p=self.fixture();r=fixed_comparison(t,p,['a','b','c'])
        self.assertEqual(r['signed_difference_km'],0);self.assertEqual(r['peer_journeys'],4)
        self.assertFalse(r['causal_effect_estimated'])

    def test_one_unavailable_peer_or_date_prevents_comparison(self):
        """Verify an unavailable peer, missing control window, or duplicate window ID blocks distance comparison."""
        t,p=self.fixture();p.loc[1,'status']='exit_gate_not_observed_in_prefix'
        r=fixed_comparison(t,p,['a','b','c']);self.assertEqual(r['status'],'missing_target_or_fixed_peer_segment')
        self.assertNotIn('signed_difference_km',r)
        self.assertEqual(fixed_comparison(t,p[p.window_id.ne('c')],['a','b','c'])['status'],'missing_fixed_aircraft_hour_control')
        with self.assertRaises(ValueError):fixed_comparison(t,p,['a','a','b'])

    def test_endpoint_incompatibility_withholds_difference(self):
        """Verify incompatible peer endpoint coordinates trigger endpoint_review_required and omit distance differences."""
        t,p=self.fixture();p.loc[0,'end_latitude']=34
        r=fixed_comparison(t,p,['a','b','c']);self.assertEqual(r['status'],'endpoint_review_required');self.assertNotIn('signed_difference_km',r)

    def test_duplicate_or_nonfinite_peers_cannot_change_the_baseline(self):
        """Verify duplicate peer keys raise ValueError and nonfinite peer distances withhold the comparison result."""
        t,p=self.fixture()
        with self.assertRaisesRegex(ValueError,'Duplicate peer'):fixed_comparison(t,pd.concat([p,p.iloc[[0]]]),['a','b','c'])
        p.loc[0,'distance_km']=np.nan
        r=fixed_comparison(t,p,['a','b','c']);self.assertEqual(r['status'],'nonfinite_segment_distance');self.assertNotIn('signed_difference_km',r)

    def test_runner_dispatch(self):
        """Verify the pipeline CLI dispatches coastal-feasibility to coastal_feasibility.run."""
        with patch('coastal_feasibility.run') as run:
            self.assertEqual(pipeline.main(['coastal-feasibility','--run','prior','--pilot','national','--out','fresh']),0)
        run.assert_called_once()


if __name__=='__main__':unittest.main()
