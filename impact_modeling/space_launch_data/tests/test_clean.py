"""Tests for batch data cleaning, deduplication, quarantine, and manifest inventory."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
from concurrent.futures import Future
from concurrent.futures.process import BrokenProcessPool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pyarrow as pa
import pyarrow.parquet as pq
import clean_data as c

MAPPING = {"LAX":"LAX", "KLAX":"LAX", "SFO":"SFO", "KSFO":"SFO"}


def options(mode="full", batch=2):
    """Build deterministic clean_file option dictionaries for test fixtures."""
    return dict(mode=mode,batch_rows=batch,memory_gb=1,arrow_threads=1,refresh=False,
                mapping=MAPPING,mapping_hash="fixture")


class CleaningTests(unittest.TestCase):
    """Unit and integration tests for clean_data normalization and deduplication."""

    def test_field_specific_missing_rules_keep_signed_values_and_none(self):
        """Verify rd_records cleaning normalizes airport codes and maps sentinel values to null."""
        table = pa.table({"sherlock_flight_id":["scope|001"], "Orig":[" KLAX "],
                          "Dest":["FIXNAME"], "Duration":["60.0"], "tFFX":["-9999999.000"],
                          "FFXDist":["-99999.898"], "tOUT":["0.000"], "Centers":["NONE"]})
        cleaned,bad,_ = c.clean_batch(table,"rd_records",MAPPING)
        self.assertFalse(bad[0].as_py())
        self.assertEqual(cleaned["origin_iata"][0].as_py(),"LAX")
        # Non-airport fix names do not map to an IATA code, while raw fields remain intact.
        self.assertIsNone(cleaned["destination_iata"][0].as_py())
        self.assertEqual(cleaned["Dest"][0].as_py(),"FIXNAME")
        self.assertEqual(cleaned["Centers"][0].as_py(),"NONE")
        self.assertIsNone(cleaned["tFFX"][0].as_py())
        self.assertIsNone(cleaned["FFXDist"][0].as_py())
        self.assertIsNone(cleaned["tOUT"][0].as_py())

    def test_weather_missing_trace_and_negative_temperature(self):
        """Verify weather observation cleaning handles negative temperatures, trace precip, and out-of-range values."""
        table=pa.table({"station":["LAX","LAX"], "observed_utc":["2026-07-01 00:00:00+00:00","2026-07-01T01:00:00Z"],
                        "tmpf":["-10","M"], "p01i":["T","0"], "sknt":["-2","0"], "relh":["101","50"]})
        cleaned,bad,_=c.clean_batch(table,"weather_observations",MAPPING)
        self.assertEqual(cleaned["tmpf"].to_pylist(),[-10.,None])
        # Trace precipitation ("T") sets p01i_trace=True and numeric p01i=None.
        self.assertEqual(cleaned["p01i_trace"].to_pylist(),[True,False])
        self.assertEqual(cleaned["p01i"].to_pylist(),[None,0.])
        self.assertEqual(cleaned["sknt"].to_pylist(),[None,0.])
        self.assertEqual(cleaned["relh"].to_pylist(),[None,50.])
        self.assertEqual(str(cleaned["observed_utc"].type),"timestamp[us, tz=UTC]")
        self.assertFalse(any(bad.to_pylist()))

    def test_event_zero_fields_and_climb_descent_are_preserved(self):
        """Verify ev_records cleaning keeps signed climb/descent rates and numeric zero fields."""
        table=pa.table({"sherlock_flight_id":["scope|1"], "EvType":["EV_TOD"], "rEv":["-800"],
                        "FlD":["0"], "FlT":["0"], "aEv":["13.1"], "tEv":["1000"]})
        cleaned,_,_=c.clean_batch(table,"ev_records",MAPPING)
        self.assertEqual(cleaned["rEv"][0].as_py(),-800.)
        self.assertEqual(cleaned["FlD"][0].as_py(),0.)
        self.assertEqual(cleaned["FlT"][0].as_py(),0.)
        self.assertEqual(cleaned["aEv"][0].as_py(),13.1)
        self.assertNotIn("event_timestamp_utc",cleaned.column_names)

    def test_bts_negative_delay_is_valid_cancellation_times_are_cleared(self):
        """Verify BTS flights keep early departures/arrivals while clearing cancelled arrival times."""
        table=pa.table({"flight_key":["001","002"], "Cancelled":[0.,1.], "Diverted":[0.,0.],
                        "scheduled_departure_utc":["2026-07-01T08:00:00Z"]*2,
                        "actual_arrival_utc_derived":["2026-07-01T09:00:00Z"]*2,
                        "DepDelay":[-10.,None], "ArrDelay":[-5.,None], "AirTime":[-2.,None],
                        "ActualElapsedTime":[60.,None], "CRSElapsedTime":[65.,65.]})
        cleaned,_,_=c.clean_batch(table,"flights",MAPPING)
        self.assertEqual(cleaned["DepDelay"][0].as_py(),-10.)
        self.assertEqual(cleaned["ArrDelay"][0].as_py(),-5.)
        # Negative AirTime is invalid and nulled, and cancelled flights have derived arrival cleared.
        self.assertIsNone(cleaned["AirTime"][0].as_py())
        self.assertIsNone(cleaned["actual_arrival_utc_derived"][1].as_py())
        self.assertEqual(cleaned["elapsed_minus_schedule_min"][0].as_py(),-5.)
        self.assertEqual(cleaned["flight_key"][0].as_py(),"001")

    def test_rd_reversed_times_do_not_become_positive_duration(self):
        """Verify reversed track start/stop timestamps set the quality flag and null duration."""
        table=pa.table({"sherlock_flight_id":["scope|1"],"Duration":["60"],
                        "track_start_utc":pa.array([datetime(2026,7,1,1,tzinfo=timezone.utc)],type=c.UTC),
                        "track_stop_utc":pa.array([datetime(2026,7,1,0,tzinfo=timezone.utc)],type=c.UTC)})
        cleaned,_,_=c.clean_batch(table,"rd_records",MAPPING)
        self.assertTrue(cleaned["quality_reversed_track_times"][0].as_py())
        self.assertIsNone(cleaned["track_duration_seconds"][0].as_py())

    def test_full_track_dedup_across_batches_preserves_distinct_sensors_geo_and_bad_rows(self):
        """Verify full-file track cleaning deduplicates across batches, quarantines invalid coordinates, and writes WKB GeoParquet."""
        t=datetime(2026,7,1,tzinfo=timezone.utc)
        # Rows 0 and 2 are identical and in separate batches; another sensor is not a duplicate.
        table=pa.table({"flight_id":["scope|1"]*5,"timestamp_utc":pa.array([t]*5,type=c.UTC),
                        "latitude":[34.,34.,34.,100.,34.],"longitude":[-120.]*5,
                        "altitude_ft":[-100.]*5,"ground_speed_knots":[0.]*5,
                        "source":["A","B","A","A","C"]})
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/"track_points.parquet";target=root/"cleaned.parquet"
            pq.write_table(table,source)
            original=source.read_bytes()
            result=c.clean_file(dict(id="track",kind="track_points",source=str(source),target=str(target)),options())
            self.assertEqual(result["quarantined_rows"],1)
            self.assertEqual(result["exact_duplicate_rows_removed"],1)
            self.assertEqual(result["output_rows"],3)
            self.assertEqual(source.read_bytes(),original)
            data=pq.read_table(target)
            self.assertEqual(set(data["source"].to_pylist()),{"A","B","C"})
            self.assertEqual(set(data["altitude_ft"].to_pylist()),{-100.})
            # Check little-endian WKB Point header (byte_order=1, type=1) and (lon, lat) payload.
            self.assertEqual(struct.unpack("<BIdd",data["geometry"][0].as_py()),(1,1,-120.,34.))
            self.assertEqual(json.loads(data.schema.metadata[b"geo"])["primary_column"],"geometry")
            quarantine=pq.read_table(target.with_suffix(".quarantine.parquet"))
            self.assertEqual(quarantine["latitude"][0].as_py(),100.)
            self.assertEqual(quarantine["cleaning_source_row"][0].as_py(),3)

    def test_duplicate_keys_with_different_values_are_flagged_not_silently_dropped(self):
        """Verify conflicting records sharing a flight key are retained with warnings rather than dropped."""
        table=pa.table({"sherlock_flight_id":["scope|1","scope|1"],"AcId":["AAA1","BBB2"]})
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/"rd_records.parquet";target=root/"out.parquet"
            pq.write_table(table,source)
            result=c.clean_file(dict(id="rd",kind="rd_records",source=str(source),target=str(target)),options())
            self.assertEqual(result["output_rows"],2)
            self.assertEqual(result["duplicate_key_groups_remaining"],1)
            self.assertEqual(result["status"],"complete_with_warnings")

    def test_resume_and_source_change_invalidation(self):
        """Verify clean_file reuses cached outputs on unchanged inputs and invalidates when source changes."""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/"rd_records.parquet";target=root/"out.parquet"
            job=dict(id="rd",kind="rd_records",source=str(source),target=str(target))
            pq.write_table(pa.table({"sherlock_flight_id":["scope|1"]}),source)
            c.clean_file(job,options())
            self.assertTrue(c.clean_file(job,options())["cache_used"])
            pq.write_table(pa.table({"sherlock_flight_id":["scope|1","scope|2"]}),source)
            self.assertEqual(c.clean_file(job,options())["output_rows"],2)

    def test_cross_fileset_reference_is_flagged(self):
        """Verify records referencing flight IDs absent from the header index are flagged."""
        table=pa.table({"sherlock_flight_id":["dayA|1","dayB|1"]})
        cleaned,_,_=c.clean_batch(table,"ev_records",MAPPING,pa.array(["dayA|1"]))
        self.assertEqual(cleaned["quality_missing_header_reference"].to_pylist(),[False,True])

    def test_manifest_inventory_keeps_gaps_and_avoids_stale_runs(self):
        """Verify inventory reads month_report.json manifests, tracks gap jobs, and ignores unlisted Parquet files."""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);month=root/"sherlock_months/2026-07";out=root/"cleaned";out.mkdir()
            fileset="USA_20260731_050000_86398"
            header=month/"processed/20260731/IFF/run_1"/fileset/"iff/flight_headers.parquet"
            rd=month/"processed/20260731/RD/run_1"/fileset/"rd/rd_records.parquet"
            header.parent.mkdir(parents=True);rd.parent.mkdir(parents=True)
            pq.write_table(pa.table({"flight_id":[fileset+"|1"]}),header)
            pq.write_table(pa.table({"sherlock_flight_id":[fileset+"|1"]}),rd)
            # Stale unlisted file on disk must not be picked up by manifest-based inventory.
            stale=rd.parent/"unused.parquet";pq.write_table(pa.table({"id":["old"]}),stale)
            report={"requested_jobs":["31/IFF","31/RD","11/IFF"],"jobs":{
                "31/IFF":{"status":"complete","outputs":[{"path":str(header)}]},
                "31/RD":{"status":"complete_with_quarantine","quarantined_rows":6,"outputs":[{"path":str(rd)}]},
                "11/IFF":{"status":"gap_empty_archive","outputs":[]}}}
            (month/"month_report.json").write_text(json.dumps(report))
            args=argparse.Namespace(project=root,out=out,sources=["sherlock"],month="2026-07",
                                    airports=["LAX","SFO","SEA","SAN"],end=__import__('datetime').date(2026,7,31))
            jobs,_,info=c.inventory(args)
            self.assertEqual(len(jobs),2)
            self.assertEqual(info["previous_importer_quarantined_rows"],6)
            self.assertEqual(info["coverage_gaps"][0]["job"],"11/IFF")
            selected=next(j for j in jobs if j["kind"]=="rd_records")
            self.assertEqual(selected["header_source"],str(header.resolve()))

    def test_null_track_position_quarantine_is_explained(self):
        """Verify null latitude causes quarantine with quality_unusable_track_point and null geometry."""
        table=pa.table({"flight_id":["scope|1"],"timestamp_utc":pa.array([datetime(2026,7,1,tzinfo=timezone.utc)],type=c.UTC),
                        "latitude":pa.array([None],type=pa.float64()),"longitude":[-120.]})
        cleaned,bad,_=c.clean_batch(table,"track_points",MAPPING)
        self.assertTrue(bad[0].as_py())
        self.assertTrue(cleaned["quality_unusable_track_point"][0].as_py())
        self.assertIsNone(cleaned["geometry"][0].as_py())

    def test_partitioned_dedup_matches_single_query_and_preserves_geo(self):
        """Verify partitioned DuckDB deduplication produces identical output and geo metadata to single-pass deduplication."""
        t=datetime(2026,7,1,tzinfo=timezone.utc)
        table=pa.table({"flight_id":["scope|1"]*6,"timestamp_utc":pa.array([t]*6,type=c.UTC),
                        "latitude":[34.]*6,"longitude":[-120.]*6,"source":["A","B","A","C","B","D"]})
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/"track_points.parquet";pq.write_table(table,source)
            outputs=[]
            for label,threshold in [("single",100),("partitioned",1)]:
                target=root/(label+".parquet")
                settings=options();settings.update(partition_threshold=threshold,bucket_rows=1)
                result=c.clean_file(dict(id=label,kind="track_points",source=str(source),target=str(target)),settings)
                self.assertEqual(result["output_rows"],4)
                self.assertEqual(result["exact_duplicate_rows_removed"],2)
                output=pq.read_table(target)
                self.assertIn(b"geo",output.schema.metadata)
                outputs.append(sorted(output.to_pylist(),key=lambda r:r["source"]))
            self.assertEqual(outputs[0],outputs[1])
            self.assertNotIn("__cleaning_bucket",outputs[1][0])

    def test_completed_normalization_is_reused_after_dedup_failure(self):
        """Verify a failed dedup step preserves normalization checkpoint files for reuse on retry."""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/"rd_records.parquet";target=root/"out.parquet"
            pq.write_table(pa.table({"sherlock_flight_id":["scope|1",None,"scope|1"],"AcId":["AAA1"]*3}),source)
            job=dict(id="rd",kind="rd_records",source=str(source),target=str(target))
            with patch('clean_data.finish_parquet',side_effect=RuntimeError('simulated dedup failure')):
                with self.assertRaisesRegex(RuntimeError,'simulated dedup'):
                    c.clean_file(job,options())
            self.assertTrue(target.with_suffix('.normalized.part').is_file())
            self.assertTrue(target.with_suffix('.normalization.json').is_file())
            with patch('clean_data.clean_batch',side_effect=AssertionError('normalization should be reused')):
                result=c.clean_file(job,options())
            self.assertTrue(result['normalization_cache_used'])
            self.assertEqual(result['output_rows'],1)
            self.assertEqual(result['quarantined_rows'],1)
            self.assertEqual(result['exact_duplicate_rows_removed'],1)
            self.assertFalse(target.with_suffix('.normalization.json').exists())

    def test_broken_pool_stops_submission_without_marking_every_file_failed(self):
        """Verify a BrokenProcessPool aborts remaining submissions without marking unsubmitted jobs as failed."""
        submitted=[]
        class BrokenExecutor:
            """Mock executor that simulates a broken process pool on the first submitted job."""

            def __init__(self,*args,**kwargs):
                """Initialize the mock broken executor."""
                pass
            def __enter__(self):
                """Enter the context manager returning self."""
                return self
            def __exit__(self,*args):
                """Exit the context manager without suppressing exceptions."""
                pass
            def submit(self,function,job,settings):
                """Record job submission and return a Future failed with BrokenProcessPool."""
                submitted.append(job['id'])
                future=Future();future.set_exception(BrokenProcessPool('simulated worker exit'));return future
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'rd_records.parquet'
            pq.write_table(pa.table({'sherlock_flight_id':['scope|1']}),source)
            jobs=[dict(id=str(n),kind='rd_records',source=str(source),target=str(root/f'out{n}.parquet')) for n in range(5)]
            report=dict(files={},requested_files=[j['id'] for j in jobs]);results=[]
            with patch('clean_data.ProcessPoolExecutor',BrokenExecutor):
                broken=c.run_phase(jobs,options(),1,report,results,root/'report.json')
            self.assertTrue(broken)
            # Only the first job was submitted before run_phase halted on BrokenProcessPool.
            self.assertEqual(submitted,['0'])
            self.assertEqual(list(report['files']),['0'])


if __name__=="__main__":
    unittest.main()
