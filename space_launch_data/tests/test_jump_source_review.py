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
    def row(self):
        r=['']*45;r[0]='3';r[1]='1783995300.125';r[5]='SCT';r[8]='1';r[9]='33.5';r[10]='-120.0';r[16]='450';r[21]='1';return r

    def test_raw_columns_and_fractional_time_are_preserved(self):
        p=raw_point(self.row());self.assertEqual(p['source'],'SCT');self.assertEqual(p['track_status'],'1')
        self.assertEqual(p['latitude'],33.5);self.assertEqual(p['longitude'],-120)
        self.assertEqual(p['timestamp_utc'].microsecond,125000)

    def test_field_change_or_missing_status_cannot_pass_roundtrip(self):
        p=raw_point(self.row());self.assertTrue(equivalent(p,dict(p)))
        for field,value in [('longitude',-119.),('source','SBA'),('track_status',None),('timestamp_utc',p['timestamp_utc']+pd.Timedelta(seconds=1))]:
            with self.subTest(field=field):self.assertFalse(equivalent(p,dict(p,**{field:value})))
        empty=dict(p,track_status='');self.assertTrue(equivalent(empty,dict(empty,track_status=None)))

    def test_transition_is_descriptive_not_a_repair_rule(self):
        a=raw_point(self.row());b=dict(a,timestamp_utc=a['timestamp_utc']+pd.Timedelta(seconds=10),source='SBA',track_status='0',longitude=-120.06)
        r=pair_metrics(a,b);self.assertTrue(r['source_changed']);self.assertTrue(r['prior_status_one'])
        self.assertGreater(r['implied_speed_knots'],750)
        self.assertNotIn('repair_applied',r)
        with self.assertRaises(ValueError):pair_metrics(a,a)

    def test_wrong_record_type_and_unsafe_keys_are_rejected(self):
        r=self.row();r[0]='4'
        with self.assertRaises(ValueError):raw_point(r)
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(ValueError):extract_raw(Path('unused'),['1|.*'],Path(t)/'out')

    def test_native_runner_dispatch(self):
        with patch('jump_source_review.run') as run:
            self.assertEqual(pipeline.main(['source-jump-review','--run','r','--pilot','p','--coastal','c','--out','o']),0)
        run.assert_called_once()


class WeatherIdentifierTests(unittest.TestCase):
    def fixture(self,station):
        columns='station,valid,tmpf,sknt,gust,vsby\n'
        return columns+f'{station},2026-07-01 12:00,80,10,M,10\n'

    def run_weather(self,station,airports):
        class HTTP:
            def fetch(self,name,url,params,kind):
                self.params=params;return raw
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);raw=root/'raw.csv';raw.write_text(self.fixture(station));h=HTTP();out=root/'out'
            result=collect.collect_weather(h,out,date(2026,7,1),date(2026,7,1),airports)
            return result,h.params,pd.read_csv(out/'weather_observations.csv'),pd.read_csv(out/'weather_daily.csv')

    def test_honolulu_uses_provider_id_and_preserves_both_identities(self):
        r,params,w,d=self.run_weather('PHNL',['HNL'])
        self.assertEqual(params['station'],['PHNL']);self.assertEqual(r['station_mapping'],{'HNL':'PHNL'})
        self.assertEqual(w.station.tolist(),['HNL']);self.assertEqual(w.provider_station.tolist(),['PHNL'])
        self.assertEqual(w.requested_airport.tolist(),['HNL']);self.assertEqual(r['station_days_without_observations'],0)
        self.assertEqual(d.station.tolist(),['HNL'])

    def test_existing_mainland_station_retains_its_identity(self):
        r,params,w,d=self.run_weather('LAX',['LAX'])
        self.assertEqual(params['station'],['LAX']);self.assertEqual(w.provider_station.tolist(),['LAX'])

    def test_other_hawaii_airports_use_verified_provider_identifiers(self):
        for airport,provider in [('OGG','PHOG'),('KOA','PHKO'),('LIH','PHLI'),('ITO','PHTO')]:
            with self.subTest(airport=airport):
                r,params,w,d=self.run_weather(provider,[airport])
                self.assertEqual(params['station'],[provider])
                self.assertEqual(w.station.tolist(),[airport])
                self.assertEqual(w.provider_station.tolist(),[provider])
                self.assertEqual(r['station_days_without_observations'],0)

    def test_unrequested_station_is_not_accepted_as_endpoint_evidence(self):
        with self.assertRaises(collect.SourceError):self.run_weather('PHKO',['HNL'])


if __name__=='__main__':unittest.main()
