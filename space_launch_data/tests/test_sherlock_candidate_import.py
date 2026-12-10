"""Unit tests for candidate-prefiltered Sherlock IFF imports and selection signatures."""
import argparse
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest

import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import download_month
import sherlock


class CandidateImportTests(unittest.TestCase):
    """Test prefiltered IFF import equivalence and narrowed selection-signature verification."""
    def test_prefilter_equals_full_import_then_selection_and_keeps_all_headers(self):
        """Verify candidate-prefiltered parse_iff matches full import on selected points, retains all headers, and leaves physical_identity_reviewed false."""
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);source=root/'IFF_USA_20260608_050000_86398.csv'
            rows=[]
            for key,call,origin,dest in [('1','UAL2390','',''),('2','OTHER','KLAX','PHOG'),('3','OTHER','KSFO','KSEA')]:
                h=['']*22
                for i,value in {0:'2',1:'1780910000',2:key,7:call,8:'1',9:'B738',10:origin,11:dest}.items():h[i]=value
                rows.append(h)
                # Keep an excessive-speed jump and a later separate block intact.
                for stamp,lon in [('1780910010','-118'),('1780910020','-125'),('1780912000','-119')]:
                    p=['']*22
                    for i,value in {0:'3',1:stamp,2:key,5:'SRC',7:call,8:'1',9:'34',10:lon,11:'100',16:'400',21:'1'}.items():p[i]=value
                    rows.append(p)
            with source.open('w') as stream:csv.writer(stream).writerows(rows)
            population=root/'population.parquet';codes=root/'codes.csv'
            pd.DataFrame(dict(Reporting_Airline=['UA'],Flight_Number_Reporting_Airline=['2390'],Origin=['LAX'],Dest=['HNL'])).to_parquet(population,index=False)
            pd.DataFrame(dict(iata=['UA'],icao=['UAL'])).to_csv(codes,index=False)
            full=root/'full';narrow=root/'narrow';full.mkdir();narrow.mkdir()
            args=argparse.Namespace(airport_codes=set(),all_flights=True,categories=['1','4'],altitude_unit='hundreds-ft',format='parquet',batch_rows=2)
            namespace=sherlock.fileset(source)[1]
            sherlock.parse_iff(source,namespace,args,full)
            args.candidate_population=population;args.candidate_carrier_codes=codes
            report=sherlock.parse_iff(source,namespace,args,narrow)
            before=pd.read_parquet(full/'track_points.parquet');after=pd.read_parquet(narrow/'track_points.parquet')
            # Key '1' matches UAL2390 by callsign; key '2' matches KLAX->PHOG; key '3' (KSFO->KSEA) is excluded from points.
            selected=before[before.fltKey.isin(['1','2'])].reset_index(drop=True)
            pd.testing.assert_frame_equal(selected,after)
            pd.testing.assert_frame_equal(pd.read_parquet(full/'flight_headers.parquet'),pd.read_parquet(narrow/'flight_headers.parquet'))
            self.assertEqual(len(after),6)
            self.assertEqual(report['retained_header_records'],3)
            self.assertEqual(report['selected_flights'],2)
            self.assertFalse(report['point_selection']['physical_identity_reviewed'])

    def test_narrowed_import_cannot_satisfy_changed_or_national_population(self):
        """Verify download_month.completed requires an exact selection signature match for narrowed imports and rejects national checks without a signature."""
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);report=root/'import_report.json';report.write_text('{"status":"complete"}')
            output=root/'points.parquet';output.write_bytes(b'fixture')
            item=dict(status='complete',import_report=str(report),outputs=[dict(path=str(output),bytes=7)],import_selection_signature='A')
            self.assertTrue(download_month.completed(item,selection_signature='A'))
            self.assertFalse(download_month.completed(item,selection_signature='B'))
            # National check (selection_signature=None) cannot be satisfied by a narrowed import.
            self.assertFalse(download_month.completed(item))
            item.pop('import_selection_signature')
            self.assertTrue(download_month.completed(item,selection_signature='A'))


if __name__=='__main__':unittest.main()
