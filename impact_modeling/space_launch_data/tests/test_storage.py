"""Tests for GeoParquet batch writing, atomic commit safety, and CSV-to-Parquet table compaction."""

import argparse
import csv
import json
import struct
import tempfile
import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from table_output import TableWriter
from compact import compact_tables

class StorageTests(unittest.TestCase):
    """Unit tests for TableWriter GeoParquet output and compact_tables type preservation."""

    def test_geoparquet_multiple_batches_and_wkb_coordinates(self):
        """Verify TableWriter flushes batches into Parquet row groups with WKB Point geometry and UTC timestamps."""
        import pyarrow.parquet as pq
        with tempfile.TemporaryDirectory() as d:
            args=argparse.Namespace(format='geoparquet',batch_rows=2)
            with TableWriter(d,'points',['flight_id','timestamp_utc','latitude','longitude','altitude_ft'],args,spatial=True) as writer:
                for i in range(5):writer.writerow({'flight_id':'001','timestamp_utc':'2026-07-08T12:00:00+00:00','latitude':34.5,'longitude':-120.5,'altitude_ft':35000})
            p=Path(d)/'points.parquet';table=pq.read_table(p)
            self.assertEqual(table.num_rows,5)
            # 5 rows at batch_rows=2 produce 3 row groups (2 + 2 + 1).
            self.assertEqual(pq.ParquetFile(p).metadata.num_row_groups,3)
            geo=json.loads(table.schema.metadata[b'geo'])
            self.assertEqual(geo['primary_column'],'geometry')
            # Little-endian WKB Point (1, 1) encodes (longitude, latitude) in X, Y order.
            self.assertEqual(struct.unpack('<BIdd',table['geometry'][0].as_py()),(1,1,-120.5,34.5))
            self.assertEqual(table['flight_id'][0].as_py(),'001')
            self.assertEqual(str(table.schema.field('timestamp_utc').type),'timestamp[us, tz=UTC]')
            self.assertFalse((Path(d)/'points.csv').exists())

    def test_failed_table_does_not_commit_partial_output(self):
        """Verify exceptions inside TableWriter discard temporary files without publishing output."""
        with tempfile.TemporaryDirectory() as d:
            args=argparse.Namespace(format='parquet',batch_rows=1)
            with self.assertRaises(RuntimeError):
                with TableWriter(d,'x',['id'],args) as writer:
                    writer.writerow({'id':'001'})
                    raise RuntimeError('fixture')
            self.assertFalse(list(Path(d).glob('*')))

    def test_panel_counts_and_weather_timestamps_keep_correct_types(self):
        """Verify compact_tables preserves integer panel counts and string weather timestamps."""
        import pyarrow.parquet as pq
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/'route_day_panel.csv').write_text('completed_nondiverted,observed_airtime_flights\n100,90\n')
            (Path(d)/'weather_observations.csv').write_text('observed_utc\n2026-07-08 12:00:00+00:00\n')
            compact_tables(d)
            self.assertEqual(pq.read_table(Path(d)/'route_day_panel.parquet')['completed_nondiverted'][0].as_py(),100)
            self.assertEqual(pq.read_table(Path(d)/'weather_observations.parquet')['observed_utc'][0].as_py(),'2026-07-08 12:00:00+00:00')

    def test_core_conversion_keeps_identifiers_and_missing_values(self):
        """Verify compact_tables preserves leading-zero flight_key strings, nulls, booleans, and removes source CSV."""
        import pyarrow.parquet as pq
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'flights.csv'
            p.write_text('flight_key,AirTime,completed_nondiverted\n001,60,True\n002,,False\n')
            report=compact_tables(d)
            data=pq.read_table(Path(d)/'flights.parquet')
            # Leading zeros on string identifiers must not be cast to integer.
            self.assertEqual(data['flight_key'].to_pylist(),['001','002'])
            self.assertEqual(data['AirTime'].to_pylist(),[60.,None])
            self.assertEqual(data['completed_nondiverted'].to_pylist(),[True,False])
            self.assertEqual(report[0]['rows'],2)
            self.assertFalse(p.exists())

if __name__=='__main__':unittest.main()
