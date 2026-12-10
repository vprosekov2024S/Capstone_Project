"""Unit tests for LAX-Hawaii route filtering, header selection, Parquet export, and CLI dispatch."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import filter_pacific_routes as f
import pipeline


class PacificFilterTests(unittest.TestCase):
    """Test suite for LAX-Hawaii route masks, callsign/metadata header screening, and track export."""

    def population(self):
        """Return a single-row synthetic BTS LAX-HNL flight population DataFrame."""
        return pd.DataFrame(dict(Reporting_Airline=['UA'], Flight_Number_Reporting_Airline=['2390'],
                                 Origin=['LAX'], Dest=['HNL']))

    def carriers(self):
        """Return a synthetic IATA-to-ICAO carrier mapping DataFrame."""
        return pd.DataFrame(dict(iata=['UA'], icao=['UAL']))

    def test_both_directions_and_all_five_hawaii_airports(self):
        """Verify route_mask matches bidirectional LAX-Hawaii pairs for all five Hawaii airports and rejects others."""
        for airport in f.HAWAII:
            self.assertTrue(f.route_mask(pd.Series(['LAX',airport]), pd.Series([airport,'LAX'])).all())
        self.assertFalse(f.route_mask(pd.Series(['SFO',None]), pd.Series(['HNL','LAX'])).any())

    def test_callsign_retains_missing_and_disagreeing_route_metadata(self):
        """Verify select_headers keeps matching callsigns despite missing or disagreeing route metadata with review unapproved."""
        headers=pd.DataFrame(dict(flight_id=['a','b','c'],callsign=['UAL2390','UAL2390','UAL99'],
                                  origin=[None,'KSFO','KSFO'],destination=[None,'KSEA','KSEA']))
        selected=f.select_headers(headers,self.population(),self.carriers())
        self.assertEqual(selected.flight_id.tolist(),['a','b'])
        self.assertFalse(selected.physical_identity_reviewed.any())

    def test_metadata_can_retain_unknown_reporting_carrier(self):
        """Verify select_headers retains Pacific route candidates by observed or estimated airport metadata even for unmapped carriers."""
        headers=pd.DataFrame(dict(flight_id=['a','b'],callsign=['HAL1','X'],
                                  origin=['PHNL',None],destination=['KLAX',None],
                                  estimated_origin=[None,'KLAX'],estimated_destination=[None,'PHOG']))
        selected=f.select_headers(headers,self.population(),self.carriers())
        self.assertEqual(set(selected.flight_id),{'a','b'})
        self.assertTrue(selected.loc[selected.flight_id.eq('b'),'estimated_pacific_route_candidate'].iloc[0])

    def test_conflicting_scope_rows_remain_flagged(self):
        """Verify duplicate flight_ids with conflicting metadata are retained and flagged with source_id_conflict_or_duplicate."""
        h=pd.DataFrame(dict(flight_id=['a','a'],callsign=['UAL2390','UAL2390'],
                            origin=['KLAX','KSFO'],destination=['PHNL','KSEA']))
        selected=f.select_headers(h,self.population(),self.carriers())
        self.assertEqual(len(selected),2)
        self.assertTrue(selected.source_id_conflict_or_duplicate.all())

    def test_ambiguous_carrier_mapping_fails(self):
        """Verify select_headers raises ValueError when an IATA carrier maps to multiple ICAO codes."""
        carriers=pd.DataFrame(dict(iata=['UA','UA'],icao=['UAL','XXX']))
        with self.assertRaises(ValueError):
            f.select_headers(pd.DataFrame(dict(flight_id=['a'])),self.population(),carriers)

    def test_export_preserves_jump_later_block_and_geo_metadata(self):
        """Verify export_scopes filters to selected flight IDs while preserving all points, geo metadata, and source bytes."""
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);source=root/'raw.parquet';target=root/'out.parquet'
            table=pa.table(dict(flight_id=['a','a','a','b'],timestamp_utc=[1,2,9999,1],
                                longitude=[-118.,-120.,-150.,-100.],latitude=[34.,34.,20.,40.]))
            table=table.replace_schema_metadata({b'geo':b'{"source":"retained"}'})  # Preserve GeoParquet metadata.
            pq.write_table(table,source)
            before=source.read_bytes()
            rows,_=f.export_scopes(source,target,{'a'},batch_rows=2)  # Chunk size < 3 exercises multi-batch streaming.
            result=pq.read_table(target)
            self.assertEqual(rows,3)
            self.assertEqual(result['timestamp_utc'].to_pylist(),[1,2,9999])
            self.assertEqual(result.schema.metadata,table.schema.metadata)
            self.assertEqual(source.read_bytes(),before)

    def test_missing_sherlock_sources_stay_unknown(self):
        """Verify run completes with research gaps and leaves filtered tracks None when Sherlock sources are missing."""
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);clean=root/'clean';clean.mkdir();source=clean/'flights.parquet'
            self.population().to_parquet(source,index=False)
            (clean/'cleaning_report.json').write_text(json.dumps(dict(month='2026-06',files={
                'bts':dict(kind='flights',status='complete',output=str(source),bytes=source.stat().st_size)},
                coverage_gaps=[dict(source='sherlock',details='No source available')])) )
            codes=root/'carriers.csv';self.carriers().to_csv(codes,index=False)
            result=f.run(argparse.Namespace(month='2026-06',cleaned=clean,out=root/'out',carrier_codes=codes,batch_rows=100))
            self.assertIsNone(result['filtered_track_rows'])
            self.assertEqual(len(result['missing_source_fileset_days']),30)  # All 30 days in June remain missing, not 0.
            self.assertEqual(result['status'],'completed_with_research_gaps')
            self.assertFalse(result['spatial_screen_applied'])

    def test_runner_dispatches_without_research_config(self):
        """Verify the pipeline CLI dispatches filter-pacific-routes to filter_pacific_routes.run."""
        with patch('filter_pacific_routes.run') as run:
            self.assertEqual(pipeline.main(['filter-pacific-routes','--month','2026-06','--cleaned','/tmp/clean',
                                            '--out','/tmp/filter']),0)
            run.assert_called_once()


if __name__=='__main__':unittest.main()
