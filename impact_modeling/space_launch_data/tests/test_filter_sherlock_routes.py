"""Tests for baseline route selection, full-track expansion, calendar screening, and lock/export safety."""

import argparse
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import filter_sherlock_routes as r


class Fixture:
    """Synthetic multi-day Sherlock cleaned dataset fixture for route-selection tests."""

    def __init__(self, root):
        """Create cleaned Parquet headers, tracks, RD, EV, and cleaning_report.json under root."""
        self.root = root
        self.clean = root / "cleaned"
        self.clean.mkdir()
        self.files = {}
        self.region = r.geo.Circle(r.geo.DEFAULT_CENTER_LAT, r.geo.DEFAULT_CENTER_LON, 100)
        for day in (3, 4, 5, 7):
            scope = f"USA_202607{day:02d}_050000_86399"
            base = f"sherlock/202607{day:02d}/IFF/run/{scope}/iff"
            # On comparison days (3, 4, 5), 'good' crosses the 100 km circle; on day 7 it stays >=300 km away.
            records = [("good", "SFO", "SAN", [10_000, 150_000] if day != 7 else [300_000, 400_000]),
                       ("peer", "SFO", "SAN", [310_000]),
                       ("reverse", "SAN", "SFO", [310_000]),
                       ("launch_only", "LAX", "SEA", [10_000] if day == 7 else [310_000]),
                       ("unknown", None, None, [20_000])]
            headers, tracks = [], []
            for name, origin, destination, distances in records:
                fid = f"{scope}|{name}"
                headers.append(dict(flight_id=fid, origin=origin, destination=destination,
                                    origin_iata=origin, destination_iata=destination,
                                    estimated_origin="SEA", estimated_destination="LAX",
                                    estimated_origin_iata="SEA", estimated_destination_iata="LAX"))
                for i, distance in enumerate(distances):
                    lon, lat, _ = r.geo.GEOD.fwd(self.region.center_lon, self.region.center_lat, 90, distance)
                    tracks.append(dict(flight_id=fid, timestamp_utc=datetime(2026, 7, day, 12, i, tzinfo=timezone.utc),
                                       longitude=lon, latitude=lat, altitude_ft=30000.,
                                       geometry=struct.pack("<BIdd", 1, 1, lon, lat)))
            self.add(f"{base}/flight_headers.parquet", "flight_headers", pa.Table.from_pylist(headers))
            points = pa.Table.from_pylist(tracks).replace_schema_metadata({b"geo": json.dumps(dict(
                version="1.1.0", primary_column="geometry", columns={"geometry": dict(encoding="WKB", geometry_types=["Point"], bbox=[-180,-90,180,90])})).encode()})
            self.add(f"{base}/track_points.parquet", "track_points", points)
            for product, kind in (("RD", "rd_records"), ("EV", "ev_records")):
                key = f"sherlock/202607{day:02d}/{product}/run/{scope}/{product.lower()}/{kind}.parquet"
                rows = [dict(sherlock_flight_id=row["flight_id"], value="original") for row in headers]
                self.add(key, kind, pa.Table.from_pylist(rows))
        self.report = dict(month="2026-07", files=self.files, coverage_gaps=[dict(source="sherlock", job="11/IFF")])
        self.save()

    def add(self, key, kind, table):
        """Write a Parquet table to the fixture cleaned directory and register it in self.files."""
        path = self.clean / key
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(table, path, row_group_size=2)
        self.files[key] = dict(kind=kind, status="complete", output=str(path), output_rows=table.num_rows, bytes=path.stat().st_size)

    def save(self):
        """Write self.report to cleaning_report.json in the fixture cleaned directory."""
        (self.clean / "cleaning_report.json").write_text(json.dumps(self.report))

    def arguments(self, out):
        """Build default CLI argument list for running filter_sherlock_routes against this fixture."""
        return ["--month", "2026-07", "--cleaned", str(self.clean), "--out", str(out),
                "--comparison-days", "3", "4", "5", "--radius-km", "100", "--min-crossing-flights", "3",
                "--min-crossing-days", "3", "--tables", "tracks", "headers", "rd", "ev", "--days", "7", "--batch-rows", "2"]


class RouteSelectionTests(unittest.TestCase):
    """Unit and integration tests for filter_sherlock_routes.py."""

    def test_route_expansion_retains_outside_only_flights_full_points_and_related_rows(self):
        """Verify baseline route selection retains outside-only route flights and matching RD/EV/header rows."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); fixture = Fixture(root); out = root / "out"
            originals = {str(p): p.read_bytes() for p in fixture.clean.rglob("*.parquet")}
            self.assertEqual(r.main(fixture.arguments(out)), 3)
            report = json.loads((out / "route_filter_report.json").read_text())
            self.assertEqual(report["selection"]["selected_route_pairs"], 1)
            self.assertGreater(report["selection"]["route_only_added_ids"], 0)
            routes = pq.read_table(out / "selected_routes.parquet").to_pylist()
            self.assertEqual([(x["origin"], x["destination"]) for x in routes], [("SFO", "SAN")])
            self.assertEqual(routes[0]["comparison_crossing_ids"], 3)
            self.assertEqual(routes[0]["comparison_crossing_fraction"], .5)
            data = next(item for item in report["files"].values() if item["kind"] == "track_points")
            table = pq.read_table(data["output"])
            good = table.filter(pa.compute.ends_with(table["flight_id"], "|good"))
            self.assertEqual(good.num_rows, 2)
            self.assertEqual(good["inside_launch_region"].to_pylist(), [False, False])
            self.assertTrue(all(x > 100 for x in good["distance_from_launch_site_km"].to_pylist()))
            self.assertTrue(any(fid.endswith("|unknown") for fid in table["flight_id"].to_pylist()))
            self.assertFalse(any(fid.endswith("|reverse") for fid in table["flight_id"].to_pylist()))
            self.assertTrue(all(item["fileset_date"] == "2026-07-07" for item in report["files"].values()))
            selected = set(table["flight_id"].to_pylist())
            for item in report["files"].values():
                if item["kind"] in {"rd_records", "ev_records"}:
                    self.assertEqual(set(pq.read_table(item["output"])["sherlock_flight_id"].to_pylist()), selected)
            geo_metadata = json.loads(table.schema.metadata[b"geo"])
            self.assertNotIn("bbox", geo_metadata["columns"]["geometry"])
            self.assertIn("2026-07-11", report["missing_fileset_dates"])
            cohort = pq.read_table(out / "selected_flights.parquet").to_pylist()
            outside = [x for x in cohort if x["flight_id"].endswith("|peer")]
            self.assertEqual(len(outside), 4)
            self.assertTrue(all(x["selection_reason"] == "route_only" for x in outside))
            self.assertEqual({str(p): p.read_bytes() for p in fixture.clean.rglob("*.parquet")}, originals)
            # A matching second run must reuse geographic selection and all exports.
            with patch.object(r.geo, "scan", side_effect=AssertionError("unnecessary rescan")):
                self.assertEqual(r.main(fixture.arguments(out)), 3)
            resumed = json.loads((out / "route_filter_report.json").read_text())
            self.assertTrue(all(item["cache_used"] for item in resumed["files"].values()))

    def test_plan_only_then_export_and_reuse_existing_circle_report(self):
        """Verify --plan-only, --map export, circle report reuse, and input-change invalidation."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); fixture = Fixture(root); out = root / "out"
            jobs, _, _ = r.geo.inventory(fixture.clean, fixture.report, "2026-07", set(range(1,32)))
            _, _, selection = r.geo.select_flights(jobs, fixture.region, root / "circle", 2)
            circle_report = root / "circle_report.json"
            circle_report.write_text(json.dumps(dict(configuration=dict(version=r.geo.VERSION, region=r.asdict(fixture.region)), flight_selection=selection)))
            args = fixture.arguments(out) + ["--region-report", str(circle_report)]
            with patch.object(r.geo, "scan", side_effect=AssertionError("coordinates must be reused")):
                self.assertEqual(r.main(args + ["--plan-only"]), 3)
            self.assertFalse((out / "data").exists())
            self.assertTrue((out / "selected_routes.csv").is_file())
            self.assertEqual(r.main(args + ["--map"]), 3)
            mapped = json.loads((out / "route_filter_report.json").read_text())["quality_map"]
            self.assertEqual(mapped["status"], "complete")
            self.assertGreater(mapped["plotted_positions"], 0)
            self.assertTrue(all(Path(p).is_file() for p in mapped["files"]))
            # A changed source cannot be silently paired with stale circle hits.
            source = Path(jobs[0]["source"])
            info = source.stat(); os.utime(source, ns=(info.st_atime_ns, info.st_mtime_ns + 1_000_000))
            changed, _, _ = r.geo.inventory(fixture.clean, fixture.report, "2026-07", set(range(1,32)))
            with self.assertRaisesRegex(ValueError, "current input"):
                r.region_checkpoints(changed, fixture.region, out, 2, circle_report)

    def test_launch_only_crossings_cannot_create_baseline_routes(self):
        """Verify routes that cross only on launch days (0 comparison crossings) are not selected as baseline routes."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); fixture = Fixture(root); out = root / "out"
            self.assertEqual(r.main(fixture.arguments(out) + ["--plan-only"]), 3)
            candidates = pq.read_table(out / "route_candidates.parquet").to_pylist()
            launch_only = next(row for row in candidates if row["origin"] == "LAX" and row["destination"] == "SEA")
            self.assertEqual(launch_only["comparison_crossing_ids"], 0)
            self.assertFalse(launch_only["selected_route"])

    def test_thresholds_and_direction_prevent_unjustified_route_expansion(self):
        """Verify strict crossing-fraction thresholds block route expansion while keeping direct crossings."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); fixture = Fixture(root); out = root / "out"
            args = fixture.arguments(out) + ["--min-crossing-fraction", ".75", "--plan-only"]
            self.assertEqual(r.main(args), 3)
            report = json.loads((out / "route_filter_report.json").read_text())
            self.assertEqual(report["selection"]["selected_route_pairs"], 0)
            self.assertEqual(report["selection"]["route_only_added_ids"], 0)
            self.assertGreater(report["selection"]["selected_flight_ids"], 0)

    def test_airport_aliases_and_estimated_fallback_are_explicit(self):
        """Verify route_for_header distinguishes listed airports, unresolved fixes, and opt-in estimated endpoints."""
        mapping = {"KSFO":"SFO", "KSAN":"SAN", "CYVR":"YVR"}
        self.assertEqual(r.route_for_header(dict(origin=" ksfo ",destination="CYVR"), mapping), ("SFO","YVR","listed"))
        row = dict(origin="FIXNAME", destination="KSAN", estimated_origin="KSFO")
        self.assertEqual(r.route_for_header(row, mapping), (None,None,"unresolved"))
        self.assertEqual(r.route_for_header(row, mapping, True), ("SFO","SAN","estimated_endpoint"))
        self.assertEqual(r.route_for_header(dict(origin="ABC",destination="KSAN"), mapping), (None,None,"unresolved"))

    def test_calendar_screening_uses_pacific_windows_guard_and_all_statuses(self):
        """Verify comparison-day screening excludes launch-window Pacific dates plus guard days regardless of status."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); root.mkdir(exist_ok=True)
            path = root / "non_sherlock" / "launches.parquet"; path.parent.mkdir()
            # 2026-07-08T02:00Z is 2026-07-07 19:00 PDT; window spans Pacific dates 7, 8, and 9.
            pq.write_table(pa.table(dict(net_utc=pa.array([datetime(2026,7,8,2,tzinfo=timezone.utc)], type=pa.timestamp("us",tz="UTC")),
                                        window_end_utc=pa.array([datetime(2026,7,9,8,tzinfo=timezone.utc)], type=pa.timestamp("us",tz="UTC")),
                                        status=["scrubbed"])), path)
            report = dict(files={"non_sherlock/launches":dict(kind="launches",status="complete",output_rows=1,bytes=path.stat().st_size)},
                          source_reports=dict(non_sherlock=dict(sources=dict(launches=dict(status="complete")))))
            args = argparse.Namespace(month="2026-07", comparison_days=None, calendar_guard_days=1,
                                      exclude_comparison_days=[], min_crossing_days=1)
            available = {f"2026-07-{day:02d}" for day in range(1,12)}
            chosen, details = r.comparison_days(args, root, report, available)
            self.assertEqual(details["reported_pacific_dates"], ["2026-07-07","2026-07-08","2026-07-09"])
            self.assertTrue(all(f"2026-07-{d:02d}" not in chosen for d in range(6,11)))
            self.assertIn("2026-07-05", chosen)
            report["source_reports"]["non_sherlock"]["sources"]["launches"]["status"] = "partial"
            with self.assertRaisesRegex(ValueError, "complete collected launch calendar"):
                r.comparison_days(args, root, report, available)

    def test_conflicting_header_ids_are_not_used_to_expand_routes(self):
        """Verify conflicting route headers for the same flight_id are counted and excluded from route expansion."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); db = r.open_database(root / "work.sqlite")
            try:
                path = root / "headers.parquet"
                pq.write_table(pa.table(dict(flight_id=["a","a"],origin_iata=["SFO","LAX"],destination_iata=["SAN","SAN"])), path)
                stats = r.load_headers(db, [dict(source=str(path),fileset_date="2026-07-03",input_profile=r.geo.profile(path))], {}, 1, False)
                self.assertEqual(stats["conflicting_header_ids"], 1)
            finally:
                db.close()

    def test_lock_failure_does_not_overwrite_existing_report(self):
        """Verify an active filter.lock exits with code 2 without modifying an existing report."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); fixture = Fixture(root); out = root / "out"
            args = fixture.arguments(out) + ["--plan-only"]
            self.assertEqual(r.main(args), 3)
            path = out / "route_filter_report.json"; before = path.read_bytes()
            (out / "filter.lock").write_text(json.dumps(dict(pid=os.getpid())))
            self.assertEqual(r.main(args), 2)
            self.assertEqual(path.read_bytes(), before)

    def test_related_export_changes_selection_and_does_not_publish_partial(self):
        """Verify export_related invalidates cache on new selection hash and cleans up .part files on error."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); source = root / "rd.parquet"; target = root / "out" / "rd.parquet"
            pq.write_table(pa.table(dict(sherlock_flight_id=["a","b"],value=[1,2])), source)
            job = dict(id="rd",kind="rd_records",source=str(source),fileset_date="2026-07-03",input_profile=r.geo.profile(source))
            r.export_related(job,target,pa.array(["a"]),"first",2)
            result = r.export_related(job,target,pa.array(["b"]),"second",2)
            self.assertFalse(result["cache_used"])
            self.assertEqual(pq.read_table(target)["sherlock_flight_id"].to_pylist(), ["b"])
            with patch.object(r.geo,"scan",side_effect=RuntimeError("interruption")):
                with self.assertRaises(RuntimeError):
                    r.export_related(job,root/"broken.parquet",pa.array(["a"]),"third",2)
            self.assertFalse((root/"broken.parquet").exists())
            self.assertFalse((root/"broken.parquet.part").exists())


if __name__ == "__main__":
    unittest.main()
