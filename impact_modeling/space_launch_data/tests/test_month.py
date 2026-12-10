"""Tests for monthly Sherlock download orchestration, gap reporting, archive safety, and resume checkpoints."""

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
    """Unit and integration tests for download_month.py and TableWriter atomic outputs."""

    def test_empty_archive_continues_other_jobs_and_retry_fetches_once(self):
        """Verify empty ZIP archives record coverage gaps without halting, and --retry-gaps fetches once."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            args=argparse.Namespace(month='2026-07',days=[11,12],products=['RD'],out=root,batch_rows=1,workers=2,arrow_threads=1,retry_gaps=False)
            empty=True
            def fake_download(options):
                """Write a synthetic output.zip that is empty for day 11 until empty=False."""
                options.out.mkdir(parents=True,exist_ok=True)
                stamp=options.remote_paths[0].rstrip(',').split('/')[-1]
                archive=options.out/'output.zip'
                with zipfile.ZipFile(archive,'w') as z:
                    if stamp.endswith('12') or not empty:
                        z.writestr(f'RD_USA_{stamp}_050000_86399.csv',b'Msn,tStartSecs,tStopSecs\n001,1783515600,1783515660\n')
                (options.out/'download_manifest.json').write_text(json.dumps({'files':[{'remote_path':options.remote_paths[0],'local_file':str(archive),'bytes':archive.stat().st_size}]}))
            with patch.dict('os.environ',{'SHERLOCK_COOKIE':'test'}),patch.object(sherlock,'download',side_effect=fake_download) as download,patch.object(m.time,'sleep'):
                self.assertFalse(m.run(args))
                path=root/'2026-07/month_report.json'
                state=json.loads(path.read_text())
                self.assertEqual(state['jobs']['11/RD']['status'],'gap_empty_archive')
                self.assertEqual(state['jobs']['11/RD']['archive_bytes'],22)
                self.assertEqual(state['jobs']['12/RD']['status'],'complete')
                self.assertEqual(state['status'],'incomplete_due_to_coverage_gaps')
                self.assertEqual(len(state['coverage_gaps']),1)
                self.assertEqual(download.call_count,2)
                # Resume reuses the empty response without claiming it is complete.
                self.assertFalse(m.run(args))
                self.assertEqual(download.call_count,2)
                # Explicit retry replaces the empty response and does not double-download.
                args.retry_gaps=True
                empty=False
                self.assertTrue(m.run(args))
                self.assertEqual(download.call_count,3)
                state=json.loads(path.read_text())
                self.assertFalse(state['coverage_gaps'])
                self.assertEqual(state['jobs']['11/RD']['status'],'complete')

    def test_nonempty_unrecognized_archive_is_reported_without_guessing(self):
        """Verify archives with unrecognized filenames report gap_unrecognized_files instead of guessing."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);archive=root/'output.zip'
            with zipfile.ZipFile(archive,'w') as z:z.writestr('unexpected_name.txt','not a supported dataset')
            result=m.convert_job(archive,root/'extract','RD','20260711',argparse.Namespace())
            self.assertEqual(result['status'],'gap_unrecognized_files')
            self.assertEqual(result['outputs'],[])
            self.assertTrue(archive.is_file())

    def test_clipboard_reads_long_cookie_without_terminal_prompt_or_logging(self):
        """Verify --cookie-clipboard passes long cookies in env without prompting or leaking to month_report.json."""
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            args=argparse.Namespace(month='2026-07',days=[2],products=['EV'],out=Path(d),batch_rows=1,workers=8,arrow_threads=1,cookie_clipboard=True)
            cookie='session='+('x'*6000)
            def fake_download(options):
                """Assert the clipboard cookie reached SHERLOCK_COOKIE and abort before any network call."""
                import os
                self.assertEqual(os.environ['SHERLOCK_COOKIE'],cookie)
                raise sherlock.SherlockError('test stops before network')
            with patch.dict('os.environ',{},clear=True),patch.object(m.subprocess,'run',return_value=subprocess.CompletedProcess([],0,cookie,'')) as clipboard,patch.object(m.getpass,'getpass') as prompt,patch.object(sherlock,'download',side_effect=fake_download),patch.object(m.multiprocessing,'get_context') as context:
                with self.assertRaises(sherlock.SherlockError):m.run(args)
                prompt.assert_not_called()
                context.assert_not_called()
                self.assertEqual(clipboard.call_args.args[0],['wl-paste','--no-newline'])
            self.assertNotIn(cookie,(Path(d)/'2026-07/month_report.json').read_text())

    def test_rejected_cookie_stops_before_workers_start(self):
        """Verify session rejection during the initial download stops before spawning worker processes."""
        with tempfile.TemporaryDirectory() as d:
            args=argparse.Namespace(month='2026-07',days=[2],products=['EV'],out=Path(d),batch_rows=1,workers=8,arrow_threads=1)
            with patch.dict('os.environ',{},clear=True),patch.object(m.getpass,'getpass',return_value='local-test-cookie'),patch.object(sherlock,'download',side_effect=sherlock.SherlockError('HTTP 302: session rejected')) as download,patch.object(m.multiprocessing,'get_context') as context:
                with self.assertRaises(sherlock.SherlockError):m.run(args)
                context.assert_not_called()
                download.assert_called_once()
            report=(Path(d)/'2026-07/month_report.json').read_text()
            self.assertNotIn('local-test-cookie',report)
            state=json.loads(report)
            self.assertEqual(state['jobs']['02/EV']['status'],'failed')
            self.assertEqual(state['status'],'interrupted')

    def test_daily_paths_calendar(self):
        """Verify remote_path formatting and rejection of invalid calendar days."""
        self.assertEqual(m.remote_path('2026-07',8,'RD'),'/home/data/atac/SVDataPublic/RD/USA/2026/202607/20260708,')
        with self.assertRaises(ValueError):m.remote_path('2026-07',32,'IFF')

    def test_archive_traversal_rejected(self):
        """Verify ZIP entries with parent-directory traversal paths are rejected before extraction."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);archive=root/'data.zip'
            with zipfile.ZipFile(archive,'w') as z:z.writestr('../RD_USA_20260708_050000_86399.csv',b'x')
            with self.assertRaises(sherlock.SherlockError):m.extract_data(archive,root/'out','RD','20260708')
            self.assertFalse((root/'RD_USA_20260708_050000_86399.csv').exists())

    def test_month_download_extract_both_outputs_and_resume(self):
        """Verify gzipped CSV extraction to Parquet+CSV and re-conversion from cached archive if CSV is deleted."""
        import pyarrow.parquet as pq
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            args=argparse.Namespace(month='2026-07',days=[8],products=['RD'],out=root,batch_rows=1,csv_days=[8])
            def fake_download(options):
                """Write a gzipped RD CSV inside output.zip and its download manifest."""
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

    def test_csv_first_day_only_and_legacy_resume(self):
        """Verify default CSV export on day 1 only, quarantine reporting, and legacy resume checks."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            args=argparse.Namespace(month='2026-07',days=[1,2],products=['RD'],out=root,batch_rows=1,workers=2,arrow_threads=1)
            def fake_download(options):
                """Write synthetic RD archives for days 1 and 2, adding one malformed row on day 2."""
                options.out.mkdir(parents=True,exist_ok=True)
                stamp=options.remote_paths[0].rstrip(',').split('/')[-1]
                archive=options.out/'output.zip'
                with zipfile.ZipFile(archive,'w') as z:
                    content=b'Msn,tStartSecs,tStopSecs\n001,1783515600,1783515660\n'
                    if stamp.endswith('02'):content+=b'002,1783515600,1783515660,0.000,ZTL,KAPF..KCEU/2137\n'
                    z.writestr(f'RD_USA_{stamp}_050000_86399.csv',content)
                (options.out/'download_manifest.json').write_text(json.dumps({'files':[{'remote_path':options.remote_paths[0],'local_file':str(archive),'bytes':archive.stat().st_size}]}))
            with patch.dict('os.environ',{'SHERLOCK_COOKIE':'test'}),patch.object(sherlock,'download',side_effect=fake_download) as mock,patch.object(m.time,'sleep'):
                m.run(args)
                self.assertEqual(len(list((root/'2026-07/processed/20260701').rglob('*.csv'))),1)
                self.assertFalse(list((root/'2026-07/processed/20260702').rglob('*.csv')))
                self.assertEqual(len(list(root.rglob('rd_records.parquet'))),2)
                report_path=root/'2026-07/month_report.json'
                state=json.loads(report_path.read_text())
                self.assertEqual(state['jobs']['02/RD']['status'],'complete_with_quarantine')
                self.assertEqual(state['quarantined_rows'],1)
                self.assertEqual(state['status'],'requested_jobs_complete_with_quarantine_inventory_unverified')
                # A missing legacy CSV must not force a Parquet-only day to reprocess.
                state['jobs']['02/RD']['outputs'].append({'path':str(root/'missing.csv'),'bytes':20})
                report_path.write_text(json.dumps(state))
                m.run(args)
                self.assertEqual(mock.call_count,2)
                self.assertEqual(len(list(root.rglob('rd_records.parquet'))),2)
                # Day 1 still requires its CSV, so a missing copy is rebuilt from cache.
                next((root/'2026-07/processed/20260701').rglob('*.csv')).unlink()
                m.run(args)
                self.assertEqual(mock.call_count,2)
                state=json.loads(report_path.read_text())
                self.assertTrue(m.completed(state['jobs']['01/RD'],require_csv=True))
                quarantine=next(Path(o['path']) for o in state['jobs']['02/RD']['outputs'] if o['path'].endswith('.jsonl'))
                quarantine.unlink()
                self.assertFalse(m.completed(state['jobs']['02/RD'],require_csv=False))
                m.run(args)
                state=json.loads(report_path.read_text())
                self.assertTrue(m.completed(state['jobs']['02/RD'],require_csv=False))
                self.assertEqual(mock.call_count,2)

    def test_worker_failure_persists_failed_job(self):
        """Verify worker parse exceptions mark the job failed and month status interrupted."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            args=argparse.Namespace(month='2026-07',days=[1],products=['RD'],out=root,batch_rows=1,workers=2,arrow_threads=1)
            def fake_download(options):
                """Write a malformed RD CSV lacking the required Msn column."""
                options.out.mkdir(parents=True,exist_ok=True)
                archive=options.out/'output.zip'
                with zipfile.ZipFile(archive,'w') as z:
                    z.writestr('RD_USA_20260701_050000_86399.csv',b'bad_header\nnot_a_flight\n')
                (options.out/'download_manifest.json').write_text(json.dumps({'files':[{'remote_path':options.remote_paths[0],'local_file':str(archive),'bytes':archive.stat().st_size}]}))
            with patch.dict('os.environ',{'SHERLOCK_COOKIE':'test'}),patch.object(sherlock,'download',side_effect=fake_download):
                with self.assertRaises(sherlock.SherlockError):m.run(args)
            state=json.loads((root/'2026-07/month_report.json').read_text())
            self.assertEqual(state['status'],'interrupted')
            self.assertEqual(state['jobs']['01/RD']['status'],'failed')
            self.assertIn('Msn',state['jobs']['01/RD']['error'])

    def test_both_point_outputs_geometry_only_in_parquet(self):
        """Verify TableWriter writes WKB geometry only to GeoParquet (not CSV) and discards partial files on error."""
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
            self.assertFalse(list(Path(d).glob('bad*')))

if __name__=='__main__':unittest.main()
