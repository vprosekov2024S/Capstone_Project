#!/usr/bin/env python3
"""Explain track QC failures without changing thresholds or assigning exposure."""
import argparse
import json
import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/capstone-matplotlib")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from memo_common import fresh_output, identity, manifest, write_json
from memo_tracks import GEOD, measure_selected, segment_data, validated_paths
from memo_pipeline import write_html


def diagnose_frame(frame, gap=120, speed_limit=750):
    """Classify track QC failures, extract contiguous >=3-point blocks, and compute segment metrics."""
    f, invalid, duplicates, conflicts, dt, km, speed, good = segment_data(frame, gap, speed_limit)
    gap_bad, speed_bad = dt > gap, speed > speed_limit
    other = invalid > 0 or conflicts > 0 or len(f) < 3 or bool((dt <= 0).any())
    kind = "both" if gap_bad.any() and speed_bad.any() else "gap_only" if gap_bad.any() else "speed_only" if speed_bad.any() else "pass"
    if other:
        kind = "other_quality_failure"
    starts = np.r_[0, np.flatnonzero(~good) + 1]
    ends = np.r_[np.flatnonzero(~good), len(f) - 1]
    blocks = []
    for first, last in zip(starts, ends):
        if last - first + 1 < 3:
            continue
        a, b = f.iloc[first], f.iloc[last]
        blocks.append(dict(start_utc=a.timestamp_utc.isoformat(), end_utc=b.timestamp_utc.isoformat(),
            start_longitude=float(a.longitude), start_latitude=float(a.latitude),
            end_longitude=float(b.longitude), end_latitude=float(b.latitude),
            points=int(last-first+1), observed_span_min=float(dt[first:last].sum()/60),
            distance_km=float(km[first:last].sum())))
    result = dict(failure_class=kind, recomputed_pass=kind == "pass", invalid_rows=invalid,
        conflicting_timestamp_rows=conflicts, points=len(f), duplicates_removed=duplicates,
        gap_segments=int(gap_bad.sum()), speed_segments=int(speed_bad.sum()),
        rejected_segments=int((~good).sum()),
        max_gap_seconds=float(dt.max()) if len(dt) else np.nan,
        max_implied_speed_knots=float(speed.max()) if len(speed) else np.nan,
        span_inside_long_gaps_min=float(dt[gap_bad].sum()/60),
        total_observed_span_min=float(dt.sum()/60), contiguous_blocks=len(blocks),
        longest_block_min=max((b["observed_span_min"] for b in blocks), default=0),
        longest_block_points=max((b["points"] for b in blocks), default=0))
    return result, blocks, f, dt, km, speed, good


def route_summary(f):
    """Aggregate track QC, passing-date, 10-minute-block, and endpoint counts by directed route."""
    return f.groupby(["route_origin", "route_destination"], dropna=False).agg(
        scoped_tracks=("flight_id", "size"), passing_tracks=("recomputed_pass", "sum"),
        source_dates=("fileset_date", "nunique"),
        passing_source_dates=("passing_date", "nunique"),
        failed_with_10min_block=("failed_has_10min_block", "sum"),
        endpoint_compatible_tracks=("endpoint_compatible", "sum"),
        endpoint_compatible_dates=("endpoint_date", "nunique")).reset_index()


def run(measurement, cohort_path, airports_path, out):
    """Diagnose track QC failures for a measured cohort and write tables, figures, and HTML summary."""
    measurement = Path(measurement)
    prior = json.loads((measurement / "manifest.json").read_text())
    if prior.get("stage") != "measure":
        raise ValueError("Use a completed raw measurement run")
    paths = []
    for item in prior["track_inputs"]:
        p = Path(item["path"])
        current = identity(p, content_hash=False)
        if any(current[k] != item[k] for k in ["bytes", "modified_ns"]):
            raise ValueError(f"Source changed since measurement: {p}")
        paths.append(p)
    paths = validated_paths(paths, 120, 750)
    cohort = pd.read_parquet(cohort_path)
    expected = pd.read_parquet(measurement / "track_metrics.parquet").set_index("flight_id")
    if cohort.flight_id.duplicated().any() or expected.index.duplicated().any():
        raise ValueError("Duplicate scoped IDs need review")
    out = fresh_output(out, [measurement, cohort_path, airports_path, *paths])
    rejected, blocks, examples = [], [], {}
    def inspect(fid, frame):
        """Evaluate one track against expected QC parity and collect rejected segments and severe examples."""
        result, chunks, f, dt, km, speed, good = diagnose_frame(frame)
        if fid not in expected.index or bool(expected.loc[fid, "track_quality_ok"]) != result["recomputed_pass"]:
            raise ValueError(f"QC outcome disagrees with previous run: {fid}")
        for i, b in enumerate(chunks):
            blocks.append(dict(flight_id=fid, block_index=i, **b))
        for i in np.flatnonzero(~good):
            a, b = f.iloc[i], f.iloc[i+1]
            rejected.append(dict(flight_id=fid, start_utc=a.timestamp_utc.isoformat(),
                end_utc=b.timestamp_utc.isoformat(), gap_seconds=float(dt[i]), distance_km=float(km[i]),
                implied_speed_knots=float(speed[i]), gap_failure=bool(dt[i]>120), speed_failure=bool(speed[i]>750),
                start_longitude=float(a.longitude), start_latitude=float(a.latitude),
                end_longitude=float(b.longitude), end_latitude=float(b.latitude)))
        kind = result["failure_class"]
        if kind != "pass":
            score = max(result["max_gap_seconds"]/120, result["max_implied_speed_knots"]/750)
            for label in [kind+"_first", kind+"_severe"]:
                if label not in examples or (label.endswith("_severe") and score>examples[label][0]):
                    examples[label] = (score, fid, f[["timestamp_utc","longitude","latitude"]].copy(), dt.copy(), speed.copy(), good.copy())
        return result
    diagnostics = measure_selected(paths, None, out, 120, 750, on_track=inspect)
    if set(diagnostics.flight_id) != set(expected.index):
        raise ValueError("Diagnostic scoped IDs differ from the measurement run")
    joined = diagnostics.merge(cohort, on="flight_id", how="left", validate="one_to_one", indicator=True)
    if not joined._merge.eq("both").all():
        raise ValueError("Some tracks lack route-selection provenance")
    joined = joined.drop(columns="_merge")
    joined["failed_has_10min_block"] = ~joined.recomputed_pass & joined.longest_block_min.ge(10)
    joined["passing_date"] = joined.fileset_date.where(joined.recomputed_pass)
    # Endpoints near directed O/D airports are a screening criterion, not proof
    # of takeoff/landing coverage, commercial status, or complete physical identity.
    airports = pd.read_parquet(airports_path)
    lookups = {}
    for column in ["iata", "icao", "lid"]:
        for key, group in airports.dropna(subset=[column]).groupby(column):
            coords = group[["lon", "lat"]].apply(pd.to_numeric, errors="coerce").dropna().drop_duplicates()
            if str(key).strip() and len(coords)==1:
                lookups.setdefault(str(key).strip(), tuple(coords.iloc[0]))
    base = expected.reset_index()[["flight_id","start_longitude","start_latitude","end_longitude","end_latitude"]]
    joined = joined.merge(base,on="flight_id",validate="one_to_one")
    for prefix, route_col in [("start","route_origin"),("end","route_destination")]:
        coordinate = joined[route_col].map(lookups)
        alon = coordinate.map(lambda a: a[0] if isinstance(a,tuple) else np.nan).to_numpy()
        alat = coordinate.map(lambda a: a[1] if isinstance(a,tuple) else np.nan).to_numpy()
        _,_,distance=GEOD.inv(joined[prefix+"_longitude"].to_numpy(),joined[prefix+"_latitude"].to_numpy(),alon,alat)
        joined[prefix+"_airport_distance_km"]=distance/1000
    joined["endpoint_compatible"] = joined.recomputed_pass & joined.start_airport_distance_km.le(10) & joined.end_airport_distance_km.le(10)
    joined["endpoint_date"] = joined.fileset_date.where(joined.endpoint_compatible)
    joined.to_parquet(out/"flight_diagnostics.parquet",index=False)
    joined.to_csv(out/"flight_diagnostics.csv",index=False)
    pd.DataFrame(rejected).to_parquet(out/"rejected_segments.parquet",index=False)
    block_frame=pd.DataFrame(blocks)
    block_frame.to_parquet(out/"contiguous_blocks.parquet",index=False)
    routes=route_summary(joined)
    routes["pass_share"]=routes.passing_tracks/routes.scoped_tracks
    routes=routes.sort_values("passing_tracks",ascending=False)
    routes.to_csv(out/"route_coverage.csv",index=False)
    daily=joined.groupby("fileset_date").agg(scoped_tracks=("flight_id","size"),passing_tracks=("recomputed_pass","sum"),
        gap_failures=("gap_segments",lambda s:int(s.gt(0).sum())),speed_failures=("speed_segments",lambda s:int(s.gt(0).sum()))).reset_index()
    daily.to_csv(out/"daily_coverage.csv",index=False)
    strata=joined.groupby(["fileset_date","route_origin","route_destination"],dropna=False).agg(
        scoped_tracks=("flight_id","size"),passing_tracks=("recomputed_pass","sum"),endpoint_compatible_tracks=("endpoint_compatible","sum")).reset_index()
    strata.to_csv(out/"route_date_coverage.csv",index=False)
    sensitivity=[]
    for gap in [60,120,180,300]:
        for speed in [650,750,900]:
            ok=joined.points.ge(3)&joined.invalid_rows.eq(0)&joined.conflicting_timestamp_rows.eq(0)&joined.max_gap_seconds.le(gap)&joined.max_implied_speed_knots.le(speed)
            sensitivity.append(dict(max_gap_seconds=gap,max_speed_knots=speed,passing_tracks=int(ok.sum()),
                change_from_default=int(ok.sum()-joined.recomputed_pass.sum())))
    pd.DataFrame(sensitivity).to_csv(out/"threshold_sensitivity.csv",index=False)
    figures=out/"figures"; figures.mkdir()
    fig,axs=plt.subplots(1,3,figsize=(14,4),constrained_layout=True)
    counts=joined.failure_class.value_counts().reindex(["pass","gap_only","speed_only","both"],fill_value=0)
    axs[0].bar(counts.index,counts.values,color=["#237c75","#d39a25","#b34a4a","#744e91"]); axs[0].tick_params(axis="x",rotation=25); axs[0].set(title="Scoped tracks by QC outcome",ylabel="Track IDs")
    for ax,col,limit,label in [(axs[1],"max_gap_seconds",120,"Largest gap per track (seconds)"),(axs[2],"max_implied_speed_knots",750,"Largest implied speed (knots)")]:
        values=joined[col].replace([np.inf,-np.inf],np.nan).dropna(); values=values[values>0]
        ax.hist(values,bins=np.geomspace(max(.1,values.min()),values.max()*1.01,65),color="#527b9d")
        ax.set_xscale("log"); ax.axvline(limit,color="#c04840",label=f"Default: {limit}"); ax.set(xlabel=label,ylabel="Track IDs"); ax.legend()
    fig.savefig(figures/"failure_overview.png",dpi=150); plt.close(fig)
    fig,ax=plt.subplots(figsize=(12,4),constrained_layout=True)
    ax.bar(daily.fileset_date.str[-2:],daily.passing_tracks,label="Pass",color="#237c75")
    ax.bar(daily.fileset_date.str[-2:],daily.scoped_tracks-daily.passing_tracks,bottom=daily.passing_tracks,label="Fail",color="#d39a25")
    ax.set(xlabel="July source-fileset day (July 11 unavailable)",ylabel="Scoped track IDs",title="Quality coverage by source day"); ax.legend()
    fig.savefig(figures/"daily_coverage.png",dpi=150); plt.close(fig)
    example_rows=[]
    for label,(_,fid,f,dt,speed,good) in examples.items():
        fig,axs=plt.subplots(1,3,figsize=(14,4),constrained_layout=True)
        lon,lat=f.longitude.to_numpy(),f.latitude.to_numpy()
        for i in range(len(dt)):
            axs[0].plot(lon[i:i+2],lat[i:i+2],color="#527b9d" if good[i] else "#c04840",linestyle="-" if good[i] else "--",lw=1)
        axs[0].scatter(lon[[0,-1]],lat[[0,-1]],c=["green","black"],s=25); axs[0].set(xlabel="Longitude",ylabel="Latitude",title="Observed points; rejected links dashed")
        axs[1].plot(dt,lw=.7); axs[1].axhline(120,color="red",ls="--"); axs[1].set(xlabel="Consecutive segment index",ylabel="Seconds",title="Observation gaps")
        axs[2].plot(speed,lw=.7); axs[2].axhline(750,color="red",ls="--"); axs[2].set(xlabel="Consecutive segment index",ylabel="Implied ground speed (knots)",title="Position-to-position speeds")
        fig.suptitle(label+": "+fid,fontsize=10)
        fig.savefig(figures/(label+".png"),dpi=150); plt.close(fig)
        example_rows.append(dict(example=label,flight_id=fid))
    pd.DataFrame(example_rows).to_csv(out/"example_tracks.csv",index=False)
    unresolved=joined.route_origin.isna()|joined.route_destination.isna()
    summary=dict(scoped_tracks=len(joined),outcome_counts=joined.failure_class.value_counts().to_dict(),
        gap_seconds_quantiles=joined.loc[joined.gap_segments.gt(0),"max_gap_seconds"].quantile([.1,.5,.9,.99]).to_dict(),
        speed_knots_quantiles=joined.loc[joined.speed_segments.gt(0),"max_implied_speed_knots"].quantile([.1,.5,.9,.99]).to_dict(),
        failed_tracks_with_at_least_10min_contiguous_block=int(joined.failed_has_10min_block.sum()),
        unresolved_route_tracks=int(unresolved.sum()),resolved_route_tracks=int((~unresolved).sum()),
        resolved_route_passing_tracks=int((~unresolved&joined.recomputed_pass).sum()),
        endpoint_compatible_tracks=int(joined.endpoint_compatible.sum()),
        known_source_dates=sorted(joined.fileset_date.unique().tolist()),
        constraints=["No QC thresholds were changed.","No gaps were interpolated; each candidate block stops at a rejected link.",
            "Longest blocks are candidate scopes, not matched common-gate segments.",
            "10 km endpoint proximity is a screening rule, not confirmation of complete flights.",
            "Route metadata and physical/commercial-flight identities still need independent review.",
            "Source-fileset dates are not launch exposure or necessarily departure dates.",
            "Verified FAA active intervals and reviewed controls remain required for launch estimates."])
    write_json(out/"diagnosis_summary.json",summary)
    manifest(out,"diagnose",[measurement/"manifest.json",measurement/"track_metrics.parquet",cohort_path,airports_path],
        dict(max_gap_seconds=120,max_speed_knots=750,candidate_block_minutes=10,endpoint_screen_km=10),
        diagnostic_implementation=identity(Path(__file__)),track_inputs=[identity(p,content_hash=False) for p in paths],summary=summary)
    known=routes[routes.route_origin.notna()&routes.route_destination.notna()]
    body="<h1>Track-quality diagnosis</h1><p>Observed route-selected July data. No launch effect estimated.</p>"
    body+=counts.rename_axis("Outcome").reset_index(name="Scoped tracks").to_html(index=False,border=0)
    body+='<img src="figures/failure_overview.png" style="width:100%"><img src="figures/daily_coverage.png" style="width:100%">'
    body+="<h2>Known directed routes, ordered by passing tracks</h2>"+known.head(20).round(3).to_html(index=False,border=0)
    body+="<p>Unresolved-route track IDs: "+str(int(unresolved.sum()))+". Counts use source-scoped IDs and are not commercial flight counts.</p>"
    body+="<h2>Threshold sensitivity (exploratory)</h2>"+pd.DataFrame(sensitivity).to_html(index=False,border=0)
    body+="<h2>Examples</h2>"+"".join('<img src="figures/'+label+'.png" style="width:100%">' for label in examples)
    body+="<h2>Limits and next decisions</h2><ul>"+"".join("<li>"+s+"</li>" for s in summary["constraints"])+"</ul>"
    write_html(out/"diagnosis.html","Track-quality diagnosis",body)
    print(json.dumps(summary,indent=2))
    return summary


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measurement",type=Path,required=True)
    p.add_argument("--cohort",type=Path,required=True)
    p.add_argument("--airports",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    run(a.measurement,a.cohort,a.airports,a.out)
