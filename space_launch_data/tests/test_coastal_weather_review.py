"""Weather evidence preserves missing fields, UTC endpoints and fixed peers."""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from coastal_weather_review import endpoint_samples,fixed_surface_pairs
import pipeline


class CoastalWeatherTests(unittest.TestCase):
    """Test suite for endpoint surface weather sampling and fixed control-date pairing."""

    def fixtures(self):
        """Build synthetic population, scope, and LAX/HNL surface weather DataFrames."""
        population=pd.DataFrame([dict(flight_key=k,association_id=k,window_id=w,role=r,aircraft_type='B738',pacific_hour=18)
            for k,w,r in [('t','target','target'),('c1','control1','control'),('c2','control2','control'),('c3','control3','control')]])
        scopes=pd.DataFrame([dict(association_id=k,wheels_off_utc_derived='2026-07-14T01:30Z',wheels_on_utc_derived='2026-07-14T07:30Z') for k in population.flight_key])
        weather=pd.DataFrame([dict(station=s,observed_utc=pd.Timestamp(t),sknt='4',drct='90',vsby='10',gust='M',
            skyc1='FEW',skyl1='2500',wxcodes='',metar='') for s in ['LAX','HNL'] for t in ['2026-07-14T01:00Z','2026-07-14T02:00Z','2026-07-14T07:00Z','2026-07-14T08:00Z']])
        return population,scopes,weather

    def test_utc_arrival_endpoint_is_separate_from_departure_interval(self):
        """Verify arrival weather sampling brackets the UTC arrival window separately from departure and keeps review flags false."""
        p,s,w=self.fixtures();r=endpoint_samples(p,s,w)
        h=r[r.flight_key.eq('t')&r.station.eq('HNL')].iloc[0]
        self.assertEqual(h.sample_start_utc,pd.Timestamp('2026-07-14T07:00Z'))
        self.assertEqual(h.sample_end_utc,pd.Timestamp('2026-07-14T08:00Z'))  # Brackets 07:30Z arrival UTC.
        self.assertTrue(h.bracketed_without_large_gap)
        self.assertFalse(h.weather_reviewed);self.assertFalse(h.enroute_weather_available)

    def test_variable_direction_does_not_become_zero_wind_or_drop_peer(self):
        """Verify missing wind direction or VRB METAR keeps wind incomplete while preserving all fixed control pairs."""
        p,s,w=self.fixtures();w.loc[w.station.eq('HNL'),'drct']='M';w.loc[w.station.eq('HNL'),'metar']='PHNL VRB04KT'
        r=endpoint_samples(p,s,w);self.assertFalse(r[r.station.eq('HNL')].wind_complete.any())  # Missing/VRB direction stays incomplete, not 0 deg.
        pairs=fixed_surface_pairs(p,r,['control1','control2','control3'])
        self.assertEqual(set(pairs.control_flight_key),{'c1','c2','c3'})
        self.assertEqual(len(pairs),6)
        self.assertFalse(pairs[pairs.station.eq('HNL')].surface_evidence_complete.any())
        self.assertFalse(pairs.weather_reviewed.any())

    def test_missing_arrival_time_remains_unassessable(self):
        """Verify missing wheels-on times leave endpoint availability and surface evidence incomplete without dropping the peer."""
        p,s,w=self.fixtures();s.loc[s.association_id.eq('c2'),'wheels_on_utc_derived']=None
        r=endpoint_samples(p,s,w);h=r[r.flight_key.eq('c2')&r.station.eq('HNL')].iloc[0]
        self.assertFalse(h.endpoint_time_available);self.assertFalse(h.bracketed_without_large_gap)
        pairs=fixed_surface_pairs(p,r,['control1','control2','control3'])
        self.assertEqual(set(pairs.control_flight_key),{'c1','c2','c3'})
        self.assertFalse(pairs[pairs.control_flight_key.eq('c2')&pairs.station.eq('HNL')].surface_evidence_complete.any())

    def test_duplicate_journey_cannot_inflate_sample_population(self):
        """Verify duplicate flight records in the population raise ValueError in endpoint_samples."""
        p,s,w=self.fixtures()
        with self.assertRaises(ValueError):endpoint_samples(pd.concat([p,p.iloc[[0]]]),s,w)

    def test_entire_missing_control_date_is_not_silently_redefined(self):
        """Verify omitting a fixed control date flags missing_fixed_control_windows and rejects mismatched expected control lists."""
        p,s,w=self.fixtures();p=p[p.window_id.ne('control2')]
        r=endpoint_samples(p,s,w)
        # Missing fixed control2 date remains flagged rather than silently dropped from expected slots.
        pairs=fixed_surface_pairs(p,r,['control1','control2','control3'])
        self.assertFalse(pairs.all_fixed_control_dates_present.any())
        self.assertTrue(pairs.missing_fixed_control_windows.eq('control2').all())
        with self.assertRaises(ValueError):fixed_surface_pairs(p,r,['control1','control3'])

    def test_native_pipeline_dispatch(self):
        """Verify the pipeline CLI dispatches coastal-weather-review to coastal_weather_review.run."""
        with patch('coastal_weather_review.run') as run:
            self.assertEqual(pipeline.main(['coastal-weather-review','--coastal','c','--pilot','p','--weather','w','--jumps','j','--format-reference','f','--out','o']),0)
        run.assert_called_once()


if __name__=='__main__':unittest.main()
