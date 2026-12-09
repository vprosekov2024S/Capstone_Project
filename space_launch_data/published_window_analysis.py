#!/usr/bin/env python3
"""Observed routing during published launch reservations: descriptive analysis.

Preserves the verified-activation model contract. No activation/review flag is
promoted, and none of these differences is attributed causally to a launch.
"""
import argparse
import html
import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from shapely.geometry import LineString, Point, shape, box

from launch_periods import endpoints_comparable, group_result
from memo_common import PACIFIC, fresh_output, identity, is_true, manifest, write_json
from memo_tracks import segment_data
from pilot_route_context import common_candidate_sets, scheduled_retention

STRATA = ["aircraft_type", "pacific_hour"]


def members(scopes, start, end):
    """Membership is scheduled departure [start,end); never realized routing."""
    x = scopes[scopes.scheduled_departure_utc.ge(start) & scopes.scheduled_departure_utc.lt(end)].copy()
    x["pacific_hour"] = x.scheduled_departure_utc.dt.tz_convert(PACIFIC).dt.hour
    return x


def compare_periods(scopes, windows, wid, control_ids, strata):
    """Standardize equal-window means to target mix; incomplete strata block totals."""
    rows, flights = [], []
    target_window = windows[wid]
    target = members(scopes, target_window["start_utc"], target_window["end_utc"])
    if not control_ids or len(set(control_ids)) != len(control_ids):
        raise ValueError("Distinct nonempty control IDs required")
    for aircraft, hour in strata:
        t = target[target.aircraft_type.eq(aircraft) & target.pacific_hour.eq(hour)].copy()
        blocks = []
        for cid in control_ids:
            w = windows[cid]
            c = members(scopes, w["start_utc"], w["end_utc"])
            c = c[c.aircraft_type.eq(aircraft) & c.pacific_hour.eq(hour)].copy()
            c["window_id"] = cid
            blocks.append(c)
        c = pd.concat(blocks, ignore_index=True)
        base = dict(aircraft_type=aircraft, pacific_hour=hour, target_journeys=len(t),
                    control_journeys=len(c), control_windows=len(control_ids))
        if t.empty or any(b.empty for b in blocks):
            rows.append(dict(**base, status="missing_fixed_stratum", signed_total_difference_km=np.nan))
            continue
        if not endpoints_comparable(t, c, 10):
            rows.append(dict(**base, status="endpoints_not_comparable", signed_total_difference_km=np.nan))
            continue
        # Reuse the historical estimator's equal-window means without calling its
        # verified-activation model or using its affected-flight classification.
        t["direct_time_reviewed"], t["direct_time_min"] = False, np.nan
        c["direct_time_reviewed"], c["direct_time_min"] = False, np.nan
        result = group_result(t, c, control_ids)
        baseline = result["mean_baseline_distance_km"]
        rows.append(dict(**base, status="descriptive_comparison", target_mean_km=result["mean_launch_distance_km"],
            equal_window_baseline_mean_km=baseline, signed_mean_difference_km=result["mean_additional_distance_km"],
            signed_total_difference_km=result["additional_distance_km"]))
        for r in t.to_dict("records"):
            flights.append(dict(flight_key=r["flight_key"], association_id=r["association_id"],
                callsign=r["callsign"], aircraft_type=aircraft, pacific_hour=hour,
                scheduled_departure_utc=r["scheduled_departure_utc"], observed_distance_km=r["distance_km"],
                baseline_mean_km=baseline, signed_difference_km=r["distance_km"]-baseline,
                missing_boundary_seconds=r["boundary_missing_seconds"], forced_reroute_verified=False))
    groups = pd.DataFrame(rows)
    complete = bool(len(groups) and groups.status.eq("descriptive_comparison").all())
    n = int(groups.target_journeys.sum()) if len(groups) else 0
    total = float(groups.signed_total_difference_km.sum()) if complete else None
    result = dict(status="descriptive_comparison" if complete else "insufficient_fixed_stratum_support",
        target_journeys=n, retained_strata=len(strata), control_windows=len(control_ids),
        signed_total_difference_km=total, signed_mean_difference_km=total/n if complete and n else None,
        causal_effect_estimated=False, actual_activation_verified=False)
    return result, groups, pd.DataFrame(flights)


def timing_variant(windows, ids, shift_minutes=0, trim_minutes=0):
    """Apply the identical declared timing assumption to target and controls."""
    result = {k:dict(v) for k,v in windows.items()}
    for key in ids:
        w = result[key]
        w["start_utc"] += pd.Timedelta(minutes=shift_minutes+trim_minutes)
        w["end_utc"] += pd.Timedelta(minutes=shift_minutes-trim_minutes)
        if w["end_utc"] <= w["start_utc"]:
            raise ValueError("Timing assumption leaves an empty interval")
    return result


def control_timing_conflicts(windows, ids, features, guard_minutes=120):
    """Changed timing assumptions must retain the known-reservation guard screen."""
    guard = pd.Timedelta(minutes=guard_minutes)
    hits=[]
    for cid in ids:
        w=windows[cid]
        for f in features:
            p=f["properties"]
            a,b=pd.Timestamp(p["start_utc"])-guard,pd.Timestamp(p["end_utc"])+guard
            if max(w["start_utc"],a)<min(w["end_utc"],b):hits.append(cid+":"+p["window_id"])
    return hits


def footprint_intersections(frame, features, shift=pd.Timedelta(0)):
    """Horizontal segment/time screen on accepted links, not activation/exposure proof."""
    f, invalid, _, conflicts, dt, _, _, good = segment_data(frame)
    if invalid or conflicts or not good.all():
        raise ValueError("Only QC-passing observed tracks may be spatially screened")
    hits = []
    for feature in features:
        p = feature["properties"]
        a, b = pd.Timestamp(p["start_utc"]), pd.Timestamp(p["end_utc"])
        polygon = shape(feature["geometry"])
        for i in range(len(dt)):
            t0, t1 = f.timestamp_utc.iloc[i]+shift, f.timestamp_utc.iloc[i+1]+shift
            if t1 <= a or t0 >= b: continue
            u, v = max(t0,a), min(t1,b)
            if v <= u: continue
            x0, y0 = f.longitude.iloc[i], f.latitude.iloc[i]
            x1, y1 = f.longitude.iloc[i+1], f.latitude.iloc[i+1]
            fractions = [(u-t0)/(t1-t0), (v-t0)/(t1-t0)]
            # Clip within a valid <=120-second observed link, never across a gap.
            coords = [(x0+(x1-x0)*q,y0+(y1-y0)*q) for q in fractions]
            geometry=LineString(coords) if coords[0]!=coords[-1] else Point(coords[0])
            intersection=geometry.intersection(polygon)
            # A moving segment touching only at the excluded end time is not a hit.
            if v==b and coords[0]!=coords[-1] and not intersection.is_empty:
                intersection=intersection.difference(Point(coords[-1]))
            if not intersection.is_empty:
                hits.append(p["window_id"]); break
    return hits


def observed_points(pilot, ids, out):
    """Load and concatenate extracted pilot observed track points for selected flight IDs via DuckDB."""
    source_paths = sorted((pilot/"points").glob("source_*.parquet"))
    if not source_paths: raise ValueError("Pilot has no extracted observed points")
    db = duckdb.connect()
    try:
        db.register("needed",pd.DataFrame({"flight_id":sorted(set(ids))}))
        frame = db.execute("""SELECT t.* FROM read_parquet(?) t JOIN needed n USING(flight_id)
            ORDER BY t.flight_id,t.timestamp_utc""", [[str(p) for p in source_paths]]).fetchdf()
    finally: db.close()
    frame.to_parquet(out/"mapped_observed_points.parquet",index=False)
    return {fid:g for fid,g in frame.groupby("flight_id")}, source_paths


def regional_comparisons(state, out):
    """Extend the schedule-anchored method to existing regional candidate routes.

    These use the older geographic export. They are a coverage-limited screen,
    distinct from the national-population LAX–SFO pilot.
    """
    root=Path(state["stages"]["cohort_candidates"]["artifact"])
    inputs=[root/n for n in ["flight_scope_review.csv","window_candidates.csv","comparison_candidates.csv"]]
    s=pd.read_csv(inputs[0],keep_default_na=False)
    s=s[s.candidate_scope_eligible.map(is_true)].copy()
    if s.flight_key.duplicated().any():raise ValueError("Regional scopes duplicate physical BTS journeys")
    s["association_id"]=s.flight_id
    s["scheduled_departure_utc"]=pd.to_datetime(s.scheduled_departure_utc,utc=True)
    for name in ["start_longitude","start_latitude","end_longitude","end_latitude"]:
        s[name]=pd.to_numeric(s[name+"_y"],errors="raise")
    for name in ["distance_km","boundary_missing_seconds"]:s[name]=pd.to_numeric(s[name],errors="raise")
    wf=pd.read_csv(inputs[1],keep_default_na=False)
    for name in ["start_utc","end_utc"]:wf[name]=pd.to_datetime(wf[name],utc=True)
    windows=wf.set_index("window_id").to_dict("index")
    p=pd.read_csv(inputs[2],keep_default_na=False)
    p=p[p.candidate_comparison_eligible.map(is_true)]
    rows=[]
    for (origin,destination),route in s.groupby(["candidate_origin","candidate_destination"]):
        for w in wf[wf.kind.eq("launch")].itertuples():
            target=members(route,w.start_utc,w.end_utc)
            if target.empty:continue
            base=dict(origin=origin,destination=destination,launch_window_id=w.window_id,event_id=w.event_id,
                published_start_pacific=w.start_utc.tz_convert(PACIFIC),observed_scheduled_target_journeys=len(target),
                population_basis="Geographically selected regional candidate export; not a national route population audit",
                selection_anchor="BTS scheduled departure",causal_effect_estimated=False)
            if int(w.event_slice_count)>1:
                rows.append(dict(**base,status="multi_interval_attempts_not_pooled"));continue
            if not is_true(w.within_observed_source_bounds):
                rows.append(dict(**base,status="incomplete_source_extent"));continue
            ids=p.loc[p.launch_window_id.eq(w.window_id),"control_window_id"].tolist()
            strata=[];sets=[]
            for key,t in target.groupby(STRATA):
                available=[]
                for cid in ids:
                    cw=windows[cid];block=members(route,cw["start_utc"],cw["end_utc"])
                    if ((block.aircraft_type.eq(key[0])) & block.pacific_hour.eq(key[1])).any():available.append(cid)
                if len(available)>=3:strata.append(key);sets.append(set(available))
            common=sorted(set.intersection(*sets)) if sets else []
            if len(common)<3:
                rows.append(dict(**base,status="insufficient_common_controls",retained_strata=len(strata),common_control_windows=len(common)));continue
            result,groups,_=compare_periods(route,windows,w.window_id,common,strata)
            rows.append({**base,**result,"common_control_windows":len(common),
                "excluded_target_strata":len(target.groupby(STRATA))-len(strata),"control_window_ids":";".join(common)})
    result=pd.DataFrame(rows)
    result.to_csv(out/"regional_route_comparisons.csv",index=False)
    return result,inputs


def plot_regional(out, regional):
    """Render a heatmap of descriptive signed mean distance differences across regional routes and dates."""
    import matplotlib.pyplot as plt
    from matplotlib.colors import TwoSlopeNorm
    data=regional[regional.status.eq("descriptive_comparison")].copy()
    if data.empty:return
    data["route"]=data.origin+" → "+data.destination
    data["date"]=pd.to_datetime(data.published_start_pacific).dt.strftime("%m-%d")
    grid=data.pivot(index="route",columns="date",values="signed_mean_difference_km").sort_index()
    limit=max(float(np.nanmax(np.abs(grid.to_numpy()))),1.)
    fig,ax=plt.subplots(figsize=(10,max(5,len(grid)*.3)),layout="constrained")
    cmap=plt.get_cmap("RdBu_r").copy();cmap.set_bad("#e6eaed")
    m=ax.imshow(grid.to_numpy(),aspect="auto",cmap=cmap,norm=TwoSlopeNorm(vmin=-limit,vcenter=0,vmax=limit))
    ax.set_xticks(range(len(grid.columns)),grid.columns)
    ax.set_yticks(range(len(grid)),grid.index,fontsize=9)
    for i in range(len(grid)):
        for j in range(len(grid.columns)):
            value=grid.iloc[i,j]
            if np.isfinite(value):ax.text(j,i,f"{value:+.1f}",ha="center",va="center",fontsize=8,
                color="white" if abs(value)>.6*limit else "#193c50")
    ax.set_xlabel("Published launch-period start date · Pacific time")
    ax.set_title("Regional exploratory distance comparisons\nGeographic candidate export; grey = no supported comparison",loc="left",fontsize=13)
    fig.colorbar(m,ax=ax,label="Signed mean observed distance difference (km / journey)",shrink=.75)
    fig.savefig(out/"regional_comparisons.png",dpi=160);fig.savefig(out/"regional_comparisons.svg");plt.close(fig)


def plot_results(out, flights, pairs, groups):
    """Plot per-flight and per-control-date descriptive signed distance differences for the July 21 pilot."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1,2,figsize=(13,5.2),layout="constrained")
    f = flights.sort_values(["pacific_hour","callsign"])
    labels = [f"{r.callsign} · {r.aircraft_type} · {r.pacific_hour:02d}h" for r in f.itertuples()]
    axes[0].barh(labels,f.signed_difference_km,color=["#bb6034" if x>=0 else "#247c96" for x in f.signed_difference_km])
    axes[0].axvline(0,color="#445",lw=.8)
    axes[0].set_xlabel("Observed distance minus matched baseline (km)")
    axes[0].set_title("Each retained July 21 journey",loc="left")
    p = pairs.sort_values("control_start_utc")
    values = p.signed_mean_difference_km.astype(float)
    axes[1].bar(p.control_date,values,color="#526b92")
    axes[1].axhline(0,color="#445",lw=.8)
    axes[1].set_ylabel("Mean signed distance difference (km / journey)")
    axes[1].set_title("Same target flights, each control date",loc="left")
    fig.suptitle("LAX → SFO · published-window routing comparison\nObserved associations; no causal launch attribution",fontsize=15)
    fig.savefig(out/"distance_comparison.png",dpi=160)
    fig.savefig(out/"distance_comparison.svg")
    plt.close(fig)


def plot_routes(out, points, map_rows, features, land_path):
    """Map observed target/control routes and published reservation polygons for the July 21 pilot."""
    import matplotlib.pyplot as plt
    from matplotlib.patches import Polygon, Patch
    from matplotlib.lines import Line2D
    fig, axes = plt.subplots(1,2,figsize=(13,7.6),layout="constrained",
                             gridspec_kw={"width_ratios":[1,1.35]})
    bounds = [(-124.5,-117.5,27,39.2),(-123.2,-117.5,33.2,38.6)]
    land = json.loads(land_path.read_text())
    for ax, limits in zip(axes,bounds):
        region = box(limits[0],limits[2],limits[1],limits[3])
        ax.set_facecolor("#eef5fa")
        for f in land["features"]:
            clipped = shape(f["geometry"]).intersection(region)
            if clipped.is_empty: continue
            parts = list(clipped.geoms) if hasattr(clipped,"geoms") else [clipped]
            for p in parts:
                if p.geom_type=="Polygon":ax.add_patch(Polygon(np.asarray(p.exterior.coords),fc="#e8e7dc",ec="#8b9292",lw=.55,zorder=1))
        for feature in features:
            polygon = shape(feature["geometry"])
            ax.add_patch(Polygon(np.asarray(polygon.exterior.coords),fc="#c45669",ec="#a13850",alpha=.25,lw=1.2,zorder=2))
            if ax==axes[0]:
                center=polygon.representative_point()
                p=feature["properties"]
                a,b=pd.Timestamp(p["start_utc"]).tz_convert(PACIFIC),pd.Timestamp(p["end_utc"]).tz_convert(PACIFIC)
                ax.text(center.x-.15,center.y,f"{p['area']}\n{a:%H:%M}–{b:%H:%M}\n{p['vertical_text']}",fontsize=8,ha="right")
        for r in sorted(map_rows,key=lambda r:r["role"]=="target"):
            f=points[r["association_id"]]
            color="#c1612a" if r["role"]=="target" else "#b03a62" if r["horizontal_intersection"] else "#347eac"
            ax.plot(f.longitude,f.latitude,color=color,lw=1.35 if r["role"]=="target" else .8,
                    alpha=.8 if r["role"]=="target" else .45,zorder=4 if r["role"]=="target" else 3)
        for name,lon,lat in [("LAX",-118.4085,33.9416),("SFO",-122.375,37.6189),("Vandenberg",-120.601,34.742)]:
            ax.scatter(lon,lat,s=20,color="#213f50",zorder=5)
            ax.annotate(name,(lon,lat),xytext=(5,5),textcoords="offset points",fontsize=9,zorder=5)
        ax.set(xlim=limits[:2],ylim=limits[2:],xlabel="Longitude",ylabel="Latitude")
        ax.set_aspect(1/np.cos(np.deg2rad(34)))
        ax.grid(alpha=.18)
    axes[0].set_title("Published component blocks · July 21 PDT",loc="left")
    axes[1].set_title("Observed target and matched control routes",loc="left")
    target_n=sum(r["role"]=="target" for r in map_rows)
    control_n=sum(r["role"]=="control" for r in map_rows)
    hit_n=sum(r["role"]=="control" and r["horizontal_intersection"] for r in map_rows)
    handles=[Line2D([0],[0],color="#c1612a",lw=2,label=f"July 21 observed journeys (n={target_n})"),
             Line2D([0],[0],color="#347eac",lw=2,label=f"Observed control journeys (n={control_n})"),
             Line2D([0],[0],color="#b03a62",lw=2,label=f"Control footprint/time intersections (n={hit_n})"),
             Patch(fc="#c45669",alpha=.25,label="Published reservation footprint")]
    fig.legend(handles=handles,loc="outside lower center",ncol=2,fontsize=9,frameon=False)
    fig.suptitle("LAX → SFO · observed trajectories and published launch reservations\nControl timestamps aligned to July 21; no verified activation or forced-reroute inference",fontsize=13)
    fig.savefig(out/"observed_routes.png",dpi=170)
    fig.savefig(out/"observed_routes.svg")
    plt.close(fig)


def run(args):
    """Execute descriptive published-window comparisons, timing/control sensitivities, and regional summaries."""
    pilot, review, run_root = args.pilot.resolve(), args.review.resolve(), args.run.resolve()
    state_path = run_root/"pipeline_state.json"
    state = json.loads(state_path.read_text())
    restriction_path = Path(state["stages"]["restrictions"]["artifact"])/"restriction_windows.geojson"
    inputs = [state_path,restriction_path,*[pilot/n for n in ["manifest.json","summary.json","scope_review.csv",
        "window_candidates.csv","comparison_support.csv","population_audit.csv"]],
        *[review/n for n in ["summary.json","comparison_review.csv","retained_strata.csv"]],args.land]
    out = fresh_output(args.out,inputs)
    pilot_summary=json.loads((pilot/"summary.json").read_text())
    if pilot_summary["route"]!="LAX → SFO":raise ValueError("This report currently supports the LAX → SFO pilot")
    scopes = pd.read_csv(pilot/"scope_review.csv",keep_default_na=False)
    if scopes.association_id.duplicated().any():raise ValueError("Duplicate association IDs")
    scopes = scopes[scopes.candidate_eligible.map(is_true)].copy()
    if scopes.flight_key.duplicated().any():raise ValueError("Duplicate physical journeys")
    scopes["distance_km"] = pd.to_numeric(scopes.distance_km,errors="raise")
    if not np.isfinite(scopes.distance_km).all() or scopes.distance_km.lt(0).any():raise ValueError("Invalid observed distance")
    scopes["scheduled_departure_utc"] = pd.to_datetime(scopes.scheduled_departure_utc,utc=True)
    for c in ["start_longitude","start_latitude","end_longitude","end_latitude","boundary_missing_seconds"]:
        scopes[c] = pd.to_numeric(scopes[c],errors="raise")
    window_frame = pd.read_csv(pilot/"window_candidates.csv",keep_default_na=False)
    for c in ["start_utc","end_utc"]:window_frame[c] = pd.to_datetime(window_frame[c],utc=True)
    windows = window_frame.set_index("window_id").to_dict("index")
    support = pd.read_csv(pilot/"comparison_support.csv",keep_default_na=False)
    events = common_candidate_sets(support,window_frame)
    population = pd.read_csv(pilot/"population_audit.csv",keep_default_na=False)
    population["scheduled_departure_utc"] = pd.to_datetime(population.scheduled_departure_utc,utc=True)
    mapped = set(scopes.Reporting_Airline)
    catalog = json.loads(restriction_path.read_text())["features"]
    by_event = {f["properties"]["event_id"]:f["properties"] for f in catalog}
    all_results, all_groups = [], []
    for w in window_frame[window_frame.kind.eq("launch")].itertuples():
        p = by_event[w.event_id]
        retention = scheduled_retention(population,w.start_utc,w.end_utc,mapped)
        row = dict(window_id=w.window_id,event_id=w.event_id,mission=p["launch_name"],
            catalog_pacific_date=p["launch_pacific_date"],published_start_utc=w.start_utc,published_end_utc=w.end_utc,
            published_start_pacific=w.start_utc.tz_convert(PACIFIC),published_end_pacific=w.end_utc.tz_convert(PACIFIC),
            event_slice_count=w.event_slice_count,**retention,status="insufficient_common_controls",
            signed_total_difference_km=None,signed_mean_difference_km=None,causal_effect_estimated=False)
        e = events[events.launch_window_id.eq(w.window_id)]
        if len(e) and e.iloc[0].structural_pilot_candidate:
            ids = e.iloc[0].control_window_ids.split(";")
            s = support[support.launch_window_id.eq(w.window_id)&support.three_candidate_controls.map(is_true)]
            strata = list(s[STRATA].itertuples(index=False,name=None))
            result,groups,_ = compare_periods(scopes,windows,w.window_id,ids,strata)
            groups["launch_window_id"] = w.window_id;all_groups.append(groups)
            row.update(result)
        elif int(w.event_slice_count)>1:row["status"] = "multi_interval_attempts_not_pooled"
        elif not is_true(w.within_observed_source_bounds):row["status"] = "incomplete_source_extent"
        all_results.append(row)
    event_table = pd.DataFrame(all_results)
    event_table.to_csv(out/"july_window_comparisons.csv",index=False)
    if all_groups:pd.concat(all_groups).to_csv(out/"july_stratum_comparisons.csv",index=False)
    selected = json.loads((review/"summary.json").read_text())["selected_pilot"]
    if not selected:raise ValueError("Supply a previously selected pilot; do not select by observed distance")
    selected_row = events[events.launch_window_id.eq(selected)].iloc[0]
    if windows[selected]["start_utc"].tz_convert(PACIFIC).strftime("%Y-%m-%d")!="2026-07-21":
        raise ValueError("This report currently supports the preselected July21 pilot")
    controls = selected_row.control_window_ids.split(";")
    retained = pd.read_csv(review/"retained_strata.csv")
    strata = list(retained[STRATA].itertuples(index=False,name=None))
    primary,groups,flights = compare_periods(scopes,windows,selected,controls,strata)
    if primary["status"]!="descriptive_comparison":raise ValueError("Fixed pilot no longer has comparable endpoints/support")
    groups.to_csv(out/"pilot_stratum_comparisons.csv",index=False)
    flights.to_csv(out/"pilot_flight_comparisons.csv",index=False)
    review_pairs = pd.read_csv(review/"comparison_review.csv",keep_default_na=False)
    single_pairs, baseline_sensitivity = [], []
    for cid in controls:
        result,_,_ = compare_periods(scopes,windows,selected,[cid],strata)
        context = review_pairs[review_pairs.control_window_id.eq(cid)]
        single_pairs.append(dict(control_window_id=cid,control_date=windows[cid]["start_utc"].tz_convert(PACIFIC).strftime("%m-%d"),
            control_start_utc=windows[cid]["start_utc"],surface_patterns_pass=bool(context.surface_pattern_candidate.map(is_true).all()),
            retention_screen_pass=bool(context.retention_pattern_candidate.map(is_true).all()),**result))
        remaining = [c for c in controls if c!=cid]
        result,_,_ = compare_periods(scopes,windows,selected,remaining,strata)
        baseline_sensitivity.append(dict(variant="omit_"+windows[cid]["start_utc"].strftime("%m-%d"),**result))
    pairs = pd.DataFrame(single_pairs)
    pairs.to_csv(out/"control_date_comparisons.csv",index=False)
    pd.DataFrame(baseline_sensitivity).to_csv(out/"leave_one_control_out.csv",index=False)
    timings = []
    for label,shift,trim in [("published_window",0,0),("shift_30_minutes_earlier",-30,0),
                             ("shift_30_minutes_later",30,0),("trim_30_minutes_each_end",0,30),
                             ("trim_60_minutes_each_end",0,60)]:
        altered = timing_variant(windows,[selected,*controls],shift,trim)
        result,_,_ = compare_periods(scopes,altered,selected,controls,strata)
        conflicts=control_timing_conflicts(altered,controls,catalog)
        if conflicts:
            result.update(status="known_control_reservation_conflict",signed_mean_difference_km=None,signed_total_difference_km=None)
        timings.append(dict(assumption=label,assumption_is_actual_activation=False,
            start_utc=altered[selected]["start_utc"],end_utc=altered[selected]["end_utc"],
            known_control_conflicts=";".join(conflicts),**result))
    pd.DataFrame(timings).to_csv(out/"timing_sensitivity.csv",index=False)
    map_rows = []
    for key in [selected,*controls]:
        w = windows[key]
        block = members(scopes,w["start_utc"],w["end_utc"])
        block = block[[(r.aircraft_type,r.pacific_hour) in strata for r in block.itertuples()]]
        for r in block.to_dict("records"):
            map_rows.append(dict(window_id=key,association_id=r["association_id"],flight_key=r["flight_key"],
                role="target" if key==selected else "control",aircraft_type=r["aircraft_type"],callsign=r["callsign"]))
    points, point_inputs = observed_points(pilot,[r["association_id"] for r in map_rows],out)
    parts = [f for f in catalog if f["properties"]["event_id"]==windows[selected]["event_id"] and
             f["properties"]["window_id"] in windows[selected]["source_component_window_ids"].split(";")]
    if not parts:raise ValueError("Missing pilot source component blocks")
    for r in map_rows:
        shift = windows[selected]["start_utc"]-windows[r["window_id"]]["start_utc"]
        hits = footprint_intersections(points[r["association_id"]],parts,shift)
        r.update(horizontal_intersection=bool(hits),component_window_ids=";".join(hits),
            timestamp_shift_seconds=shift.total_seconds(),actual_activation_verified=False,
            screen_basis="Horizontal/time screen, control clock aligned to target; vertical evidence in component catalog; not actual exposure")
    pd.DataFrame(map_rows).to_csv(out/"footprint_screen.csv",index=False)
    write_json(out/"mapped_reservations.geojson",dict(type="FeatureCollection",features=parts))
    blocks = pd.DataFrame([f["properties"] for f in parts])
    blocks.to_csv(out/"pilot_component_time_blocks.csv",index=False)
    plot_results(out,flights,pairs,groups)
    plot_routes(out,points,map_rows,parts,args.land)
    regional,regional_inputs=regional_comparisons(state,out)
    plot_regional(out,regional)
    regional_ok=regional[regional.status.eq("descriptive_comparison")]
    primary.update(mode="published_window_descriptive",route="LAX → SFO",selected_pilot=selected,
        published_start_utc=windows[selected]["start_utc"],published_end_utc=windows[selected]["end_utc"],
        control_dates=[windows[c]["start_utc"].tz_convert(PACIFIC).strftime("%Y-%m-%d") for c in controls],
        control_date_mean_difference_min_km=float(pairs.signed_mean_difference_km.min()),
        control_date_mean_difference_max_km=float(pairs.signed_mean_difference_km.max()),
        target_horizontal_intersections=sum(r["horizontal_intersection"] for r in map_rows if r["role"]=="target"),
        control_horizontal_intersections=sum(r["horizontal_intersection"] for r in map_rows if r["role"]=="control"),
        mapped_control_journeys=sum(r["role"]=="control" for r in map_rows),
        july_published_windows_examined=len(event_table),july_descriptively_compared_windows=int(event_table.status.eq("descriptive_comparison").sum()),
        regional_route_window_records=len(regional),regional_descriptive_route_windows=len(regional_ok),
        regional_distinct_routes_compared=len(regional_ok[["origin","destination"]].drop_duplicates()),
        forecast_estimated=False,review_flags_promoted=False)
    write_json(out/"summary.json",primary)
    write_report(out,primary,flights,pairs,event_table,pd.DataFrame(timings),blocks,regional)
    manifest(out,"published_window_descriptive",[*inputs,*regional_inputs],dict(anchor="BTS scheduled departure [start,end)",
        strata="exact aircraft type and Pacific hour; same weekday equal-duration control windows",
        baseline="equal control-window means standardized to target mix",min_main_controls=3,
        timing_sensitivity="assumptions only; identical shifts/trims for target and controls"),
        implementation_extra=[identity(Path(__file__)),identity(Path(__file__).parent/"pilot_route_context.py")],
        point_inputs=[identity(p) for p in point_inputs],summary=primary,
        limitations=["Observed candidate scope differences, not causal effects or forced reroutes.",
            "All three controls unreviewed for complete external factors; only July14 meets available surface/retention screens.",
            "Five selected target journeys; missing journeys and excluded strata prevent route-wide extrapolation.",
            "Signed negative differences retained; control-date range is not a confidence interval or causal bound.",
            "Published polygons/validity are archived transcriptions; actual activation and amendment completeness unknown.",
            "Within-link clipping only; no gaps bridged, no scope stitching, no independent trajectory flight certification."])
    print(json.dumps({k:str(v) if isinstance(v,pd.Timestamp) else v for k,v in primary.items()},indent=2))
    return primary


def write_report(out, summary, flights, pairs, events, timings, blocks, regional):
    """Write Markdown meeting notes and the HTML summary report for published-window descriptive comparisons."""
    esc = html.escape
    mean, total = summary["signed_mean_difference_km"], summary["signed_total_difference_km"]
    text = (f"The five retained July 21 journeys averaged {mean:+.1f} km relative to their aircraft/hour-matched "
            f"equal-date baseline ({total:+.1f} km summed across those journeys). These are signed observed-scope "
            "differences. They do not establish a launch effect.")
    (out/"RESULTS.md").write_text("# Published-window routing analysis\n\n"+text+"\n\n"
        "All three candidate control dates are included in the descriptive baseline. Only July14 meets the available "
        "surface-weather and retention screens; en-route weather, GDP revisions, identity and exposure remain unreviewed. "
        "Do not extrapolate these five journeys to all traffic or use these differences as forecast coefficients.\n\n"
        f"The regional screen produced {summary['regional_descriptive_route_windows']} descriptive route/window comparisons "
        f"across {summary['regional_distinct_routes_compared']} routes, from {summary['regional_route_window_records']} attempted "
        "route/window records. Regional data retain the older geographic-selection limitation.\n\n"
        f"Footprint/time intersections: {summary['target_horizontal_intersections']} of {summary['target_journeys']} mapped "
        f"target journeys; {summary['control_horizontal_intersections']} of {summary['mapped_control_journeys']} aligned "
        "control journeys. The sample demonstrates no baseline crossing to explain as a forced detour.\n")
    table=lambda x:x.to_html(index=False,escape=True,border=0,float_format=lambda v:f"{v:.2f}")
    body=f"<h1>Published-window routing analysis</h1><p class='sub'>LAX → SFO · July 2026 · observed flight data</p>"
    body+=f"<div class='finding'><b>First numerical result</b><p>{esc(text)}</p></div>"
    body+="<p>Target: July21, 07:00–11:30 PDT scheduled departures. Controls: July7,14,28 at the same weekday/time. "
    body+="Five fixed aircraft/hour strata were selected earlier using coverage and control support, before distance comparisons. "
    body+="The three dates are candidate comparison periods; only July14 passes the available surface-weather and retention checks. "
    body+="This mode does not require verified activation and does not approve any scientific-review flags.</p>"
    body+="<img src='observed_routes.png' alt='Observed target/control trajectories and published component polygons'>"
    body+=f"<p><b>Footprint screen:</b> {summary['target_horizontal_intersections']} of {summary['target_journeys']} target journeys and "
    body+=f"{summary['control_horizontal_intersections']} of {summary['mapped_control_journeys']} mapped control journeys intersect the pilot components in the aligned horizontal/time screen. "
    body+="This sample provides no demonstrated baseline crossing to explain as a forced detour.</p>"
    body+="<p>Every line is an observed QC-passing source scope. Control timestamps are shifted to the target clock solely "
    body+="for the horizontal footprint/time screen. A footprint crossing does not establish active restriction exposure; "
    body+="route avoidance does not establish a forced detour. All mapped pilot component blocks state SFC–UNL.</p>"
    body+="<img src='distance_comparison.png' alt='Flight-level and control-date signed distance comparisons'>"
    body+="<h2>Matched journeys</h2>"+table(flights[["callsign","aircraft_type","pacific_hour","observed_distance_km","baseline_mean_km","signed_difference_km","missing_boundary_seconds"]])
    body+="<h2>Dependence on the control date</h2><p>Same target mix for every date; negative differences are retained. "
    body+="Variation across dates is descriptive and is not a confidence interval.</p>"+table(pairs[["control_date","target_journeys","signed_mean_difference_km","surface_patterns_pass","retention_screen_pass"]])
    body+="<h2>Timing assumptions</h2><p>Identical shifts/trims applied to target/control selection. Fixed strata retained; "
    body+="an absent stratum leaves the aggregate unavailable. No assumption is labeled actual activation.</p>"+table(timings[["assumption","target_journeys","status","signed_mean_difference_km"]])
    body+="<h2>Published component boundaries and time blocks</h2>"+table(blocks[["area","start_pacific","end_pacific","vertical_text","source","actual_activation_verified"]])
    body+="<h2>All July LAX → SFO published-window inventory</h2><p>Ten temporal slices represent eight catalog missions, "
    body+="including Transporter17 disjoint/alternate attempts. Slices are not additional launches and are never pooled. "
    body+="Counts concern scheduled BTS reporting records; missing tracks are unknown. No month-wide total is estimated.</p>"
    body+=table(events[["catalog_pacific_date","mission","published_start_pacific","scheduled_reporting_records","retained_journeys","status","signed_mean_difference_km"]])
    body+="<h2>Regional route comparisons</h2><p>The same schedule-anchored, aircraft/hour and common-control method also "
    body+=f"produced {summary['regional_descriptive_route_windows']} descriptive route/window comparisons across "
    body+=f"{summary['regional_distinct_routes_compared']} directed routes. These use the earlier geographic export and "
    body+="remain subject to route-selection bias, incomplete coverage and unreviewed weather/traffic. They are not a "
    body+="regional causal estimate. All attempted route/window records and exclusion statuses are retained in the download.</p>"
    body+="<img src='regional_comparisons.png' alt='Signed distance differences across regional routes and published launch dates'>"
    compared=regional[regional.status.eq("descriptive_comparison")]
    body+=table(compared[["origin","destination","published_start_pacific","target_journeys","common_control_windows","signed_mean_difference_km"]]) if len(compared) else "<p>No supported regional comparisons.</p>"
    body+="<p><a href='regional_route_comparisons.csv'>Complete regional comparison inventory</a></p>"
    body+="<h2>How to interpret this</h2><p>The baseline gives each control date equal weight within exact aircraft/hour "
    body+="strata and weights strata by target journey count. Distances are observed BTS-bounded airborne scopes; small "
    body+="missing boundary tails remain explicit. Full-window route coverage is incomplete. SFO traffic programs, "
    body+="weather, unrelated reservations and identity need review before attributing differences to launches. "
    body+="No fuel, cost, forced-reroute count or forecast is estimated.</p>"
    body+="<p><a href='summary.json'>Summary</a> · <a href='RESULTS.md'>Meeting notes</a> · "
    body+="<a href='pilot_flight_comparisons.csv'>Flight results</a> · <a href='footprint_screen.csv'>Footprint/time audit</a> · "
    body+="<a href='leave_one_control_out.csv'>Control sensitivity</a> · <a href='manifest.json'>Sources and method</a></p>"
    css="body{max-width:1200px;margin:36px auto;padding:0 22px;font:16px/1.6 system-ui;color:#213f50;background:#fafcfd}h1{font-size:32px}.sub{color:#607484}.finding{background:#e7f1f5;padding:18px;border-left:5px solid #347eac}img{max-width:100%;margin-top:24px}table{display:block;overflow:auto;border-collapse:collapse;font-size:13px;max-width:100%}th,td{padding:9px;text-align:left;border-bottom:1px solid #ccd8df}h2{margin-top:36px}"
    (out/"index.html").write_text("<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Published-window routing results</title><style>"+css+"</style>"+body)


def add_arguments(parser):
    """Register CLI arguments for the published-window descriptive analysis."""
    parser.add_argument("--run",type=Path,required=True,help="Unified pipeline run")
    parser.add_argument("--pilot",type=Path,required=True,help="National route extraction")
    parser.add_argument("--review",type=Path,required=True,help="Previously selected pilot evidence review")
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--land",type=Path,default=Path(__file__).resolve().parents[1]/"output/figures/west_coast_routes/source/ne_50m_land.geojson")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);add_arguments(p);run(p.parse_args())
