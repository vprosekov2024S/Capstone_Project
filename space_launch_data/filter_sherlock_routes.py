#!/usr/bin/env python
"""Keep geographic matches plus flights on repeatedly observed comparison routes."""
import argparse
import calendar
from collections import Counter
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
import csv
import hashlib
import json
import math
from pathlib import Path
import random
import re
import sqlite3
import sys
import time
from zoneinfo import ZoneInfo

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

import filter_sherlock as geo

VERSION = "1.0"
PACIFIC = ZoneInfo("America/Los_Angeles")
RELATED = {"flight_headers", "rd_records", "ev_records", "flight_plans"}
NOTES = [
    "This is an exploratory candidate cohort, not a list of launch-affected flights.",
    "Selection is the union of observed geographic matches and qualifying directed airport-pair routes.",
    "Route members remain selected even when every available position is outside the circle.",
    "Comparison days are source fileset dates, not calendar-day flight departure dates.",
    "Calendar screening uses reported NET/window dates with an explicit source-day guard; absence of a record does not verify absence of launch activity or restrictions.",
    "A directed airport pair can contain several different airways and is only a broad route proxy.",
    "Crossing fraction uses comparison flight-header IDs as its denominator; incomplete track coverage can reduce it.",
    "An observed point inside the circle establishes geographic inclusion; crossings between observations are not inferred.",
    "All available rows for matching scoped IDs are retained within selected export files. IDs in different filesets are not merged into physical flights.",
    "Closure polygons, active times, historical flight plans, comparable weather/schedules, and independent controls are still needed for impact estimation.",
    "An outside-only route member is a candidate for investigation, not a verified detour.",
    "Read exported paths from this report; do not glob all Parquet files beneath the output folder.",
]


def stamp_now():
    """Return the current UTC timestamp as an ISO-8601 string."""
    return datetime.now(timezone.utc).isoformat()


def atomic_table(path, table):
    """Atomically write a PyArrow table to Parquet with ZSTD compression via a .part file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".part")
    try:
        pq.write_table(table, temporary, compression="zstd")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_csv(path, rows, fields):
    """Atomically write dict rows to a UTF-8 CSV file via a .part temporary file."""
    temporary = path.with_suffix(path.suffix + ".part")
    try:
        with temporary.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def resolve_file(root, key, item):
    """Locate and validate row count and byte size of a manifest-listed cleaned Parquet file."""
    relative = Path(key)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Unsafe cleaned source ID: " + key)
    # Non-Sherlock manifest keys omit .parquet; Sherlock keys include it.
    candidates = [root / relative, (root / relative).with_suffix(".parquet")]
    if item.get("output"):
        candidates.append(Path(item["output"]))
    path = next((p for p in candidates if p.is_file()), None)
    if path is None:
        raise ValueError("Missing cleaned file: " + key)
    info = geo.profile(path)
    if info["rows"] != item.get("output_rows"):
        raise ValueError("Cleaned row count differs from report: " + key)
    if item.get("bytes") is not None and info["bytes"] != item["bytes"]:
        raise ValueError("Cleaned file size differs from report: " + key)
    return path.resolve(), info


def kind_file(root, report, kind):
    """Resolve the single completed cleaned Parquet file of the given kind from cleaning_report.json."""
    matches = [(key, item) for key, item in report.get("files", {}).items()
               if item.get("kind") == kind and item.get("status", "").startswith("complete")]
    if len(matches) != 1:
        raise ValueError(f"Expected one completed cleaned {kind} table; found {len(matches)}")
    key, item = matches[0]
    return resolve_file(root, key, item)


def other_jobs(root, report, month):
    """Collect completed Sherlock header, RD, EV, and flight-plan jobs for the target month."""
    jobs, issues = [], []
    for key, item in sorted(report.get("files", {}).items()):
        match = re.match(r"sherlock/(\d{8})/(?:IFF|RD|EV)/", key)
        if not match or item.get("kind") not in RELATED or match[1][:6] != month.replace("-", ""):
            continue
        day = date.fromisoformat(f"{match[1][:4]}-{match[1][4:6]}-{match[1][6:]}")
        try:
            if not item.get("status", "").startswith("complete"):
                raise ValueError("Cleaning output is unfinished")
            path, info = resolve_file(root, key, item)
            jobs.append(dict(id=key, kind=item["kind"], source=str(path),
                             fileset_date=day.isoformat(), input_profile=info))
        except (OSError, ValueError, pa.ArrowException) as exc:
            issues.append(dict(id=key, reason=str(exc)))
    return jobs, issues


def comparison_days(args, root, report, available_days):
    """Conservatively screen source-day labels; do not call them verified controls."""
    if args.comparison_days is not None:
        wanted = {f"{args.month}-{d:02d}" for d in args.comparison_days}
        selected = wanted & available_days
        details = dict(method="explicit_source_fileset_days", requested=sorted(wanted),
                       unavailable=sorted(wanted - available_days), launch_calendar=None,
                       verification="User-selected comparison candidates; no absence-of-launch verification")
    else:
        status = (report.get("source_reports", {}).get("non_sherlock", {})
                  .get("sources", {}).get("launches", {}).get("status"))
        if status != "complete":
            raise ValueError("Automatic comparison screening needs a complete collected launch calendar. "
                             "Clean launches too, or specify --comparison-days after reviewing dates.")
        path, info = kind_file(root, report, "launches")
        launches = pq.read_table(path)
        known, unresolved = set(), 0
        for row in launches.to_pylist():
            dates = set()
            for column in ("net_utc", "actual_launch_utc_verified", "window_start_utc", "window_end_utc"):
                value = row.get(column)
                if value is not None:
                    if not isinstance(value, datetime) or value.tzinfo is None:
                        raise ValueError(f"Cleaned launch {column} must be a timezone-aware timestamp")
                    dates.add(value.astimezone(PACIFIC).date())
            value = row.get("net_pacific_date")
            if value is not None:
                dates.add(value if isinstance(value, date) else date.fromisoformat(str(value)))
            if not dates:
                unresolved += 1
                continue
            # Include the whole reported window, even if it spans several dates.
            start, end = min(dates), max(dates)
            known.update(start + timedelta(days=i) for i in range((end - start).days + 1))
        if unresolved:
            raise ValueError(f"{unresolved} launch records lack usable dates; review --comparison-days explicitly")
        blocked = {day + timedelta(days=offset) for day in known
                   for offset in range(-args.calendar_guard_days, args.calendar_guard_days + 1)}
        selected = available_days - {day.isoformat() for day in blocked}
        details = dict(method="reported_launch_dates_with_source_day_guard", launch_calendar=info,
                       reported_pacific_dates=sorted(d.isoformat() for d in known),
                       calendar_guard_days=args.calendar_guard_days,
                       excluded_available_days=sorted(available_days - selected),
                       verification="Calendar-screened comparison candidates; NOT verified no-launch/no-closure days")
    excluded = {f"{args.month}-{d:02d}" for d in args.exclude_comparison_days}
    selected -= excluded
    details.update(additionally_excluded=sorted(excluded), selected=sorted(selected))
    if len(selected) < args.min_crossing_days:
        raise ValueError(f"Only {len(selected)} comparison days available, fewer than --min-crossing-days "
                         f"{args.min_crossing_days}; review dates or thresholds")
    return selected, details


def airport_mapping(root, report):
    """Build an IATA/ICAO-to-IATA airport code lookup from the cleaned airports table if present."""
    mapping = {}
    try:
        path, info = kind_file(root, report, "airports")
    except ValueError:
        return mapping, None
    for row in pq.read_table(path, columns=["iata", "icao"]).to_pylist():
        iata = str(row.get("iata") or "").strip().upper()
        icao = str(row.get("icao") or "").strip().upper()
        if re.fullmatch(r"[A-Z0-9]{3}", iata):
            mapping[iata] = iata
            if icao:
                mapping[icao] = iata
    return mapping, info


def route_for_header(row, mapping, allow_estimated=False):
    """Resolve directed origin and destination IATA codes for a flight header row."""
    def airport(raw, normalized):
        """Return a valid 3-character IATA code from the normalized column or mapped raw field."""
        norm = row.get(normalized)
        if isinstance(norm, str) and re.fullmatch(r"[A-Z0-9]{3}", norm.strip().upper()):
            return norm.strip().upper()
        return mapping.get(str(row.get(raw) or "").strip().upper())

    origin = airport("origin", "origin_iata")
    destination = airport("destination", "destination_iata")
    source = "listed"
    if allow_estimated and (origin is None or destination is None):
        origin = origin or airport("estimated_origin", "estimated_origin_iata")
        destination = destination or airport("estimated_destination", "estimated_destination_iata")
        source = "estimated_endpoint"
    if origin is None or destination is None:
        return None, None, "unresolved"
    return origin, destination, source


def open_database(path):
    """Create a fresh SQLite scratch database for route-cohort selection and header deduplication."""
    path.unlink(missing_ok=True)  # Rebuilt from authoritative inputs on every run.
    for suffix in ("-journal", "-wal", "-shm"):
        Path(str(path) + suffix).unlink(missing_ok=True)
    db = sqlite3.connect(path)
    db.execute("PRAGMA cache_size=-131072")
    db.execute("PRAGMA temp_store=FILE")
    db.executescript("""
        CREATE TABLE headers(fid TEXT PRIMARY KEY, day TEXT, origin TEXT, destination TEXT,
                             airport_source TEXT, conflict INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE hits(fid TEXT, day TEXT, PRIMARY KEY(fid,day));
        CREATE TABLE comparison_days(day TEXT PRIMARY KEY);
        CREATE TABLE routes(origin TEXT, destination TEXT, PRIMARY KEY(origin,destination));
    """)
    return db


def load_headers(db, jobs, mapping, batch_rows, allow_estimated):
    """Load cleaned flight headers into SQLite, flagging cross-fileset route/date conflicts."""
    stats = Counter()
    sql = """INSERT INTO headers(fid,day,origin,destination,airport_source) VALUES(?,?,?,?,?)
        ON CONFLICT(fid) DO UPDATE SET
        conflict=CASE WHEN headers.day IS NOT excluded.day OR headers.origin IS NOT excluded.origin
                      OR headers.destination IS NOT excluded.destination THEN 1 ELSE headers.conflict END,
        airport_source=CASE WHEN headers.airport_source='listed' AND excluded.airport_source='listed'
                            THEN 'listed' ELSE 'estimated_or_unresolved' END"""
    for index, job in enumerate(jobs, 1):
        print(f"[Headers {index}/{len(jobs)}] {job['fileset_date']}", flush=True)
        file = pq.ParquetFile(job["source"])
        names = [n for n in ("flight_id", "origin", "destination", "estimated_origin", "estimated_destination",
                            "origin_iata", "destination_iata", "estimated_origin_iata", "estimated_destination_iata")
                 if n in file.schema_arrow.names]
        if "flight_id" not in names:
            raise ValueError("Header is missing flight_id: " + job["source"])
        for batch in file.iter_batches(batch_size=batch_rows, columns=names):
            values = []
            for row in batch.to_pylist():
                fid = row.get("flight_id")
                if not isinstance(fid, str) or not fid:
                    stats["missing_header_id"] += 1
                    continue
                origin, destination, source = route_for_header(row, mapping, allow_estimated)
                stats[source] += 1
                values.append((fid, job["fileset_date"], origin, destination, source))
            db.executemany(sql, values)
        db.commit()
        if geo.profile(Path(job["source"])) != job["input_profile"]:
            raise ValueError("Header file changed during selection")
    db.execute("CREATE INDEX header_route ON headers(origin,destination,day)")
    stats["unique_header_ids"] = db.execute("SELECT COUNT(*) FROM headers").fetchone()[0]
    stats["conflicting_header_ids"] = db.execute("SELECT COUNT(*) FROM headers WHERE conflict=1").fetchone()[0]
    return dict(stats)


def region_checkpoints(jobs, region, out, batch_rows, region_report=None, refresh=False):
    """Obtain per-day circle-crossing flight-ID checkpoints from cache, --region-report, or coordinate scan."""
    if region_report is None:
        # Reuse the tested point-to-ID selection; no track export in this pass.
        _, _, selection = geo.select_flights(jobs, region, out / "geographic_selection", batch_rows, refresh)
        return selection["selection_files"]
    data = json.loads(region_report.read_text())
    if data.get("configuration", {}).get("region") != asdict(region):
        raise ValueError("--region-report uses different circle settings")
    if data.get("configuration", {}).get("version") != geo.VERSION:
        raise ValueError("Unsupported circle-report version; rerun filter_sherlock.py or omit --region-report")
    entries = data.get("flight_selection", {}).get("selection_files", [])
    lookup = {entry["input_profile"]["path"]: entry for entry in entries}
    result = []
    for job in jobs:
        item = lookup.get(job["input_profile"]["path"])
        if item is None or item.get("input_profile") != job["input_profile"]:
            raise ValueError("Circle report does not cover the current input: " + job["id"] +
                             ". Use a whole-month report or omit --region-report.")
        path = Path(item["output"])
        if (not path.is_file() or path.stat().st_size != item.get("output_bytes")
                or pq.ParquetFile(path).metadata.num_rows != item.get("selected_flights")):
            raise ValueError("Circle selection checkpoint is missing or changed: " + str(path))
        result.append(item)
    print(f"Reusing {len(result)} geographic selection checkpoints; no coordinate rescan.", flush=True)
    return result


ROUTE_SCHEMA = pa.schema([
    ("origin", pa.string()), ("destination", pa.string()), ("comparison_header_ids", pa.int64()),
    ("comparison_crossing_ids", pa.int64()), ("comparison_crossing_days", pa.int64()),
    ("comparison_crossing_fraction", pa.float64()), ("selected_route", pa.bool_()),
    ("selection_note", pa.string()),
])
COHORT_SCHEMA = pa.schema([
    ("flight_id", pa.string()), ("fileset_date", pa.string()), ("route_origin", pa.string()),
    ("route_destination", pa.string()), ("route_airport_source", pa.string()),
    ("observed_inside_region", pa.bool_()), ("selected_by_route", pa.bool_()),
    ("comparison_candidate_day", pa.bool_()), ("selection_reason", pa.string()),
])


def build_cohort(db, jobs, checkpoints, comparisons, out, min_flights=10, min_days=3, min_fraction=.25):
    """Score candidate directed routes on comparison days and export the union of geographic and route matches."""
    db.executemany("INSERT INTO comparison_days VALUES(?)", [(d,) for d in sorted(comparisons)])
    for job, item in zip(jobs, checkpoints):
        ids = pq.read_table(item["output"], columns=["flight_id"])["flight_id"].to_pylist()
        db.executemany("INSERT OR IGNORE INTO hits VALUES(?,?)", [(fid, job["fileset_date"]) for fid in ids])
    db.commit()
    db.executescript("""
        CREATE VIEW observations AS
        SELECT h.*, EXISTS(SELECT 1 FROM comparison_days c WHERE c.day=h.day) AS comparison_day,
        EXISTS(SELECT 1 FROM hits x JOIN comparison_days c ON c.day=x.day WHERE x.fid=h.fid) AS comparison_crossing
        FROM headers h WHERE h.conflict=0 AND h.origin IS NOT NULL AND h.destination IS NOT NULL;
    """)
    query = """SELECT origin,destination,SUM(comparison_day),
        SUM(comparison_day AND comparison_crossing),
        COUNT(DISTINCT CASE WHEN comparison_day AND comparison_crossing THEN day END)
        FROM observations GROUP BY origin,destination ORDER BY origin,destination"""
    rows = []
    for origin, destination, total, crossing, days in db.execute(query):
        fraction = crossing / total if total else None
        selected = crossing >= min_flights and days >= min_days and fraction is not None and fraction >= min_fraction
        failures = []
        if crossing < min_flights:
            failures.append("too_few_comparison_crossings")
        if days < min_days:
            failures.append("too_few_comparison_days")
        if fraction is None or fraction < min_fraction:
            failures.append("crossing_fraction_below_threshold")
        rows.append(dict(origin=origin, destination=destination, comparison_header_ids=total,
                         comparison_crossing_ids=crossing, comparison_crossing_days=days,
                         comparison_crossing_fraction=fraction, selected_route=selected,
                         selection_note="qualified" if selected else ";".join(failures)))
    candidates = pa.Table.from_pylist(rows, schema=ROUTE_SCHEMA)
    qualified = [row for row in rows if row["selected_route"]]
    db.executemany("INSERT INTO routes VALUES(?,?)", [(r["origin"], r["destination"]) for r in qualified])
    db.executescript("""
        CREATE TABLE chosen AS
        SELECT h.fid,h.day,h.origin,h.destination,h.airport_source,
            EXISTS(SELECT 1 FROM hits x WHERE x.fid=h.fid) AS geographic_match,1 AS route_match
        FROM headers h JOIN routes r ON r.origin=h.origin AND r.destination=h.destination WHERE h.conflict=0;
        CREATE UNIQUE INDEX chosen_id ON chosen(fid);
        INSERT OR IGNORE INTO chosen
        SELECT x.fid,COALESCE(h.day,MIN(x.day)),
            CASE WHEN h.conflict=0 THEN h.origin END,CASE WHEN h.conflict=0 THEN h.destination END,
            CASE WHEN h.conflict=0 THEN h.airport_source ELSE 'unresolved_or_conflicting' END,1,0
        FROM hits x LEFT JOIN headers h ON h.fid=x.fid GROUP BY x.fid;
    """)
    db.commit()
    atomic_table(out / "route_candidates.parquet", candidates)
    atomic_table(out / "selected_routes.parquet", pa.Table.from_pylist(qualified, schema=ROUTE_SCHEMA))
    write_csv(out / "route_candidates.csv", rows, ROUTE_SCHEMA.names)
    write_csv(out / "selected_routes.csv", qualified, ROUTE_SCHEMA.names)
    target = out / "selected_flights.parquet"
    temporary = target.with_suffix(".parquet.part")
    digest, ids, total = hashlib.sha256(), [], 0
    cursor = db.execute("SELECT fid,day,origin,destination,airport_source,geographic_match,route_match FROM chosen ORDER BY fid")
    try:
        with pq.ParquetWriter(temporary, COHORT_SCHEMA, compression="zstd") as writer:
            while records := cursor.fetchmany(100_000):
                batch = []
                for fid, day, origin, destination, source, geographic, route in records:
                    reason = "geographic_and_route" if geographic and route else "geographic_match" if geographic else "route_only"
                    batch.append(dict(flight_id=fid, fileset_date=day, route_origin=origin,
                                      route_destination=destination, route_airport_source=source,
                                      observed_inside_region=bool(geographic), selected_by_route=bool(route),
                                      comparison_candidate_day=day in comparisons, selection_reason=reason))
                    encoded = fid.encode()
                    digest.update(len(encoded).to_bytes(8, "big")); digest.update(encoded)
                    ids.append(fid)
                total += len(batch)
                writer.write_table(pa.Table.from_pylist(batch, schema=COHORT_SCHEMA))
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    daily = []
    for day in sorted({j["fileset_date"] for j in jobs}):
        counts = db.execute("SELECT COUNT(*),COALESCE(SUM(geographic_match),0),COALESCE(SUM(route_match),0),"
                            "COALESCE(SUM(route_match AND NOT geographic_match),0) FROM chosen WHERE day=?", (day,)).fetchone()
        daily.append(dict(fileset_date=day, comparison_candidate_day=day in comparisons,
                          selected_ids=counts[0], geographic_match_ids=counts[1],
                          qualifying_route_ids=counts[2], route_only_added_ids=counts[3], status="available"))
    write_csv(out / "daily_selection.csv", daily, list(daily[0]) if daily else ["fileset_date", "status"])
    counts = db.execute("SELECT COUNT(*),COALESCE(SUM(geographic_match),0),COALESCE(SUM(route_match AND NOT geographic_match),0) FROM chosen").fetchone()
    summary = dict(selected_route_pairs=len(qualified), candidate_route_pairs=len(rows),
                   selected_flight_ids=total, geographic_match_ids=counts[1], route_only_added_ids=counts[2],
                   selected_flights_file=str(target.resolve()), selection_sha256=digest.hexdigest(),
                   daily_selection=daily,
                   geographic_ids_without_header=db.execute("SELECT COUNT(DISTINCT x.fid) FROM hits x LEFT JOIN headers h ON h.fid=x.fid WHERE h.fid IS NULL").fetchone()[0])
    return pa.array(ids, type=pa.string()), summary


def export_related(job, target, ids, signature, batch_rows, refresh=False):
    """Export rows matching selected flight IDs from a related Sherlock table with caching and row accounting."""
    sidecar = target.with_suffix(".route.json")
    if not refresh and target.is_file() and sidecar.is_file():
        try:
            previous = json.loads(sidecar.read_text())
            if (previous.get("version") == VERSION and previous.get("selection_signature") == signature
                    and previous.get("input_profile") == job["input_profile"]
                    and previous.get("output_bytes") == target.stat().st_size
                    and previous.get("retained_rows") == pq.ParquetFile(target).metadata.num_rows):
                return {**previous, "cache_used": True}
        except (OSError, ValueError, pa.ArrowException):
            pass
    source = Path(job["source"])
    if source.resolve() == target.resolve():
        raise ValueError("Output cannot replace source")
    file = pq.ParquetFile(source)
    key = "sherlock_flight_id" if job["kind"] in {"rd_records", "ev_records"} else "flight_id"
    if key not in file.schema_arrow.names:
        raise ValueError("Related table is missing " + key + ": " + str(source))
    schema = file.schema_arrow
    metadata = dict(schema.metadata or {})
    if b"geo" in metadata:
        data = json.loads(metadata[b"geo"])
        for column in data.get("columns", {}).values():
            column.pop("bbox", None)
        metadata[b"geo"] = json.dumps(data).encode()
        schema = schema.with_metadata(metadata)
    target.parent.mkdir(parents=True, exist_ok=True)
    partial, kept = target.with_suffix(".parquet.part"), 0
    last = time.monotonic()
    try:
        with pq.ParquetWriter(partial, schema, compression="zstd") as writer:
            for batch in geo.scan(source, batch_rows, geo.ds.field(key).isin(ids)).to_batches():
                if batch.num_rows:
                    writer.write_table(pa.Table.from_batches([batch]).replace_schema_metadata(schema.metadata), row_group_size=batch_rows)
                    kept += batch.num_rows
                if time.monotonic() - last >= 10:
                    print(f"  {job['kind']}: {kept:,} rows retained", flush=True); last = time.monotonic()
        if geo.profile(source) != job["input_profile"]:
            raise ValueError("Related source changed during export")
        if pq.ParquetFile(partial).metadata.num_rows != kept:
            raise ValueError("Related-table row accounting failed")
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    result = dict(version=VERSION, id=job["id"], kind=job["kind"], status="complete", source=str(source),
                  fileset_date=job["fileset_date"], input_profile=job["input_profile"],
                  selection_signature=signature, retained_rows=kept, input_rows=file.metadata.num_rows,
                  output=str(target.resolve()), output_bytes=target.stat().st_size, cache_used=False)
    geo.save_json(sidecar, result)
    return result


def plot_sample(report, out, region, day=None, sample_per_group=20, points_per_flight=2000):
    """Bounded visual check of recorded positions, not inferred continuous paths."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle
    import numpy as np

    outputs = [item for item in report["files"].values()
               if item.get("status") == "complete" and item.get("kind") == "track_points"]
    if not outputs:
        return dict(status="unavailable", reason="No completed track exports")
    day = day or max(item["fileset_date"] for item in outputs)
    outputs = [item for item in outputs if item["fileset_date"] == day]
    if not outputs:
        return dict(status="unavailable", reason="No completed tracks for map day", fileset_date=day)
    rows = geo.scan(out / "selected_flights.parquet", 100_000, geo.ds.field("fileset_date") == day).to_table().to_pylist()
    samples = []
    for geographic in (True, False):
        group = [row for row in rows if row["observed_inside_region"] == geographic]
        samples.extend(sorted(group, key=lambda row: hashlib.sha256(row["flight_id"].encode()).digest())[:sample_per_group])
    selected = {row["flight_id"]: row for row in samples}
    # Each ID has a bounded reservoir. Only a local map view is plotted; exports retain all positions.
    points = {fid: [] for fid in selected}; seen = Counter(); rng = random.Random(42)
    view_radius = min(region.radius_km * 3, 20_000)
    view = geo.Circle(region.center_lat, region.center_lon, view_radius)
    expression = geo.ds.field("flight_id").isin(pa.array(list(selected), type=pa.string())) & view.expression()
    for item in outputs:
        for batch in geo.scan(item["output"], 100_000, expression, ["flight_id", "longitude", "latitude"]).to_batches():
            for row in batch.to_pylist():
                fid = row["flight_id"]; seen[fid] += 1
                point = (row["longitude"], row["latitude"])
                if len(points[fid]) < points_per_flight:
                    points[fid].append(point)
                else:
                    index = rng.randrange(seen[fid])
                    if index < points_per_flight:
                        points[fid][index] = point
    fig, ax = plt.subplots(figsize=(9, 8))
    plotted = 0
    colors = {True: "#19718A", False: "#CB6926"}
    for geographic in (True, False):
        coords = [point for fid, values in points.items()
                  if selected[fid]["observed_inside_region"] == geographic for point in values]
        if not coords:
            continue
        lon, lat = np.asarray(coords).T
        azimuth, _, distance = geo.GEOD.inv(np.full(len(lon), region.center_lon), np.full(len(lat), region.center_lat), lon, lat)
        angle = np.radians(azimuth); distance = np.asarray(distance) / 1000
        x, y = distance * np.sin(angle), distance * np.cos(angle)
        label = "Observed circle-crossing IDs" if geographic else "Added route IDs; no observed circle crossing"
        ax.scatter(x, y, s=2, alpha=.35, color=colors[geographic], label=label, rasterized=True)
        plotted += len(coords)
    ax.add_patch(Circle((0,0), region.radius_km, facecolor="#D8E8F0", edgecolor="#263E53", alpha=.4, label=f"{region.radius_km:g} km screen"))
    ax.scatter([0], [0], marker="*", s=150, color="#263E53", label="Launch-site center", zorder=5)
    airport = report["configuration"].get("airport_metadata")
    if airport:
        for row in pq.read_table(airport["path"], columns=["iata", "lat", "lon"]).to_pylist():
            if row["iata"] not in {"LAX", "SFO", "SEA", "SAN", "SBA", "SMX", "SBP"} or row["lat"] is None or row["lon"] is None:
                continue
            azimuth, _, distance = geo.GEOD.inv(region.center_lon, region.center_lat, row["lon"], row["lat"])
            x = distance / 1000 * math.sin(math.radians(azimuth)); y = distance / 1000 * math.cos(math.radians(azimuth))
            if abs(x) <= view_radius and abs(y) <= view_radius:
                ax.scatter([x], [y], marker="^", color="#4A5360", s=30)
                ax.annotate(row["iata"], (x,y), xytext=(4,4), textcoords="offset points", fontsize=9)
    ax.set(xlim=(-view_radius,view_radius), ylim=(-view_radius,view_radius), xlabel="East/west distance from center (km)",
           ylabel="North/south distance from center (km)", title=f"Sampled recorded flight positions — source day {day}")
    ax.set_aspect("equal"); ax.grid(alpha=.2); ax.legend(loc="upper right", fontsize=8, markerscale=2)
    fig.text(.06,.025,"Local geodesic-distance view; up to 20 IDs per group and 2,000 positions per ID.\n"
             "Map is cropped and sampled. Saved tracks retain all available points. Outside-only does not establish rerouting.", fontsize=9)
    fig.tight_layout(rect=(0,.08,1,1))
    files = []
    for suffix in ("png", "svg"):
        path = out / f"sample_positions_{day}.{suffix}"
        fig.savefig(path, dpi=170); files.append(str(path.resolve()))
    plt.close(fig)
    return dict(status="complete", fileset_date=day, sampled_ids=len(selected), plotted_positions=plotted,
                view_radius_km=view_radius, files=files)


def main(argv=None):
    """Parse CLI arguments and run Sherlock route-cohort selection and optional table/map export."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", required=True)
    parser.add_argument("--cleaned", type=Path, help="Default cleaned/MONTH")
    parser.add_argument("--region-report", type=Path, help="Reuse all-month circle-selection checkpoints without scanning coordinates")
    parser.add_argument("--radius-km", type=float, help="Default 200, or inherit the circle from --region-report")
    parser.add_argument("--center-lat", type=float)
    parser.add_argument("--center-lon", type=float)
    parser.add_argument("--comparison-days", type=int, nargs="+", help="Explicit comparison source-day numbers; otherwise screen the cleaned launch calendar")
    parser.add_argument("--exclude-comparison-days", type=int, nargs="*", default=[])
    parser.add_argument("--calendar-guard-days", type=int, default=1, help="Exclude +/- this many source-day labels around reported Pacific launch/window dates")
    parser.add_argument("--min-crossing-flights", type=int, default=10)
    parser.add_argument("--min-crossing-days", type=int, default=3)
    parser.add_argument("--min-crossing-fraction", type=float, default=.25)
    parser.add_argument("--include-estimated-airports", action="store_true", help="Allow estimated endpoint fallbacks; source stays labeled")
    parser.add_argument("--days", type=int, nargs="+", help="Export only these source days; route training still uses all available month inputs")
    parser.add_argument("--plan-only", action="store_true", help="Write small review tables without exporting track/RD/EV data")
    parser.add_argument("--map", action="store_true", help="After export, plot a bounded sample of recorded positions on one source day")
    parser.add_argument("--map-day", type=int, help="Source-day number to map; default latest exported track day")
    parser.add_argument("--tables", nargs="+", choices=["tracks", "headers", "rd", "ev", "plans"], default=["tracks", "headers", "rd", "ev", "plans"])
    parser.add_argument("--out", type=Path)
    parser.add_argument("--batch-rows", type=int, default=100_000)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args(argv)
    report, report_path, wrote_report = None, None, False
    try:
        first = date.fromisoformat(args.month + "-01")
        if first.strftime("%Y-%m") != args.month:
            raise ValueError("Use --month YYYY-MM")
        all_days = set(range(1, calendar.monthrange(first.year, first.month)[1] + 1))
        for values in (args.days, args.comparison_days, args.exclude_comparison_days):
            if values is not None and not set(values) <= all_days:
                raise ValueError("Day numbers must fall within --month")
        if args.map_day is not None and (args.map_day not in all_days or (args.days and args.map_day not in args.days)):
            raise ValueError("--map-day must be an exported day within --month")
        if args.map and "tracks" not in args.tables and not args.plan_only:
            raise ValueError("--map requires tracks in --tables")
        if (args.min_crossing_flights < 1 or args.min_crossing_days < 1
                or not 0 <= args.min_crossing_fraction <= 1 or not 0 <= args.calendar_guard_days <= 31
                or not 1 <= args.batch_rows <= 1_000_000 or args.threads < 1):
            raise ValueError("Invalid threshold, guard, batch size or thread count")
        inherited = {}
        if args.region_report:
            args.region_report = args.region_report.resolve()
            inherited = json.loads(args.region_report.read_text()).get("configuration", {}).get("region", {})
            if not inherited:
                raise ValueError("--region-report has no circle configuration")
        region = geo.Circle(args.center_lat if args.center_lat is not None else inherited.get("center_lat", geo.DEFAULT_CENTER_LAT),
                            args.center_lon if args.center_lon is not None else inherited.get("center_lon", geo.DEFAULT_CENTER_LON),
                            args.radius_km if args.radius_km is not None else inherited.get("radius_km", 200)).validate()
        root = (args.cleaned or Path("cleaned") / args.month).resolve()
        source = json.loads((root / "cleaning_report.json").read_text())
        if source.get("month") != args.month:
            raise ValueError("Cleaning report month differs from --month")
        tracks, issues, missing = geo.inventory(root, source, args.month, all_days)
        if not tracks:
            raise ValueError("No completed cleaned track inputs are available")
        other, related_issues = other_jobs(root, source, args.month)
        available = {j["fileset_date"] for j in tracks}
        headers = [j for j in other if j["kind"] == "flight_headers" and j["fileset_date"] in available]
        comparisons, screening = comparison_days(args, root, source, available)
        mapping, airport_info = airport_mapping(root, source)
        export_days = sorted(args.days or all_days)
        config = dict(version=VERSION, month=args.month, cleaned=str(root), region=asdict(region),
                      comparison_screening=screening, min_crossing_flights=args.min_crossing_flights,
                      min_crossing_days=args.min_crossing_days, min_crossing_fraction=args.min_crossing_fraction,
                      include_estimated_airports=args.include_estimated_airports, airport_metadata=airport_info,
                      export_days=export_days, export_tables=sorted(set(args.tables)),
                      region_report=str(args.region_report) if args.region_report else None)
        tag = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()[:12]
        out = (args.out or Path("filtered_sherlock_routes") / args.month / f"routes_{region.radius_km:g}km_{tag}").resolve()
        if out == root or root in out.parents or out in root.parents:
            raise ValueError("Use an output directory separate from cleaned inputs")
        report_path = out / "route_filter_report.json"
        if report_path.is_file():
            if json.loads(report_path.read_text()).get("configuration") != config:
                raise ValueError("Output folder uses different settings; choose another --out")
        elif out.exists() and any(out.iterdir()):
            raise ValueError("Output folder is not empty; choose another --out")
        out.mkdir(parents=True, exist_ok=True)
        report = dict(configuration=config, status="planning", started_utc=stamp_now(), notes=NOTES,
                      missing_fileset_dates=missing, excluded_inputs=issues + related_issues,
                      source_coverage_gaps=source.get("coverage_gaps", []), files={})
        print(f"Circle radius: {region.radius_km:g} km; comparison candidate days: {', '.join(sorted(comparisons))}", flush=True)
        print("Output:", out, flush=True)
        pa.set_cpu_count(args.threads); pa.set_io_thread_count(min(args.threads, 4))
        with geo.output_lock(out):
            geo.save_json(report_path, report)
            wrote_report = True
            checkpoints = region_checkpoints(tracks, region, out, args.batch_rows, args.region_report, args.refresh)
            report["geographic_selection_inputs"] = checkpoints
            report["header_inputs"] = headers
            db = open_database(out / "cohort_work.sqlite")
            try:
                report["header_quality"] = load_headers(db, headers, mapping, args.batch_rows, args.include_estimated_airports)
                ids, summary = build_cohort(db, tracks, checkpoints, comparisons, out, args.min_crossing_flights,
                                            args.min_crossing_days, args.min_crossing_fraction)
            finally:
                db.close()
                (out / "cohort_work.sqlite").unlink(missing_ok=True)
            report["selection"] = summary
            report["missing_header_dates"] = sorted(available - {j["fileset_date"] for j in headers})
            kinds = {"headers": "flight_headers", "rd": "rd_records", "ev": "ev_records", "plans": "flight_plans"}
            available_related = {(j["fileset_date"], j["kind"]) for j in other}
            report["missing_related_tables"] = [dict(fileset_date=f"{args.month}-{day:02d}", kind=kinds[table])
                for day in export_days for table in sorted(set(args.tables) & set(kinds))
                if (f"{args.month}-{day:02d}", kinds[table]) not in available_related]
            gaps = bool(missing or issues or related_issues or report["missing_header_dates"] or report["missing_related_tables"])
            report["status"] = "selection_ready_with_coverage_gaps" if gaps else "selection_ready"
            geo.save_json(report_path, report)
            print(f"Selected {summary['selected_route_pairs']:,} directed routes; {len(ids):,} flight IDs: "
                  f"{summary['geographic_match_ids']:,} geographic matches + {summary['route_only_added_ids']:,} outside-only route members.", flush=True)
            if not summary["selected_route_pairs"]:
                print("No routes met the thresholds. Geographic matches remain selected; review route_candidates.csv and header quality.", flush=True)
            if args.plan_only:
                print("Plan saved. Review selected_routes.csv and daily_selection.csv; rerun without --plan-only to export.", flush=True)
                return 3 if gaps else 0
            signature = hashlib.sha256((VERSION + summary["selection_sha256"] + json.dumps(config, sort_keys=True)).encode()).hexdigest()
            export = ([{**j, "kind": "track_points"} for j in tracks] if "tracks" in args.tables else [])
            export += [j for j in other if j["kind"] in {kinds[t] for t in args.tables if t in kinds}]
            export = [j for j in export if int(j["fileset_date"][-2:]) in export_days]
            report["status"] = "exporting"
            geo.save_json(report_path, report)
            for index, job in enumerate(export, 1):
                print(f"[Export {index}/{len(export)}] {job['fileset_date']} {job['kind']}", flush=True)
                target = out / "data" / job["id"]
                if job["kind"] == "track_points":
                    result = geo.filter_file(job, target, region, args.batch_rows, args.refresh, ids, signature)
                    result["kind"] = "track_points"
                else:
                    result = export_related(job, target, ids, signature, args.batch_rows, args.refresh)
                report["files"][job["id"]] = result
                geo.save_json(report_path, report)
                print(f"  Retained {result['retained_rows']:,} rows" + (" (cached)" if result["cache_used"] else ""), flush=True)
            report.update(status="export_complete_with_coverage_gaps" if gaps else "export_complete", finished_utc=stamp_now())
            report["exported_rows_by_kind"] = dict(Counter())
            for result in report["files"].values():
                counts = report["exported_rows_by_kind"]
                counts[result["kind"]] = counts.get(result["kind"], 0) + result["retained_rows"]
            if args.map:
                try:
                    report["quality_map"] = plot_sample(report, out, region, f"{args.month}-{args.map_day:02d}" if args.map_day else None)
                    print("Map:", report["quality_map"], flush=True)
                except Exception as exc:
                    # A plot failure must not hide successfully exported data.
                    report["quality_map"] = dict(status="failed", error=str(exc))
                    print("Map failed; data exports are complete:", str(exc), file=sys.stderr)
            geo.save_json(report_path, report)
        print("Finished. Report:", report_path, flush=True)
        return 3 if gaps else 0
    except (Exception, KeyboardInterrupt) as exc:
        if wrote_report:
            report.update(status="interrupted" if isinstance(exc, KeyboardInterrupt) else "failed", error=str(exc))
            geo.save_json(report_path, report)
        print("Error:", str(exc), file=sys.stderr)
        return 130 if isinstance(exc, KeyboardInterrupt) else 2


if __name__ == "__main__":
    raise SystemExit(main())
