"""Tests for NASA Sherlock IFF/RD/EV parsing, quarantine handling, flight keys, and authenticated download requests."""

import argparse
import csv
import gzip
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import sherlock as s


def iff_rows():
    """Return synthetic IFF header, flight-plan, and track rows covering valid, out-of-range, and non-target records."""
    return [
        ['2','1700000000','1','','','','','TEST1','1','A320','KLAX','KSEA','D','LAX','SEA','ABC'],
        ['4','1700000001','1','','','','','TEST1','1','A320','KLAX','KSEA','','','','','','KLAX..KSEA'],
        ['3','1700000002','1','','','0/ZLA','','TEST1','1','34.2','-120.1','350','','','','','420','20','0'],
        ['3','1700000003','1','','','0/ZLA','','TEST1','2','34.3','-120.2','351','','','','','420','20','0'],
        ['3','1700000004','1','','','0/ZLA','','TEST1','1','-999','-999','350','','','','','420','20','0'],
        ['2','1700000000','2','','','','','TEST2','1','B738','KJFK','KBOS','D','JFK','BOS','DEF'],
        ['3','1700000002','2','','','0/ZNY','','TEST2','1','42','-73','100','','','','','-99','20','0']]


def args(**updates):
    """Build a Sherlock parser Namespace with default project airports and altitude units."""
    obj=dict(airport_codes=s.AIRPORTS,all_flights=False,categories=['1','4'],altitude_unit='hundreds-ft')
    obj.update(updates)
    return argparse.Namespace(**obj)

class TestSherlock(unittest.TestCase):
    """Unit tests for sherlock.py CSV/IFF parsing, quarantine, keys, and portal request validation."""

    def test_malformed_rd_preserved_without_shifting_valid_columns(self):
        """Verify malformed RD rows are quarantined with line numbers while valid rows retain exact column alignment."""
        import pyarrow.parquet as pq
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/'RD_USA_20260702_050001_86398_LADDfiltered.csv.gz';out=root/'out';out.mkdir()
            records=[['Msn','tStartSecs','tStopSecs','Route'],
                     ['001','1783515600','1783515660','ROUTE,WITH,COMMAS'],
                     ['002','1783515600','1783515660','route','0.000','ZTL','KAPF..KCEU/2137'],
                     ['003','1783515600'],
                     ['','1783515600','1783515660','no key'],
                     ['004','1783515600','1783515660','last valid']]
            with gzip.open(p,'wt',newline='') as f:csv.writer(f).writerows(records)
            original=p.read_bytes()
            a=argparse.Namespace(format='parquet',also_csv=True,batch_rows=1)
            report=s.parse_table(p,'rd',s.fileset(p)[1],out,a)
            self.assertEqual(report['rows'],2)
            self.assertEqual(report['input_records'],5)
            # Three malformed/keyless records quarantined: extra columns, too few columns, and empty Msn.
            self.assertEqual(report['quarantined_rows'],3)
            self.assertEqual(p.read_bytes(),original)
            data=pq.read_table(out/'rd_records.parquet')
            self.assertEqual(data['Msn'].to_pylist(),['001','004'])
            self.assertEqual(data['Route'].to_pylist(),['ROUTE,WITH,COMMAS','last valid'])
            quarantined=[json.loads(line) for line in Path(report['quarantine_file']).read_text().splitlines()]
            self.assertEqual(quarantined[0]['fields'],records[2])
            self.assertEqual(quarantined[0]['source_line_end'],3)
            self.assertEqual(quarantined[1]['actual_columns'],2)
            self.assertEqual(quarantined[2]['reason'],'missing_flight_key')
            with (out/'rd_records.csv').open() as f:self.assertEqual(len(list(csv.DictReader(f))),2)

    def test_duplicate_source_header_still_fails(self):
        """Verify duplicate column names in source headers raise SherlockError without writing output."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/'EV_USA_20260702_050001_86398.csv';out=root/'out';out.mkdir()
            p.write_text('Msn,Msn,EvType\n1,2,EV_STOP\n')
            with self.assertRaises(s.SherlockError):s.parse_table(p,'ev',s.fileset(p)[1],out)
            self.assertFalse(list(out.glob('*')))

    def test_iff_units_categories_filtering_and_keys(self):
        """Verify IFF parsing converts hundreds-ft altitudes, filters by airport/category, and rejects invalid coordinates."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/'IFF_USA_20231114_050000_86400.csv'
            with p.open('w',newline='') as f:csv.writer(f).writerows(iff_rows())
            target=root/'out';target.mkdir()
            kind,ns=s.fileset(p)
            report=s.parse_iff(p,ns,args(),target)
            self.assertEqual(report['track_points'],1)
            self.assertEqual(report['selected_flights'],1)
            self.assertEqual(report['flight_plans'],1)
            self.assertEqual(report['excluded_categories'],1)
            self.assertEqual(report['invalid_track_rows'],1)
            with (target/'track_points.csv').open() as f: rows=list(csv.DictReader(f))
            # Flight level 350 in hundreds-ft becomes 35,000 ft.
            self.assertEqual(float(rows[0]['altitude_ft']),35000)
            self.assertEqual(rows[0]['flight_id'],'USA_20231114_050000_86400|1')
            self.assertEqual(rows[0]['timestamp_utc'],'2023-11-14T22:13:22+00:00')

    def test_gzip_and_all_flights(self):
        """Verify gzipped IFF input with --all-flights retains non-project airport flights too."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/'IFF_USA_20231114_050000_86400.csv.gz'
            with gzip.open(p,'wt',newline='') as f:csv.writer(f).writerows(iff_rows())
            target=root/'out';target.mkdir()
            report=s.parse_iff(p,s.fileset(p)[1],args(all_flights=True),target)
            self.assertEqual(report['selected_flights'],2)
            self.assertEqual(report['track_points'],2)

    def test_rd_matches_iff_and_retains_missing_placeholders(self):
        """Verify RD parsing strips float .0 on Msn, nulls -9999999 timestamps, and keeps tOUT=0."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/'RD_USA_20231114_050000_86400.csv';out=root/'out';out.mkdir()
            p.write_text('Msn,tStartSecs,tStopSecs,tOUT\n1.0,1700000000,-9999999,0\n')
            s.parse_table(p,'rd',s.fileset(p)[1],out)
            with (out/'rd_records.csv').open() as f:r=next(csv.DictReader(f))
            self.assertEqual(r['sherlock_flight_id'],'USA_20231114_050000_86400|1')
            self.assertEqual(r['track_stop_utc'],'')
            self.assertEqual(r['tOUT'],'0')

    def test_real_laddfiltered_filename(self):
        """Verify LADDfiltered RD gzipped filenames parse cleanly via sherlock.parse into Parquet."""
        name='RD_USA_20260708_050000_86399_LADDfiltered.csv.gz'
        self.assertEqual(s.fileset(Path(name)),('rd','USA_20260708_050000_86399'))
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);downloads=root/'downloads';downloads.mkdir()
            with gzip.open(downloads/name,'wt') as f:
                f.write('Msn,tStartSecs,tStopSecs\n1,1783500000,1783500600\n')
            a=argparse.Namespace(inputs=[downloads],out=root/'out',month='2026-07',format='parquet',threads=0,batch_rows=2,airports=['LAX','SFO','SEA','SAN'],all_flights=False,categories=['1','4'],altitude_unit='hundreds-ft')
            s.parse(a)
            self.assertEqual(len(list((root/'out').rglob('rd_records.parquet'))),1)

    def test_same_fltkey_different_day_not_merged(self):
        """Verify row_key namespaces flight IDs by fileset so identical FltKeys on different days stay distinct."""
        a=s.fileset(Path('IFF_USA_20231114_050000_86400.csv'))[1]
        b=s.fileset(Path('IFF_USA_20231115_050000_86400.csv'))[1]
        self.assertNotEqual(s.row_key(['3','0','1'],a),s.row_key(['3','0','1'],b))

    def test_ev_original_fields_preserved(self):
        """Verify EV parsing keeps original columns intact without adding derived label columns."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/'EV_USA_20231114_050000_86400.csv';out=root/'out';out.mkdir()
            p.write_text('Msn,EvType,FlD,FlT\n1,EV_STOP,100,600\n')
            s.parse_table(p,'ev',s.fileset(p)[1],out)
            with (out/'ev_records.csv').open() as f:r=next(csv.DictReader(f))
            self.assertEqual(r['FlD'],'100')
            self.assertNotIn('launch_impact',r)

    def test_missing_token_fails_before_network(self):
        """Verify missing SHERLOCK_COOKIE fails before opening any HTTP connection."""
        with patch.dict('os.environ',{},clear=True), patch('sherlock.build_opener') as opener:
            with self.assertRaises(s.SherlockError): s.request('/search/file/20260601/20260602')
            opener.assert_not_called()

    def test_current_portal_url_preserves_path_and_comma(self):
        """Verify direct_remote_path preserves trailing commas and rejects untrusted hosts or query tokens."""
        url=s.DOWNLOAD_BASE+'/download/file?path=/home/data/atac/SVDataPublic/RD/USA/2026/202607/20260708,'
        self.assertEqual(s.direct_remote_path(url),'/home/data/atac/SVDataPublic/RD/USA/2026/202607/20260708,')
        with self.assertRaises(s.SherlockError):
            s.direct_remote_path(url.replace('sherlock.opendata.arc.nasa.gov','example.com'))
        with self.assertRaises(s.SherlockError):
            s.direct_remote_path(url+'&token=secret')

    def test_current_download_route_and_private_cookie(self):
        """Verify download requests send SHERLOCK_COOKIE in the Cookie header rather than the URL query string."""
        with patch.dict('os.environ',{'SHERLOCK_COOKIE':'test_session=fixture_only'},clear=True), patch('sherlock.build_opener') as opener:
            s.request('/download/file',{'path':'/example,'})
            request=opener.return_value.open.call_args.args[0]
            self.assertEqual(request.full_url,s.DOWNLOAD_BASE+'/download/file?path=%2Fexample%2C')
            self.assertEqual(request.get_header('Cookie'),'test_session=fixture_only')
            # Session cookie must never leak into the request URL.
            self.assertNotIn('fixture_only',request.full_url)

    def test_no_untrusted_filename_or_ambiguous_key(self):
        """Verify unrecognized filenames and empty flight keys raise SherlockError."""
        with self.assertRaises(s.SherlockError):s.fileset(Path('random.csv'))
        with self.assertRaises(s.SherlockError):s.row_key(['3','0',''],'USA')

if __name__=='__main__':unittest.main()
