"""Unit tests for monthly Sherlock download paths, traversal checks, Parquet/CSV output, and resume logic."""
import argparse
import csv
import gzip
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import download_month as m
import sherlock
from table_output import TableWriter

class MonthTests(unittest.TestCase):
    """Test suite for Sherlock remote path validation, zip security, and monthly table writers."""

    def test_daily_paths_calendar(self):
        """Verify daily remote path formatting and invalid calendar day rejection."""
        self.assertEqual(m.remote_path('2026-07',8,'RD'),'/home/data/atac/SVDataPublic/RD/USA/2026/202607/20260708,')
        with self.assertRaises(ValueError):m.remote_path('2026-07',32,'IFF')

    def test_archive_traversal_rejected(self):
        """Verify zip archive entries attempting path traversal raise SherlockError without extracting."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);archive=root/'data.zip'
            with zipfile.ZipFile(archive,'w') as z:z.writestr('../RD_USA_20260708_050000_86399.csv',b'x')  # Path traversal attempt.
            with self.assertRaises(sherlock.SherlockError):m.extract_data(archive,root/'out','RD','20260708')
            self.assertFalse((root/'RD_USA_20260708_050000_86399.csv').exists())

    def test_month_download_extract_both_outputs_and_resume(self):
        """Verify monthly download extraction, Parquet/CSV generation, and resume caching on missing outputs."""
        import pyarrow.parquet as pq
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            args=argparse.Namespace(month='2026-07',days=[8],csv_days=[8],products=['RD'],out=root,batch_rows=1)
            def fake_download(options):
                """Write a synthetic RD zip archive and download manifest for the mocked download."""
                options.out.mkdir(parents=True,exist_ok=True)
                archive=options.out/'output.zip'
                content=gzip.compress(b'Msn,tStartSecs,tStopSecs,AcId\n001,1783515600,1783515660,TEST\n')
                with zipfile.ZipFile(archive,'w') as z:z.writestr('nested/RD_USA_20260708_050000_86399_LADDfiltered.csv.gz',content)
                (options.out/'download_manifest.json').write_text(json.dumps({'files':[{'remote_path':options.remote_paths[0],'local_file':str(archive),'bytes':archive.stat().st_size}]}))
            with patch.dict('os.environ',{'SHERLOCK_COOKIE':'test'}),patch.object(sherlock,'download',side_effect=fake_download) as mock:
                m.run(args)
                self.assertEqual(mock.call_count,1)
                m.run(args)
                self.assertEqual(mock.call_count,1)
                parquet=list(root.rglob('rd_records.parquet'))
                self.assertEqual(len(parquet),1)
                self.assertEqual(pq.read_table(parquet[0])['Msn'].to_pylist(),['001'])
                with parquet[0].with_suffix('.csv').open() as f:
                    rows=list(csv.DictReader(f))
                self.assertEqual(rows[0]['Msn'],'001')
                # Missing output triggers re-conversion using the cached download.
                parquet[0].with_suffix('.csv').unlink()
                m.run(args)
                self.assertEqual(mock.call_count,1)
                report=json.loads((root/'2026-07/month_report.json').read_text())
                self.assertEqual(report['jobs']['08/RD']['status'],'complete')

    def test_both_point_outputs_geometry_only_in_parquet(self):
        """Verify TableWriter writes geometry only to GeoParquet, omits it from CSV, and cleans up on exception."""
        import pyarrow.parquet as pq
        with tempfile.TemporaryDirectory() as d:
            args=argparse.Namespace(format='geoparquet',batch_rows=1,also_csv=True)
            with TableWriter(d,'points',['flight_id','latitude','longitude'],args,spatial=True) as writer:
                writer.writerow({'flight_id':'001','latitude':34.,'longitude':-120.})
            self.assertIn('geometry',pq.read_table(Path(d)/'points.parquet').column_names)
            with (Path(d)/'points.csv').open() as f:
                reader=csv.DictReader(f)
                self.assertNotIn('geometry',reader.fieldnames)
                self.assertEqual(next(reader)['flight_id'],'001')
            with self.assertRaises(RuntimeError):
                with TableWriter(d,'bad',['id'],args) as writer:
                    writer.writerow({'id':'001'})
                    raise RuntimeError('fixture')
            self.assertFalse(list(Path(d).glob('bad*')))  # Staging files removed on failed write.

if __name__=='__main__':unittest.main()
