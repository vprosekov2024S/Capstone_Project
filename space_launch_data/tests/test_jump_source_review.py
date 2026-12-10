"""Literal raw lineage is evidence, not permission to remove questionable points."""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch
import tempfile
from datetime import date
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from jump_source_review import raw_point,equivalent,pair_metrics,extract_raw
import collect
import pipeline


class JumpSourceTests(unittest.TestCase):
    """Test suite for literal IFF point extraction, transition metrics, and unsafe key rejection."""

    def row(self):
        """Build a minimal 45-column raw IFF type-3 track-point row fixture."""
        r=['']*45;r[0]='3';r[1]='1783995300.125';r[5]='SCT';r[8]='1';r[9]='33.5';r[10]='-120.0';r[16]='450';r[21]='1';return r

    def test_raw_columns_and_fractional_time_are_preserved(self):
        """Verify raw_point preserves source, track status, coordinates, and sub-second fractional timestamp precision."""
        p=raw_point(self.row());self.assertEqual(p['source'],'SCT');self.assertEqual(p['track_status'],'1')
        self.assertEqual(p['latitude'],33.5);self.assertEqual(p['longitude'],-120)
        self.assertEqual(p['timestamp_utc'].microsecond,125000)

    def test_field_change_or_missing_status_cannot_pass_roundtrip(self):
        """Verify equivalent detects altered fields or missing track status while treating empty string and None statuses equivalently."""
        p=raw_point(self.row());self.assertTrue(equivalent(p,dict(p)))
        for field,value in [('longitude',-119.),('source','SBA'),('track_status',None),('timestamp_utc',p['timestamp_utc']+pd.Timedelta(seconds=1))]:
            with self.subTest(field=field):self.assertFalse(equivalent(p,dict(p,**{field:value})))
        empty=dict(p,track_status='');self.assertTrue(equivalent(empty,dict(empty,track_status=None)))

    def test_transition_is_descriptive_not_a_repair_rule(self):
        """Verify pair_metrics computes descriptive jump speed and transition flags without repair_applied and rejects identical timestamps."""
        a=raw_point(self.row());b=dict(a,timestamp_utc=a['timestamp_utc']+pd.Timedelta(seconds=10),source='SBA',track_status='0',longitude=-120.06)
        r=pair_metrics(a,b);self.assertTrue(r['source_changed']);self.assertTrue(r['prior_status_one'])
        self.assertGreater(r['implied_speed_knots'],750)  # 0.06 deg (~5.5 km) in 10s exceeds 750kt QC threshold.
        self.assertNotIn('repair_applied',r)
        with self.assertRaises(ValueError):pair_metrics(a,a)

    def test_wrong_record_type_and_unsafe_keys_are_rejected(self):
        """Verify raw_point rejects non-type-3 records and extract_raw rejects unsafe flight key strings."""
        r=self.row();r[0]='4'  # Record type 4 is header metadata, not a type-3 track point.
        with self.assertRaises(ValueError):raw_point(r)
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(ValueError):extract_raw(Path('unused'),['1|.*'],Path(t)/'out')  # Rejects regex metacharacters.

    def test_native_runner_dispatch(self):
        """Verify pipeline.main dispatches source-jump-review to jump_source_review.run and returns zero."""
        with patch('jump_source_review.run') as run:
            self.assertEqual(pipeline.main(['source-jump-review','--run','r','--pilot','p','--coastal','c','--out','o']),0)
        run.assert_called_once()


class WeatherIdentifierTests(unittest.TestCase):
    """Test suite for IATA-to-ICAO provider station mapping in collect_weather."""

    def fixture(self,station):
        """Return a single-observation synthetic ASOS CSV string for the requested station identifier."""
        columns='station,valid,tmpf,sknt,gust,vsby\n'
        return columns+f'{station},2026-07-01 12:00,80,10,M,10\n'

    def run_weather(self,station,airports):
        """Execute collect.collect_weather with a mocked HTTP fetcher returning synthetic station CSV data."""
        class HTTP:
            """Mock HTTP client recording query parameters and returning the local fixture path."""

            def fetch(self,name,url,params,kind):
                """Capture request parameters and return the synthetic raw weather CSV file path."""
                self.params=params;return raw
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);raw=root/'raw.csv';raw.write_text(self.fixture(station));h=HTTP();out=root/'out'
            result=collect.collect_weather(h,out,date(2026,7,1),date(2026,7,1),airports)
            return result,h.params,pd.read_csv(out/'weather_observations.csv'),pd.read_csv(out/'weather_daily.csv')

    def test_honolulu_uses_provider_id_and_preserves_both_identities(self):
        """Verify collect_weather queries PHNL for HNL while preserving both airport and provider station identifiers."""
        r,params,w,d=self.run_weather('PHNL',['HNL'])
        self.assertEqual(params['station'],['PHNL']);self.assertEqual(r['station_mapping'],{'HNL':'PHNL'})
        self.assertEqual(w.station.tolist(),['HNL']);self.assertEqual(w.provider_station.tolist(),['PHNL'])
        self.assertEqual(w.requested_airport.tolist(),['HNL']);self.assertEqual(r['station_days_without_observations'],0)
        self.assertEqual(d.station.tolist(),['HNL'])

    def test_existing_mainland_station_retains_its_identity(self):
        """Verify collect_weather queries mainland LAX directly and records LAX as provider_station."""
        r,params,w,d=self.run_weather('LAX',['LAX'])
        self.assertEqual(params['station'],['LAX']);self.assertEqual(w.provider_station.tolist(),['LAX'])

    def test_other_hawaii_airports_use_verified_provider_identifiers(self):
        """Verify collect_weather maps OGG, KOA, LIH, and ITO to their verified PH* ICAO provider codes with zero missing station-days."""
        for airport,provider in [('OGG','PHOG'),('KOA','PHKO'),('LIH','PHLI'),('ITO','PHTO')]:
            with self.subTest(airport=airport):
                r,params,w,d=self.run_weather(provider,[airport])
                self.assertEqual(params['station'],[provider])
                self.assertEqual(w.station.tolist(),[airport])
                self.assertEqual(w.provider_station.tolist(),[provider])
                self.assertEqual(r['station_days_without_observations'],0)

    def test_unrequested_station_is_not_accepted_as_endpoint_evidence(self):
        """Verify collect_weather raises SourceError when the returned CSV contains an unrequested station identifier."""
        with self.assertRaises(collect.SourceError):self.run_weather('PHKO',['HNL'])


if __name__=='__main__':unittest.main()
