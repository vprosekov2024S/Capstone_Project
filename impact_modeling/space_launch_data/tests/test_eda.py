"""Tests for national EDA aggregation, date exclusions, inventory checks, and Sherlock metadata counting."""

import json
from pathlib import Path
import sys
import tempfile
import unittest

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import eda


class EDATests(unittest.TestCase):
    """Unit tests for eda.py cohort denominators, manifest inventory, and Sherlock EDA."""

    def test_sherlock_date_exclusion_removes_records_without_zero_filling(self):
        """Verify excluded Sherlock dates are dropped from totals and left NaN rather than zero-filled."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);tables=root/'tables';tables.mkdir();files={}
            for day,size in [(11,20),(12,2)]:
                for kind,table in [
                    ('track_points',pa.table({'unused':list(range(size))})),
                    ('flight_headers',pa.table({'origin':['KLAX'],'destination':['KSEA'],'aircraft_type':['B738']})),
                    ('ev_records',pa.table({'EvType':['EV_TEST']*size}))]:
                    path=root/f'{day}_{kind}.parquet';pq.write_table(table,path)
                    product='EV' if kind=='ev_records' else 'IFF'
                    key=f'sherlock/202607{day:02d}/{product}/run/scope/{kind}.parquet'
                    files[key]={'id':key,'kind':kind,'output_rows':len(table),'resolved_path':str(path)}
            class Capture:
                """Stub figure collector that closes figures without writing images."""

                month='2026-07'
                def save(self,fig,slug,caption):
                    """Close the generated Matplotlib figure without saving to disk."""
                    eda.plt.close(fig)
            summary={};notes=[]
            eda.sherlock_eda(files,{},eda.month_days('2026-07'),['LAX','SAN','SEA','SFO'],
                Capture(),tables,summary,notes,True,excluded_days=[11])
            self.assertEqual(summary['excluded_sherlock_fileset_dates'],['2026-07-11'])
            self.assertEqual(summary['sherlock']['available_fileset_days'],1)
            self.assertEqual(summary['sherlock']['excluded_available_files'],3)
            self.assertEqual(summary['sherlock']['rows_by_kind']['track_points'],2)
            self.assertEqual(summary['sherlock']['track_rows_scanned'],0)
            self.assertEqual(summary['sherlock']['event_rows_scanned'],2)
            daily=pd.read_csv(tables/'sherlock_daily_record_counts.csv').set_index('date')
            # Excluded date 2026-07-11 must remain NaN, not zero.
            self.assertTrue(pd.isna(daily.loc['2026-07-11','track_points']))
            self.assertTrue(daily.loc['2026-07-11','excluded_from_sherlock_eda'])
            self.assertEqual(daily.loc['2026-07-12','track_points'],2)
            self.assertEqual(pd.read_csv(tables/'sherlock_event_types.csv').event_records.sum(),2)

    def test_arrival_denominator_excludes_cancelled_diverted_and_unknown(self):
        """Verify arrival delay averages exclude cancelled, diverted, and missing-delay flights."""
        f=pd.DataFrame({"flight_key":list("abcdef"),"scheduled_departure_pacific_date":["2026-07-01"]*6,
            "completed_nondiverted":pd.Series([True,True,False,False,None,True],dtype="boolean"),
            "ArrDelay":[-5,20,100,200,300,None],
            "Cancelled":pd.Series([False,False,True,False,None,False],dtype="boolean"),
            "Diverted":pd.Series([False,False,False,True,None,False],dtype="boolean")})
        cohort=eda.flight_cohort(f,eda.month_days("2026-07"))
        # Only rows 'a' (-5) and 'b' (20) are completed, non-diverted, and have non-null ArrDelay.
        self.assertEqual(cohort.delay_valid.sum(),2)
        self.assertEqual(cohort.arrival_delay.mean(),7.5)
        self.assertEqual(cohort.late_15.mean(),.5)
        self.assertEqual(cohort.cancel_status.mean(),.2)
        daily=eda.daily_summary(cohort,eda.month_days("2026-07"))
        self.assertEqual(daily.loc["2026-07-01","flight_records"],6)
        self.assertTrue(pd.isna(daily.loc["2026-07-02","flight_records"]))
        self.assertTrue(pd.isna(daily.loc["2026-07-02","mean_arrival_delay"]))

    def test_duplicate_flight_key_blocks_aggregation(self):
        """Verify duplicate flight_key rows raise ValueError in flight_cohort."""
        f=pd.DataFrame({"flight_key":["a","a"],"scheduled_departure_pacific_date":["2026-07-01"]*2})
        with self.assertRaisesRegex(ValueError,"conflicting"):
            eda.flight_cohort(f,eda.month_days("2026-07"))

    def test_inventory_uses_relocated_committed_files_and_rejects_wrong_counts(self):
        """Verify inventory resolves relocated cleaned files and flags row-count mismatches."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"non_sherlock").mkdir()
            p=root/"non_sherlock"/"flights.parquet";pq.write_table(pa.table({"a":[1]}),p)
            report={"files":{"non_sherlock/flights":{"status":"complete","output":"/old/location/flights.parquet","output_rows":1,"bytes":p.stat().st_size},
                "non_sherlock/fuel_prices":{"status":"processing"}}}
            files,issues=eda.inventory(root,report)
            self.assertEqual(files["non_sherlock/flights"]["resolved_path"],str(p))
            self.assertEqual(len(issues),1)
            report["files"]["non_sherlock/flights"]["output_rows"]=2
            files,issues=eda.inventory(root,report)
            self.assertFalse(files)
            self.assertEqual(len(issues),2)

    def test_sherlock_counts_metadata_and_separates_estimated_headers(self):
        """Verify Sherlock EDA counts track rows via Parquet metadata and isolates estimated-only airport headers."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"tables").mkdir();files={}
            h=root/"headers.parquet"
            pq.write_table(pa.table({"origin":["KLAX","FIX","KSEA"],"destination":["KSEA","FIX","KSFO"],
                "estimated_origin":[None,"KSAN",None],"estimated_destination":[None,None,None],
                "aircraft_type":["B738","C172","A320"]}),h)
            # A track file with no position columns proves the default path only reads metadata.
            t=root/"track.parquet";pq.write_table(pa.table({"unused":[1,2,3,4]}),t)
            for kind,path in [("flight_headers",h),("track_points",t)]:
                key=f"sherlock/20260701/IFF/run/scope/iff/{kind}.parquet"
                files[key]={"id":key,"kind":kind,"output_rows":pq.ParquetFile(path).metadata.num_rows,"resolved_path":str(path)}
            class Capture:
                """Stub figure collector that records saved figure slugs."""

                month="2026-07"
                def __init__(self):
                    """Initialize the empty saved-figure list."""
                    self.items=[]
                def save(self,fig,slug,caption):
                    """Close the figure and record its slug."""
                    eda.plt.close(fig);self.items.append(slug)
            capture=Capture();summary={};notes=[]
            eda.sherlock_eda(files,{},eda.month_days("2026-07"),["LAX","SAN","SEA","SFO"],capture,root/"tables",summary,notes,False)
            headers=pd.read_csv(root/"tables"/"sherlock_project_headers.csv")
            # Two headers match project airports directly; one matches only via estimated_origin.
            self.assertEqual(headers.loc[0,"listed_project_airport_headers"],2)
            self.assertEqual(headers.loc[0,"estimated_only_headers"],1)
            self.assertTrue(pd.isna(headers.loc[1,"listed_project_airport_headers"]))
            self.assertEqual(summary["sherlock"]["track_rows_scanned"],0)
            self.assertEqual(summary["sherlock"]["rows_by_kind"]["track_points"],4)


if __name__=="__main__": unittest.main()
