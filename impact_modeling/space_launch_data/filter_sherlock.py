#!/usr/bin/env python
"""Select flights observed near a launch pad, then keep their full available tracks."""
import argparse
import calendar
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import time

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.dataset as ds
import pyarrow.parquet as pq
from pyproj import Geod

VERSION = "2.0"
DEFAULT_CENTER_LAT = 34.6320
DEFAULT_CENTER_LON = -120.6107
CENTER_SOURCE = "https://www.spacex.com/assets/media/falcon-users-guide-2025-05-09.pdf"
DISTANCE_COLUMN = "distance_from_launch_site_km"
INSIDE_COLUMN = "inside_launch_region"
GEOD = Geod(ellps="WGS84")


def save_json(path, value):
    """Atomically write finite JSON to disk using a .part staging file."""
    temporary=path.with_suffix(path.suffix+".part")
    temporary.write_text(json.dumps(value,indent=2,allow_nan=False)+"\n")
    temporary.replace(path)


@dataclass(frozen=True)
class Bounds:
    """Geographic latitude/longitude bounding box, supporting antimeridian wraparound."""

    min_lat: float
    max_lat: float
    min_lon: float
    max_lon: float

    def validate(self):
        """Verify finite, ordered latitude bounds and valid distinct longitude bounds."""
        if not all(math.isfinite(x) for x in asdict(self).values()):
            raise ValueError("Bounds must be finite numbers")
        if not -90 <= self.min_lat < self.max_lat <= 90:
            raise ValueError("Use -90 <= min-lat < max-lat <= 90")
        if not (-180 <= self.min_lon <= 180 and -180 <= self.max_lon <= 180) or self.min_lon==self.max_lon:
            raise ValueError("Longitude bounds must differ and lie between -180 and 180")
        return self

    def expression(self):
        """Build a PyArrow dataset filter expression matching points inside the bounding box."""
        lat,lon=ds.field("latitude"),ds.field("longitude")
        latitude=(lat>=self.min_lat)&(lat<=self.max_lat)
        # Handle antimeridian-crossing boxes where min_lon > max_lon via OR across +-180 deg.
        longitude=((lon>=self.min_lon)&(lon<=self.max_lon) if self.min_lon<self.max_lon
                   else (lon>=self.min_lon)|(lon<=self.max_lon))
        return latitude & longitude & (lon>=-180) & (lon<=180)


@dataclass(frozen=True)
class Circle:
    """WGS84 horizontal geodesic circle centered at (center_lat, center_lon)."""

    center_lat: float
    center_lon: float
    radius_km: float

    def validate(self):
        """Verify finite coordinates and positive radius within Earth's half-meridian."""
        if not all(math.isfinite(x) for x in asdict(self).values()):raise ValueError("Center and radius must be finite")
        if not -90<=self.center_lat<=90 or not -180<=self.center_lon<=180:raise ValueError("Center latitude/longitude is outside its valid range")
        if not 0<self.radius_km<=20_100:raise ValueError("Use radius-km > 0 and <= 20100")
        return self

    def candidate_bounds(self):
        """Compute an enclosing spherical-cap lon/lat bounding box for Parquet pushdown prefiltering."""
        # WGS84's minimum meridional curvature radius bounds the metric below.
        # This spherical cap therefore encloses the geodesic circle; it is only
        # an I/O prefilter, never the final membership test.
        minimum_radius=GEOD.b*GEOD.b/GEOD.a
        angle=min(math.pi,self.radius_km*1000/minimum_radius+1e-10)
        delta=math.degrees(angle)
        south,north=max(-90.,self.center_lat-delta),min(90.,self.center_lat+delta)
        if south<=-90 or north>=90:return Bounds(south,north,-180.,180.)
        longitude_delta=math.degrees(math.asin(min(1.,math.sin(angle)/math.cos(math.radians(self.center_lat)))))
        west=(self.center_lon-longitude_delta+180)%360-180
        east=(self.center_lon+longitude_delta+180)%360-180
        return Bounds(south,north,west,east)

    def expression(self):
        """Return the PyArrow dataset prefilter expression for candidate_bounds."""
        return self.candidate_bounds().expression()

    def annotate_batch(self,batch):
        """Append WGS84 geodesic distance_from_launch_site_km and inside_launch_region columns."""
        lat=pc.cast(batch.column(batch.schema.get_field_index("latitude")),pa.float64()).to_numpy(zero_copy_only=False)
        lon=pc.cast(batch.column(batch.schema.get_field_index("longitude")),pa.float64()).to_numpy(zero_copy_only=False)
        _,_,distance=GEOD.inv(np.full(len(lon),self.center_lon),np.full(len(lat),self.center_lat),lon,lat)
        distance=np.asarray(distance,dtype=float)
        # Sub-millimeter numerical tolerance includes points on the requested edge.
        keep=np.isfinite(distance)&(distance<=self.radius_km*1000+1e-6)
        return batch.append_column(DISTANCE_COLUMN,pa.array(distance/1000,from_pandas=True)).append_column(INSIDE_COLUMN,pa.array(keep))

    def select_batch(self,batch):
        """Annotate a batch with circle metrics and filter to rows inside the geodesic circle."""
        annotated=self.annotate_batch(batch)
        return annotated.filter(annotated.column(annotated.schema.get_field_index(INSIDE_COLUMN)))


def profile(path):
    """Capture Parquet file metadata (path, size, mtime_ns, row count, and serialized schema SHA-256)."""
    info=path.stat();file=pq.ParquetFile(path)
    return dict(path=str(path.resolve()),bytes=info.st_size,mtime_ns=info.st_mtime_ns,
        rows=file.metadata.num_rows,schema_sha256=hashlib.sha256(file.schema_arrow.serialize().to_pybytes()).hexdigest())


def inventory(root, report, month, days):
    """Validate completed cleaned Sherlock track_points files for the requested month and days."""
    jobs=[];issues=[];excluded=[]
    for key,item in sorted(report.get("files",{}).items()):
        if not key.startswith("sherlock/") or item.get("kind")!="track_points":continue
        relative=Path(key)
        if relative.is_absolute() or ".." in relative.parts:raise ValueError("Unsafe source ID: "+key)
        match=re.match(r"sherlock/(\d{8})/IFF/",key)
        if not match:raise ValueError("Cannot identify track fileset date: "+key)
        stamp=match.group(1);day=date(int(stamp[:4]),int(stamp[4:6]),int(stamp[6:8]))
        if day.strftime("%Y-%m")!=month or day.day not in days:continue
        if not item.get("status","").startswith("complete"):
            issues.append(dict(id=key,status=item.get("status"),reason="Cleaning output is unfinished"));continue
        local=root/relative
        path=local if local.is_file() else Path(item.get("output",""))
        try:
            if not path.is_file():raise ValueError("Completed cleaned file is missing")
            source_profile=profile(path)
            if source_profile["rows"]!=item.get("output_rows"):raise ValueError("Cleaned row count differs from report")
            if item.get("bytes") is not None and source_profile["bytes"]!=item["bytes"]:
                raise ValueError("Cleaned file size differs from report")
            jobs.append(dict(id=key,source=str(path.resolve()),fileset_date=day.isoformat(),input_profile=source_profile))
        except (OSError,ValueError,pa.ArrowException) as exc:
            issues.append(dict(id=key,status="unavailable",reason=str(exc)))
    present={int(j["fileset_date"][-2:]) for j in jobs}
    for day in sorted(days-present):excluded.append(f"{month}-{day:02d}")
    return jobs,issues,excluded


def output_schema(schema, region, mode="points"):
    """Validate input track columns and build output Arrow schema with region metadata."""
    for name in ("flight_id","timestamp_utc","latitude","longitude"):
        if name not in schema.names:raise ValueError("Missing track column: "+name)
    for name in ("latitude","longitude"):
        kind=schema.field(name).type
        if not (pa.types.is_floating(kind) or pa.types.is_integer(kind)):
            raise ValueError(name+" must be numeric; use cleaned Sherlock files")
    if DISTANCE_COLUMN in schema.names or INSIDE_COLUMN in schema.names:raise ValueError("Source already has region annotations; use the original cleaned tracks")
    metadata=dict(schema.metadata or {})
    if b"geo" in metadata:
        geo=json.loads(metadata[b"geo"])
        # CRS, WKB encoding and geometry columns stay intact. Source-wide spatial
        # extents no longer describe the subset, so omit those optional bboxes.
        for column in geo.get("columns",{}).values():column.pop("bbox",None)
        metadata[b"geo"]=json.dumps(geo).encode()
    metadata[b"sherlock_geographic_filter"]=json.dumps(dict(version=VERSION,shape="circle",region=asdict(region),mode=mode,distance_model="WGS84 geodesic horizontal",boundary="inclusive")).encode()
    return schema.append(pa.field(DISTANCE_COLUMN,pa.float64())).append(pa.field(INSIDE_COLUMN,pa.bool_())).with_metadata(metadata)


def cached_result(job, target, region, mode="points", selection_sha256=None):
    """Return validated cached filter metadata if version, region, input profile, and output match."""
    sidecar=target.with_suffix(".filter.json")
    if not target.is_file() or not sidecar.is_file():return None
    try:
        result=json.loads(sidecar.read_text())
        if (result.get("version")==VERSION and result.get("region")==asdict(region)
            and result.get("selection_mode")==mode and result.get("selection_sha256")==selection_sha256
            and result.get("input_profile")==job["input_profile"]
            and result.get("output_bytes")==target.stat().st_size
            and result.get("matched_rows")==pq.ParquetFile(target).metadata.num_rows):
            return {**result,"output":str(target.resolve()),"cache_used":True}
    except (OSError,ValueError,pa.ArrowException):pass
    return None


def scan(source,batch_rows,expression,columns=None):
    """Create a memory-bounded PyArrow dataset scanner with buffered streaming and readahead."""
    options=ds.ParquetFragmentScanOptions(pre_buffer=False,use_buffered_stream=True,buffer_size=65536)
    return ds.dataset(str(source),format="parquet").scanner(columns=columns,filter=expression,
        batch_size=batch_rows,batch_readahead=2,fragment_readahead=1,use_threads=True,
        fragment_scan_options=options)


def select_flights(jobs,region,out,batch_rows=100_000,refresh=False):
    """Scan position columns first; retain only unique scoped flight identifiers in RAM."""
    selected=set();selection_files=[];inside_total=0
    for index,job in enumerate(jobs,1):
        target=(out/"selection"/job["id"]).with_name("flight_ids.parquet")
        sidecar=target.with_suffix(".selection.json")
        current=None
        if not refresh and target.is_file() and sidecar.is_file():
            try:
                cached=json.loads(sidecar.read_text())
                if (cached.get("version")==VERSION and cached.get("region")==asdict(region)
                    and cached.get("input_profile")==job["input_profile"]
                    and cached.get("output_bytes")==target.stat().st_size
                    and cached.get("selected_flights")==pq.ParquetFile(target).metadata.num_rows):current=cached
            except (ValueError,OSError,pa.ArrowException):pass
        print(f"[Select {index}/{len(jobs)}] {job['fileset_date']}: finding flight IDs"+(" (cached)" if current else ""),flush=True)
        if current is None:
            ids=set();inside=0;last_progress=time.monotonic()
            for batch in scan(job["source"],batch_rows,region.expression(),["flight_id","latitude","longitude"]).to_batches():
                if batch.num_rows:
                    matched=region.select_batch(batch)
                    inside+=matched.num_rows
                    ids.update(value for value in pc.unique(matched.column(matched.schema.get_field_index("flight_id"))).to_pylist() if value is not None)
                if time.monotonic()-last_progress>=10:
                    print(f"  Selection: {len(ids):,} flights; {inside:,} points inside circle",flush=True)
                    last_progress=time.monotonic()
            if profile(Path(job["source"]))!=job["input_profile"]:raise ValueError("Source changed while selecting flights")
            target.parent.mkdir(parents=True,exist_ok=True)
            partial=target.with_suffix(".parquet.part")
            try:
                pq.write_table(pa.table({"flight_id":pa.array(sorted(ids),type=pa.string())}),partial,compression="zstd")
                partial.replace(target)
            finally:partial.unlink(missing_ok=True)
            current=dict(version=VERSION,region=asdict(region),input_profile=job["input_profile"],
                output=str(target),output_bytes=target.stat().st_size,selected_flights=len(ids),inside_region_points=inside)
            save_json(sidecar,current)
        else:ids=set(pq.read_table(target,columns=["flight_id"])["flight_id"].to_pylist())
        selected.update(ids);inside_total+=current["inside_region_points"];selection_files.append(current)
        print(f"  Selected {current['selected_flights']:,} flight IDs from {current['inside_region_points']:,} inside points",flush=True)
    values=sorted(selected);digest=hashlib.sha256()
    for value in values:
        encoded=value.encode();digest.update(len(encoded).to_bytes(8,"big"));digest.update(encoded)
    ids=pa.array(values,type=pa.string())
    target=out/"selected_flight_ids.parquet";partial=target.with_suffix(".parquet.part")
    try:
        pq.write_table(pa.table({"flight_id":ids}),partial,compression="zstd");partial.replace(target)
    finally:partial.unlink(missing_ok=True)
    return ids,digest.hexdigest(),dict(selected_flight_ids=len(ids),inside_region_points=inside_total,
        selected_ids_file=str(target),selection_files=selection_files)


def filter_file(job, target, region, batch_rows=100_000, refresh=False,selected_ids=None,selection_sha256=None):
    """Filter one cleaned track Parquet file by flight IDs or points, writing annotated output atomically."""
    source=Path(job["source"])
    if source.resolve()==target.resolve():raise ValueError("Output cannot replace source data")
    mode="full-flights" if selected_ids is not None else "points"
    if not refresh:
        result=cached_result(job,target,region,mode,selection_sha256)
        if result:return result
    target.parent.mkdir(parents=True,exist_ok=True)
    schema=output_schema(pq.ParquetFile(source).schema_arrow,region,mode)
    partial=target.with_suffix(".parquet.part")
    # Full-flight pass filters only identifiers: no geographic clipping is applied.
    expression=ds.field("flight_id").isin(selected_ids) if selected_ids is not None else region.expression()
    scanner=scan(source,batch_rows,expression)
    matched=0;inside_count=0;pending=[];pending_rows=0;writer=None;extent=None
    started=last_progress=time.monotonic()
    try:
        writer=pq.ParquetWriter(partial,schema,compression="zstd",use_dictionary=True)
        for batch in scanner.to_batches():
            if batch.num_rows:batch=region.annotate_batch(batch) if selected_ids is not None else region.select_batch(batch)
            if batch.num_rows:
                inside_count+=int(pc.sum(batch.column(batch.schema.get_field_index(INSIDE_COLUMN))).as_py() or 0)
                # Retain all original fields, identifiers, units and geometry values.
                pending.append(batch);pending_rows+=batch.num_rows;matched+=batch.num_rows
                lo=pc.min_max(batch.column(batch.schema.get_field_index("longitude"))).as_py()
                la=pc.min_max(batch.column(batch.schema.get_field_index("latitude"))).as_py()
                box=[lo["min"],la["min"],lo["max"],la["max"]]
                extent=box if extent is None else [min(extent[0],box[0]),min(extent[1],box[1]),max(extent[2],box[2]),max(extent[3],box[3])]
                if pending_rows>=batch_rows:
                    table=pa.Table.from_batches(pending).replace_schema_metadata(schema.metadata)
                    writer.write_table(table,row_group_size=batch_rows)
                    pending=[];pending_rows=0
            now=time.monotonic()
            if now-last_progress>=10:
                print(f"  {job['fileset_date']}: {matched:,} track points retained; {now-started:.0f}s elapsed (scan in progress)",flush=True)
                last_progress=now
        if pending:
            writer.write_table(pa.Table.from_batches(pending).replace_schema_metadata(schema.metadata),row_group_size=batch_rows)
        writer.close();writer=None
        if profile(source)!=job["input_profile"]:raise ValueError("Source file changed during filtering; retry after cleaning stops")
        footer=pq.ParquetFile(partial)
        if footer.metadata.num_rows!=matched or matched>job["input_profile"]["rows"]:
            raise ValueError("Filtered row accounting failed")
        if not footer.schema_arrow.equals(schema,check_metadata=True):
            raise ValueError("Output schema/GeoParquet metadata changed unexpectedly")
        partial.replace(target)
        result=dict(version=VERSION,id=job["id"],status="complete",fileset_date=job["fileset_date"],
            source=str(source),input_profile=job["input_profile"],region=asdict(region),
            input_rows=job["input_profile"]["rows"],matched_rows=matched,retained_rows=matched,
            selection_mode=mode,selection_sha256=selection_sha256,inside_region_rows=inside_count,
            retained_outside_region_rows=matched-inside_count,discarded_rows=job["input_profile"]["rows"]-matched,
            outside_or_invalid_coordinate_rows=job["input_profile"]["rows"]-matched if mode=="points" else None,
            output=str(target.resolve()),output_bytes=target.stat().st_size,
            observed_coordinate_extent_lon_lat=extent,elapsed_seconds=round(time.monotonic()-started,2),cache_used=False)
        save_json(target.with_suffix(".filter.json"),result)
        return result
    finally:
        if writer:writer.close()
        partial.unlink(missing_ok=True)


@contextmanager
def output_lock(root):
    """Acquire an exclusive PID lock file in the output directory, reclaiming stale locks from dead PIDs."""
    path=root/"filter.lock"
    try:handle=path.open("x")
    except FileExistsError:
        try:
            pid=int(json.loads(path.read_text())["pid"])
            if pid<1:raise ValueError()
        except (ValueError,KeyError,TypeError):raise ValueError("Unrecognized filter lock; verify no filter is running before removing "+str(path))
        # Signal 0 checks PID liveness without terminating a running process.
        try:os.kill(pid,0)
        except ProcessLookupError:path.unlink();handle=path.open("x")
        except PermissionError:raise ValueError(f"Filter output is locked by PID {pid}")
        else:raise ValueError(f"Another filter is using this output folder: PID {pid}")
    with handle:json.dump(dict(pid=os.getpid()),handle)
    try:yield
    finally:path.unlink(missing_ok=True)


def main(argv=None):
    """Parse CLI flags and run circle-based flight selection and track filtering."""
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month",required=True,help="YYYY-MM; selects source fileset dates, not point timestamps")
    parser.add_argument("--cleaned",type=Path,help="Folder containing cleaning_report.json; default cleaned/MONTH")
    parser.add_argument("--radius-km",type=float,default=100,help="Circle radius in kilometers; default 100 is an exploratory screening choice")
    parser.add_argument("--mode",choices=["full-flights","points"],default="full-flights",
        help="Default full-flights: keep all available points for flights observed inside; points clips individual positions")
    parser.add_argument("--center-lat",type=float,default=DEFAULT_CENTER_LAT,help="Center latitude; default Vandenberg SLC-4E")
    parser.add_argument("--center-lon",type=float,default=DEFAULT_CENTER_LON,help="Center longitude; default Vandenberg SLC-4E")
    parser.add_argument("--days",nargs="+",type=int,help="Process only these fileset days, useful for a one-day test")
    parser.add_argument("--out",type=Path,help="Default filtered_sherlock/MONTH/full_flights_RADIUSkm_HASH; mode/region determine a separate folder")
    parser.add_argument("--batch-rows",type=int,default=100_000)
    parser.add_argument("--threads",type=int,default=4,help="Arrow thread capacity; files run one at a time")
    parser.add_argument("--refresh",action="store_true",help="Recompute outputs instead of resuming validated files")
    parser.add_argument("--dry-run",action="store_true",help="List input files and coverage without scanning track points")
    args=parser.parse_args(argv)
    try:
        first=date.fromisoformat(args.month+"-01")
        if first.strftime("%Y-%m")!=args.month:raise ValueError("Use --month YYYY-MM")
        days=set(args.days or range(1,calendar.monthrange(first.year,first.month)[1]+1))
        if not days or min(days)<1 or max(days)>calendar.monthrange(first.year,first.month)[1]:raise ValueError("Invalid fileset day")
        if not 1<=args.batch_rows<=1_000_000 or args.threads<1:raise ValueError("Use positive threads and batch-rows between 1 and 1000000")
        region=Circle(args.center_lat,args.center_lon,args.radius_km).validate()
        root=(args.cleaned or Path("cleaned")/args.month).resolve()
        source_report=root/"cleaning_report.json"
        if not source_report.is_file():raise ValueError("Not found: "+str(source_report)+"; pass --cleaned or run cleaning first")
        source=json.loads(source_report.read_text())
        if source.get("month")!=args.month:raise ValueError("Cleaning report month differs from --month")
        jobs,issues,missing=inventory(root,source,args.month,days)
        print(f"Circle: center ({region.center_lat}, {region.center_lon}); radius {region.radius_km:g} km; WGS84 horizontal distance",flush=True)
        print(f"Available cleaned track files: {len(jobs)}; input points: {sum(j['input_profile']['rows'] for j in jobs):,}",flush=True)
        if missing:print("No available cleaned tracks for fileset dates: "+", ".join(missing),flush=True)
        if args.dry_run:
            for job in jobs:print(job["fileset_date"],f"{job['input_profile']['rows']:,} rows",job["source"])
            for issue in issues:print("Excluded:",issue["id"],issue["reason"])
            return 3 if missing or issues else 0
        config=dict(version=VERSION,month=args.month,shape="circle",region=asdict(region),boundary="inclusive",distance_model="WGS84 geodesic horizontal",selection_mode=args.mode,
            selection="all available points for flight IDs observed inside circle" if args.mode=="full-flights" else "observed points inside circle only")
        tag=hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()[:12]
        prefix="full_flights" if args.mode=="full-flights" else "points"
        out=(args.out or Path("filtered_sherlock")/args.month/(f"{prefix}_{region.radius_km:g}km_"+tag)).resolve()
        if root==out or root in out.parents or out in root.parents:raise ValueError("Use a separate output folder outside the cleaned data tree")
        report_path=out/"filter_report.json"
        if report_path.is_file():
            previous=json.loads(report_path.read_text())
            if previous.get("configuration")!=config:raise ValueError("Output folder uses different filter settings; choose another --out")
        elif out.exists() and any(out.iterdir()):raise ValueError("Output folder is not empty; choose another --out")
        out.mkdir(parents=True,exist_ok=True)
        report=dict(configuration=config,started_utc=datetime.now(timezone.utc).isoformat(),status="running",
            source_cleaning_report=str(source_report),source_cleaning_status=source.get("status"),
            source_coverage_gaps=source.get("coverage_gaps",[]),selected_fileset_days=sorted(days),
            default_launch_pad="Vandenberg SLC-4E",default_center_source=CENTER_SOURCE,
            missing_fileset_dates=missing,excluded_inputs=issues,requested_inputs=[j["id"] for j in jobs],files={},
            notes=["Original cleaned and raw data are retained. Only completed manifest-listed track files are used.",
                "The circle includes its edge within numerical precision. No airport filter is applied; flights from any airport can match.",
                "Full-flights mode selects scoped flight IDs using observed points inside the circle, then retains every available row for those IDs across selected input files.",
                "Points mode clips individual positions. Full available tracks do not establish end-to-end flight coverage; IDs are not merged across different filesets.",
                "No positions, missing days or flights are interpolated. File dates are source fileset dates, not Pacific flight dates.",
                "Read output paths from files in this report; the directory may also hold cached days from earlier selections.",
                "Coordinates are interpreted as WGS84 latitude/longitude. Distance is horizontal; no altitude or launch-time filter is applied.",
                "This circle is an exploratory screening region, not a verified launch closure or causal impact zone.",
                "Rows retain input order and may need sorting by flight_id and timestamp_utc for analysis."])
        pa.set_cpu_count(args.threads);pa.set_io_thread_count(min(args.threads,4))
        with output_lock(out):
            save_json(report_path,report)
            selected_ids=None;selection_sha256=None
            if args.mode=="full-flights":
                try:
                    selected_ids,selection_sha256,selection=select_flights(jobs,region,out,args.batch_rows,args.refresh)
                    report["flight_selection"]={**selection,"selection_sha256":selection_sha256}
                    print(f"Flight selection complete: {len(selected_ids):,} IDs. Retaining all their available track points.",flush=True)
                    save_json(report_path,report)
                except (Exception,KeyboardInterrupt) as exc:
                    report.update(status="interrupted" if isinstance(exc,KeyboardInterrupt) else "filter_failed",selection_error=str(exc))
                    save_json(report_path,report);raise
            for index,job in enumerate(jobs,1):
                target=out/job["id"]
                print(f"[{index}/{len(jobs)}] {job['fileset_date']}: filtering {job['input_profile']['rows']:,} input points",flush=True)
                try:
                    result=filter_file(job,target,region,args.batch_rows,args.refresh,selected_ids,selection_sha256)
                    report["files"][job["id"]]=result
                    print(f"  Kept {result['matched_rows']:,}/{result['input_rows']:,} points; {result['retained_outside_region_rows']:,} retained outside circle"+(" (cached)" if result["cache_used"] else ""),flush=True)
                except (Exception,KeyboardInterrupt) as exc:
                    report["files"][job["id"]]=dict(status="interrupted" if isinstance(exc,KeyboardInterrupt) else "failed",error=str(exc),source=job["source"])
                    report["status"]="interrupted" if isinstance(exc,KeyboardInterrupt) else "filter_failed"
                    save_json(report_path,report)
                    raise
                save_json(report_path,report)
            report["input_rows"]=sum(r["input_rows"] for r in report["files"].values())
            report["matched_rows"]=sum(r["matched_rows"] for r in report["files"].values())
            report["retained_rows"]=report["matched_rows"]
            report["retained_outside_region_rows"]=sum(r["retained_outside_region_rows"] for r in report["files"].values())
            report["output_bytes"]=sum(r["output_bytes"] for r in report["files"].values())
            report["status"]="filter_complete_with_coverage_gaps" if missing or issues else "filter_complete"
            report["finished_utc"]=datetime.now(timezone.utc).isoformat()
            save_json(report_path,report)
        print(f"\nOutput: {out}\nRetained track points: {report['matched_rows']:,}\nReport: {report_path}")
        return 3 if missing or issues else 0
    except KeyboardInterrupt:
        print("Stopped; rerun the same command to reuse completed files.",file=sys.stderr);return 130
    except (ValueError,OSError,KeyError,pa.ArrowException) as exc:
        print("Filter error:",exc,file=sys.stderr);return 2


if __name__=="__main__":sys.exit(main())
