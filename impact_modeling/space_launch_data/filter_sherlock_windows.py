#!/usr/bin/env python
"""Build restriction-window candidate links and retain full available Sherlock tracks."""
import argparse
import calendar
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import sys
import time

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from pyproj import CRS, Transformer
import shapely
from shapely.geometry import shape

import filter_sherlock as geo
import filter_sherlock_routes as routes

VERSION = "1.0"
FLAGS = ["observed_core_active", "observed_buffer_active", "observed_guard",
         "observed_core_3d_known", "expected_core_active", "expected_buffer_active",
         "expected_guard", "expected_core_3d_known", "expected_active_vertical_possible",
         "altitude_unknown", "known_vertical_exclusion", "pre_restriction_plan",
         "reference_prediction", "route_fallback"]
LINK_SQL = ("INSERT INTO links VALUES(" + ",".join("?" for _ in range(2+len(FLAGS))) + ") "
            "ON CONFLICT(window_id,flight_id) DO UPDATE SET " +
            ",".join(f"{name}=MAX(links.{name},excluded.{name})" for name in FLAGS))
NOTES = [
    "Outputs identify candidate flights and evidence. They do not establish actual launch effects or confirmed reroutes.",
    "Core inclusion follows the supplied WGS84 GeoJSON polygon. A surrounding metric buffer is an exploratory screening choice.",
    "Buffers use a local azimuthal-equidistant projection per polygon component; edge distances are approximate away from the projection center.",
    "Only recorded actual/expected points are tested. No crossings between sparse points, route geometry, passage times or missing flights are invented.",
    "Active intervals include the start and exclude the end. Guard-period matches remain separate from active-window matches.",
    "Published NOTAM times and verified actual activation times are different provenance categories, retained in every window output.",
    "Missing altitude or incompatible altitude references remain unknown; geometric proximity alone is not a verified 3D conflict.",
    "Route fallback uses any resolved pair seen near the footprint in supplied comparison windows, without hard 10/3/25% cutoffs.",
    "Fallback-only links have unresolved intended timing. Never count them automatically as flights exposed during a restriction window.",
    "A directed airport pair can use multiple airways. Comparison periods require independent review for weather, traffic, other restrictions and spillovers.",
    "Flight IDs remain scoped to source filesets. Missing surveillance coverage and different-file-set IDs are not reconstructed into whole physical flights.",
    "Tracks are stored once per source file, without clipping to window bounds or timestamps; the separate link table supports many windows per ID.",
    "A window with no matches is not verified zero traffic. Timestamp metadata overlap and missing source dates are coverage diagnostics, not proof of continuous surveillance.",
    "Verification properties are the input author's source-review attestations; this script does not independently authenticate restriction notices or reconstruct activation history.",
]


def utc(value, label):
    """Parse an ISO-8601 string or datetime into UTC, requiring an explicit timezone."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(label + " must be an ISO timestamp with an explicit timezone")
    return value.astimezone(timezone.utc)


def micros(value):
    """Convert a UTC-aware datetime to integer microseconds since 1970-01-01T00:00:00Z."""
    epoch = datetime(1970,1,1,tzinfo=timezone.utc)
    delta = value-epoch
    return delta.days*86_400_000_000 + delta.seconds*1_000_000 + delta.microseconds


def file_identity(path):
    """Return resolved path, byte size, and mtime_ns for cache fingerprinting."""
    info=path.stat()
    return dict(path=str(path.resolve()),bytes=info.st_size,mtime_ns=info.st_mtime_ns)


@dataclass
class Component:
    """Single polygon part with its local WGS84 azimuthal-equidistant buffer and prefilter bounds."""

    polygon: object
    projected_buffer: object
    forward: object
    bounds: object
    projection: dict

    def masks(self, longitude, latitude):
        """Return boolean masks (core, nearby_or_core) for points inside the polygon or its metric buffer."""
        bounds=self.bounds
        longitude_ok=((longitude>=bounds.min_lon)&(longitude<=bounds.max_lon) if bounds.min_lon<bounds.max_lon
                      else (longitude>=bounds.min_lon)|(longitude<=bounds.max_lon))
        candidate=(latitude>=bounds.min_lat)&(latitude<=bounds.max_lat)&longitude_ok
        core=np.zeros(len(latitude),dtype=bool); nearby=core.copy()
        index=np.flatnonzero(candidate)
        if len(index):
            core[index]=shapely.intersects_xy(self.polygon,longitude[index],latitude[index])
            x,y=self.forward.transform(longitude[index],latitude[index])
            nearby[index]=shapely.intersects_xy(self.projected_buffer,x,y)
        return core,nearby|core


@dataclass
class Window:
    """Validated restriction or comparison window with [start, end) UTC interval and spatial components."""

    window_id: str
    kind: str
    parent_window_id: str
    start: datetime
    end: datetime
    properties: dict
    polygon: object
    components: list
    guard_us: int

    @property
    def start_us(self):
        """Return window start in UTC microseconds."""
        return micros(self.start)

    @property
    def end_us(self):
        """Return exclusive window end in UTC microseconds."""
        return micros(self.end)

    def expression(self):
        """Build a PyArrow prefilter matching timestamps within guarded [start, end) and component bounds."""
        # Prefilter uses half-open [start - guard, end + guard) matching active/guard interval semantics.
        temporal=(geo.ds.field("timestamp_utc")>=self.start-self.guard_delta()) & (geo.ds.field("timestamp_utc")<self.end+self.guard_delta())
        bounds=self.components[0].bounds.expression()
        for component in self.components[1:]: bounds=bounds|component.bounds.expression()
        return temporal & bounds

    def guard_delta(self):
        """Return the symmetric guard duration as a timedelta."""
        from datetime import timedelta
        return timedelta(microseconds=self.guard_us)

    def spatial(self, longitude, latitude):
        """Evaluate core and buffered polygon membership across all polygon components."""
        core=np.zeros(len(latitude),dtype=bool); nearby=core.copy()
        for component in self.components:
            inside,buffered=component.masks(longitude,latitude)
            core|=inside; nearby|=buffered
        return core,nearby

    def vertical(self, altitude, reference):
        """Return (known_mask, vertical_match_mask) comparing point altitudes against window limits."""
        if self.properties.get("all_altitudes") is True:
            return np.ones(len(altitude),dtype=bool),np.ones(len(altitude),dtype=bool)
        wanted=self.properties.get("altitude_reference","unknown")
        known=np.isfinite(altitude)&(reference==wanted)&(wanted in {"MSL","pressure"})
        if self.properties.get("lower_ft") is None and self.properties.get("upper_ft") is None:
            known[:]=False  # Missing vertical limits never imply an all-altitudes restriction.
        match=known.copy()
        lower=self.properties.get("lower_ft"); upper=self.properties.get("upper_ft")
        if lower is not None: match&=altitude>=lower
        if upper is not None: match&=altitude<=upper
        return known,match


def components(polygon, buffer_km):
    """Split a Polygon/MultiPolygon into parts and project each into a local WGS84 AEQD buffer."""
    result=[]
    pieces=list(polygon.geoms) if polygon.geom_type=="MultiPolygon" else [polygon]
    for part in pieces:
        coordinates=shapely.get_coordinates(part)
        if (not np.isfinite(coordinates).all() or (np.abs(coordinates[:,0])>180).any()
                or (np.abs(coordinates[:,1])>85).any()):
            raise ValueError("Use finite WGS84 lon/lat coordinates away from the poles")
        for ring in [part.exterior,*part.interiors]:
            if any(len(point)!=2 for point in ring.coords):
                raise ValueError("Supply 2D polygons; vertical limits belong in properties")
            if (np.abs(np.diff(np.asarray(ring.coords)[:,0]))>180).any():
                raise ValueError("Split dateline-crossing polygons before filtering")
        dense=shapely.segmentize(part,.02)
        center=part.centroid
        xy=shapely.get_coordinates(dense)
        _,_,meters=geo.GEOD.inv(np.full(len(xy),center.x),np.full(len(xy),center.y),xy[:,0],xy[:,1])
        radius=float(np.max(meters))/1000
        if radius+buffer_km>1000:
            raise ValueError("A polygon component plus buffer exceeds the 1000 km local-projection limit; split the study geometry into smaller components")
        crs=CRS.from_proj4(f"+proj=aeqd +lat_0={center.y} +lon_0={center.x} +datum=WGS84 +units=m +no_defs")
        forward=Transformer.from_crs("EPSG:4326",crs,always_xy=True)
        metric=shapely.transform(dense,forward.transform,interleaved=False)
        expanded=metric.buffer(buffer_km*1000,quad_segs=32) if buffer_km else metric
        # One millimeter only accommodates numerical boundary error in projected predicates.
        expanded=expanded.buffer(.001)
        shapely.prepare(part);shapely.prepare(expanded)
        bounds=geo.Circle(center.y,center.x,radius+buffer_km+5).candidate_bounds()
        result.append(Component(part,expanded,forward,bounds,dict(center_lat=center.y,center_lon=center.x,
                       maximum_core_radius_km=radius,buffer_km=buffer_km,method="local WGS84 AEQD")))
    return result


def load_windows(path,buffer_km,time_buffer_minutes=0,allow_unverified=False):
    """Parse and validate restriction and comparison GeoJSON windows and parent/child invariants."""
    if not math.isfinite(buffer_km) or not 0<=buffer_km<=500 or not math.isfinite(time_buffer_minutes) or not 0<=time_buffer_minutes<=1440:
        raise ValueError("Use buffer-km in [0,500] and time-buffer-minutes in [0,1440]")
    document=json.loads(path.read_text())
    if document.get("type")!="FeatureCollection" or not document.get("features"):
        raise ValueError("The window GeoJSON must contain real Polygon/MultiPolygon features; the empty template is not analysis data")
    if document.get("crs") is not None:
        raise ValueError("Use RFC 7946 WGS84 lon/lat GeoJSON without a custom crs member")
    windows=[];seen=set()
    for feature in document["features"]:
        p=dict(feature.get("properties") or {})
        identifier=p.get("window_id")
        if not isinstance(identifier,str) or not identifier.strip() or identifier in seen:
            raise ValueError("Every window_id must be a unique nonempty string")
        seen.add(identifier)
        kind=p.get("kind")
        if kind not in {"restriction","comparison"}: raise ValueError(identifier+": kind must be restriction or comparison")
        if not isinstance(p.get("source"),str) or not p["source"].strip(): raise ValueError(identifier+": source is required")
        allowed={"actual_activation","published_notam"} if kind=="restriction" else {"reviewed_comparison"}
        if p.get("time_basis") not in allowed: raise ValueError(identifier+": invalid time_basis")
        if not allow_unverified and (p.get("geometry_verified") is not True or p.get("times_verified") is not True):
            raise ValueError(identifier+": verify source geometry/times, or use --allow-unverified-windows for explicitly provisional work")
        start,end=utc(p.get("start_utc"),identifier+" start_utc"),utc(p.get("end_utc"),identifier+" end_utc")
        if end<=start: raise ValueError(identifier+": end_utc must follow start_utc")
        if p.get("altitude_reference","unknown") not in {"unknown","MSL","pressure","AGL"}: raise ValueError(identifier+": unsupported altitude_reference")
        for key in ("lower_ft","upper_ft"):
            if p.get(key) is not None and (isinstance(p[key],bool) or not isinstance(p[key],(int,float)) or not math.isfinite(p[key])):
                raise ValueError(identifier+": vertical limits must be finite numbers or null")
        if p.get("lower_ft") is not None and p.get("upper_ft") is not None and p["lower_ft"]>p["upper_ft"]:
            raise ValueError(identifier+": lower_ft exceeds upper_ft")
        if p.get("all_altitudes") is True and (p.get("lower_ft") is not None or p.get("upper_ft") is not None):
            raise ValueError(identifier+": all_altitudes cannot be combined with finite vertical limits")
        for key in ("all_altitudes","geometry_verified","times_verified"):
            if key in p and not isinstance(p[key],bool):raise ValueError(identifier+": "+key+" must be boolean")
        polygon=shape(feature["geometry"])
        if polygon.geom_type not in {"Polygon","MultiPolygon"} or polygon.is_empty or not polygon.is_valid:
            raise ValueError(identifier+": supply a nonempty valid Polygon/MultiPolygon; geometry is never automatically repaired")
        parent=identifier if kind=="restriction" else p.get("parent_window_id")
        windows.append(Window(identifier,kind,parent,start,end,p,polygon,components(polygon,buffer_km),int(time_buffer_minutes*60_000_000)))
    lookup={w.window_id:w for w in windows}
    for window in windows:
        if window.kind=="comparison":
            parent=lookup.get(window.parent_window_id)
            if parent is None or parent.kind!="restriction": raise ValueError(window.window_id+": comparison needs a restriction parent_window_id")
            if window.end-window.start!=parent.end-parent.start or not window.polygon.equals(parent.polygon):
                raise ValueError(window.window_id+": comparisons must have equal duration and the same footprint as their parent")
            for restriction in windows:
                if restriction.kind=="restriction" and max(window.start,restriction.start)<min(window.end,restriction.end):
                    raise ValueError(window.window_id+": comparison overlaps a supplied restriction; choose another comparison period")
            for key in ("lower_ft","upper_ft","altitude_reference","all_altitudes"):
                if window.properties.get(key)!=parent.properties.get(key): raise ValueError(window.window_id+": comparison vertical limits differ from parent")
    return windows,document


def make_db(path):
    """Initialize a fresh SQLite staging database for window links, headers, and route evidence."""
    for suffix in ("","-journal","-wal","-shm"):Path(str(path)+suffix).unlink(missing_ok=True)
    db=sqlite3.connect(path);db.execute("PRAGMA cache_size=-131072");db.execute("PRAGMA temp_store=FILE")
    db.executescript("""CREATE TABLE headers(fid TEXT PRIMARY KEY,day TEXT,origin TEXT,destination TEXT,airport_source TEXT,conflict INTEGER DEFAULT 0);
        CREATE TABLE window_defs(window_id TEXT PRIMARY KEY,kind TEXT,parent_id TEXT);
        CREATE TABLE route_evidence(parent_id TEXT,origin TEXT,destination TEXT,reference_ids INTEGER,reference_windows INTEGER,PRIMARY KEY(parent_id,origin,destination));""")
    db.execute("CREATE TABLE links(window_id TEXT,flight_id TEXT,"+",".join(name+" INTEGER DEFAULT 0" for name in FLAGS)+",PRIMARY KEY(window_id,flight_id))")
    return db


def link_batch(db,window,table,longitude,latitude,times,altitude,reference,expected=False):
    """Aggregate spatial, [start, end) temporal, and vertical flags per flight_id into SQLite."""
    # Active window interval is half-open [start, end); guard excludes active timestamps.
    active=(times>=window.start_us)&(times<window.end_us)
    guard=(times>=window.start_us-window.guard_us)&(times<window.end_us+window.guard_us)&~active
    temporal=active|guard
    if not temporal.any(): return 0
    core,nearby=window.spatial(longitude,latitude)
    keep=nearby&temporal
    if not keep.any(): return 0
    known,vertical=window.vertical(altitude,reference)
    zeros=np.zeros(len(times),dtype=np.int64)
    flags={name:zeros for name in FLAGS}
    prefix="expected" if expected else "observed"
    flags[prefix+"_core_active"]=(core&active).astype(np.int64)
    flags[prefix+"_buffer_active"]=(nearby&~core&active).astype(np.int64)
    flags[prefix+"_guard"]=(nearby&guard).astype(np.int64)
    flags[prefix+"_core_3d_known"]=(core&active&vertical).astype(np.int64)
    flags["altitude_unknown"]=(nearby&temporal&~known).astype(np.int64)
    flags["known_vertical_exclusion"]=(nearby&temporal&known&~vertical).astype(np.int64)
    if expected:
        flags["expected_active_vertical_possible"]=(nearby&active&(~known|vertical)).astype(np.int64)
        for field in ("pre_restriction_plan","reference_prediction"):
            flags[field]=np.asarray(table["evidence_kind"].to_pylist())==field
    values={"flight_id":table["flight_id"].filter(pa.array(keep))}
    values.update({name:pa.array(np.asarray(flags[name])[keep],type=pa.int64()) for name in FLAGS})
    # Arrow group-by reduces per-point masks to one MAX row per flight_id before SQLite upsert.
    grouped=pa.table(values).group_by("flight_id").aggregate([(name,"max") for name in FLAGS])
    db.executemany(LINK_SQL,[(window.window_id,row["flight_id"],*[row[name+"_max"] for name in FLAGS]) for row in grouped.to_pylist()])
    return int(keep.sum())


def actual_cache(job,windows,cache_root,config,batch_rows,altitude_reference,refresh=False):
    """Scan one cleaned track file against all windows and cache per-(window, flight) link flags."""
    if geo.profile(Path(job["source"]))!=job["input_profile"]:raise ValueError("Track source changed before window filtering")
    signature=dict(version=VERSION,input_profile=job["input_profile"],settings=config)
    tag=hashlib.sha256(json.dumps(signature,sort_keys=True).encode()).hexdigest()
    target=cache_root/(tag+".parquet");sidecar=cache_root/(tag+".json")
    if not refresh and target.is_file() and sidecar.is_file():
        try:
            saved=json.loads(sidecar.read_text())
            if (saved.get("signature")==signature and saved.get("bytes")==target.stat().st_size
                    and saved.get("links")==pq.ParquetFile(target).metadata.num_rows):
                return target,{**saved,"cache_used":True}
        except (OSError,ValueError,pa.ArrowException): pass
    work=cache_root/(tag+".sqlite.part");db=make_db(work)
    scanned=invalid=matched=0;last=time.monotonic()
    try:
        expression=windows[0].expression()
        for window in windows[1:]:expression=expression|window.expression()
        schema=pq.ParquetFile(job["source"]).schema_arrow
        columns=["flight_id","timestamp_utc","longitude","latitude"]
        if not set(columns)<=set(schema.names):raise ValueError("Missing required track columns: "+job["source"])
        timestamp=schema.field("timestamp_utc").type
        if not pa.types.is_timestamp(timestamp) or timestamp.tz!="UTC": raise ValueError("Use cleaned UTC track timestamps")
        if "altitude_ft" in schema.names: columns.append("altitude_ft")
        for batch in geo.scan(job["source"],batch_rows,expression,columns).to_batches():
            scanned+=batch.num_rows
            table=pa.Table.from_batches([batch])
            lon=pc.cast(table["longitude"],pa.float64()).to_numpy();lat=pc.cast(table["latitude"],pa.float64()).to_numpy()
            valid=np.isfinite(lon)&np.isfinite(lat)&(np.abs(lon)<=180)&(np.abs(lat)<=90)&pc.is_valid(table["flight_id"]).to_numpy()&pc.is_valid(table["timestamp_utc"]).to_numpy()
            invalid+=int((~valid).sum());table=table.filter(pa.array(valid));lon=lon[valid];lat=lat[valid]
            times=pc.cast(pc.cast(table["timestamp_utc"],pa.timestamp("us",tz="UTC"),safe=False),pa.int64()).to_numpy()
            altitude=pc.cast(table["altitude_ft"],pa.float64()).to_numpy() if "altitude_ft" in columns else np.full(len(times),np.nan)
            reference=np.full(len(times),altitude_reference,dtype=object)
            for window in windows:matched+=link_batch(db,window,table,lon,lat,times,altitude,reference)
            if time.monotonic()-last>=10:
                print(f"  {job['fileset_date']}: {scanned:,} time/bounds-prefiltered positions checked",flush=True);db.commit();last=time.monotonic()
        db.commit()
        if geo.profile(Path(job["source"]))!=job["input_profile"]:raise ValueError("Track source changed during window filtering")
        rows=db.execute("SELECT * FROM links ORDER BY window_id,flight_id").fetchall()
        table=pa.Table.from_pylist([dict(zip(["window_id","flight_id",*FLAGS],row)) for row in rows],schema=LINK_BASE_SCHEMA)
        routes.atomic_table(target,table)
        saved=dict(signature=signature,links=len(rows),bytes=target.stat().st_size,prefiltered_rows_scanned=scanned,
                   invalid_prefiltered_rows=invalid,point_window_matches=matched,cache_used=False)
        geo.save_json(sidecar,saved)
        return target,saved
    finally:
        db.close();work.unlink(missing_ok=True)


LINK_BASE_SCHEMA=pa.schema([("window_id",pa.string()),("flight_id",pa.string()),*[(name,pa.int64()) for name in FLAGS]])


def ingest_expected(db,path,windows,batch_rows):
    """Stream expected-passage CSV/Parquet records and link pre-window predictions (as_of < start)."""
    profile=file_identity(path);required={"flight_id","timestamp_utc","longitude","latitude","evidence_kind","source","as_of_utc"}
    counts=dict(input_rows=0,rejected_future_point_window_pairs=0,matched_point_window_pairs=0)
    def batches():
        """Yield normalized batches of raw expected-passage row dicts from Parquet or CSV."""
        if path.suffix.lower()==".parquet":
            file=pq.ParquetFile(path)
            if not required<=set(file.schema_arrow.names):raise ValueError("Expected-passage Parquet lacks required columns")
            for batch in file.iter_batches(batch_size=batch_rows):yield batch.to_pylist()
        elif path.suffix.lower()==".csv":
            with path.open(newline="",encoding="utf-8-sig") as handle:
                reader=csv.DictReader(handle)
                if not required<=set(reader.fieldnames or []):raise ValueError("Expected-passage CSV lacks required columns")
                pending=[]
                for row in reader:
                    if None in row:raise ValueError("Malformed expected-passage CSV row")
                    pending.append(row)
                    if len(pending)>=batch_rows:yield pending;pending=[]
                if pending:yield pending
        else:raise ValueError("Expected passages must be CSV or Parquet")
    for records in batches():
        normalized=[]
        for row in records:
            for key in ("flight_id","source"):
                if not isinstance(row.get(key),str) or not row[key].strip():raise ValueError("Expected passages require nonempty "+key)
            if row.get("evidence_kind") not in {"pre_restriction_plan","reference_prediction"}:raise ValueError("Invalid expected-passage evidence_kind")
            lon,lat=float(row["longitude"]),float(row["latitude"])
            if not math.isfinite(lon) or not math.isfinite(lat) or abs(lon)>180 or abs(lat)>90:raise ValueError("Invalid expected-passage coordinates")
            altitude=row.get("altitude_ft");altitude=float(altitude) if altitude not in (None,"") else np.nan
            reference=row.get("altitude_reference") or "unknown"
            if reference not in {"unknown","MSL","pressure","AGL"}:raise ValueError("Invalid expected altitude reference")
            stamp=utc(row["timestamp_utc"],"expected timestamp_utc");as_of=utc(row["as_of_utc"],"expected as_of_utc")
            normalized.append(dict(flight_id=row["flight_id"],timestamp_us=micros(stamp),as_of_us=micros(as_of),longitude=lon,latitude=lat,
                                   altitude_ft=altitude,altitude_reference=reference,evidence_kind=row["evidence_kind"],source=row["source"]))
        counts["input_rows"]+=len(normalized)
        table=pa.Table.from_pylist(normalized)
        for window in windows:
            times=np.asarray(table["timestamp_us"])
            temporal=(times>=window.start_us-window.guard_us)&(times<window.end_us+window.guard_us)
            prior=np.asarray(table["as_of_us"])<window.start_us
            counts["rejected_future_point_window_pairs"]+=int((temporal&~prior).sum())
            keep=temporal&prior
            subset=table.filter(pa.array(keep))
            if not subset.num_rows:continue
            counts["matched_point_window_pairs"]+=link_batch(db,window,subset,np.asarray(subset["longitude"]),np.asarray(subset["latitude"]),
                np.asarray(subset["timestamp_us"]),np.asarray(subset["altitude_ft"]),np.asarray(subset["altitude_reference"]),expected=True)
        db.commit()
    if file_identity(path)!=profile:raise ValueError("Expected-passage input changed during filtering")
    return dict(profile=profile,**counts)


def expand_routes(db,enabled):
    """Record comparison-window route evidence and optionally add route_fallback links."""
    # Comparison evidence is spatial and timed to supplied reviewed windows.
    db.execute("""INSERT INTO route_evidence
        SELECT w.parent_id,h.origin,h.destination,COUNT(DISTINCT l.flight_id),COUNT(DISTINCT l.window_id)
        FROM links l JOIN window_defs w USING(window_id) JOIN headers h ON h.fid=l.flight_id
        WHERE w.kind='comparison' AND h.conflict=0 AND h.origin IS NOT NULL AND h.destination IS NOT NULL
          AND (l.observed_core_active OR l.observed_buffer_active)
        GROUP BY w.parent_id,h.origin,h.destination""")
    if enabled:
        fields=["window_id","flight_id",*FLAGS]
        selected=["w.window_id","h.fid",*["1" if name=="route_fallback" else "0" for name in FLAGS]]
        db.execute("INSERT INTO links("+",".join(fields)+") SELECT "+",".join(selected)+" FROM route_evidence r "
                   "JOIN window_defs w ON w.parent_id=r.parent_id JOIN headers h ON h.origin=r.origin AND h.destination=r.destination "
                   "WHERE h.conflict=0 ON CONFLICT(window_id,flight_id) DO UPDATE SET route_fallback=1")
    db.commit()


def write_outputs(db,out,windows):
    """Export flight_window_links.parquet, selected IDs, route evidence, and window summaries."""
    lookup={w.window_id:w for w in windows}
    schema=pa.schema([("window_id",pa.string()),("flight_id",pa.string()),*[(name,pa.bool_()) for name in FLAGS],
        *[(name,pa.string()) for name in ("window_kind","parent_window_id")],
        ("window_start_utc",pa.timestamp("us",tz="UTC")),("window_end_utc",pa.timestamp("us",tz="UTC")),("time_basis",pa.string()),
        ("window_geometry_verified",pa.bool_()),("window_times_verified",pa.bool_()),
        *[(name,pa.string()) for name in ("origin","destination","airport_source","source_fileset_date")],
        ("intended_timing_unresolved",pa.bool_()),("eligible_by_expected_passage",pa.bool_()),("selection_reason",pa.string()),
        ("reference_crossing_ids",pa.int64()),("reference_crossing_windows",pa.int64())])
    query="""SELECT l.*,h.origin,h.destination,h.airport_source,h.day,COALESCE(r.reference_ids,0),COALESCE(r.reference_windows,0)
        FROM links l JOIN window_defs w USING(window_id) LEFT JOIN headers h ON h.fid=l.flight_id AND h.conflict=0
        LEFT JOIN route_evidence r ON r.parent_id=w.parent_id AND r.origin=h.origin AND r.destination=h.destination
        ORDER BY l.window_id,l.flight_id"""
    target=out/"flight_window_links.parquet";partial=target.with_suffix(".parquet.part");total=0
    cursor=db.execute(query)
    try:
        with pq.ParquetWriter(partial,schema,compression="zstd") as writer:
            while values:=cursor.fetchmany(100_000):
                records=[]
                for value in values:
                    window_id,fid,*rest=value; flags=dict(zip(FLAGS,rest[:len(FLAGS)])); origin,destination,source,day,n,periods=rest[len(FLAGS):]
                    w=lookup[window_id]
                    expected=flags["expected_core_active"] or flags["expected_buffer_active"]
                    reason=("expected_active" if expected else "observed_active_proximity" if flags["observed_core_active"] or flags["observed_buffer_active"]
                            else "guard_period_only" if flags["expected_guard"] or flags["observed_guard"] else "route_fallback_timing_unknown")
                    records.append(dict(window_id=window_id,flight_id=fid,**{k:bool(v) for k,v in flags.items()},
                        window_kind=w.kind,parent_window_id=w.parent_window_id,window_start_utc=w.start,window_end_utc=w.end,
                        time_basis=w.properties["time_basis"],window_geometry_verified=w.properties.get("geometry_verified") is True,
                        window_times_verified=w.properties.get("times_verified") is True,origin=origin,destination=destination,airport_source=source,
                        source_fileset_date=day,intended_timing_unresolved=not bool(expected or flags["expected_guard"]),
                        eligible_by_expected_passage=bool(flags["expected_active_vertical_possible"]),selection_reason=reason,
                        reference_crossing_ids=n,reference_crossing_windows=periods))
                total+=len(records);writer.write_table(pa.Table.from_pylist(records,schema=schema))
        partial.replace(target)
    finally:partial.unlink(missing_ok=True)
    ids=[row[0] for row in db.execute("SELECT DISTINCT flight_id FROM links ORDER BY flight_id")]
    routes.atomic_table(out/"selected_flight_ids.parquet",pa.table({"flight_id":pa.array(ids,type=pa.string())}))
    evidence=[dict(zip(["parent_window_id","origin","destination","reference_crossing_ids","reference_crossing_windows"],row))
              for row in db.execute("SELECT * FROM route_evidence ORDER BY parent_id,origin,destination")]
    routes.write_csv(out/"route_reference_evidence.csv",evidence,["parent_window_id","origin","destination","reference_crossing_ids","reference_crossing_windows"])
    summaries=[]
    for w in windows:
        row=db.execute("SELECT COUNT(*),COALESCE(SUM(observed_core_active OR observed_buffer_active),0),"
                       "COALESCE(SUM(expected_active_vertical_possible),0),COALESCE(SUM(route_fallback AND NOT(observed_core_active OR observed_buffer_active OR observed_guard OR expected_core_active OR expected_buffer_active OR expected_guard)),0) "
                       "FROM links WHERE window_id=?",(w.window_id,)).fetchone()
        summaries.append(dict(window_id=w.window_id,kind=w.kind,parent_window_id=w.parent_window_id,start_utc=w.start.isoformat(),end_utc=w.end.isoformat(),
            time_basis=w.properties["time_basis"],candidate_ids=row[0],observed_active_proximity_ids=row[1],expected_passage_candidate_ids=row[2],fallback_only_timing_unknown_ids=row[3]))
    routes.write_csv(out/"window_candidate_summary.csv",summaries,list(summaries[0]))
    digest=hashlib.sha256()
    for fid in ids:
        value=fid.encode();digest.update(len(value).to_bytes(8,"big"));digest.update(value)
    absent=db.execute("SELECT COUNT(DISTINCT l.flight_id) FROM links l LEFT JOIN headers h ON h.fid=l.flight_id WHERE h.fid IS NULL").fetchone()[0]
    return pa.array(ids,type=pa.string()),dict(flight_window_links=total,selected_flight_ids=len(ids),selected_ids_without_header=absent,
        selection_sha256=digest.hexdigest(),window_summaries=summaries,
        selected_ids_file=str((out/"selected_flight_ids.parquet").resolve()),links_file=str(target.resolve()))


def timestamp_coverage(jobs,windows):
    """Footer-only diagnostic; min/max overlap is never a completeness assertion."""
    ranges=[];unknown=[]
    for job in jobs:
        file=pq.ParquetFile(job["source"])
        if "timestamp_utc" not in file.schema.names:unknown.append(job["fileset_date"]);continue
        index=file.schema.names.index("timestamp_utc");minimum=[];maximum=[];missing=False
        for group in range(file.metadata.num_row_groups):
            statistics=file.metadata.row_group(group).column(index).statistics
            if statistics is None or not statistics.has_min_max:missing=True;continue
            minimum.append(utc(statistics.min,"track metadata timestamp"));maximum.append(utc(statistics.max,"track metadata timestamp"))
        if missing:unknown.append(job["fileset_date"])
        if minimum:ranges.append((job["fileset_date"],min(minimum),max(maximum)))
    return [dict(window_id=w.window_id,continuous_coverage_verified=False,
                 fileset_dates_with_timestamp_range_overlap=sorted({day for day,start,end in ranges if end>=w.start-w.guard_delta() and start<w.end+w.guard_delta()}),
                 fileset_dates_with_unknown_timestamp_ranges=sorted(set(unknown))) for w in windows]


def templates(folder):
    """Write empty GeoJSON window and expected-passage CSV templates without overwriting existing files."""
    folder.mkdir(parents=True,exist_ok=True)
    files={"restriction_windows.geojson":json.dumps({"type":"FeatureCollection","features":[]},indent=2)+"\n",
           "expected_passages.csv":"flight_id,timestamp_utc,longitude,latitude,altitude_ft,altitude_reference,evidence_kind,source,as_of_utc\n"}
    for name,text in files.items():
        target=folder/name
        if target.exists():raise ValueError("Template already exists; refusing to overwrite "+str(target))
    for name,text in files.items():(folder/name).write_text(text)
    print("Empty input templates written to",folder.resolve())


def main(argv=None):
    """Parse CLI options, build window-linked flight cohorts, and optionally export full tables."""
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month",default="2026-07")
    parser.add_argument("--cleaned",type=Path,nargs="+",help="One or more cleaned month folders; default cleaned/MONTH")
    parser.add_argument("--windows",type=Path,help="Reviewed restriction/comparison Polygon GeoJSON")
    parser.add_argument("--buffer-km",type=float,help="Explicit exploratory buffer measured outward from each restriction polygon")
    parser.add_argument("--time-buffer-minutes",type=float,default=0)
    parser.add_argument("--expected-passages",type=Path,nargs="*",default=[])
    parser.add_argument("--track-altitude-reference",choices=["unknown","MSL","pressure"],default="unknown")
    parser.add_argument("--include-estimated-airports",action="store_true")
    parser.add_argument("--no-route-fallback",action="store_true")
    parser.add_argument("--allow-unverified-windows",action="store_true")
    parser.add_argument("--write-templates",type=Path)
    parser.add_argument("--plan-only",action="store_true")
    parser.add_argument("--tables",nargs="+",choices=["tracks","headers","rd","ev","plans"],default=["tracks","headers","rd","ev","plans"])
    parser.add_argument("--out",type=Path)
    parser.add_argument("--batch-rows",type=int,default=100_000)
    parser.add_argument("--threads",type=int,default=4)
    parser.add_argument("--refresh",action="store_true")
    args=parser.parse_args(argv);report=None;report_path=None;wrote=False
    try:
        if args.write_templates:templates(args.write_templates);return 0
        if args.windows is None or args.buffer_km is None:raise ValueError("Supply --windows and an explicit --buffer-km; use --write-templates to create empty input templates")
        if not math.isfinite(args.buffer_km) or not 0<=args.buffer_km<=500 or not math.isfinite(args.time_buffer_minutes) or not 0<=args.time_buffer_minutes<=1440:
            raise ValueError("Use buffer-km in [0,500] and time-buffer-minutes in [0,1440]")
        if not 1<=args.batch_rows<=1_000_000 or args.threads<1:raise ValueError("Invalid batch size or thread count")
        windows,document=load_windows(args.windows,args.buffer_km,args.time_buffer_minutes,args.allow_unverified_windows)
        roots=[p.resolve() for p in (args.cleaned or [Path("cleaned")/args.month])]
        if len(set(roots))!=len(roots):raise ValueError("Duplicate cleaned roots")
        tracks=[];other=[];issues=[];gaps=[];months=[];source_reports=[];mapping={}
        for root in roots:
            source=json.loads((root/"cleaning_report.json").read_text());month=source["month"]
            first=datetime.strptime(month,"%Y-%m");days=set(range(1,calendar.monthrange(first.year,first.month)[1]+1))
            jobs,problems,missing=geo.inventory(root,source,month,days);related,related_issues=routes.other_jobs(root,source,month)
            tracks.extend(jobs);other.extend(related);issues.extend(problems+related_issues);gaps.extend(missing);months.append(month)
            source_reports.append(dict(path=str(root/"cleaning_report.json"),coverage_gaps=source.get("coverage_gaps",[])))
            aliases,_=routes.airport_mapping(root,source);mapping.update(aliases)
        if len({j["id"] for j in tracks})!=len(tracks):raise ValueError("Duplicate source fileset IDs across cleaned roots")
        if not tracks:raise ValueError("No completed cleaned track inputs")
        settings=dict(version=VERSION,windows_sha256=hashlib.sha256(args.windows.read_bytes()).hexdigest(),buffer_km=args.buffer_km,
            time_buffer_minutes=args.time_buffer_minutes,track_altitude_reference=args.track_altitude_reference,
            expected_inputs=[file_identity(p) for p in args.expected_passages],route_fallback=not args.no_route_fallback,
            include_estimated_airports=args.include_estimated_airports,allow_unverified_windows=args.allow_unverified_windows,
            cleaned_roots=[str(root) for root in roots],tables=sorted(set(args.tables)))
        tag=hashlib.sha256(json.dumps(settings,sort_keys=True).encode()).hexdigest()[:12]
        out=(args.out or Path("sherlock_window_cohorts")/("_".join(sorted(set(months))))/("windows_"+tag)).resolve()
        if any(out==root or root in out.parents or out in root.parents for root in roots):raise ValueError("Use an output folder separate from cleaned inputs")
        report_path=out/"window_filter_report.json"
        if report_path.is_file():
            if json.loads(report_path.read_text()).get("configuration")!=settings:raise ValueError("Output settings differ; choose another --out")
        elif out.exists() and any(out.iterdir()):raise ValueError("Output folder is not empty; choose another --out")
        out.mkdir(parents=True,exist_ok=True);cache=out/"selection_cache";cache.mkdir(exist_ok=True)
        report=dict(configuration=settings,status="selecting",started_utc=routes.stamp_now(),notes=NOTES,source_reports=source_reports,
            missing_fileset_dates=sorted(gaps),excluded_inputs=issues,files={},actual_selection_cache=[],expected_evidence=[],
            window_inputs=[dict(window_id=w.window_id,kind=w.kind,parent_window_id=w.parent_window_id,properties=w.properties,
                                projections=[component.projection for component in w.components]) for w in windows])
        report["window_coverage_diagnostics"]=timestamp_coverage(tracks,windows)
        pa.set_cpu_count(args.threads);pa.set_io_thread_count(min(args.threads,4))
        print("Output:",out,flush=True)
        with geo.output_lock(out):
            geo.save_json(report_path,report);wrote=True
            geo.save_json(out/"windows_used.geojson",document)
            db=make_db(out/"selection_work.sqlite")
            try:
                db.executemany("INSERT INTO window_defs VALUES(?,?,?)",[(w.window_id,w.kind,w.parent_window_id) for w in windows])
                headers=[j for j in other if j["kind"]=="flight_headers"]
                report["header_quality"]=routes.load_headers(db,headers,mapping,args.batch_rows,args.include_estimated_airports)
                report["source_track_inputs"]=tracks;report["source_header_inputs"]=headers
                for index,job in enumerate(tracks,1):
                    print(f"[Window selection {index}/{len(tracks)}] {job['fileset_date']}",flush=True)
                    path,saved=actual_cache(job,windows,cache,settings,args.batch_rows,args.track_altitude_reference,args.refresh)
                    for batch in pq.ParquetFile(path).iter_batches(batch_size=args.batch_rows):
                        db.executemany(LINK_SQL,[(row["window_id"],row["flight_id"],*[row[name] for name in FLAGS]) for row in batch.to_pylist()])
                    db.commit();report["actual_selection_cache"].append(saved)
                    print(f"  {saved['links']:,} flight/window links"+(" (cached)" if saved["cache_used"] else ""),flush=True)
                    geo.save_json(report_path,report)
                for path in args.expected_passages:report["expected_evidence"].append(ingest_expected(db,path,windows,args.batch_rows))
                expand_routes(db,not args.no_route_fallback)
                ids,selection=write_outputs(db,out,windows);report["selection"]=selection
            finally:
                db.close();(out/"selection_work.sqlite").unlink(missing_ok=True)
            no_expected=sum(item["input_rows"] for item in report["expected_evidence"])==0
            report["expected_passage_evidence_missing"]=no_expected
            report["selection_limitations"]=["Primary intended-passage eligibility is unavailable without validated expected-passage evidence."] if no_expected else []
            report["status"]="selection_ready_with_coverage_gaps" if gaps or issues else "selection_ready"
            geo.save_json(report_path,report)
            print(f"Selected {len(ids):,} scoped IDs; {selection['flight_window_links']:,} flight/window candidate links.",flush=True)
            if no_expected:print("No expected-passage evidence supplied: route-only intended timing stays unresolved; no affected-flight determination is made.",flush=True)
            if args.plan_only:print("Selection tables saved. Rerun without --plan-only to export full available tracks.");return 3 if gaps or issues else 0
            kinds={"headers":"flight_headers","rd":"rd_records","ev":"ev_records","plans":"flight_plans"}
            export=([{**j,"kind":"track_points"} for j in tracks] if "tracks" in args.tables else [])
            export.extend(j for j in other if j["kind"] in {kinds[t] for t in args.tables if t in kinds})
            signature=hashlib.sha256((json.dumps(settings,sort_keys=True)+selection["selection_sha256"]).encode()).hexdigest()
            report["status"]="exporting";geo.save_json(report_path,report)
            for index,job in enumerate(export,1):
                print(f"[Full export {index}/{len(export)}] {job['fileset_date']} {job['kind']}",flush=True)
                result=routes.export_related(job,out/"data"/job["id"],ids,signature,args.batch_rows,args.refresh)
                report["files"][job["id"]]=result;geo.save_json(report_path,report)
                print(f"  Kept {result['retained_rows']:,} rows"+(" (cached)" if result["cache_used"] else ""),flush=True)
            report.update(status="export_complete_with_coverage_gaps" if gaps or issues else "export_complete",finished_utc=routes.stamp_now())
            geo.save_json(report_path,report)
        print("Finished. Report:",report_path)
        return 3 if gaps or issues else 0
    except (Exception,KeyboardInterrupt) as exc:
        if wrote:
            report.update(status="interrupted" if isinstance(exc,KeyboardInterrupt) else "failed",error=str(exc));geo.save_json(report_path,report)
        print("Error:",str(exc),file=sys.stderr)
        return 130 if isinstance(exc,KeyboardInterrupt) else 2


if __name__=="__main__":raise SystemExit(main())
