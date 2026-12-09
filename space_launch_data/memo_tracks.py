"""Measure explicitly selected observed tracks without loading a month into RAM."""
from pathlib import Path
import tempfile

import duckdb
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from pyproj import Geod

from memo_common import (finite_number, fresh_output, identity, is_true, manifest, read_table,
                         require_columns, utc, write_json)

GEOD = Geod(ellps="WGS84")
COHORT_COLUMNS = ["window_id", "flight_id", "physical_flight_id", "origin", "destination",
                  "aircraft_category", "measurement_scope", "scope_id", "scope_reviewed",
                  "cohort_reviewed", "timing_aligned", "reference_time_utc", "source",
                  "direct_time_min", "direct_time_reviewed"]
TRACK_COLUMNS = ["flight_id", "timestamp_utc", "longitude", "latitude", "category"]


def segment_data(frame, max_gap_seconds=120, max_speed_knots=750):
    """Normalize observed hits and expose consecutive-segment quality evidence."""
    f = frame.copy()
    for col in ["longitude", "latitude", "category"]:
        f[col] = pd.to_numeric(f[col], errors="coerce")
    f["timestamp_utc"] = pd.to_datetime(f.timestamp_utc, utc=True, errors="coerce")
    valid = (f.longitude.between(-180, 180) & f.latitude.between(-90, 90) &
             f.timestamp_utc.notna() & f.category.isin([1, 4]))
    invalid = int((~valid).sum())
    f = f[valid].sort_values("timestamp_utc")
    duplicates = int(f.duplicated(["timestamp_utc", "longitude", "latitude"]).sum())
    f = f.drop_duplicates(["timestamp_utc", "longitude", "latitude"])
    conflicts = int(f.timestamp_utc.duplicated(keep=False).sum())
    f = f.drop_duplicates("timestamp_utc")
    dt = np.diff(f.timestamp_utc.dt.as_unit("ns").astype("int64").to_numpy(dtype=float)) / 1e9
    lon, lat = f.longitude.to_numpy(), f.latitude.to_numpy()
    _, _, meters = GEOD.inv(lon[:-1], lat[:-1], lon[1:], lat[1:])
    km = meters / 1000
    speed = np.divide(km / 1.852 * 3600, dt, out=np.full(len(dt), np.inf), where=dt > 0)
    good = (dt > 0) & (dt <= max_gap_seconds) & (speed <= max_speed_knots)
    return f, invalid, duplicates, conflicts, dt, km, speed, good


def track_metrics(frame, max_gap_seconds=120, max_speed_knots=750):
    """Reject whole-scope distance for gaps, invalid hits, jumps or time conflicts."""
    f, invalid, duplicates, conflicts, dt, km, speed, good = segment_data(
        frame, max_gap_seconds, max_speed_knots)
    lon, lat = f.longitude.to_numpy(), f.latitude.to_numpy()
    usable = len(f) >= 3 and invalid == 0 and conflicts == 0 and bool(good.all())
    result = dict(track_quality_ok=usable, points=len(f), invalid_rows=invalid,
                  conflicting_timestamp_rows=conflicts, duplicates_removed=duplicates,
                  rejected_segments=int((~good).sum()),
                  distance_km=float(km.sum()) if usable else None,
                  valid_segment_distance_km=float(km[good].sum()),
                  observed_span_min=float(dt.sum() / 60) if len(dt) else None)
    for label, position in [("start", 0), ("end", -1)]:
        result[label + "_longitude"] = float(lon[position]) if len(f) else None
        result[label + "_latitude"] = float(lat[position]) if len(f) else None
    return result


def validate_cohort(cohort):
    """Validate required columns, nonempty fields, unique window/flight keys, valid scopes, and UTC reference times."""
    require_columns(cohort, COHORT_COLUMNS, "cohort")
    if cohort.empty:
        raise ValueError("Cohort is empty; supply reviewed flight/window membership")
    for c in COHORT_COLUMNS[:8] + ["reference_time_utc", "source"]:
        if cohort[c].fillna("").astype(str).str.strip().eq("").any():
            raise ValueError(f"Cohort requires nonempty {c}")
    if cohort.duplicated(["window_id", "physical_flight_id"]).any():
        raise ValueError("A physical flight may appear only once within a window")
    if cohort.duplicated(["window_id", "flight_id"]).any():
        raise ValueError("A scoped track ID may appear only once within a window")
    if (cohort.groupby("flight_id").physical_flight_id.nunique() > 1).any():
        raise ValueError("One scoped track cannot represent multiple physical flights")
    if not cohort.measurement_scope.isin(["full_flight", "common_segment"]).all():
        raise ValueError("measurement_scope must be full_flight or common_segment")
    for value in cohort.reference_time_utc:
        utc(value)
    return cohort


def validated_paths(tracks, max_gap_seconds, max_speed_knots):
    """Validate distinct explicit track Parquet paths, positive finite QC thresholds, and canonical UTC schemas."""
    paths = [Path(p).resolve() for p in tracks]
    if not paths or len(set(paths)) != len(paths):
        raise ValueError("Supply distinct explicit track Parquet paths")
    finite_number(max_gap_seconds, "max_gap_seconds", minimum=0)
    finite_number(max_speed_knots, "max_speed_knots", minimum=0)
    if max_gap_seconds == 0 or max_speed_knots == 0:
        raise ValueError("Gap and speed limits must be positive")
    for path in paths:
        schema = pq.read_schema(path)
        if not set(TRACK_COLUMNS) <= set(schema.names):
            raise ValueError(f"{path}: canonical observed track columns required")
        t = schema.field("timestamp_utc").type
        if not pa.types.is_timestamp(t) or t.tz != "UTC":
            raise ValueError("Use canonical cleaned UTC timestamp columns")
    return paths


def measure_selected(paths, ids, out, max_gap_seconds, max_speed_knots, on_track=None):
    """Measure raw observed scopes; ids=None processes all supplied tracks."""
    records = []
    with tempfile.TemporaryDirectory(prefix="track-sort-", dir=out) as scratch:
        db = duckdb.connect(str(Path(scratch) / "tracks.duckdb"))
        try:
            db.execute("SET memory_limit='1GB'")
            db.execute("SET temp_directory=?", [str(Path(scratch) / "spill")])
            join = ""
            if ids is not None:
                db.register("needed", pd.DataFrame({"flight_id": sorted(set(ids))}))
                join = "JOIN needed n USING(flight_id)"
            cursor = db.execute("""SELECT t.flight_id, t.timestamp_utc, t.longitude,
                t.latitude, t.category FROM read_parquet(?, union_by_name=true) t
                """ + join + " ORDER BY t.flight_id, t.timestamp_utc",
                [[str(p) for p in paths]])
            current, rows = None, []
            def save(fid, values):
                """Compute metrics for one grouped track via `on_track` or `track_metrics` and append to `records`."""
                frame = pd.DataFrame(values, columns=TRACK_COLUMNS)
                result = on_track(fid, frame) if on_track else track_metrics(frame, max_gap_seconds, max_speed_knots)
                records.append(dict(flight_id=fid, **result))
                if len(records) % 1000 == 0:
                    print(f"Measured {len(records):,} scoped tracks", flush=True)
            while batch := cursor.fetchmany(50000):
                for row in batch:
                    if current is not None and current != row[0]:
                        save(current, rows)
                        rows = []
                    current = row[0]
                    rows.append(row)
            if current is not None:
                save(current, rows)
        finally:
            db.close()
    columns = ["flight_id", *track_metrics(pd.DataFrame(columns=TRACK_COLUMNS)).keys()]
    return pd.DataFrame(records) if records else pd.DataFrame(columns=columns)


def measure(tracks, out, max_gap_seconds=120, max_speed_knots=750):
    """Measure raw observed track quality and distance metrics across `tracks` without assigning launch exposure."""
    paths = validated_paths(tracks, max_gap_seconds, max_speed_knots)
    out = fresh_output(out, paths)
    metrics = measure_selected(paths, None, out, max_gap_seconds, max_speed_knots)
    metrics.to_parquet(out / "track_metrics.parquet", index=False)
    metrics.to_csv(out / "track_quality.csv", index=False)
    counts = dict(scoped_tracks=len(metrics), usable_contiguous_tracks=int(metrics.track_quality_ok.sum()),
        rejected_tracks=int((~metrics.track_quality_ok).sum()), points=int(metrics.points.sum()),
        invalid_rows=int(metrics.invalid_rows.sum()), rejected_segments=int(metrics.rejected_segments.sum()))
    write_json(out / "measurement_summary.json", counts)
    return manifest(out, "measure", [], dict(max_gap_seconds=max_gap_seconds, max_speed_knots=max_speed_knots),
        track_inputs=[identity(p, content_hash=False) for p in paths], summary=counts,
        notes=["Raw observed-scope measurements only; no launch effects or forecasts estimated.",
               "Scoped track IDs have not been resolved into unique physical journeys.",
               "Contiguous coverage does not establish a complete flight or comparable segment.",
               "distance_km is missing for rejected tracks; valid-segment distance is diagnostic only.",
               "Supplied route-selected exports may omit other routes and detours; selection bias remains."])


def prepare(tracks, cohort_path, out, max_gap_seconds=120, max_speed_knots=750):
    """Measure selected canonical tracks matching `cohort_path`, merge metrics onto cohort rows, and write outputs."""
    paths = validated_paths(tracks, max_gap_seconds, max_speed_knots)
    cohort = validate_cohort(read_table(cohort_path))
    out = fresh_output(out, [*paths, cohort_path])
    metrics = measure_selected(paths, cohort.flight_id, out, max_gap_seconds, max_speed_knots)
    observations = cohort.merge(metrics, on="flight_id", how="left", validate="many_to_one")
    observations["track_quality_ok"] = observations.track_quality_ok.map(is_true)
    observations.to_csv(out / "observations.csv", index=False)
    metrics.to_csv(out / "track_quality.csv", index=False)
    # Large tracks are identified by path/size/mtime; do not read 98 GB again just to hash them.
    report = manifest(out, "prepare", [cohort_path], dict(max_gap_seconds=max_gap_seconds,
        max_speed_knots=max_speed_knots), track_inputs=[identity(p, content_hash=False) for p in paths],
        selected_observations=len(cohort), found_scoped_tracks=len(metrics),
        missing_track_ids=sorted(set(cohort.flight_id) - set(metrics.flight_id)),
        notes=["Observed span is surveillance coverage, not direct flight time.",
               "Scope/cohort/physical identity and timing require supplied review.",
               "A common segment must be clipped to the reviewed gates before prepare."])
    return report
