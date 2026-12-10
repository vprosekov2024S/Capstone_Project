"""Synthetic validation of missing-data, timing and matching safeguards."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import impact_model as im


class ImpactTests(unittest.TestCase):
    """Unit and integration tests for impact_model.py track QC, onset detection, and window matching."""

    def frame(self,times,lon=None,lat=None):
        """Construct a synthetic track DataFrame from epoch-second timestamps and optional lon/lat arrays."""
        n=len(times)
        return pd.DataFrame(dict(timestamp_utc=pd.to_datetime(times,unit='s',utc=True),
            longitude=lon if lon is not None else np.linspace(-120.1,-120,n),
            latitude=lat if lat is not None else np.full(n,35.)))

    def test_gap_is_not_bridged(self):
        """Verify intervals exceeding the 120s QC gap limit are rejected rather than bridged."""
        # 60s->600s is a 540s gap (>120s QC threshold), so contiguous distance is not reported.
        m,_,_=im.metrics(self.frame([0,60,600]))
        self.assertFalse(m['usable_contiguous_track'])
        self.assertIsNone(m['measured_distance_km'])
        self.assertEqual(m['rejected_segments'],1)
        self.assertGreater(m['valid_observed_distance_km'],0)

    def test_conflicting_timestamp_blocks_distance(self):
        """Verify distinct positions at identical timestamps invalidate contiguous track distance."""
        m,_,_=im.metrics(self.frame([0,0,60,120]))
        self.assertFalse(m['usable_contiguous_track'])
        self.assertGreater(m['conflicting_time_rows'],0)

    def test_identical_duplicate_does_not_add_distance(self):
        """Verify exact duplicate track points are deduplicated while keeping the track usable."""
        a=self.frame([0,60,120])
        m,_,_=im.metrics(pd.concat([a,a.iloc[[1]]]))
        self.assertTrue(m['usable_contiguous_track'])
        self.assertEqual(m['identical_duplicates_removed'],1)

    def test_single_outlier_is_not_sustained(self):
        """Verify a single isolated lateral displacement spike does not trigger sustained onset."""
        t=np.column_stack([np.arange(6)*60,np.zeros(6),np.zeros(6)])
        self.assertIsNone(im.onset(t,np.array([0,0,20,0,0,0]),10))

    def test_first_observation_displaced_is_censored(self):
        """Verify displacement already present at the first sample is marked left_censored with no lower bound."""
        t=np.column_stack([np.arange(6)*60,np.zeros(6),np.zeros(6)])
        result=im.onset(t,np.full(6,20),10)
        self.assertTrue(result['left_censored'])
        self.assertIsNone(result['onset_lower_epoch'])

    def fixture(self,root,basis='actual_activation',future_evidence=False):
        """Write synthetic tracks, GeoJSON window, links, matched controls, and expected-passage CSV under root."""
        start=pd.Timestamp('2026-07-01T11:50Z')
        frames=[]
        for i,fid in enumerate(['target','c1','c2','c3']):
            t=pd.date_range(start-pd.Timedelta(days=i*7),periods=31,freq='60s')
            lat=np.full(31,35.)
            if fid=='target':
                # Introduce a sustained 0.3 deg northward detour beginning before the 12:00Z window.
                lat+=np.interp(np.arange(31),[0,2,10,20,28,30],[0,0,.3,.3,0,0])
            frames.append(pd.DataFrame(dict(flight_id=fid,timestamp_utc=t,
                longitude=np.linspace(-121,-119,31),latitude=lat,category=1)))
        pd.concat(frames).to_parquet(root/'tracks.parquet',index=False)
        prop=dict(window_id='w1',kind='restriction',start_utc='2026-07-01T12:00Z',
            end_utc='2026-07-01T12:10Z',source='SYNTHETIC FIXTURE ONLY',time_basis=basis,
            geometry_verified=True,times_verified=True,all_altitudes=True,altitude_reference='unknown')
        doc=dict(type='FeatureCollection',features=[dict(type='Feature',properties=prop,
            geometry=dict(type='Polygon',coordinates=[[[-120.1,34.9],[-119.9,34.9],[-119.9,35.1],[-120.1,35.1],[-120.1,34.9]]]))])
        (root/'windows.geojson').write_text(json.dumps(doc))
        pd.DataFrame([dict(window_id='w1',flight_id='target',origin='A',destination='B')]).to_parquet(root/'links.parquet')
        pairs=[dict(window_id='w1',flight_id='target',control_flight_id=cid,
            measurement_scope='full_flight',source='SYNTHETIC REVIEW',**{c:True for c in im.REVIEWS}) for cid in ['c1','c2','c3']]
        pd.DataFrame(pairs).to_csv(root/'matches.csv',index=False)
        pd.DataFrame([dict(flight_id='target',timestamp_utc='2026-07-01T12:05Z',longitude=-120,latitude=35,
            as_of_utc='2026-07-01T11:56Z' if future_evidence else '2026-07-01T11:00Z',
            evidence_kind='pre_restriction_plan',source='SYNTHETIC PLAN')]).to_csv(root/'expected.csv',index=False)

    def execute(self,root,**kwargs):
        """Build the fixture and invoke impact_model.main, returning the measured output row."""
        self.fixture(root,**kwargs)
        code=im.main(['--tracks',str(root/'tracks.parquet'),'--windows',str(root/'windows.geojson'),
            '--links',str(root/'links.parquet'),'--matches',str(root/'matches.csv'),
            '--expected-passages',str(root/'expected.csv'),'--out',str(root/'out')])
        self.assertEqual(code,0)
        return pd.read_csv(root/'out'/'flight_window_measurements.csv').iloc[0]

    def test_early_reroute_with_later_active_passage_is_retained(self):
        """Verify an early reroute backed by a prior expected active passage reports positive additional distance."""
        with tempfile.TemporaryDirectory() as d:
            row=self.execute(Path(d))
            self.assertEqual(row.status,'restriction_consistent_route_change_candidate')
            self.assertEqual(row.onset_timing,'before_restriction')
            self.assertGreater(row.additional_distance_km,0)
            self.assertAlmostEqual(row.additional_observed_span_min,0)
            self.assertEqual(row.usable_controls,3)

    def test_published_window_is_not_actual_activation(self):
        """Verify published_notam time_basis downgrades status to activation-or-altitude uncertain."""
        with tempfile.TemporaryDirectory() as d:
            row=self.execute(Path(d),basis='published_notam')
            self.assertEqual(row.status,'route_change_candidate_activation_or_altitude_uncertain')

    def test_plan_after_early_deviation_is_rejected(self):
        """Verify expected passage issued after early deviation onset is rejected as non-independent."""
        with tempfile.TemporaryDirectory() as d:
            row=self.execute(Path(d),future_evidence=True)
            self.assertEqual(row.status,'measured_no_independent_active_passage')

    def test_expected_passage_at_end_is_excluded(self):
        """Verify expected passage at exact window end_utc is excluded by half-open [start, end) semantics."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            self.fixture(root)
            windows,_=im.wf.load_windows(root/'windows.geojson',0)
            e=pd.read_csv(root/'expected.csv')
            # Window end is 12:10Z; [start, end) excludes timestamps equal to end_utc.
            e['timestamp_utc']='2026-07-01T12:10Z'
            self.assertIsNone(im.independent_expected(e,'target',windows[0]))

    def test_expected_altitude_exclusion(self):
        """Verify expected passage outside the window's altitude band with matching reference is excluded."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            self.fixture(root)
            doc=json.loads((root/'windows.geojson').read_text())
            p=doc['features'][0]['properties']
            p.update(all_altitudes=False,lower_ft=0,upper_ft=10000,altitude_reference='pressure')
            (root/'windows.geojson').write_text(json.dumps(doc))
            windows,_=im.wf.load_windows(root/'windows.geojson',0)
            e=pd.read_csv(root/'expected.csv')
            e['altitude_ft']=35000
            e['altitude_reference']='pressure'
            self.assertIsNone(im.independent_expected(e,'target',windows[0]))


if __name__=='__main__':
    unittest.main()
