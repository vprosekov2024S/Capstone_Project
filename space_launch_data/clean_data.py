#!/usr/bin/env python3
"""Batch cleaning of processed project Parquet files; originals are never modified."""
import argparse
import calendar
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
from concurrent.futures.process import BrokenProcessPool
from datetime import date, datetime, timezone
import hashlib
import json
import multiprocessing
import os
import re
from pathlib import Path
import shutil
import tempfile
import time

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import duckdb

VERSION = "1.0"
EXECUTION_VERSION = "1.1"
UTC = pa.timestamp("us", tz="UTC")
TIMES = {"timestamp_utc", "track_start_utc", "track_stop_utc", "observed_utc",
         "scheduled_departure_utc", "actual_departure_utc_derived", "wheels_off_utc_derived",
         "wheels_on_utc_derived", "actual_arrival_utc_derived", "net_utc", "window_start_utc",
         "window_end_utc", "actual_launch_utc_verified", "last_updated"}
DATES = {"FlightDate", "date", "pacific_date", "net_pacific_date", "scheduled_departure_pacific_date"}
RD_NUMERIC = {"tMidnightSecs", "tStartSecs", "tStopSecs", "tStart", "tStop", "Duration", "tTOC",
              "tTOD", "FFXDist", "tFFX", "ATAThdDep", "ATACtrDep", "ATAOutDep", "ATACtrArr",
              "ATATcnArr", "ATAThdArr", "ETAThdArrO", "ETAThdArrI", "tOAGDep", "tOAGArr",
              "tOUT", "tTAXI", "tOFF", "tON", "tIN"}
RD_UNUSED_TIMES = {"tOAGDep", "tOAGArr", "tOUT", "tTAXI", "tOFF", "tON", "tIN"}
EV_NUMERIC = {"tMidnightSecs", "tStartSecs", "tStopSecs", "tStart", "tStop", "Duration", "tEv",
              "Lat", "Lon", "aEv", "cEv", "vEv", "rEv", "DTD", "FlD", "DDT", "FlT", "EvNumInfo"}
WX_NUMERIC = {"elevation", "tmpf", "dwpf", "relh", "drct", "sknt", "p01i", "alti", "mslp",
              "vsby", "gust", "skyl1", "skyl2", "skyl3", "skyl4", "ice_accretion_1hr",
              "ice_accretion_3hr", "ice_accretion_6hr", "peak_wind_gust", "peak_wind_drct", "feel", "snowdepth"}
TRACE_FIELDS = {"p01i", "ice_accretion_1hr", "ice_accretion_3hr", "ice_accretion_6hr"}
BTS_NUMERIC = {"AirTime", "ActualElapsedTime", "CRSElapsedTime", "DepDelay", "ArrDelay",
               "DepDelayMinutes", "ArrDelayMinutes", "TaxiOut", "TaxiIn", "airport_pair_distance_miles",
               "CarrierDelay", "WeatherDelay", "NASDelay", "SecurityDelay", "LateAircraftDelay",
               "elapsed_minus_schedule_min", "scheduled_departure_pacific_hour", "Flights",
               "TotalAddGTime", "LongestAddGTime", "DivActualElapsedTime", "DivArrDelay", "DivDistance"}
SIGNED_BTS = {"DepDelay", "ArrDelay", "elapsed_minus_schedule_min", "DivArrDelay"}
UPPER = {"Origin", "Dest", "Orig", "EstOrig", "EstDest", "origin", "destination", "estimated_origin",
         "estimated_destination", "AcId", "callsign", "AcType", "aircraft_type", "station", "icao",
         "iata", "Reporting_Airline", "IATA_CODE_Reporting_Airline", "Tail_Number", "EvType", "ObjClass"}
KEYS = {"rd_records": ["sherlock_flight_id"], "flight_headers": ["flight_id"],
        "flights": ["flight_key"], "launches": ["launch_id"], "airports": ["iata"],
        "weather_observations": ["station", "observed_utc"], "fuel_prices": ["date"]}
NOTES = ["Input raw and processed files are retained.",
         "Exact duplicate removal is within each selected Parquet file; records from different filesets are not merged.",
         "Same-timestamp track hits with different sources or other different fields remain separate.",
         "EV zero-valued state/distance fields and negative values are retained unless a documented rule applies; event-field semantics vary by EvType.",
         "EV tEv and aEv units/basis are not inferred; no new absolute event timestamp or EV altitude conversion is introduced.",
         "Track duration is surveillance coverage, not complete-flight airtime.",
         "No missing flights, weather, closure periods, or launch times are imputed.",
         "Outputs are not globally sorted; order tracks by flight_id and timestamp_utc before trajectory analysis.",
         "Launch NET is not independently verified actual launch time; no causal impact or cost is inferred."]


def save_json(path, value):
    """Atomically write JSON-serializable value to path via a .part temporary file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_text(json.dumps(value, indent=2, default=str), encoding="utf-8")
    tmp.replace(path)


def count(mask):
    """Count True elements in a PyArrow boolean mask array, treating nulls as False."""
    return int(pc.sum(pc.cast(pc.fill_null(mask, False), pa.int64())).as_py() or 0)


def put(table, name, array):
    """Replace column name in table if present, or append it otherwise."""
    index = table.schema.get_field_index(name)
    return table.set_column(index, name, array) if index >= 0 else table.append_column(name, array)


def to_number(array, stats, name):
    """Cast array to float64, counting and nulling non-finite or unparseable entries."""
    try:
        value = pc.cast(array, pa.float64())
    except (pa.ArrowInvalid, pa.ArrowNotImplementedError):
        value = pa.array(pd.to_numeric(array.to_pandas(), errors="coerce"), type=pa.float64(), from_pandas=True)
    stats[f"invalid_numeric:{name}"] += count(pc.and_(pc.is_valid(array), pc.is_null(value)))
    nonfinite = pc.and_(pc.is_valid(value), pc.invert(pc.is_finite(value)))
    stats[f"nonfinite:{name}"] += count(nonfinite)
    return pc.if_else(pc.fill_null(nonfinite, False), pa.scalar(None, pa.float64()), value)


def to_time(array, stats, name, date_only=False):
    """Normalize array to UTC microsecond timestamps or date32 while counting invalid values."""
    if pa.types.is_timestamp(array.type):
        result = pc.cast(array, UTC)
    elif pa.types.is_date(array.type):
        return pc.cast(array, pa.date32()) if date_only else pc.cast(array, UTC)
    else:
        values = pd.to_datetime(array.to_pandas(), utc=True, errors="coerce", format="mixed")
        result = pa.array(values, type=UTC, from_pandas=True)
    stats[f"invalid_timestamp:{name}"] += count(pc.and_(pc.is_valid(array), pc.is_null(result)))
    return pc.cast(result, pa.date32()) if date_only else result


def null_if(array, mask, stats, name):
    """Replace elements where mask is True with nulls and record the replacement count in stats."""
    mask = pc.fill_null(mask, False)
    stats[name] += count(mask)
    return pc.if_else(mask, pa.scalar(None, array.type), array)


def wkb_points(longitude, latitude):
    """Build a vectorized WKB Point binary array from longitude and latitude PyArrow arrays."""
    # Vectorized WKB points, little endian, longitude then latitude; no Python loop per point.
    n = len(longitude)
    data = np.empty(n, dtype=[("endian", "u1"), ("type", "<u4"), ("x", "<f8"), ("y", "<f8")])
    data["endian"] = 1
    data["type"] = 1
    data["x"] = longitude.to_numpy(zero_copy_only=False)
    data["y"] = latitude.to_numpy(zero_copy_only=False)
    valid = pc.and_(pc.is_valid(longitude), pc.is_valid(latitude))
    offsets = np.arange(n + 1, dtype="<i4") * 21
    return pa.Array.from_buffers(pa.binary(), n, [valid.buffers()[1], pa.py_buffer(offsets), pa.py_buffer(data.tobytes())])


def airport_codes(array, mapping):
    """Map recognized airport identifiers in array to normalized IATA codes."""
    # Only recognized airport codes are mapped; flight-plan fix names remain in original fields.
    keys = pa.array(list(mapping), type=pa.string())
    values = pa.array(list(mapping.values()), type=pa.string())
    return pc.take(values, pc.index_in(array, value_set=keys))


def clean_batch(table, kind, mapping, header_ids=None):
    """Normalize strings, timestamps, numeric ranges, airport codes, and quality flags for one batch."""
    stats = Counter()
    flags = {}
    bad = pa.array(np.zeros(len(table), dtype=bool))
    # Trim exact strings; preserve NONE (including airspace traversal semantics) and unknown categorical codes.
    for field in list(table.schema):
        name, array = field.name, table[field.name].combine_chunks()
        if pa.types.is_string(field.type) or pa.types.is_large_string(field.type):
            trimmed = pc.utf8_trim_whitespace(array)
            stats[f"trimmed:{name}"] += count(pc.not_equal(array, trimmed))
            array = pc.cast(trimmed, pa.string())
            unknown = pc.match_substring_regex(array, r"^\?+$")
            missing = pc.or_(pc.equal(array, ""), unknown)
            if kind == "weather_observations":
                missing = pc.or_(missing, pc.equal(array, "M"))
                if name in TRACE_FIELDS:
                    flags[name + "_trace"] = pc.fill_null(pc.equal(array, "T"), False)
                    missing = pc.or_(missing, flags[name + "_trace"])
            array = null_if(array, missing, stats, f"placeholder_to_null:{name}")
            if name in UPPER:
                array = pc.utf8_upper(array)
            table = put(table, name, array)
        if name in TIMES or name in DATES:
            table = put(table, name, to_time(array, stats, name, name in DATES))
            continue
        numeric = ((kind == "rd_records" and name in RD_NUMERIC)
                   or (kind == "ev_records" and name in EV_NUMERIC)
                   or (kind == "weather_observations" and name in WX_NUMERIC)
                   or (kind == "flights" and (name in BTS_NUMERIC or name in {"Cancelled", "Diverted"}))
                   or name in {"latitude", "longitude", "lat", "lon", "altitude_ft", "ground_speed_knots", "jet_fuel_spot_usd_per_us_gallon"})
        if numeric or pa.types.is_floating(field.type):
            array = to_number(table[name].combine_chunks(), stats, name)
            if kind == "rd_records" and name in RD_NUMERIC:
                array = null_if(array, pc.equal(array, -9999999.0), stats, f"sentinel_to_null:{name}")
                if name == "FFXDist":
                    array = null_if(array, pc.equal(array, -99999.898), stats, f"sentinel_to_null:{name}")
                if name in RD_UNUSED_TIMES:
                    array = null_if(array, pc.equal(array, 0), stats, f"unpopulated_zero_to_null:{name}")
            table = put(table, name, array)
    # Coordinate validation is field-specific. Negative longitude, temperature, delay and altitude stay valid.
    for name, lower, upper in [("latitude", -90, 90), ("Lat", -90, 90), ("lat", -90, 90),
                               ("longitude", -180, 180), ("Lon", -180, 180), ("lon", -180, 180)]:
        if name in table.column_names:
            value = table[name].combine_chunks()
            invalid = pc.or_(pc.less(value, lower), pc.greater(value, upper))
            flags[f"quality_invalid_{name}"] = pc.fill_null(invalid, False)
            table = put(table, name, null_if(value, invalid, stats, f"out_of_range:{name}"))
    nonnegative = set()
    if kind == "flights":
        nonnegative |= BTS_NUMERIC - SIGNED_BTS
    if kind == "weather_observations":
        nonnegative |= {"sknt", "gust", "vsby", "p01i", "alti", "mslp", "peak_wind_gust", "snowdepth"} | TRACE_FIELDS
    if kind == "track_points":
        nonnegative.add("ground_speed_knots")
    if kind == "rd_records":
        nonnegative.add("Duration")
    if kind == "fuel_prices":
        nonnegative.add("jet_fuel_spot_usd_per_us_gallon")
    for name in nonnegative & set(table.column_names):
        value = table[name].combine_chunks()
        invalid = pc.less_equal(value, 0) if kind == "fuel_prices" else pc.less(value, 0)
        table = put(table, name, null_if(value, invalid, stats, f"negative_or_invalid:{name}"))
    if kind == "weather_observations":
        for name, maximum in [("relh", 100), ("drct", 360), ("peak_wind_drct", 360)]:
            if name in table.column_names:
                value = table[name].combine_chunks()
                table = put(table, name, null_if(value, pc.or_(pc.less(value, 0), pc.greater(value, maximum)), stats, f"out_of_range:{name}"))
    for name, normalized in [("Orig", "origin_iata"), ("origin", "origin_iata"),
                             ("Dest", "destination_iata"), ("destination", "destination_iata"),
                             ("EstOrig", "estimated_origin_iata"), ("estimated_origin", "estimated_origin_iata"),
                             ("EstDest", "estimated_destination_iata"), ("estimated_destination", "estimated_destination_iata")]:
        if name in table.column_names:
            normalized_value = airport_codes(table[name].combine_chunks(), mapping)
            stats[f"unmapped_airport_or_fix:{name}"] += count(pc.and_(pc.is_valid(table[name]), pc.is_null(normalized_value)))
            table = put(table, normalized, normalized_value)
    if kind == "flights":
        for name in ["Cancelled", "Diverted"]:
            value = table[name].combine_chunks()
            invalid = pc.invert(pc.is_in(value, value_set=pa.array([0., 1.])))
            value = null_if(value, pc.and_(pc.is_valid(value), invalid), stats, f"invalid_flag:{name}")
            table = put(table, name, pc.equal(value, 1))
        complete = pc.and_(pc.invert(table["Cancelled"]), pc.invert(table["Diverted"]))
        table = put(table, "completed_nondiverted", complete)
        for name in TIMES & set(table.column_names):
            if name.endswith("_derived"):
                table = put(table, name, pc.if_else(pc.fill_null(complete, False), table[name], pa.scalar(None, UTC)))
        table = put(table, "departure_time_unresolved", pc.is_null(table["scheduled_departure_utc"]))
        if {"ActualElapsedTime", "CRSElapsedTime"}.issubset(table.column_names):
            difference = pc.subtract(table["ActualElapsedTime"], table["CRSElapsedTime"])
            table = put(table, "elapsed_minus_schedule_min", pc.if_else(pc.fill_null(complete, False), difference, pa.scalar(None, pa.float64())))
    if kind == "rd_records" and {"track_start_utc", "track_stop_utc"}.issubset(table.column_names):
        duration = pc.divide(pc.cast(pc.cast(pc.subtract(table["track_stop_utc"], table["track_start_utc"]), pa.int64()), pa.float64()), 1e6)
        flags["quality_reversed_track_times"] = pc.fill_null(pc.less(duration, 0), False)
        table = put(table, "track_duration_seconds", null_if(duration, flags["quality_reversed_track_times"], stats, "reversed_track_times"))
        if "Duration" in table.column_names:
            flags["quality_duration_disagreement"] = pc.fill_null(pc.greater(pc.abs(pc.subtract(duration, table["Duration"])), 1.), False)
    id_name = "sherlock_flight_id" if kind in {"rd_records", "ev_records"} else "flight_id"
    if kind in {"rd_records", "ev_records", "flight_headers", "flight_plans", "track_points"}:
        if id_name not in table.column_names:
            raise ValueError(f"{kind} is missing {id_name}")
        missing_id = pc.is_null(table[id_name])
        bad = pc.or_(bad, missing_id)
        flags["quality_missing_flight_id"] = missing_id
        if header_ids is not None and kind != "flight_headers":
            orphan = pc.and_(pc.is_valid(table[id_name]), pc.invert(pc.is_in(table[id_name], value_set=header_ids)))
            flags["quality_missing_header_reference"] = pc.fill_null(orphan, False)
    for key in KEYS.get(kind, []):
        if key not in table.column_names:
            raise ValueError(f"{kind} is missing required key {key}")
        bad = pc.or_(bad, pc.is_null(table[key]))
    flags["quality_missing_required_key"] = bad
    if kind == "track_points":
        for name in ["timestamp_utc", "latitude", "longitude"]:
            bad = pc.or_(bad, pc.is_null(table[name]))
        flags["quality_unusable_track_point"] = bad
        geometry = wkb_points(table["longitude"].combine_chunks(), table["latitude"].combine_chunks())
        table = put(table, "geometry", geometry)
        metadata = dict(table.schema.metadata or {})
        metadata.setdefault(b"geo", json.dumps({"version":"1.1.0", "primary_column":"geometry", "columns":{"geometry":{"encoding":"WKB", "geometry_types":["Point"]}}}).encode())
        table = table.replace_schema_metadata(metadata)
    for name, flag in flags.items():
        stats[name] += count(flag)
        table = put(table, name, flag)
    return table, pc.fill_null(bad, False), stats


def literal(value):
    """Quote value as a single-quoted SQL string literal for DuckDB queries."""
    return "'" + str(value).replace("'", "''") + "'"


def ident(value):
    """Quote value as a double-quoted SQL identifier for DuckDB queries."""
    return '"' + str(value).replace('"', '""') + '"'


def partitioned_distinct(con, staged, part, work, batch_rows, bucket_rows=250_000):
    """Hash only assigns buckets; DISTINCT still compares every original column exactly."""
    file = pq.ParquetFile(staged)
    count_needed = max(8, (file.metadata.num_rows + bucket_rows - 1) // bucket_rows)
    bucket_count = 1 << (count_needed - 1).bit_length()
    names = file.schema_arrow.names
    bucket_name = "__cleaning_bucket"
    if bucket_name in names:
        raise ValueError("Source conflicts with the cleaner's temporary partition field")
    hash_columns = ", ".join(ident(name) for name in names)
    buckets = Path(work)/"buckets"
    print(f"{staged.parent.name}/{part.name}: partitioning {file.metadata.num_rows:,} rows into {bucket_count} duplicate-check buckets",flush=True)
    # Small row groups and few open output files keep partition-write buffers small.
    con.execute(f"COPY (SELECT *, hash({hash_columns}) % {bucket_count} AS {ident(bucket_name)} FROM read_parquet({literal(staged)})) TO {literal(buckets)} (FORMAT PARQUET, COMPRESSION ZSTD, PARTITION_BY ({ident(bucket_name)}), ROW_GROUP_SIZE 16384)")
    directories = sorted(p for p in buckets.iterdir() if p.is_dir())
    writer = pq.ParquetWriter(part,file.schema_arrow,compression="zstd")
    try:
        for number,directory in enumerate(directories,1):
            paths = sorted(directory.glob("*.parquet"))
            sources = "[" + ", ".join(literal(p) for p in paths) + "]"
            temporary = Path(work)/"bucket_result.parquet"
            con.execute(f"COPY (SELECT DISTINCT * FROM read_parquet({sources}, hive_partitioning=false)) TO {literal(temporary)} (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 16384)")
            for batch in pq.ParquetFile(temporary).iter_batches(batch_size=batch_rows):
                table = pa.Table.from_batches([batch]).cast(file.schema_arrow)
                writer.write_table(table)
            temporary.unlink()
            for path in paths: path.unlink()
            directory.rmdir()
            if number % 16 == 0 or number == len(directories):
                print(f"{staged.parent.name}/{part.name}: duplicate-check buckets {number}/{len(directories)}",flush=True)
    finally:
        writer.close()


def finish_parquet(staged, target, mode, memory_gb, threads, batch_rows, metadata, kind,
                   partition_threshold=2_000_000, bucket_rows=250_000):
    """Finalize a normalized Parquet file with optional deduplication, key-conflict check, and GeoParquet metadata check."""
    with tempfile.TemporaryDirectory(prefix=f"spill_{target.stem}_", dir=target.parent) as spill:
        con = duckdb.connect(config={"memory_limit":f"{memory_gb}GB", "threads":threads,
                                     "temp_directory":spill, "preserve_insertion_order":False,
                                     "partitioned_write_max_open_files":8,
                                     "autoinstall_known_extensions":False, "autoload_known_extensions":False})
        try:
            con.execute("SET enable_progress_bar=false")
            query = f"SELECT {'DISTINCT ' if mode == 'full' else ''}* FROM read_parquet({literal(staged)})"
            part = target.with_suffix(".parquet.part")
            kv = {"cleaning_version":VERSION}
            if b"geo" in metadata:
                kv["geo"] = metadata[b"geo"].decode()
            sql_metadata = ", ".join(f"{ident(k)}: {literal(v)}" for k,v in kv.items())
            if mode == "full" and pq.ParquetFile(staged).metadata.num_rows >= partition_threshold:
                partitioned_distinct(con,staged,part,spill,batch_rows,bucket_rows)
            else:
                con.execute(f"COPY ({query}) TO {literal(part)} (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE {min(batch_rows,16384)}, KV_METADATA {{{sql_metadata}}})")
            keys = [k for k in KEYS.get(kind, []) if k in pq.ParquetFile(part).schema_arrow.names]
            conflicts = 0
            if keys:
                grouping = ", ".join(ident(k) for k in keys)
                conflicts = con.execute(f"SELECT count(*) FROM (SELECT {grouping} FROM read_parquet({literal(part)}) GROUP BY {grouping} HAVING count(*) > 1)").fetchone()[0]
            rows = pq.ParquetFile(part).metadata.num_rows
            if b"geo" in metadata and pq.ParquetFile(part).schema_arrow.metadata.get(b"geo") != metadata[b"geo"]:
                raise ValueError("GeoParquet metadata did not survive deduplication")
            part.replace(target)
            return rows, int(conflicts)
        finally:
            con.close()


def profile(source, options):
    """Compute input size, mtime, row count, schema hash, and cleaning-option fingerprint for source."""
    info = source.stat()
    f = pq.ParquetFile(source)
    return {"source":str(source.resolve()), "bytes":info.st_size, "mtime_ns":info.st_mtime_ns,
            "rows":f.metadata.num_rows, "schema_sha256":hashlib.sha256(f.schema_arrow.serialize().to_pybytes()).hexdigest(),
            "version":VERSION, "mode":options["mode"], "airport_mapping_sha256":options["mapping_hash"]}


def cached_output(job, options):
    """Return cached quality metadata if the cleaned output and sidecar match current input profiles."""
    source,target = Path(job["source"]),Path(job["target"])
    quality = target.with_suffix(".quality.json")
    if not quality.is_file() or not target.is_file() or options["refresh"]:
        return None
    try:
        expected = profile(source,options)
        if job.get("header_source"):
            expected["header_reference"] = profile(Path(job["header_source"]),options)
        result = json.loads(quality.read_text())
        if (result.get("input_profile")==expected and result.get("bytes")==target.stat().st_size
                and pq.ParquetFile(target).metadata.num_rows==result.get("output_rows")):
            return {**result,"cache_used":True}
    except (ValueError,OSError,pa.ArrowInvalid):
        pass
    return None


def normalization_checkpoint(path, staged, quarantined, expected, refresh):
    """Load and validate an existing normalization checkpoint and staged/quarantine Parquet files."""
    if refresh or not path.is_file() or not staged.is_file():
        return None
    try:
        item=json.loads(path.read_text())
        if (item["input_profile"] != expected or item["staged_bytes"] != staged.stat().st_size
                or pq.ParquetFile(staged).metadata.num_rows != item["retained_rows"]
                or item["input_rows"] != item["retained_rows"]+item["quarantined_rows"]):
            return None
        if item["quarantined_rows"] and (not quarantined.is_file()
                or pq.ParquetFile(quarantined).metadata.num_rows != item["quarantined_rows"]):
            return None
        return item
    except (KeyError,ValueError,OSError,pa.ArrowInvalid):
        return None


def clean_file(job, options):
    """Normalize, validate, quarantine bad rows, and deduplicate one Parquet table into target."""
    started = time.monotonic()
    source, target = Path(job["source"]), Path(job["target"])
    target.parent.mkdir(parents=True, exist_ok=True)
    quality_path = target.with_suffix(".quality.json")
    expected = profile(source, options)
    if job.get("header_source"):
        expected["header_reference"] = profile(Path(job["header_source"]), options)
    previous = cached_output(job,options)
    if previous: return previous
    pa.set_cpu_count(options["arrow_threads"])
    pa.set_io_thread_count(options["arrow_threads"])
    reference = job.get("header_source")
    header_ids = pc.utf8_trim_whitespace(pq.read_table(reference, columns=["flight_id"])["flight_id"].combine_chunks()) if reference else None
    file = pq.ParquetFile(source)
    counters, missing = Counter(), Counter()
    before, rejected = 0, 0
    quarantine_path = target.with_suffix(".quarantine.parquet")
    staged = target.with_suffix(".normalized.part")
    quarantined = target.with_suffix(".quarantine.part")
    checkpoint_path = target.with_suffix(".normalization.json")
    checkpoint = normalization_checkpoint(checkpoint_path,staged,quarantined,expected,options["refresh"])
    writer = quarantine_writer = None
    seen = 0
    normalization_ready = committed = False
    if checkpoint:
        counters = Counter(checkpoint["changes_and_flags"])
        missing = Counter(checkpoint["null_counts"])
        before,rejected,seen = checkpoint["retained_rows"],checkpoint["quarantined_rows"],checkpoint["input_rows"]
        normalization_ready = True
        print(f"{job['id']}: reusing completed normalization checkpoint ({before:,} retained rows)",flush=True)
    next_progress = 1_000_000
    try:
        batches = () if checkpoint else file.iter_batches(batch_size=options["batch_rows"], use_threads=True)
        for batch in batches:
            original = pa.Table.from_batches([batch])
            cleaned, bad, changed = clean_batch(original, job["kind"], options["mapping"], header_ids)
            counters.update(changed)
            if writer is None:
                writer = pq.ParquetWriter(staged, cleaned.schema, compression="zstd")
            if count(bad):
                raw_bad = original.filter(bad)
                raw_bad = raw_bad.append_column("cleaning_source_row", pc.filter(pa.array(np.arange(seen, seen+len(original), dtype="int64")), bad))
                reasons = cleaned.select([n for n in cleaned.column_names if n.startswith("quality_")]).filter(bad)
                for name in reasons.column_names:
                    raw_bad = raw_bad.append_column("cleaning_"+name, reasons[name])
                if quarantine_writer is None:
                    quarantine_writer = pq.ParquetWriter(quarantined, raw_bad.schema, compression="zstd")
                quarantine_writer.write_table(raw_bad)
                rejected += raw_bad.num_rows
            good = cleaned.filter(pc.invert(bad))
            writer.write_table(good)
            before += good.num_rows
            missing.update({name:good[name].null_count for name in good.column_names})
            seen += original.num_rows
            if seen >= next_progress:
                print(f"{job['id']}: normalized {seen:,}/{file.metadata.num_rows:,} rows", flush=True)
                next_progress = seen + 1_000_000
        if writer is None and not checkpoint:
            empty = pa.Table.from_batches([], schema=file.schema_arrow)
            cleaned, _, _ = clean_batch(empty, job["kind"], options["mapping"], header_ids)
            writer = pq.ParquetWriter(staged, cleaned.schema, compression="zstd")
            writer.write_table(cleaned)
        if writer: writer.close(); writer = None
        if quarantine_writer:
            quarantine_writer.close(); quarantine_writer = None
        if not checkpoint:
            if seen != file.metadata.num_rows or seen != before+rejected or pq.ParquetFile(staged).metadata.num_rows != before:
                raise ValueError("Normalization row accounting failed")
            save_json(checkpoint_path,{"input_profile":expected,"staged_bytes":staged.stat().st_size,
                                      "input_rows":seen,"retained_rows":before,"quarantined_rows":rejected,
                                      "changes_and_flags":dict(counters),"null_counts":dict(missing)})
            normalization_ready = True
        metadata = pq.ParquetFile(staged).schema_arrow.metadata or {}
        print(f"{job['id']}: {'removing identical rows' if options['mode']=='full' else 'writing cleaned copy'} ({before:,} retained rows)", flush=True)
        rows, conflicts = finish_parquet(staged, target, options["mode"], options["memory_gb"], options["arrow_threads"], options["batch_rows"], metadata, job["kind"],
                                         options.get("partition_threshold",2_000_000),options.get("bucket_rows",250_000))
        if seen != file.metadata.num_rows or seen != before + rejected:
            raise ValueError("Input/retained/quarantine row accounting failed")
        if rows > before:
            raise ValueError("Output has more rows than the cleaned input")
        if rejected:
            if pq.ParquetFile(quarantined).metadata.num_rows != rejected:
                raise ValueError("Quarantine row count mismatch")
            quarantined.replace(quarantine_path)
        else:
            quarantine_path.unlink(missing_ok=True)
        warnings = conflicts > 0 or any(v for k,v in counters.items() if k.startswith(
            ("quality_", "invalid_numeric:", "invalid_timestamp:", "out_of_range:", "negative_or_invalid:", "nonfinite:")))
        result = {"id":job["id"], "kind":job["kind"], "source":str(source), "output":str(target),
                  "execution_version":EXECUTION_VERSION,"normalization_cache_used":bool(checkpoint),
                  "status":"complete_with_warnings" if warnings else "complete", "input_profile":expected,
                  "input_rows":seen, "retained_before_deduplication":before, "output_rows":rows,
                  "quarantined_rows":rejected, "quarantine_file":str(quarantine_path) if rejected else None,
                  "exact_duplicate_rows_removed":before-rows, "duplicate_key_groups_remaining":conflicts,
                  "changes_and_flags":{k:v for k,v in counters.items() if v},
                  "null_counts_before_deduplication":dict(missing),
                  "reference_check":"matched against paired IFF headers" if reference else "not available or not applicable",
                  "bytes":target.stat().st_size, "elapsed_seconds":round(time.monotonic()-started,2)}
        save_json(quality_path, result)
        committed = True
        return result
    finally:
        if writer: writer.close()
        if quarantine_writer: quarantine_writer.close()
        if committed or not normalization_ready:
            staged.unlink(missing_ok=True)
            quarantined.unlink(missing_ok=True)
            checkpoint_path.unlink(missing_ok=True)
        target.with_suffix(".parquet.part").unlink(missing_ok=True)


def inventory(args):
    """Discover matching non-Sherlock and Sherlock Parquet inputs and build cleaning jobs and airport map."""
    root = args.project.resolve()
    report = {"source_reports":{}, "coverage_gaps":[], "notes":NOTES, "sources":args.sources}
    jobs = []
    nonrun = None
    if "non-sherlock" in args.sources:
        if args.non_sherlock_run:
            nonrun = args.non_sherlock_run.resolve()
        else:
            candidates = []
            for path in (root/"data").rglob("coverage_report.json"):
                source = json.loads(path.read_text())
                if (source.get("start_pacific") == args.month+"-01" and source.get("end_pacific") == args.end.isoformat()
                        and sorted(source.get("airports", [])) == sorted(args.airports)):
                    if (path.parent/"flights.parquet").is_file():
                        candidates.append(path.parent)
            if candidates:
                nonrun = max(candidates, key=lambda p:p.name)
        if nonrun and (nonrun/"coverage_report.json").is_file():
            source = json.loads((nonrun/"coverage_report.json").read_text())
            if source.get("start_pacific") != args.month+"-01" or source.get("end_pacific") != args.end.isoformat():
                raise ValueError("The non-Sherlock run does not match --month")
            if sorted(source.get("airports", [])) != sorted(args.airports):
                raise ValueError("The collected airport list does not match --airports")
            report["source_reports"]["non_sherlock"] = source
            for name, status in source.get("sources", {}).items():
                if status.get("status") != "complete":
                    report["coverage_gaps"].append({"source":name, "details":status})
            for path in sorted(nonrun.glob("*.parquet")):
                if path.stem in {"weather_daily", "route_day_panel"}:
                    continue  # These are rebuilt from cleaned parents below.
                jobs.append({"id":"non_sherlock/"+path.stem, "kind":path.stem,
                             "source":str(path.resolve()), "target":str(args.out/"non_sherlock"/path.name)})
        else:
            report["coverage_gaps"].append({"source":"non_sherlock", "details":"No matching collected run found"})
    if "sherlock" in args.sources:
        month = (getattr(args,"sherlock_months_root",None) or root/"sherlock_months")/args.month
        path = month/"month_report.json"
        if path.is_file():
            source = json.loads(path.read_text())
            report["source_reports"]["sherlock"] = source
            report["previous_importer_quarantined_rows"] = sum(j.get("quarantined_rows",0) for j in source.get("jobs", {}).values())
            for name in source.get("requested_jobs", list(source.get("jobs", {}))):
                item = source.get("jobs", {}).get(name, {})
                if item.get("status") not in {"complete", "complete_with_quarantine"}:
                    report["coverage_gaps"].append({"source":"sherlock", "job":name, "details":item.get("status","not_started")})
                    continue
                for entry in item.get("outputs", []):
                    path = Path(entry["path"])
                    if path.suffix == ".parquet":
                        path = path.resolve()
                        relative = path.relative_to((month/"processed").resolve())
                        jobs.append({"id":"sherlock/"+relative.as_posix(), "kind":path.stem,
                                     "source":str(path), "target":str(args.out/"sherlock"/relative)})
        else:
            report["coverage_gaps"].append({"source":"sherlock", "details":"No month_report.json found"})
    mapping = {"LAX":"LAX", "KLAX":"LAX", "SFO":"SFO", "KSFO":"SFO",
               "SEA":"SEA", "KSEA":"SEA", "SAN":"SAN", "KSAN":"SAN"}
    if nonrun and (nonrun/"airports.parquet").is_file():
        airports = pq.read_table(nonrun/"airports.parquet", columns=["iata","icao"]).to_pandas()
        for row in airports.itertuples(index=False):
            if isinstance(row.iata,str) and row.iata.strip():
                code = row.iata.strip().upper()
                mapping[code] = code
                if isinstance(row.icao,str) and row.icao.strip(): mapping[row.icao.strip().upper()] = code
    headers = {Path(j["source"]).parent.parent.name:j["source"] for j in jobs if j["kind"]=="flight_headers"}
    for job in jobs:
        if job["id"].startswith("sherlock/") and job["kind"] != "flight_headers":
            job["header_source"] = headers.get(Path(job["source"]).parent.parent.name)
        if not Path(job["source"]).is_file():
            raise ValueError(f"Listed source file is missing: {job['source']}")
        if Path(job["target"]).resolve() == Path(job["source"]).resolve():
            raise ValueError("Cleaned output cannot replace an input file")
    report["non_sherlock_run"] = str(nonrun) if nonrun else None
    if nonrun:
        destination = args.out/"non_sherlock"
        destination.mkdir(parents=True,exist_ok=True)
        for name in ["source_manifest.json", "fuel_source.json", "coverage_report.json"]:
            if (nonrun/name).is_file(): shutil.copy2(nonrun/name,destination/name)
    return jobs, mapping, report


def write_summary(frame, path):
    """Atomically write a pandas summary DataFrame to a ZSTD Parquet file with row-count validation."""
    table = pa.Table.from_pandas(frame,preserve_index=False)
    if "pacific_date" in table.column_names:
        table = put(table,"pacific_date",to_time(table["pacific_date"].combine_chunks(),Counter(),"pacific_date",True))
    partial = path.with_suffix(".parquet.part")
    try:
        pq.write_table(table,partial,compression="zstd")
        if pq.ParquetFile(partial).metadata.num_rows != len(frame):
            raise ValueError("Summary row count validation failed")
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)


def rebuild_summaries(args, results):
    """Recompute summary tables from successfully cleaned parents, rather than reusing old means."""
    import collect
    directory = args.out/"non_sherlock"
    ready = {Path(r["output"]).stem for r in results if r.get("status","").startswith("complete") and r["id"].startswith("non_sherlock/")}
    stats = []
    with tempfile.TemporaryDirectory(prefix="summaries_", dir=args.out) as temporary:
        work = Path(temporary)
        weather_ready = "weather_observations" in ready
        if weather_ready:
            weather = pq.read_table(directory/"weather_observations.parquet", columns=["station","observed_utc","tmpf","sknt","gust","vsby"]).to_pandas()
            weather["pacific_date"] = weather.observed_utc.dt.tz_convert("America/Los_Angeles").dt.strftime("%Y-%m-%d")
            daily = weather.groupby(["station","pacific_date"]).agg(
                weather_observation_count=("observed_utc","size"), temp_f_mean=("tmpf","mean"),
                wind_knots_mean=("sknt","mean"), wind_knots_max=("sknt","max"),
                gust_knots_max=("gust","max"), visibility_miles_min=("vsby","min"),
                wind_valid_count=("sknt","count"), visibility_valid_count=("vsby","count")).reset_index()
            stations = args.airports
            grid = pd.MultiIndex.from_product([stations,pd.date_range(args.month+"-01",args.end).strftime("%Y-%m-%d")],names=["station","pacific_date"]).to_frame(index=False)
            daily = grid.merge(daily,how="left",on=["station","pacific_date"])
            daily["weather_observation_count"] = daily.weather_observation_count.fillna(0).astype(int)
            collect.write_csv(work/"weather_daily.csv",daily)
            output = directory/"weather_daily.parquet"
            write_summary(daily,output)
            stats.append({"table":"weather_daily", "rows":len(daily), "output":str(output),
                          "derived_from":"cleaned weather_observations", "days_without_observations":int(daily.weather_observation_count.eq(0).sum())})
        if "flights" in ready:
            r = next(r for r in results if r["id"]=="non_sherlock/flights")
            if r.get("duplicate_key_groups_remaining"):
                raise ValueError("Conflicting BTS flight keys remain; resolve them before aggregating")
            columns = ["flight_key","Cancelled","Diverted","completed_nondiverted","departure_time_unresolved",
                       "AirTime","ActualElapsedTime","CRSElapsedTime","ArrDelay","scheduled_departure_pacific_date",
                       "Origin","Dest","Reporting_Airline"]
            flights = pq.read_table(directory/"flights.parquet",columns=columns).to_pandas()
            # Unknown cancellation/diversion flags must not be treated as completed flights.
            flights["completed_nondiverted"] = flights.completed_nondiverted.fillna(False)
            collect.write_csv(work/"flights.csv",flights)
            launches = pq.read_table(directory/"launches.parquet").to_pandas() if "launches" in ready else None
            if launches is not None:
                launches["net_pacific_date"] = launches.net_pacific_date.astype("string")
            processing = collect.build_panel(work,launches,weather_ready)
            panel = pd.read_csv(work/"route_day_panel.csv",dtype={"Origin":"string","Dest":"string","Reporting_Airline":"string"})
            output = directory/"route_day_panel.parquet"
            write_summary(panel,output)
            stats.append({"table":"route_day_panel", "rows":len(panel), "output":str(output),
                          "derived_from":"cleaned flights, launch calendar and airport weather", "processing":processing})
    return stats


def clear_stale_spills(jobs):
    """Called only while holding the output-directory lock, before starting any workers."""
    for parent in {Path(j["target"]).parent for j in jobs}:
        if not parent.is_dir(): continue
        stems = {Path(j["target"]).stem for j in jobs if Path(j["target"]).parent==parent}
        for directory in parent.glob("spill_*"):
            if directory.is_symlink() or not directory.is_dir(): continue
            legacy = re.fullmatch(r"spill_[a-z0-9_]{8}",directory.name)
            owned = any(re.fullmatch("spill_"+re.escape(stem)+r"_[a-z0-9_]{8}",directory.name) for stem in stems)
            if legacy or owned:
                shutil.rmtree(directory)
                print(f"Removed leftover cleaner spill directory: {directory.name}",flush=True)


def record_result(job,result,report,results,report_path):
    """Record a completed or failed cleaning result in report and persist cleaning_report.json."""
    report["files"][job["id"]] = result
    if result["status"].startswith("complete"):
        results.append(result)
        print(f"[{len(report['files'])}/{len(report['requested_files'])}] {job['id']}: {result['status']}; {result['output_rows']:,} rows; {result['quarantined_rows']:,} quarantined; {result['exact_duplicate_rows_removed']:,} identical rows removed{' (cached)' if result.get('cache_used') else ''}",flush=True)
    else:
        print(f"FAILED: {job['id']}: {result.get('error','unknown error')}",flush=True)
    save_json(report_path,report)


def run_phase(jobs,options,workers,report,results,report_path):
    """Run uncached cleaning jobs in a spawned worker pool and report whether the pool broke."""
    uncached = []
    for job in jobs:
        ready = cached_output(job,options)
        if ready:
            record_result(job,ready,report,results,report_path)
        else:
            uncached.append(job)
    if not uncached: return False
    pending = {}
    iterator = iter(uncached)
    broken = False
    with ProcessPoolExecutor(max_workers=workers,mp_context=multiprocessing.get_context("spawn")) as pool:
        def fill():
            """Submit queued cleaning jobs up to the worker limit until exhausted or the pool breaks."""
            nonlocal broken
            while len(pending)<workers:
                try: job=next(iterator)
                except StopIteration: return
                try:
                    future=pool.submit(clean_file,job,options)
                except BrokenProcessPool:
                    broken=True
                    record_result(job,{"id":job["id"],"status":"not_started","source":job["source"],
                                       "error":"Worker pool exited before this task could be submitted."},report,results,report_path)
                    return
                pending[future] = job
        fill()
        while pending:
            done,_ = wait(pending,return_when=FIRST_COMPLETED)
            for future in done:
                job=pending.pop(future)
                try:
                    result=future.result()
                except BrokenProcessPool:
                    result=cached_output(job,options) or {"id":job["id"],"status":"failed","source":job["source"],
                            "error":"Worker exited abruptly. Check kernel logs for OOM/segfault; completed output and normalization checkpoints are retained."}
                    broken=True
                except Exception as exc:
                    result={"id":job["id"],"status":"failed","error":str(exc),"source":job["source"]}
                record_result(job,result,report,results,report_path)
            if broken:
                for future,job in pending.items():
                    result=cached_output(job,options) or {"id":job["id"],"status":"failed","source":job["source"],
                           "error":"Active task stopped when the worker pool broke; source file validity is not determined by this error."}
                    record_result(job,result,report,results,report_path)
                    future.cancel()
                break
            fill()
    return broken


def main(argv=None):
    """Parse CLI arguments, acquire cleaning.lock, run cleaning phases, and rebuild summary tables."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month",required=True)
    parser.add_argument("--project",type=Path,default=Path.cwd())
    parser.add_argument("--out",type=Path)
    parser.add_argument("--non-sherlock-run",type=Path)
    parser.add_argument("--sherlock-months-root",type=Path,help="Explicit raw/processed month-report root; default PROJECT/sherlock_months")
    parser.add_argument("--sources",nargs="+",choices=["sherlock","non-sherlock"],default=["sherlock","non-sherlock"])
    parser.add_argument("--airports",nargs="+",default=["LAX","SFO","SEA","SAN"])
    parser.add_argument("--workers",type=int,default=2,help="Small-table workers (capped at 2); large files always run one at a time")
    parser.add_argument("--arrow-threads",type=int,default=1)
    parser.add_argument("--memory-gb",type=int,default=2,help="DuckDB memory budget per worker; additional Python/Arrow memory is used")
    parser.add_argument("--batch-rows",type=int,default=100000)
    parser.add_argument("--mode",choices=["full","quick"],default="full",help="full also removes identical cleaned rows within each file; quick skips removal")
    parser.add_argument("--refresh",action="store_true",help="Reclean unchanged source files instead of reusing validated outputs")
    args = parser.parse_args(argv)
    try:
        first = date.fromisoformat(args.month+"-01")
        if first.strftime("%Y-%m") != args.month: raise ValueError()
    except ValueError:
        parser.error("Use --month YYYY-MM")
    args.end = first.replace(day=calendar.monthrange(first.year,first.month)[1])
    if min(args.workers,args.arrow_threads,args.memory_gb,args.batch_rows)<1 or args.batch_rows>1_000_000:
        parser.error("Workers/threads/memory/batch size must be positive; batch size must be <= 1000000")
    args.out = (args.out or args.project/"cleaned"/args.month).resolve()
    args.out.mkdir(parents=True,exist_ok=True)
    lock = args.out/"cleaning.lock"
    try:
        lock_file = lock.open("x")
    except FileExistsError:
        try:
            pid = int(json.loads(lock.read_text())["pid"])
            if pid < 1: raise ValueError()
        except (ValueError, KeyError, TypeError):
            parser.error(f"Unrecognized cleaning lock: {lock}. Verify no cleaner is running before removing it.")
        try:
            os.kill(pid,0)
        except ProcessLookupError:
            lock.unlink()
            lock_file = lock.open("x")
        except PermissionError:
            parser.error(f"An active process owns the cleaning lock: PID {pid}")
        else:
            parser.error(f"A cleaner is already running: PID {pid}; lock: {lock}")
    lock_file.write(json.dumps({"pid":os.getpid()}))
    lock_file.close()
    report_path = args.out/"cleaning_report.json"
    report = {"version":VERSION,"execution_version":EXECUTION_VERSION,"month":args.month,"status":"running","started_utc":datetime.now(timezone.utc).isoformat(),"files":{},"mode":args.mode}
    try:
        jobs, mapping, information = inventory(args)
        report.update(information)
        report["requested_files"] = [j["id"] for j in jobs]
        if not jobs:
            raise ValueError("No completed Parquet source files were found")
        options = {"batch_rows":args.batch_rows,"arrow_threads":args.arrow_threads,"memory_gb":args.memory_gb,
                   "mode":args.mode,"refresh":args.refresh,"mapping":mapping,
                   "mapping_hash":hashlib.sha256(json.dumps(mapping,sort_keys=True).encode()).hexdigest()}
        save_json(report_path,report)
        workers=min(args.workers,2)
        print(f"Cleaning {len(jobs)} source tables: {workers} small-table workers, one large-file worker; output: {args.out}",flush=True)
        clear_stale_spills(jobs)
        results = []
        large=[j for j in jobs if j["kind"]=="track_points" or Path(j["source"]).stat().st_size>=1024**3]
        large_ids={j["id"] for j in large}
        small=[j for j in jobs if j["id"] not in large_ids]
        broken=False
        for phase,phase_workers in [(small,workers),(large,1)]:
            if run_phase(phase,options,phase_workers,report,results,report_path):
                broken=True
                print("Worker exit detected; stopping new submissions and retaining completed work.",flush=True)
                break
        if broken:
            for job in jobs:
                report["files"].setdefault(job["id"],{"id":job["id"],"status":"not_started","source":job["source"],
                              "error":"Not submitted after the worker exit; this is not a file parsing failure."})
        if "non-sherlock" in args.sources:
            try:
                print("Rebuilding summaries from cleaned tables...",flush=True)
                report["rebuilt_summaries"] = rebuild_summaries(args,results)
            except Exception as exc:
                report["summary_error"] = str(exc)
        failed = [v for v in report["files"].values() if not v["status"].startswith("complete")]
        report["status"] = "cleaning_failed" if failed or report.get("summary_error") else "cleaning_complete_with_coverage_gaps" if report["coverage_gaps"] else "cleaning_complete"
        report["total_input_rows"] = sum(r.get("input_rows",0) for r in results)
        report["total_output_rows"] = sum(r.get("output_rows",0) for r in results)
        report["quarantined_rows"] = sum(r.get("quarantined_rows",0) for r in results)
        report["exact_duplicate_rows_removed"] = sum(r.get("exact_duplicate_rows_removed",0) for r in results)
        report["files_with_quality_warnings"] = [r["id"] for r in results if r.get("status")=="complete_with_warnings"]
        report["finished_utc"] = datetime.now(timezone.utc).isoformat()
        save_json(report_path,report)
        print(f"\nStatus: {report['status']}\nReport: {report_path}")
        print(f"Originals retained. {report['quarantined_rows']:,} rows quarantined; {report['exact_duplicate_rows_removed']:,} identical rows removed.")
        return 2 if failed or report.get("summary_error") else 3 if report["coverage_gaps"] else 0
    except BaseException as exc:
        report.update(status="interrupted" if isinstance(exc,KeyboardInterrupt) else "cleaning_failed",error=str(exc))
        save_json(report_path,report)
        raise
    finally:
        lock.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
