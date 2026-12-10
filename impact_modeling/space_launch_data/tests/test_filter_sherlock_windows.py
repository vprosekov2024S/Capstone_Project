"""Tests for GeoJSON restriction-window filtering, half-open [start, end) bounds, altitude checks, and fallback selection."""

import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import filter_sherlock_windows as w
from test_filter_sherlock_routes import Fixture


def feature(identifier="restriction", day=7, kind="restriction", polygon=None, **properties):
    """Build a synthetic GeoJSON Feature dict representing a restriction or comparison window."""
    lon, lat = w.geo.DEFAULT_CENTER_LON, w.geo.DEFAULT_CENTER_LAT
    polygon = polygon or {"type": "Polygon", "coordinates": [[[lon-.15,lat-.15], [lon+.15,lat-.15],
                    [lon+.15,lat+.15], [lon-.15,lat+.15], [lon-.15,lat-.15]]]}
    props = dict(window_id=identifier,kind=kind,start_utc=f"2026-07-{day:02d}T12:00:00Z",
                 end_utc=f"2026-07-{day:02d}T12:01:00Z",source="synthetic test data, not a real restriction",
                 time_basis="reviewed_comparison" if kind=="comparison" else "actual_activation",
                 geometry_verified=True,times_verified=True,altitude_reference="unknown")
    if kind=="comparison":props["parent_window_id"]="restriction"
    props.update(properties)
    return dict(type="Feature",geometry=polygon,properties=props)


def write_windows(path, features):
    """Write a GeoJSON FeatureCollection to path and return path."""
    path.write_text(json.dumps(dict(type="FeatureCollection",features=features)))
    return path


def expected_file(path, rows):
    """Write a synthetic expected-passages CSV file to path and return path."""
    with path.open("w",newline="") as handle:
        writer=csv.DictWriter(handle,fieldnames=["flight_id","timestamp_utc","longitude","latitude",
            "altitude_ft","altitude_reference","evidence_kind","source","as_of_utc"])
        writer.writeheader();writer.writerows(rows)
    return path


class WindowFilterTests(unittest.TestCase):
    """Unit and CLI integration tests for filter_sherlock_windows.py."""

    def args(self, fixture, windows, out):
        """Construct standard CLI arguments for running filter_sherlock_windows against a fixture."""
        return ["--cleaned",str(fixture.clean),"--windows",str(windows),"--buffer-km","10",
                "--batch-rows","2","--out",str(out),"--tables","tracks","headers","rd","ev"]

    def test_polygon_holes_multipart_boundary_and_metric_buffer(self):
        """Verify MultiPolygon exterior/hole membership, boundary inclusion, and metric buffer zone checks."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            outer=[[-.1,-.1],[.1,-.1],[.1,.1],[-.1,.1],[-.1,-.1]]
            hole=[[-.02,-.02],[-.02,.02],[.02,.02],[.02,-.02],[-.02,-.02]]
            offshore=[[.9,-.1],[1.1,-.1],[1.1,.1],[.9,.1],[.9,-.1]]
            polygon=dict(type="MultiPolygon",coordinates=[[outer,hole],[offshore]])
            path=write_windows(root/"windows.json",[feature(polygon=polygon)])
            window=w.load_windows(path,1)[0][0]
            # Test points: interior (.05), edge (.1), hole center (0), 1 km buffer (.105), outside (.2), offshore (1.).
            core,nearby=window.spatial(np.array([.05,.1,0,.105,.2,1.]),np.zeros(6))
            self.assertEqual(core.tolist(),[True,True,False,False,False,True])
            self.assertEqual(nearby.tolist(),[True,True,False,True,False,True])
            self.assertEqual(len(window.components),2)

    def test_time_boundaries_guard_and_vertical_reference(self):
        """Verify half-open [start, end) window bounds, time guard intervals, and altitude reference matching."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            path=write_windows(root/"w.json",[feature(altitude_reference="MSL",lower_ft=10000,upper_ft=40000)])
            window=w.load_windows(path,0,time_buffer_minutes=1)[0][0]
            # Timestamps cover guard_before (start-1us), at_start (inclusive), at_end (exclusive), and guard_end (exclusive).
            stamps=[window.start_us-1,window.start_us,window.end_us,window.end_us+60_000_000]
            table=pa.table(dict(flight_id=["guard_before","at_start","at_end","guard_end"]))
            db=w.make_db(root/"links.sqlite")
            try:
                w.link_batch(db,window,table,np.full(4,w.geo.DEFAULT_CENTER_LON),np.full(4,w.geo.DEFAULT_CENTER_LAT),
                             np.array(stamps),np.array([30000.,30000.,30000.,30000.]),np.array(["MSL"]*4))
                flags={row[0]:dict(zip(w.FLAGS,row[1:])) for row in db.execute("SELECT flight_id,"+",".join(w.FLAGS)+" FROM links")}
                self.assertNotIn("guard_end",flags)
                self.assertEqual(flags["at_start"]["observed_core_active"],1)
                self.assertEqual(flags["at_start"]["observed_core_3d_known"],1)
                self.assertEqual(flags["at_end"]["observed_core_active"],0)
                self.assertEqual(flags["at_end"]["observed_guard"],1)
                self.assertEqual(flags["guard_before"]["observed_guard"],1)
            finally:db.close()
            known,matched=window.vertical(np.array([30000.,45000.,30000.,np.nan]),np.array(["MSL","MSL","pressure","MSL"]))
            self.assertEqual(known.tolist(),[True,True,False,False])
            self.assertEqual(matched.tolist(),[True,False,False,False])
            window.properties.update(lower_ft=None,upper_ft=None)
            self.assertFalse(window.vertical(np.array([30000.]),np.array(["MSL"]))[0][0])
            window.properties["all_altitudes"]=True
            self.assertTrue(window.vertical(np.array([np.nan]),np.array(["unknown"]))[1][0])

    def test_expected_detour_full_tracks_many_windows_and_resume(self):
        """Verify pre-restriction expected passages retain full detoured tracks without duplicating points across windows."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);fixture=Fixture(root);out=root/"out"
            path=write_windows(root/"w.json",[feature(),feature("second"),feature("reference",3,"comparison")])
            fid="USA_20260707_050000_86399|good"
            key=next(key for key,item in fixture.files.items() if item["kind"]=="track_points" and "20260707/" in key)
            original_table=pq.read_table(fixture.files[key]["output"])
            rows=original_table.to_pylist()
            for i,row in enumerate(r for r in rows if r["flight_id"]==fid):
                row["timestamp_utc"]=datetime(2026,7,7,11,59,tzinfo=timezone.utc) if i==0 else datetime(2026,7,7,12,2,tzinfo=timezone.utc)
            fixture.add(key,"track_points",pa.Table.from_pylist(rows,schema=original_table.schema));fixture.save()
            expected=expected_file(root/"expected.csv",[dict(flight_id=fid,timestamp_utc="2026-07-07T12:00:00Z",
                longitude=w.geo.DEFAULT_CENTER_LON,latitude=w.geo.DEFAULT_CENTER_LAT,altitude_ft=30000,
                altitude_reference="MSL",evidence_kind="pre_restriction_plan",source="synthetic prior plan",as_of_utc="2026-07-06T00:00:00Z")])
            original={str(p):p.read_bytes() for p in fixture.clean.rglob("*.parquet")}
            args=self.args(fixture,path,out)+["--expected-passages",str(expected)]
            self.assertEqual(w.main(args+["--plan-only"]),3)
            self.assertFalse((out/"data").exists())
            self.assertEqual(w.main(args),3)
            report=json.loads((out/"window_filter_report.json").read_text())
            links=pq.read_table(out/"flight_window_links.parquet").to_pylist()
            chosen=[row for row in links if row["flight_id"]==fid]
            self.assertEqual({r["window_id"] for r in chosen if r["expected_core_active"]},{"restriction","second"})
            for row in chosen:
                if row["window_kind"]=="restriction":
                    self.assertFalse(row["observed_core_active"])
                    self.assertTrue(row["eligible_by_expected_passage"])
                    self.assertFalse(row["intended_timing_unresolved"])
                    self.assertTrue(row["altitude_unknown"])
            export=next(item for item in report["files"].values() if item["kind"]=="track_points" and item["fileset_date"]=="2026-07-07")
            table=pq.read_table(export["output"]);track=table.filter(pa.compute.equal(table["flight_id"],fid))
            self.assertEqual(track.num_rows,2)  # Full points before/after the window, not duplicated per link.
            self.assertEqual(track["timestamp_utc"].to_pylist(),[datetime(2026,7,7,11,59,tzinfo=timezone.utc),datetime(2026,7,7,12,2,tzinfo=timezone.utc)])
            self.assertTrue(all(lon>w.geo.DEFAULT_CENTER_LON+1 for lon in track["longitude"].to_pylist()))
            self.assertNotIn("bbox",json.loads(table.schema.metadata[b"geo"])["columns"]["geometry"])
            for kind in ("rd_records","ev_records"):
                item=next(item for item in report["files"].values() if item["kind"]==kind and item["fileset_date"]=="2026-07-07")
                self.assertIn(fid,pq.read_table(item["output"])["sherlock_flight_id"].to_pylist())
            self.assertEqual(original,{str(p):p.read_bytes() for p in fixture.clean.rglob("*.parquet")})
            self.assertIn("2026-07-11",report["missing_fileset_dates"])
            self.assertTrue(all(not row["continuous_coverage_verified"] for row in report["window_coverage_diagnostics"]))
            with patch.object(w.geo,"scan",side_effect=AssertionError("resume must reuse validated caches")):
                self.assertEqual(w.main(args),3)
            resumed=json.loads((out/"window_filter_report.json").read_text())
            self.assertTrue(all(item["cache_used"] for item in resumed["files"].values()))

    def test_rare_route_fallback_is_directional_and_timing_unknown(self):
        """Verify directional route fallback marks unresolved timing and honors --no-route-fallback."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);fixture=Fixture(root);out=root/"out"
            path=write_windows(root/"w.json",[feature(),feature("reference",3,"comparison")])
            self.assertEqual(w.main(self.args(fixture,path,out)+["--plan-only"]),3)
            links=pq.read_table(out/"flight_window_links.parquet").to_pylist()
            peer=next(row for row in links if row["window_id"]=="restriction" and row["flight_id"].endswith("20260707_050000_86399|peer"))
            self.assertTrue(peer["route_fallback"])
            self.assertEqual(peer["selection_reason"],"route_fallback_timing_unknown")
            self.assertTrue(peer["intended_timing_unresolved"])
            self.assertFalse(peer["eligible_by_expected_passage"])
            self.assertEqual((peer["reference_crossing_ids"],peer["reference_crossing_windows"]),(1,1))
            self.assertFalse(any(row["flight_id"].endswith("|reverse") for row in links))
            # Actual geometry matches do not need resolvable endpoints.
            self.assertTrue(any(row["flight_id"].endswith("|unknown") for row in links))
            self.assertFalse((out/"data").exists())
            other=root/"no_fallback"
            self.assertEqual(w.main(self.args(fixture,path,other)+["--plan-only","--no-route-fallback"]),3)
            self.assertFalse(any(fid.endswith("|peer") for fid in pq.read_table(other/"selected_flight_ids.parquet")["flight_id"].to_pylist()))

    def test_future_plan_rejected_and_known_vertical_exclusion_retained_as_flag(self):
        """Verify expected passages issued at/after window timestamp are rejected and vertical exclusions are flagged."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            path=write_windows(root/"w.json",[feature(altitude_reference="MSL",lower_ft=0,upper_ft=10000)])
            windows,_=w.load_windows(path,0);db=w.make_db(root/"db.sqlite")
            base=dict(timestamp_utc="2026-07-07T12:00:00Z",longitude=w.geo.DEFAULT_CENTER_LON,latitude=w.geo.DEFAULT_CENTER_LAT,
                      altitude_ft=30000,altitude_reference="MSL",evidence_kind="reference_prediction",source="synthetic prediction")
            # 'future' has as_of_utc == timestamp_utc (not strictly prior) and must be rejected.
            expected=expected_file(root/"e.csv",[dict(base,flight_id="future",as_of_utc="2026-07-07T12:00:00Z"),
                                                   dict(base,flight_id="prior",as_of_utc="2026-07-06T12:00:00Z")])
            try:
                counts=w.ingest_expected(db,expected,windows,1)
                self.assertEqual(counts["rejected_future_point_window_pairs"],1)
                rows=db.execute("SELECT flight_id,known_vertical_exclusion,expected_active_vertical_possible FROM links").fetchall()
                self.assertEqual(rows,[("prior",1,0)])
            finally:db.close()

    def test_invalid_inputs_empty_templates_and_comparison_overlap(self):
        """Verify template writer and validation rejections for unverified flags, self-intersecting polygons, and comparison overlaps."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);folder=root/"inputs"
            self.assertEqual(w.main(["--write-templates",str(folder)]),0)
            with self.assertRaisesRegex(ValueError,"empty template"):
                w.load_windows(folder/"restriction_windows.geojson",10)
            self.assertEqual(w.main(["--write-templates",str(folder)]),2)
            invalid=[feature(geometry_verified=False),feature(end_utc="2026-07-07T11:00:00Z"),
                     feature(geometry_verified="true"),feature(altitude_reference="inferred"),feature(lower_ft=True)]
            for item in invalid:
                path=write_windows(root/"bad.json",[item])
                with self.assertRaises(ValueError):w.load_windows(path,10)
            bowtie=dict(type="Polygon",coordinates=[[[0,0],[1,1],[1,0],[0,1],[0,0]]])
            with self.assertRaisesRegex(ValueError,"valid Polygon"):
                w.load_windows(write_windows(root/"bad.json",[feature(polygon=bowtie)]),10)
            comparison=feature("reference",3,"comparison",end_utc="2026-07-03T12:02:00Z")
            with self.assertRaisesRegex(ValueError,"equal duration"):
                w.load_windows(write_windows(root/"bad.json",[feature(),comparison]),10)
            overlap=feature("other",3)
            with self.assertRaisesRegex(ValueError,"overlaps a supplied restriction"):
                w.load_windows(write_windows(root/"bad.json",[feature(),feature("reference",3,"comparison"),overlap]),10)
            with self.assertRaises(ValueError):w.load_windows(root/"bad.json",float("nan"))

    def test_source_change_invalidates_cache_and_interruption_publishes_no_partial(self):
        """Verify modified source files invalidate window caches and interrupted scans clean up .part files."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);fixture=Fixture(root)
            windows,_=w.load_windows(write_windows(root/"w.json",[feature()]),10)
            jobs,_,_=w.geo.inventory(fixture.clean,fixture.report,"2026-07",set(range(1,32)))
            job=next(j for j in jobs if j["fileset_date"]=="2026-07-07")
            cache=root/"cache";cache.mkdir()
            target,first=w.actual_cache(job,windows,cache,{},2,"unknown")
            self.assertGreater(first["links"],0)
            source=Path(job["source"]);stat=source.stat();os.utime(source,ns=(stat.st_atime_ns,stat.st_mtime_ns+1_000_000))
            with self.assertRaisesRegex(ValueError,"source changed"):
                w.actual_cache(job,windows,cache,{},2,"unknown")
            job=dict(job,input_profile=w.geo.profile(source))
            with patch.object(w.geo,"scan",side_effect=RuntimeError("interruption")):
                with self.assertRaisesRegex(RuntimeError,"interruption"):
                    w.actual_cache(job,windows,cache,{"different":True},2,"unknown")
            self.assertEqual(list(cache.glob("*.parquet")),[target])
            self.assertFalse(list(cache.glob("*.part")))

    def test_lock_failure_does_not_clobber_report_and_empty_window_not_zero_traffic(self):
        """Verify lock contention leaves existing reports intact and missing-coverage windows report unverified coverage."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);fixture=Fixture(root);out=root/"out"
            path=write_windows(root/"w.json",[feature(day=11)])
            args=self.args(fixture,path,out)+["--plan-only"]
            self.assertEqual(w.main(args),3)
            report_path=out/"window_filter_report.json";before=report_path.read_bytes();report=json.loads(before)
            self.assertEqual(report["selection"]["selected_flight_ids"],0)
            self.assertEqual(report["window_coverage_diagnostics"][0]["fileset_dates_with_timestamp_range_overlap"],[])
            self.assertFalse(report["window_coverage_diagnostics"][0]["continuous_coverage_verified"])
            (out/"filter.lock").write_text(json.dumps(dict(pid=os.getpid())))
            self.assertEqual(w.main(args),2)
            self.assertEqual(before,report_path.read_bytes())

    def test_empty_expected_csv_remains_reported_missing_and_configuration_cannot_silently_change(self):
        """Verify empty expected-passages CSV flags missing evidence and mismatched buffer overrides fail safely."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);fixture=Fixture(root);out=root/"out"
            path=write_windows(root/"w.json",[feature()])
            empty=expected_file(root/"empty.csv",[])
            args=self.args(fixture,path,out)+["--expected-passages",str(empty),"--plan-only"]
            self.assertEqual(w.main(args),3)
            report_path=out/"window_filter_report.json";before=report_path.read_bytes()
            self.assertTrue(json.loads(before)["expected_passage_evidence_missing"])
            # Different buffers require a different explicit output directory.
            self.assertEqual(w.main(args+["--buffer-km","25"]),2)
            self.assertEqual(before,report_path.read_bytes())


if __name__=="__main__":unittest.main()
