"""Bounded track scans and descriptive figures for an exported Sherlock route cohort."""
from collections import Counter
from dataclasses import asdict
import hashlib
import json
import math
from pathlib import Path
import random
import re
import sqlite3
import time

import matplotlib.pyplot as plt
from matplotlib.colors import LogNorm, Normalize
from matplotlib.dates import DateFormatter, DayLocator
from matplotlib.patches import Circle as PlotCircle
from matplotlib.ticker import FuncFormatter, MaxNLocator
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

import filter_sherlock as geo

VERSION = "1.0"
HOUR_US = 3_600_000_000
STAT_COLUMNS = ["flight_id", "track_points", "first_us", "last_us", "closest_approach_km",
                "inside_region_points", "altitude_min_ft", "altitude_max_ft", "max_ground_speed_knots",
                "altitude_observations", "speed_observations"]
MERGE_STATS = """INSERT INTO stats VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(flight_id) DO UPDATE SET
    track_points=stats.track_points+excluded.track_points,
    first_us=MIN(stats.first_us,excluded.first_us),last_us=MAX(stats.last_us,excluded.last_us),
    closest_approach_km=CASE WHEN excluded.closest_approach_km IS NULL THEN stats.closest_approach_km
      ELSE MIN(COALESCE(stats.closest_approach_km,excluded.closest_approach_km),excluded.closest_approach_km) END,
    inside_region_points=stats.inside_region_points+excluded.inside_region_points,
    altitude_min_ft=CASE WHEN excluded.altitude_min_ft IS NULL THEN stats.altitude_min_ft
      ELSE MIN(COALESCE(stats.altitude_min_ft,excluded.altitude_min_ft),excluded.altitude_min_ft) END,
    altitude_max_ft=CASE WHEN excluded.altitude_max_ft IS NULL THEN stats.altitude_max_ft
      ELSE MAX(COALESCE(stats.altitude_max_ft,excluded.altitude_max_ft),excluded.altitude_max_ft) END,
    max_ground_speed_knots=CASE WHEN excluded.max_ground_speed_knots IS NULL THEN stats.max_ground_speed_knots
      ELSE MAX(COALESCE(stats.max_ground_speed_knots,excluded.max_ground_speed_knots),excluded.max_ground_speed_knots) END,
    altitude_observations=stats.altitude_observations+excluded.altitude_observations,
    speed_observations=stats.speed_observations+excluded.speed_observations"""


def inventory(report_path, month, excluded_days=()):
    """Load and verify exported route-cohort Parquet files against route_filter_report.json."""
    report = json.loads(report_path.read_text())
    if report.get("configuration", {}).get("month") != month:
        raise ValueError("Route-filter report month differs from --month")
    region = geo.Circle(**report["configuration"]["region"]).validate()
    root, files, issues = report_path.parent, {}, []
    for key, item in report.get("files", {}).items():
        match = re.match(r"sherlock/(\d{8})/(?:IFF|RD|EV)/", key)
        if not match or Path(key).is_absolute() or ".." in Path(key).parts:
            issues.append("Excluded invalid route-export ID: " + key); continue
        day = f"{match[1][:4]}-{match[1][4:6]}-{match[1][6:]}"
        if day[:7] != month or int(day[-2:]) in excluded_days:
            continue
        if item.get("status") != "complete":
            issues.append("Excluded unfinished route export: " + key); continue
        path = root / "data" / key
        if not path.is_file():
            path = Path(item.get("output", ""))
        try:
            info = geo.profile(path)
            if info["rows"] != item.get("retained_rows") or info["bytes"] != item.get("output_bytes"):
                raise ValueError("row count or size differs from route export report")
            files[key] = dict(item, resolved_path=str(path.resolve()), profile=info, fileset_date=day)
        except (OSError, ValueError, pa.ArrowException) as exc:
            issues.append(f"Excluded {key}: {exc}")
    if not any(item.get("kind") == "track_points" for item in files.values()):
        raise ValueError("No validated exported track files. Finish filter_sherlock_routes.py without --plan-only first.")
    if not report.get("status", "").startswith("export_complete"):
        issues.append("Route export is unfinished; figures use only the committed exports listed here.")
    return report, region, files, issues


def cohort_table(root, report):
    """Read and SHA-256-verify the selected_flights.parquet cohort metadata table."""
    path = root / "selected_flights.parquet"
    if not path.is_file():
        path = Path(report.get("selection", {}).get("selected_flights_file", ""))
    table = pq.read_table(path)
    required = {"flight_id", "fileset_date", "route_origin", "route_destination", "selection_reason",
                "observed_inside_region", "selected_by_route", "route_airport_source"}
    if not required <= set(table.column_names):
        raise ValueError("Selected-flight table is missing cohort/provenance columns")
    if table.num_rows != report.get("selection", {}).get("selected_flight_ids"):
        raise ValueError("Cohort ID count differs from route-filter report")
    ids = table["flight_id"].to_pylist()
    if any(not isinstance(fid, str) or not fid for fid in ids) or len(set(ids)) != len(ids):
        raise ValueError("Cohort IDs must be nonempty and unique")
    digest = hashlib.sha256()
    for fid in sorted(ids):
        encoded = fid.encode(); digest.update(len(encoded).to_bytes(8,"big")); digest.update(encoded)
    if digest.hexdigest() != report.get("selection", {}).get("selection_sha256"):
        raise ValueError("Cohort ID hash differs from route-filter report")
    return table.to_pandas(), path.resolve()


def create_database(path):
    """Create a fresh SQLite accumulator for per-flight track stats, grid cells, hours, and samples."""
    for name in (str(path), str(path)+"-journal", str(path)+"-wal", str(path)+"-shm"):
        Path(name).unlink(missing_ok=True)
    db = sqlite3.connect(path)
    db.execute("PRAGMA cache_size=-65536")
    db.execute("PRAGMA temp_store=FILE")
    db.executescript("""
        CREATE TABLE stats(flight_id TEXT PRIMARY KEY,track_points INTEGER,first_us INTEGER,last_us INTEGER,
          closest_approach_km REAL,inside_region_points INTEGER,altitude_min_ft REAL,altitude_max_ft REAL,
          max_ground_speed_knots REAL,altitude_observations INTEGER,speed_observations INTEGER);
        CREATE TABLE cells(flight_id TEXT,cell INTEGER,PRIMARY KEY(flight_id,cell));
        CREATE TABLE hours(flight_id TEXT,utc_hour INTEGER,PRIMARY KEY(flight_id,utc_hour));
        CREATE TABLE samples(flight_id TEXT,x REAL,y REAL);
        CREATE TABLE days(flight_id TEXT,fileset_date TEXT,PRIMARY KEY(flight_id,fileset_date));
    """)
    return db


def unique_pairs(ids, values, second):
    """Deduplicate (flight_id, integer_value) pairs in Arrow before SQLite INSERT OR IGNORE."""
    if not len(values):
        return []
    table = pa.table({"flight_id": ids, second: pa.array(values, type=pa.int64())})
    return [(row["flight_id"], row[second]) for row in table.group_by(["flight_id", second]).aggregate([]).to_pylist()]


def summarize_file(item, region, cache_root, sample_ids, view_km, grid_km, batch_rows=100_000, refresh=False):
    """Stream one exported track file into a cached per-file SQLite summary database."""
    bins = int(math.ceil(2 * view_km / grid_km))
    config = dict(version=VERSION, profile=item["profile"], region=asdict(region), view_km=view_km,
                  bins=bins, sample_ids=sorted(sample_ids), sample_limit_per_id=500)
    tag = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    target, sidecar = cache_root / (tag+".sqlite"), cache_root / (tag+".json")
    if not refresh and target.is_file() and sidecar.is_file():
        try:
            cached = json.loads(sidecar.read_text())
            count_keys=("input_rows","analyzed_rows","invalid_required_rows","missing_distance_rows")
            if (cached.get("configuration") == config and cached.get("bytes") == target.stat().st_size
                    and all(isinstance(cached.get(k),int) and cached[k]>=0 for k in count_keys)
                    and cached["input_rows"]==item["profile"]["rows"]
                    and cached["analyzed_rows"]+cached["invalid_required_rows"]==cached["input_rows"]):
                with sqlite3.connect(target.as_uri()+"?mode=ro", uri=True) as check:
                    rows = check.execute("SELECT COALESCE(SUM(track_points),0) FROM stats").fetchone()[0]
                if rows == cached.get("analyzed_rows"):
                    return {**cached, "cache_used": True, "cache": str(target)}
        except (OSError, ValueError, sqlite3.DatabaseError):
            pass
    path = Path(item["resolved_path"])
    file = pq.ParquetFile(path)
    required = ["flight_id", "timestamp_utc", "latitude", "longitude", geo.DISTANCE_COLUMN, geo.INSIDE_COLUMN]
    if not set(required) <= set(file.schema_arrow.names):
        raise ValueError("Route-export track columns are missing: " + str(path))
    if not pa.types.is_timestamp(file.schema_arrow.field("timestamp_utc").type) or file.schema_arrow.field("timestamp_utc").type.tz != "UTC":
        raise ValueError("Track timestamps must be timezone-aware UTC")
    columns = required + [c for c in ("altitude_ft", "ground_speed_knots") if c in file.schema_arrow.names]
    partial = target.with_suffix(".sqlite.part")
    db = create_database(partial)
    samples, sample_seen, rng = {}, Counter(), random.Random(42)
    counts = Counter(input_rows=0, analyzed_rows=0, invalid_required_rows=0, missing_distance_rows=0)
    started = last = time.monotonic()
    committed = False
    try:
        for batch in file.iter_batches(batch_size=batch_rows, columns=columns):
            counts["input_rows"] += batch.num_rows
            table = pa.Table.from_batches([batch])
            lat = pc.cast(table["latitude"], pa.float64()).to_numpy()
            lon = pc.cast(table["longitude"], pa.float64()).to_numpy()
            valid = (np.isfinite(lat) & np.isfinite(lon) & (np.abs(lat)<=90) & (np.abs(lon)<=180)
                     & pc.is_valid(table["flight_id"]).to_numpy() & pc.is_valid(table["timestamp_utc"]).to_numpy())
            counts["invalid_required_rows"] += int((~valid).sum())
            table = table.filter(pa.array(valid))
            if not table.num_rows:
                continue
            n = table.num_rows; counts["analyzed_rows"] += n
            ids = pc.cast(table["flight_id"], pa.string())
            times = pc.cast(pc.cast(table["timestamp_utc"], pa.timestamp("us",tz="UTC"),safe=False), pa.int64())
            distance = pc.cast(table[geo.DISTANCE_COLUMN], pa.float64())
            distance = pc.if_else(pc.is_finite(distance),distance,pa.scalar(None,pa.float64()))
            inside = pc.cast(pc.fill_null(table[geo.INSIDE_COLUMN], False), pa.int64())
            values = {"flight_id": ids, "n": pa.array(np.ones(n,dtype=np.int64)), "time": times,
                      "distance": distance, "inside": inside,
                      "altitude": pc.cast(table["altitude_ft"],pa.float64()) if "altitude_ft" in columns else pa.nulls(n,pa.float64()),
                      "speed": pc.cast(table["ground_speed_knots"],pa.float64()) if "ground_speed_knots" in columns else pa.nulls(n,pa.float64())}
            for name in ("altitude","speed"):
                values[name]=pc.if_else(pc.is_finite(values[name]),values[name],pa.scalar(None,pa.float64()))
            groups = pa.table(values).group_by("flight_id").aggregate([
                ("n","sum"),("time","min"),("time","max"),("distance","min"),("inside","sum"),
                ("altitude","min"),("altitude","max"),("speed","max"),("altitude","count"),("speed","count")])
            db.executemany(MERGE_STATS, [tuple(row.values()) for row in groups.to_pylist()])
            hours = times.to_numpy() // HOUR_US
            db.executemany("INSERT OR IGNORE INTO hours VALUES(?,?)", unique_pairs(ids, hours, "utc_hour"))
            # Reuse stored distance to restrict expensive geodesic projection to the local map view.
            distances = distance.to_numpy()
            counts["missing_distance_rows"] += int((~np.isfinite(distances)).sum())
            nearby = np.isfinite(distances) & (distances <= view_km*math.sqrt(2)+1e-6)
            local = table.filter(pa.array(nearby))
            if local.num_rows:
                lon = pc.cast(local["longitude"],pa.float64()).to_numpy()
                lat = pc.cast(local["latitude"],pa.float64()).to_numpy()
                azimuth, _, meters = geo.GEOD.inv(np.full(len(lon),region.center_lon), np.full(len(lat),region.center_lat),lon,lat)
                angle = np.radians(azimuth); kilometers = np.asarray(meters)/1000
                # Convert geodesic distance and forward azimuth into local north/east km coordinates.
                x, y = kilometers*np.sin(angle), kilometers*np.cos(angle)
                keep = (np.abs(x)<=view_km) & (np.abs(y)<=view_km)
                local_ids = local["flight_id"].filter(pa.array(keep)); x, y = x[keep], y[keep]
                ix = np.minimum(bins-1,np.floor((x+view_km)/(2*view_km)*bins).astype(np.int64))
                iy = np.minimum(bins-1,np.floor((y+view_km)/(2*view_km)*bins).astype(np.int64))
                db.executemany("INSERT OR IGNORE INTO cells VALUES(?,?)",unique_pairs(local_ids,iy*bins+ix,"cell"))
                if sample_ids:
                    sample_mask = pc.is_in(local_ids,value_set=pa.array(sorted(sample_ids),type=pa.string())).to_numpy()
                    for fid, px, py in zip(local_ids.filter(pa.array(sample_mask)).to_pylist(),x[sample_mask],y[sample_mask]):
                        points = samples.setdefault(fid,[]); sample_seen[fid]+=1
                        # Vitter reservoir sampling caps local map dots at 500 per sampled ID per file.
                        if len(points)<500:
                            points.append((float(px),float(py)))
                        else:
                            index = rng.randrange(sample_seen[fid])
                            if index<500:
                                points[index]=(float(px),float(py))
            if time.monotonic()-last>=10:
                print(f"  {item['fileset_date']}: {counts['input_rows']:,}/{item['profile']['rows']:,} track records summarized",flush=True)
                db.commit(); last=time.monotonic()
        db.executemany("INSERT INTO samples VALUES(?,?,?)",[(fid,x,y) for fid,points in samples.items() for x,y in points])
        db.commit()
        if geo.profile(path)!=item["profile"]:
            raise ValueError("Track file changed during EDA; retry after export finishes")
        if counts["input_rows"]!=item["profile"]["rows"]:
            raise ValueError("Track input row accounting failed")
        db.close(); db=None
        partial.replace(target); committed=True
        result=dict(configuration=config,**counts,bytes=target.stat().st_size,elapsed_seconds=round(time.monotonic()-started,2),cache=str(target),cache_used=False)
        geo.save_json(sidecar,result)
        return result
    finally:
        if db is not None:
            db.close()
        if not committed:
            partial.unlink(missing_ok=True)


def merge_cache(db, result, day):
    """Merge a cached per-file SQLite summary into the combined route-cohort SQLite database."""
    source=sqlite3.connect(Path(result["cache"]).as_uri()+"?mode=ro",uri=True)
    try:
        cursor=source.execute("SELECT * FROM stats")
        while rows:=cursor.fetchmany(100_000):
            db.executemany(MERGE_STATS,rows)
            db.executemany("INSERT OR IGNORE INTO days VALUES(?,?)",[(row[0],day) for row in rows])
        for table in ("cells","hours","samples"):
            cursor=source.execute("SELECT * FROM "+table)
            while rows:=cursor.fetchmany(100_000):
                placeholders=",".join("?" for _ in rows[0])
                db.executemany(f"INSERT OR IGNORE INTO {table} VALUES({placeholders})",rows)
        db.commit()
    finally:
        source.close()


def ecdf(ax, values, label, color):
    """Plot an empirical cumulative distribution step curve (0–100%) on ax."""
    values=np.sort(pd.Series(values).dropna().to_numpy(dtype=float))
    if len(values):
        ax.step(np.r_[values[0],values],np.r_[0,100*np.arange(1,len(values)+1)/len(values)],
                where="post",label=label,color=color,lw=2)


def positive_axis(ax, values, threshold, ticks):
    """Configure a nonnegative x-axis, switching to symlog above threshold for skewed tails."""
    finite=pd.Series(values).dropna()
    maximum=max(1.,float(finite.max())*1.05) if len(finite) else 1.
    ax.set_xlim(0,maximum)
    if maximum>threshold:
        ax.set_xscale("symlog",linthresh=threshold)
        shown=[value for value in ticks if value<=maximum]
        ax.set_xticks(shown)
    else:
        ax.xaxis.set_major_locator(MaxNLocator(5))
    ax.xaxis.set_major_formatter(FuncFormatter(lambda value,pos:f"{value:g}"))


def spatial_axes(ax,region,view_km,airports=None):
    """Configure equal-aspect km axes with the screening circle and projected regional airports."""
    ax.add_patch(PlotCircle((0,0),region.radius_km,fill=False,edgecolor="#263E53",lw=1.7,label=f"{region.radius_km:g} km screening circle",zorder=4))
    ax.scatter([0],[0],marker="*",s=100,color="#263E53",zorder=5)
    if airports is not None:
        for row in airports.loc[airports.iata.isin(["LAX","SFO","SEA","SAN","SBA","SMX","SBP"])].itertuples():
            if pd.isna(row.lat) or pd.isna(row.lon):
                continue
            azimuth,_,meters=geo.GEOD.inv(region.center_lon,region.center_lat,float(row.lon),float(row.lat))
            x=meters/1000*math.sin(math.radians(azimuth)); y=meters/1000*math.cos(math.radians(azimuth))
            if abs(x)<=view_km and abs(y)<=view_km:
                ax.scatter([x],[y],s=15,marker="^",color="#263E53",zorder=5)
                ax.annotate(row.iata,(x,y),xytext=(3,3),textcoords="offset points",fontsize=8,zorder=5)
    ax.set(xlim=(-view_km,view_km),ylim=(-view_km,view_km),xlabel="East/west distance from center (km)",ylabel="North/south distance from center (km)")
    ax.set_aspect("equal"); ax.grid(alpha=.15)


def run(report_path,month,days,figures,tables,summary,notes,*,cache_root,batch_rows=100_000,
        view_km=None,grid_km=10,excluded_days=(),refresh=False,event_counts=False,airports=None):
    """Aggregate exported route-cohort track statistics and generate descriptive tables and figures."""
    report_path=Path(report_path).resolve()
    report,region,files,issues=inventory(report_path,month,set(excluded_days))
    cohort,cohort_path=cohort_table(report_path.parent,report)
    view_km=float(region.radius_km*3 if view_km is None else view_km)
    if not math.isfinite(view_km) or not math.isfinite(grid_km) or not region.radius_km<=view_km<=20_000 or grid_km<=0:
        raise ValueError("Use a finite track view >= circle radius and <= 20000 km, and grid-km > 0")
    bins=int(math.ceil(2*view_km/grid_km))
    if bins>1000:
        raise ValueError("Track grid would exceed 1000 bins per axis; increase --track-grid-km")
    tracks=[item for item in files.values() if item["kind"]=="track_points"]
    available_days={item["fileset_date"] for item in tracks}
    eligible=cohort.loc[cohort.fileset_date.isin(available_days)]
    sample_ids=set()
    for geographic in (True,False):
        group=eligible.loc[eligible.observed_inside_region.eq(geographic),"flight_id"]
        sample_ids.update(sorted(group,key=lambda fid:hashlib.sha256(fid.encode()).digest())[:20])
    cache_root=Path(cache_root).resolve()
    for protected in (report_path.parent,Path(report["configuration"]["cleaned"]).resolve()):
        if cache_root==protected or protected in cache_root.parents:
            raise ValueError("Write the EDA cache outside filtered and cleaned input folders")
    cache_root.mkdir(parents=True,exist_ok=True)
    work=tables.parent/"route_eda_work.sqlite"
    db=create_database(work); results=[]
    try:
        with geo.output_lock(cache_root):
            for index,item in enumerate(tracks,1):
                print(f"[Track EDA {index}/{len(tracks)}] {item['fileset_date']}: {item['profile']['rows']:,} records",flush=True)
                result=summarize_file(item,region,cache_root,sample_ids,view_km,grid_km,batch_rows,refresh)
                print("  "+("Reused cached summaries" if result["cache_used"] else f"Summarized {result['analyzed_rows']:,} records"),flush=True)
                results.append(result); merge_cache(db,result,item["fileset_date"])
        metrics=pd.read_sql_query("SELECT * FROM stats ORDER BY flight_id",db)
        metrics["first_observed_utc"]=pd.to_datetime(metrics.pop("first_us"),unit="us",utc=True)
        metrics["last_observed_utc"]=pd.to_datetime(metrics.pop("last_us"),unit="us",utc=True)
        metrics["observed_span_minutes"]=(metrics.last_observed_utc-metrics.first_observed_utc).dt.total_seconds()/60
        metadata=cohort.rename(columns={"fileset_date":"cohort_fileset_date","observed_inside_region":"cohort_geographic_match"})
        metrics=metrics.merge(metadata,on="flight_id",how="left",validate="one_to_one",indicator=True)
        missing_cohort=int(metrics._merge.eq("left_only").sum()); metrics=metrics.drop(columns="_merge")
        metrics["observed_inside_export"]=metrics.inside_region_points.gt(0)
        metrics.to_parquet(tables/"sherlock_flight_track_summary.parquet",index=False,compression="zstd")
        metrics.nlargest(50,"observed_span_minutes").to_csv(tables/"sherlock_longest_observed_spans.csv",index=False)
        # Unique scoped IDs per source day, not summed track records or physical flight departures.
        daily_raw=pd.read_sql_query("SELECT d.fileset_date,d.flight_id FROM days d",db).merge(
            cohort[["flight_id","observed_inside_region"]],on="flight_id",how="left",validate="many_to_one")
        rows=[]
        for day in days:
            stamp=day.date().isoformat(); group=daily_raw.loc[daily_raw.fileset_date.eq(stamp)]
            rows.append(dict(date=day,available=stamp in available_days,
                             track_bearing_ids=len(group) if stamp in available_days else np.nan,
                             geographic_match_ids=int(group.observed_inside_region.eq(True).sum()) if stamp in available_days else np.nan,
                             route_only_ids=int(group.observed_inside_region.eq(False).sum()) if stamp in available_days else np.nan,
                             unknown_provenance_ids=int(group.observed_inside_region.isna().sum()) if stamp in available_days else np.nan))
        daily=pd.DataFrame(rows).set_index("date"); daily.to_csv(tables/"sherlock_route_daily_ids.csv")
        grid=np.zeros((bins,bins),dtype=np.int64)
        for cell,count in db.execute("SELECT cell,COUNT(*) FROM cells GROUP BY cell"):
            grid[cell//bins,cell%bins]=count
        samples=pd.read_sql_query("SELECT * FROM samples",db)
        hours=pd.read_sql_query("SELECT * FROM hours",db)
        hours["observed_hour_utc"]=pd.to_datetime(hours.utc_hour,unit="h",utc=True)
        local=hours.observed_hour_utc.dt.tz_convert("America/Los_Angeles")
        hours["pacific_date"]=local.dt.tz_localize(None).dt.normalize(); hours["pacific_hour"]=local.dt.hour
        hourly=(hours.drop_duplicates(["flight_id","pacific_date","pacific_hour"])
                .groupby(["pacific_date","pacific_hour"]).size().rename("observed_ids").reset_index())
        hourly.to_csv(tables/"sherlock_route_hourly_presence.csv",index=False)
    finally:
        db.close(); work.unlink(missing_ok=True)
    row_counts=Counter()
    for item in files.values():
        row_counts[item["kind"]]+=item["profile"]["rows"]
    route_summary=dict(version=VERSION,route_report=str(report_path),route_export_status=report.get("status"),
        region=asdict(region),validated_export_files=len(files),rows_by_kind=dict(row_counts),
        track_rows_scanned_this_run=sum(r["input_rows"] for r in results if not r["cache_used"]),
        track_rows_represented=sum(r["input_rows"] for r in results),invalid_required_track_rows=sum(r["invalid_required_rows"] for r in results),
        missing_distance_rows=sum(r["missing_distance_rows"] for r in results),
        cache_files_reused=sum(r["cache_used"] for r in results),available_fileset_days=len(available_days),
        missing_or_unselected_fileset_dates=[d.date().isoformat() for d in days if d.date().isoformat() not in available_days],
        track_bearing_scoped_ids=len(metrics),cohort_ids_without_exported_points=int((~eligible.flight_id.isin(metrics.flight_id)).sum()),
        exported_ids_missing_cohort_metadata=missing_cohort,cohort_selection=report.get("selection",{}),
        restriction_window_analysis="pending_verified_airspace_boundaries_and_active_times",grid_km_actual=2*view_km/bins,
        map_view_km=view_km,comparison_screening=report["configuration"].get("comparison_screening"),
        sample_ids=sorted(sample_ids),input_files=files,cache_results=results)
    summary["sherlock_routes"]=route_summary
    notes.extend(issues)
    notes.extend([
        "Sherlock route-cohort graphs use only validated exported files listed in the supplied route report. BTS/weather/fuel graphs describe their separate collected populations; no BTS-to-Sherlock flight match is assumed.",
        "The cohort contains geographic matches plus qualifying directed airport-pair route members. An outside-only route member is not a verified rerouted or affected flight.",
        "Daily Sherlock counts use source fileset dates and scoped IDs. Hourly presence uses actual recorded timestamps converted to Pacific time; it is not a departure/arrival count.",
        "Observed span is the difference between first and last recorded timestamps, including gaps. It is not complete-flight airtime. No flown-distance, fuel-burn or causal impact estimate is computed.",
        "Restriction-window grouping is pending verified historical airspace boundaries and active start/end times. Calendar-screened source-day candidates are not final nonrestriction control windows.",
        "Each spatial cell counts a scoped ID at most once across the selected inputs. Positions are not interpolated between cells; the map is cropped while the saved tracks remain full.",
    ])
    if missing_cohort:
        notes.append(f"{missing_cohort} exported track IDs lack cohort metadata; they remain in track summaries and are not silently assigned a selection group.")
    if metrics.empty:
        notes.append("Validated exports contain no analyzable track positions; track distribution plots omitted.")
        return
    colors=["#2262A5","#DE783C"]
    fig,ax=plt.subplots(figsize=(12,6))
    ax.bar(daily.index,daily.geographic_match_ids,color=colors[0],label="Geographic-match IDs")
    ax.bar(daily.index,daily.route_only_ids,bottom=daily.geographic_match_ids,color=colors[1],label="Added route-only IDs")
    if daily.unknown_provenance_ids.fillna(0).sum():
        ax.bar(daily.index,daily.unknown_provenance_ids,bottom=daily.geographic_match_ids+daily.route_only_ids,color="#8A929C",label="Missing cohort provenance")
    absent=daily.index[~daily.available]
    for day in absent:
        ax.axvspan(day-pd.Timedelta(hours=12),day+pd.Timedelta(hours=12),color="#8A929C",alpha=.18)
        if len(absent)<=5:
            ax.text(day,.98,f"{day:%b %d}\ngap",transform=ax.get_xaxis_transform(),ha="center",va="top",fontsize=8,color="#475569")
    ax.set(title="Selected flights with exported track positions",ylabel="Unique scoped IDs per source day")
    ax.set_xlim(days[0]-pd.Timedelta(hours=12),days[-1]+pd.Timedelta(hours=12))
    ax.xaxis.set_major_locator(DayLocator(interval=3));ax.xaxis.set_major_formatter(DateFormatter("%b %d"))
    ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    ax.legend(); fig.autofmt_xdate()
    figures.save(fig,"sherlock_route_daily_flights","Blue and orange use cohort-selection provenance. One ID is counted once per source day.\nShaded dates are unavailable, excluded or unselected; they are not zero-traffic observations.")

    fig,ax=plt.subplots(figsize=(10,9))
    masked=np.ma.masked_where(grid==0,grid)
    maximum=int(grid.max());norm=LogNorm(vmin=1,vmax=maximum) if maximum>1 else Normalize(vmin=0,vmax=1)
    image=ax.imshow(masked,origin="lower",extent=(-view_km,view_km,-view_km,view_km),cmap="YlOrRd",norm=norm,interpolation="nearest")
    spatial_axes(ax,region,view_km,airports); ax.set_title("Recorded flight presence near the launch site")
    colorbar=fig.colorbar(image,ax=ax,shrink=.75,label="Unique scoped flight IDs per cell"+(" (log scale)" if maximum>1 else ""))
    if maximum<=10:
        colorbar.set_ticks(list(range(1,max(1,maximum)+1)))
        colorbar.ax.yaxis.set_major_formatter(FuncFormatter(lambda value,pos:f"{value:g}"))
    figures.save(fig,"sherlock_route_spatial_presence",f"All valid exported positions in the local view; cells are {2*view_km/bins:g} km wide. Each ID counts once per cell.\nBlank = no retained observed positions, not verified absence of traffic. Circle is a screening region, not a closure.")
    grid_rows=[dict(x_center_km=-view_km+(col+.5)*2*view_km/bins,y_center_km=-view_km+(row+.5)*2*view_km/bins,scoped_ids=int(grid[row,col]))
               for row,col in zip(*np.nonzero(grid))]
    pd.DataFrame(grid_rows,columns=["x_center_km","y_center_km","scoped_ids"]).to_csv(tables/"sherlock_route_spatial_cells.csv",index=False)

    fig,ax=plt.subplots(figsize=(10,9))
    if len(samples):
        samples=samples.merge(cohort[["flight_id","observed_inside_region"]],on="flight_id",how="left",validate="many_to_one")
        for flag,color,label in [(True,colors[0],"Geographic-match sample"),(False,colors[1],"Added route-only sample")]:
            group=samples.loc[samples.observed_inside_region.eq(flag)]
            if len(group): ax.scatter(group.x,group.y,s=3,alpha=.35,color=color,label=label,rasterized=True)
    spatial_axes(ax,region,view_km,airports); ax.set_title("Sampled recorded position traces"); ax.legend(fontsize=9,markerscale=2)
    figures.save(fig,"sherlock_route_sample_positions","Deterministic sample of up to 20 IDs per selection group; at most 500 local positions per ID per input file.\nDots are recorded positions; no lines bridge missing observations. Saved full tracks are not sampled.")

    fig,axes=plt.subplots(1,2,figsize=(12,6))
    for flag,color,label in [(True,colors[0],"Geographic matches"),(False,colors[1],"Added route-only")]:
        group=metrics.loc[metrics.cohort_geographic_match.eq(flag)]
        ecdf(axes[0],group.closest_approach_km,label,color)
        ecdf(axes[1],group.observed_span_minutes,label,color)
    axes[0].axvline(region.radius_km,color="#64748B",ls="--",lw=1)
    axes[0].set(title="Closest recorded approach per ID",xlabel="Minimum surface distance from center (km)",ylabel="IDs at or below value (%)",ylim=(0,100))
    positive_axis(axes[0],metrics.closest_approach_km,region.radius_km,
                  [0]+[region.radius_km*scale for scale in (.5,1,2,5,10,20,50,100,200)])
    axes[1].set(title="Observed track time span per ID",xlabel="First-to-last observation span (minutes)",ylim=(0,100))
    positive_axis(axes[1],metrics.observed_span_minutes,30,[0,15,30,60,120,240,480,1440,2880,10080])
    axes[0].legend(fontsize=9)
    figures.save(fig,"sherlock_route_track_distributions","Each scoped ID contributes once; full observed ranges are retained, including extreme values.\nClosest approach uses recorded points. Observation span includes surveillance gaps and is not flight airtime.")

    fig,axes=plt.subplots(1,2,figsize=(12,6))
    for ax,column,title,label in [(axes[0],"altitude_max_ft","Maximum recorded altitude per ID","Reported altitude (feet)"),
                                  (axes[1],"max_ground_speed_knots","Maximum recorded ground speed per ID","Reported ground speed (knots)")]:
        ecdf(ax,metrics[column],"All track-bearing IDs",colors[0]); ax.set(title=title,xlabel=label,ylabel="IDs at or below value (%)",ylim=(0,100))
    figures.save(fig,"sherlock_route_altitude_speed","One maximum per scoped ID with available values; missing altitude/speed values are excluded from that panel.\nReported extrema are descriptive quality checks, not validated aircraft performance or fuel-burn inputs.")

    routed=metrics.dropna(subset=["route_origin","route_destination"]).copy()
    if len(routed):
        routed["route"]=routed.route_origin+" → "+routed.route_destination
        route_counts=routed.groupby(["route","cohort_geographic_match"]).size().unstack(fill_value=0)
        route_counts=route_counts.reindex(columns=[True,False],fill_value=0).rename(columns={True:"geographic_matches",False:"added_route_only"})
        route_counts["total"]=route_counts.sum(axis=1); route_counts.to_csv(tables/"sherlock_route_track_counts.csv")
        show=route_counts.nlargest(15,"total").sort_values("total")
        fig,ax=plt.subplots(figsize=(12,8)); ax.barh(show.index,show.geographic_matches,color=colors[0],label="Geographic matches")
        ax.barh(show.index,show.added_route_only,left=show.geographic_matches,color=colors[1],label="Added route-only")
        ax.set(title="Most represented directed airport pairs",xlabel="Track-bearing scoped IDs in exported inputs"); ax.legend(fontsize=9)
        figures.save(fig,"sherlock_route_airport_pairs","Top 15 resolved pairs among track-bearing IDs, including geographic matches on pairs that did not qualify for expansion.\nAn airport pair can use several airways; route membership does not establish closure exposure.")

    heat=hourly.loc[hourly.pacific_date.isin(days)].pivot(index="pacific_date",columns="pacific_hour",values="observed_ids").reindex(index=days,columns=range(24))
    heat.to_csv(tables/"sherlock_route_hourly_heatmap.csv",index_label="pacific_date")
    fig,ax=plt.subplots(figsize=(12,7))
    image=ax.imshow(np.ma.masked_invalid(heat.to_numpy(dtype=float)),aspect="auto",cmap="Blues",vmin=0)
    ax.set_xticks(range(24)); ax.set_yticks(range(0,len(days),2)); ax.set_yticklabels([f"{d:%b %d}" for d in days[::2]])
    ax.set(title="When selected flight IDs have recorded positions",xlabel="Observed hour (Pacific)",ylabel="Pacific observation date"); ax.grid(False)
    fig.colorbar(image,ax=ax,label="Unique scoped IDs observed during hour")
    figures.save(fig,"sherlock_route_hourly_presence","One ID counts once per Pacific date/hour, using all exported positions, including outside the circle.\nBlank cells have no observations or unverified coverage; counts are not scheduled departures or restriction-window totals.")

    route_summary["observed_inside_export_ids"]=int(metrics.observed_inside_export.sum())
    route_summary["outside_only_export_ids"]=int((~metrics.observed_inside_export).sum())
    route_summary["median_observed_span_min"]=float(metrics.observed_span_minutes.median())
    route_summary["median_track_records_per_id"]=float(metrics.track_points.median())
    route_summary["event_rows_scanned"]=0
    if event_counts:
        events=Counter()
        for item in files.values():
            if item["kind"]!="ev_records": continue
            if "EvType" not in pq.ParquetFile(item["resolved_path"]).schema_arrow.names:
                notes.append("EV-label graph omitted for a file without EvType: "+item["resolved_path"])
                continue
            route_summary["event_rows_scanned"]+=item["profile"]["rows"]
            for batch in pq.ParquetFile(item["resolved_path"]).iter_batches(batch_size=batch_rows,columns=["EvType"]):
                values=pc.value_counts(pc.fill_null(pc.cast(batch.column(0),pa.string()),"Unknown")).to_pylist()
                events.update({row["values"]:row["counts"] for row in values})
        if events:
            series=pd.Series(events).sort_values(ascending=False); series.rename("event_records").to_csv(tables/"sherlock_route_event_types.csv",index_label="EvType")
            show=series.head(15).iloc[::-1]; fig,ax=plt.subplots(figsize=(12,7)); ax.barh(show.index,show,color="#298777")
            ax.set(title="Flight-event labels in the selected cohort",xlabel="Filtered EV records")
            figures.save(fig,"sherlock_route_event_types","Only validated filtered EV exports are counted. Each flight can have multiple events.\nRaw event labels are retained; tEv units, closure exposure and event meaning are not inferred here.")
    return metrics
