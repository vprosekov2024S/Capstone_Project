#!/usr/bin/env python3
"""Circling diagnostics and fixed airport-gate scope sensitivity; no cause assignment."""
import argparse
import html
import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from pyproj import Geod

from build_cohort_candidates import airport_lookup
from launch_periods import endpoints_comparable
from memo_common import PACIFIC,fresh_output,identity,write_json
from memo_tracks import segment_data
from plot_shorter_flights import individual_differences

GEOD=Geod(ellps="WGS84")
GATE_VARIANTS=[(75,150),(75,100),(75,200),(100,150)]


def checked_track(frame):
    """Validate that a track passes link QC with no invalid or conflicting points."""
    f,invalid,_,conflicts,dt,km,speed,good=segment_data(frame)
    if len(f)<3 or invalid or conflicts or not good.all():
        raise ValueError("Circling analysis requires a QC-passing observed scope; never bridge gaps")
    return f.reset_index(drop=True),dt,km


def circle_candidates(frame,turn_degrees=300,min_minutes=2,max_minutes=12,closure_ratio=.6):
    """Nonoverlapping geometry candidates, not confirmed ATC holds or their cause.

    Require sustained signed turning, low endpoint progress, and no rejected link.
    A chord is used for an excess-distance sensitivity proxy, never a replacement track.
    """
    f,dt,km=checked_track(frame)
    lon,lat=f.longitude.to_numpy(),f.latitude.to_numpy()
    az,_,_=GEOD.inv(lon[:-1],lat[:-1],lon[1:],lat[1:])
    turn=(np.diff(az)+180)%360-180
    # Very short links can have unstable bearing and may not establish turning.
    turn[(km[:-1]<.1)|(km[1:]<.1)]=0
    at=np.zeros(len(f));at[1:-1]=turn
    signed=np.r_[0,np.cumsum(at)];absolute=np.r_[0,np.cumsum(np.abs(at))]
    distance=np.r_[0,np.cumsum(km)]
    seconds=f.timestamp_utc.dt.as_unit("ns").astype("int64").to_numpy()/1e9
    episodes=[];i=0
    while i<len(f)-2:
        js=np.flatnonzero((seconds-seconds[i]>=min_minutes*60)&(seconds-seconds[i]<=max_minutes*60))
        js=js[js>=i+3]
        net=signed[js]-signed[i+1];total=absolute[js]-absolute[i+1]
        path=distance[js]-distance[i]
        mask=(np.abs(net)>=turn_degrees)&(path>=5)&(np.abs(net)>=.6*total)
        found=False
        for j,angle,path_km in zip(js[mask],net[mask],path[mask]):
            chord=GEOD.inv(lon[i],lat[i],lon[j],lat[j])[2]/1000
            if chord/path_km>closure_ratio:continue
            episodes.append(dict(start_index=i,end_index=int(j),start_utc=f.timestamp_utc.iloc[i],end_utc=f.timestamp_utc.iloc[j],
                signed_turn_degrees=float(angle),path_km=float(path_km),endpoint_chord_km=float(chord),
                loop_excess_proxy_km=float(max(path_km-chord,0)),duration_min=float((seconds[j]-seconds[i])/60),
                longitude=float(np.mean(lon[i:j+1])),latitude=float(np.mean(lat[i:j+1])),
                confirmed_holding=False,cause_reviewed=False))
            i=int(j);found=True;break
        if not found:i+=1
    return episodes


def _point(f,i,fraction):
    """Interpolate a point along accepted link i at the given geodesic fraction."""
    a,b=f.iloc[i],f.iloc[i+1]
    az,_,meters=GEOD.inv(a.longitude,a.latitude,b.longitude,b.latitude)
    lon,lat,_=GEOD.fwd(a.longitude,a.latitude,az,meters*fraction)
    return dict(longitude=float(lon),latitude=float(lat),timestamp_utc=a.timestamp_utc+(b.timestamp_utc-a.timestamp_utc)*fraction,
                category=1,position=i+fraction)


def first_radius_crossing(f,center,radius_km,outward,after=0.):
    """Solve a radius crossing inside accepted observed geodesic links only."""
    lon,lat=center
    for i in range(int(np.floor(after)),len(f)-1):
        lower=max(0.,after-i)
        if lower>=1:continue
        def distance(q):
            """Compute geodesic distance in km from interpolated link position q to center."""
            p=_point(f,i,q)
            return GEOD.inv(p["longitude"],p["latitude"],lon,lat)[2]/1000
        d0,d1=distance(lower),distance(1.)
        high=1.
        bracket=(d0<=radius_km<d1) if outward else (d0>radius_km>=d1)
        if not outward and not bracket and d0>radius_km and d1>radius_km:
            link=GEOD.inv(f.longitude.iloc[i],f.latitude.iloc[i],f.longitude.iloc[i+1],f.latitude.iloc[i+1])[2]/1000
            if min(d0,d1)-link/2>radius_km:continue
            # Resolve brief entries with both observed endpoints outside the circle.
            a,b=lower,1.
            for _ in range(35):
                x=a+(b-a)/3;y=b-(b-a)/3
                if distance(x)<distance(y):b=y
                else:a=x
            high=(a+b)/2
            bracket=distance(high)<radius_km-1e-8
        if not bracket:continue
        low=lower
        for _ in range(40):
            mid=(low+high)/2;value=distance(mid)
            if (value<=radius_km if outward else value>radius_km):low=mid
            else:high=mid
        return _point(f,i,(low+high)/2)
    return None


def corridor_scope(frame,origin,destination,departure_km=75,arrival_km=150):
    """First outward departure gate to first inward arrival gate; retain all turns inside."""
    if not np.isfinite([departure_km,arrival_km]).all() or min(departure_km,arrival_km)<=0:
        raise ValueError("Gate radii must be finite and positive")
    f,dt,km=checked_track(frame)
    separation=GEOD.inv(origin[0],origin[1],destination[0],destination[1])[2]/1000
    if separation<=departure_km+arrival_km+20:
        return dict(status="gates_overlap_or_corridor_too_short"),None
    first_origin=GEOD.inv(f.longitude.iloc[0],f.latitude.iloc[0],*origin)[2]/1000
    if first_origin>=departure_km:return dict(status="departure_gate_start_missing"),None
    start=first_radius_crossing(f,origin,departure_km,True)
    if start is None:return dict(status="departure_crossing_missing"),None
    end=first_radius_crossing(f,destination,arrival_km,False,start["position"])
    if end is None:return dict(status="arrival_crossing_missing"),None
    if end["position"]<=start["position"]:return dict(status="crossing_order_invalid"),None
    cumulative=np.r_[0,np.cumsum(km)]
    def along(p):
        """Return cumulative track distance in km at fractional point index p."""
        i=min(int(p["position"]),len(km)-1);fraction=p["position"]-i
        return cumulative[i]+fraction*km[i]
    distance=along(end)-along(start)
    chord=GEOD.inv(start["longitude"],start["latitude"],end["longitude"],end["latitude"])[2]/1000
    middle=f[f.timestamp_utc.gt(start["timestamp_utc"])&f.timestamp_utc.lt(end["timestamp_utc"])]
    clipped=pd.concat([pd.DataFrame([start]),middle,pd.DataFrame([end])],ignore_index=True)
    metrics=dict(status="observed_gate_segment",corridor_distance_km=float(distance),endpoint_chord_km=float(chord),
        corridor_chord_excess_km=float(max(distance-chord,0)),start_longitude=start["longitude"],start_latitude=start["latitude"],
        end_longitude=end["longitude"],end_latitude=end["latitude"],start_utc=start["timestamp_utc"],end_utc=end["timestamp_utc"],
        departure_radius_km=departure_km,arrival_radius_km=arrival_km,scope_reviewed=False)
    return metrics,clipped


def compare_target(row,peers,metrics,value_column):
    """Original controls/stratum remain fixed; no missing peer may silently disappear."""
    target=metrics.get(row["flight_id"])
    if target is None or target.get(value_column) is None or not np.isfinite(target[value_column]):return None
    means=[]
    for _,block in peers.groupby("window_id"):
        values=[metrics.get(fid,{}).get(value_column) for fid in block.flight_id]
        if any(v is None or not np.isfinite(v) for v in values):return None
        means.append(float(np.mean(values)))
    return float(target[value_column]-np.mean(means)) if len(means)>=3 else None


def run(args):
    """Compute circling diagnostics and fixed airport-gate sensitivity outputs."""
    state_path=args.run.resolve()/"pipeline_state.json";state=json.loads(state_path.read_text())
    clean=Path(state["stages"]["clean"]["artifact"])/"cleaning_report.json"
    airports_path=next(Path(r["output"]) for r in json.loads(clean.read_text())["files"].values() if r.get("kind")=="airports")
    restrictions=Path(state["stages"]["restrictions"]["artifact"])/"restriction_windows.geojson"
    inputs=[state_path,clean,airports_path,restrictions,args.diagnosis/"case_inventory.csv",args.diagnosis/"flight_memberships.csv",
        args.diagnosis/"observed_points.parquet",args.diagnosis/"advisory_and_surface_context.csv",args.land]
    out=fresh_output(args.out,inputs)
    cases=pd.read_csv(inputs[4]);members=pd.read_csv(inputs[5])
    targets,peers=individual_differences(members,cases)
    ids=set(members.flight_id)
    db=duckdb.connect()
    try:
        db.execute("SET TimeZone='UTC'");db.register("needed",pd.DataFrame({"flight_id":sorted(ids)}))
        points=db.execute("SELECT t.* FROM read_parquet(?) t JOIN needed n USING(flight_id) ORDER BY t.flight_id,t.timestamp_utc",[str(inputs[6])]).fetchdf()
    finally:db.close()
    points["timestamp_utc"]=pd.to_datetime(points.timestamp_utc,utc=True)
    points.to_parquet(out/"original_observed_points.parquet",index=False)
    tracks={fid:g for fid,g in points.groupby("flight_id")}
    if set(tracks)!=ids:raise ValueError("Missing source tracks")
    airports=airport_lookup(pd.read_parquet(airports_path))
    source=members.drop_duplicates("flight_id").set_index("flight_id")
    circle_rows=[];flight_metrics={};scope_metrics={};corridors={};scope_rows=[];corridor_points=[]
    for fid,frame in tracks.items():
        f,dt,km=checked_track(frame)
        if not np.isclose(km.sum(),float(source.loc[fid,"distance_km"]),atol=1e-6):raise ValueError("Raw distance changed")
        episodes=circle_candidates(frame)
        circle_rows.extend([dict(flight_id=fid,**e) for e in episodes])
        flight_metrics[fid]=dict(flight_id=fid,raw_distance_km=float(km.sum()),circle_candidate_count=len(episodes),
            loop_excess_proxy_km=sum(e["loop_excess_proxy_km"] for e in episodes),circle_cause_reviewed=False)
        r=source.loc[fid];origin,destination=airports[r.origin],airports[r.destination]
        for dep,arr in GATE_VARIANTS:
            variant=f"departure_{dep}km_arrival_{arr}km"
            result,clip=corridor_scope(frame,(origin["lon"],origin["lat"]),(destination["lon"],destination["lat"]),dep,arr)
            scope_metrics.setdefault(variant,{})[fid]=result
            scope_rows.append(dict(flight_id=fid,variant=variant,**result))
            if clip is not None:
                corridors[(fid,variant)]=clip
                q=clip[["timestamp_utc","longitude","latitude","category"]].copy();q["flight_id"]=fid;q["variant"]=variant;corridor_points.append(q)
    pd.DataFrame(flight_metrics.values()).to_csv(out/"all_flight_metrics.csv",index=False)
    episode_columns=["flight_id","start_index","end_index","start_utc","end_utc","signed_turn_degrees","path_km","endpoint_chord_km","loop_excess_proxy_km","duration_min","longitude","latitude","confirmed_holding","cause_reviewed"]
    episodes=pd.DataFrame(circle_rows,columns=episode_columns)
    episode_context=episodes.merge(members[["flight_id","flight_key","callsign","origin","destination","role","case_id","window_id"]],
        on="flight_id",how="left")  # Each episode retains all original window memberships.
    context=pd.read_csv(inputs[7])
    advisory=context.groupby(["case_id","window_id"]).captured_advisory_ids.agg(lambda v:";".join(sorted(set(v.dropna().astype(str)))))
    episode_context["captured_advisory_ids"]=[advisory.get((r.case_id,r.window_id),"") for r in episode_context.itertuples()]
    episode_context["advisory_applicability_verified"]=False
    episode_context["evidence_needed"]="Flight-specific ATC clearance/reason over this UTC interval; applicable traffic-program revisions, en-route weather and runway configuration; actual launch component activation/release."
    episodes.to_csv(out/"circle_candidates.csv",index=False)
    episode_context.to_csv(out/"circle_review_context.csv",index=False)
    pd.DataFrame(scope_rows).to_csv(out/"corridor_scope_evidence.csv",index=False)
    pd.concat(corridor_points,ignore_index=True).to_parquet(out/"corridor_observed_points.parquet",index=False)
    results=[]
    for row in targets.to_dict("records"):
        p=peers[peers.target_id.eq(row["target_id"])]
        loop_difference=compare_target(row,p,flight_metrics,"loop_excess_proxy_km")
        for variant,lookup in scope_metrics.items():
            value=compare_target(row,p,lookup,"corridor_distance_km")
            chord=compare_target(row,p,lookup,"corridor_chord_excess_km")
            endpoint_ok=False
            if value is not None:
                endpoint_ok=endpoints_comparable(pd.DataFrame([lookup[row["flight_id"]]]),pd.DataFrame([lookup[fid] for fid in p.flight_id]),10)
            results.append(dict(**row,variant=variant,corridor_difference_km=value,corridor_chord_excess_difference_km=chord,
                fixed_membership_complete=value is not None,within_existing_10km_endpoint_tolerance=bool(endpoint_ok),
                loop_excess_proxy_difference_km=loop_difference,
                all_detected_loop_proxy_subtraction_scenario_km=row["signed_difference_km"]-loop_difference,
                subtraction_is_confirmed_nuisance_correction=False,scope_reviewed=False,causal_effect_estimated=False))
    results=pd.DataFrame(results);results.to_csv(out/"all_target_sensitivity.csv",index=False)
    example=targets[targets.flight_key.eq("2026-07-21|OO|6330|LAX|SFO|0922")]
    if len(example)!=1:raise ValueError("Expected the previously discussed SKW6330 example")
    example=example.iloc[0].to_dict();p=peers[peers.target_id.eq(example["target_id"])]
    variant="departure_75km_arrival_150km"
    example_results=results[results.target_id.eq(example["target_id"])]
    default=example_results[example_results.variant.eq(variant)].iloc[0]
    plot_example(out,example,p,tracks,corridors,circle_rows,example_results,variant,json.loads(restrictions.read_text())["features"],json.loads(args.land.read_text()))
    plot_sensitivity(out,results,variant)
    summary=dict(status="descriptive_circling_and_scope_sensitivity",target_journeys=len(targets),original_comparison_journeys=peers.flight_key.nunique(),
        measured_source_scopes=len(tracks),scopes_with_circle_candidates=sum(v["circle_candidate_count"]>0 for v in flight_metrics.values()),circle_candidates=len(circle_rows),
        target_scopes_with_circle_candidates=int(episode_context.loc[episode_context.role.eq("target"),"flight_id"].nunique()),
        control_scopes_with_circle_candidates=int(episode_context.loc[episode_context.role.eq("control"),"flight_id"].nunique()),
        default_corridor_target_comparisons_available=int(results[results.variant.eq(variant)].fixed_membership_complete.sum()),
        default_corridor_within_existing_endpoint_tolerance=int(results[results.variant.eq(variant)].within_existing_10km_endpoint_tolerance.sum()),
        example_callsign=example["callsign"],example_raw_difference_km=example["signed_difference_km"],
        example_default_corridor_difference_km=default.corridor_difference_km,
        example_loop_proxy_scenario_difference_km=default.all_detected_loop_proxy_subtraction_scenario_km,
        example_endpoint_tolerance_pass=bool(default.within_existing_10km_endpoint_tolerance),
        circles_confirmed_as_holding=False,circle_causes_known=False,raw_tracks_modified=False,scientific_flags_promoted=False,causal_effect_estimated=False)
    write_json(out/"summary.json",summary)
    write_page(out,summary,example_results,results,episode_context)
    write_json(out/"provenance.json",dict(inputs=[identity(p) for p in inputs],implementation=identity(Path(__file__)),
        helpers=[identity(Path(__file__).parent/n) for n in ["memo_tracks.py","plot_shorter_flights.py","launch_periods.py","memo_common.py","build_cohort_candidates.py","plot_footprint_flights.py"]],
        assumptions=dict(circle_signed_turn_degrees=300,circle_duration_minutes=[2,12],circle_endpoint_path_ratio=.6,
            circle_turn_direction_consistency=.6,circle_minimum_path_km=5,gate_variants_km=GATE_VARIANTS,
            gate_rule="First outward departure radius crossing to first inward arrival radius crossing; >=20km disjoint-gate separation"),
        limitations=["Geometry candidates do not establish holding clearance or cause.","All-loop subtraction is an intentionally strong sensitivity scenario, not confirmed nuisance adjustment.",
            "First arrival-gate entry excludes subsequent routing for all target/control flights symmetrically, including any real indirect launch effects.",
            "Common geometric boundaries do not guarantee comparable crossing endpoints; 10km audit and review flags retained.",
            "The detector finds closed sustained turns, not all vectoring or complete holding episodes; its chord proxy is not a measured counterfactual route.",
            "Gate radii are exploratory sensitivity assumptions, not independently validated passage anchors.",
            "Weather, runway configuration, actual restrictions and traffic-program applicability remain unreviewed. No causal launch effect estimated."]))
    print(json.dumps({k:float(v) if isinstance(v,np.floating) else v for k,v in summary.items()},indent=2));return summary


def plot_example(out,row,peers,tracks,corridors,episodes,results,variant,features,land):
    """Plot the SKW6330 route map, circling candidates, and gate-sensitivity bars."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    from matplotlib.lines import Line2D
    from matplotlib.patches import Polygon
    from plot_footprint_flights import accepted_links,land_layer
    from shapely.geometry import shape
    fig,axes=plt.subplots(1,2,figsize=(14,8),layout="constrained",gridspec_kw={"width_ratios":[1.2,1]})
    ax=axes[0];land_layer(ax,land,(-123.3,-118,33.5,38.0))
    for f in features:
        if f["properties"]["event_id"]==row["event_id"]:
            g=shape(f["geometry"]);ax.add_patch(Polygon(np.asarray(g.exterior.coords),fc="#c97589",ec="#a65267",alpha=.12))
    ids=[row["flight_id"],*peers.flight_id.tolist()]
    for fid in ids:
        ax.add_collection(LineCollection(accepted_links(tracks[fid]),colors="#9ba8ad",linewidths=.8,alpha=.6,zorder=2))
        clip=corridors.get((fid,variant))
        if clip is not None:
            color="#14866e" if fid==row["flight_id"] else "#426ca4"
            ax.add_collection(LineCollection(accepted_links(clip),colors=color,linewidths=2.1 if fid==row["flight_id"] else 1.4,alpha=.9,zorder=4))
            ax.scatter([clip.longitude.iloc[0],clip.longitude.iloc[-1]],[clip.latitude.iloc[0],clip.latitude.iloc[-1]],s=18,color=color,zorder=5)
        f,_,_=checked_track(tracks[fid])
        for e in episodes:
            if e["flight_id"]==fid:
                fragment=f.iloc[e["start_index"]:e["end_index"]+1]
                ax.add_collection(LineCollection(accepted_links(fragment),colors="#cf7d2b",linewidths=2,alpha=.9,zorder=5))
    ax.set_title("Original tracks retained · fixed gate segment highlighted\nOrange = circling geometry candidate, cause unknown",loc="left",fontsize=12)
    current=results[results.variant.eq(variant)].iloc[0]
    values=[row["signed_difference_km"],current.corridor_difference_km,current.all_detected_loop_proxy_subtraction_scenario_km]
    labels=["Original whole scope","75km departure →\n150km arrival gate","Subtract all detected\nloop-excess proxy"]
    for i,value in enumerate(values):
        if pd.notna(value):
            axes[1].barh(i,value,color=["#8c9ca5","#14866e","#cf7d2b"][i]);axes[1].text(value,i,f" {value:+.1f} km",va="center",ha="right" if value<0 else "left",fontsize=10)
    axes[1].set_yticks(range(3),labels);axes[1].invert_yaxis();axes[1].axvline(0,color="#445",lw=.8)
    axes[1].set_xlabel("Target distance minus equal-date baseline (km)")
    screen="passes" if current.within_existing_10km_endpoint_tolerance else "fails"
    axes[1].set_title(f"Scope and circling sensitivity\nExample {screen} 10 km endpoint screen; cause unknown",loc="left",fontsize=12)
    axes[1].margins(x=.3)
    fig.suptitle(f"{row['callsign']} · LAX → SFO · July21\nAccounting for circling without deleting the observed flight paths",fontsize=15)
    fig.legend(handles=[Line2D([0],[0],color="#9ba8ad",lw=2,label="Original observed route"),Line2D([0],[0],color="#14866e",lw=2,label="Target fixed segment"),
        Line2D([0],[0],color="#426ca4",lw=2,label="Comparison fixed segments"),Line2D([0],[0],color="#cf7d2b",lw=2,label="Candidate circling")],loc="outside lower center",ncol=2,fontsize=9,frameon=False)
    fig.savefig(out/"example_circling_scope.png",dpi=160);fig.savefig(out/"example_circling_scope.svg");plt.close(fig)


def plot_sensitivity(out,results,variant):
    """Scatter-plot raw whole-scope vs. fixed-gate distance differences for all targets."""
    import matplotlib.pyplot as plt
    d=results[results.variant.eq(variant)&results.fixed_membership_complete].copy()
    fig,ax=plt.subplots(figsize=(8,7),layout="constrained")
    for flag,color,label in [(True,"#14866e","Crossing endpoints within existing10km tolerance"),(False,"#cc8a38","Crossing endpoints need review")]:
        q=d[d.within_existing_10km_endpoint_tolerance.eq(flag)]
        ax.scatter(q.signed_difference_km,q.corridor_difference_km,color=color,s=35,label=label,alpha=.85)
    ax.axhline(0,color="#667",lw=.8);ax.axvline(0,color="#667",lw=.8);ax.grid(alpha=.15)
    ax.set(xlabel="Original whole-scope difference (km)",ylabel="Fixed airport-gate segment difference (km)")
    ax.set_title("All target flights · scope sensitivity\n75km departure gate to first150km arrival entry; no cause assigned",loc="left",fontsize=12)
    ax.legend(fontsize=8)
    fig.savefig(out/"all_target_scope_sensitivity.png",dpi=160);fig.savefig(out/"all_target_scope_sensitivity.svg");plt.close(fig)


def write_page(out,summary,example,results,episodes):
    """Write the HTML summary report for circling diagnostics and gate sensitivity."""
    s=summary
    body="<h1>Circling and consistent route segments</h1>"
    body+="<p><b>The earlier shorter-flight charts were unadjusted comparisons.</b> This review measures candidate circling and "
    body+="uses the same geometric gate rule for every target and comparison flight. No source track is altered or erased.</p>"
    body+=f"<div class='notice'><b>SKW6330:</b> original difference {s['example_raw_difference_km']:+.1f} km; "
    body+=f"fixed-gate segment difference {s['example_default_corridor_difference_km']:+.1f} km; "
    body+=f"all-loop-proxy subtraction scenario {s['example_loop_proxy_scenario_difference_km']:+.1f} km. "
    body+="These compare different measurement scopes and assumptions, not independently verified launch effects.</div>"
    body+="<img src='example_circling_scope.png' alt='Original paths, circling candidates and fixed geometric corridor'>"
    body+="<h2>What changed</h2><ul><li>Original observed trajectories and all 39 target flights remain in the audit.</li>"
    body+="<li>Geometry candidates require 300° sustained signed turning in 2–12 minutes, limited endpoint progress and no rejected link. "
    body+="This does not confirm holding or its cause; FAA holding involves an operational clearance context.</li>"
    body+="<li>Fixed-segment sensitivity starts at the first outward75km departure crossing and ends at the first inward150km arrival crossing. "
    body+="Arrival routing after that entry is excluded symmetrically, even if the aircraft later leaves the arrival circle. All circling inside the segment remains.</li>"
    body+="<li>Alternate gate radii test dependence on the scope. Short routes with overlapping gates are unavailable, not zero.</li>"
    body+="<li>The all-loop-proxy scenario subtracts path-minus-chord for detected episodes only as a sensitivity. It could remove real launch-related holding, "
    body+="so it is not a confirmed nuisance adjustment and does not replace the measured route.</li></ul>"
    body+="<p>Holding context: <a href='https://www.faa.gov/air_traffic/publications/atpubs/aip_html/part2_enr_section_1.5.html'>FAA holding procedures</a>. "
    body+="Flight-specific ATC instructions, weather/runway effects and actual launch activation remain unverified.</p>"
    body+="<p><b>The SKW6330 gate comparison fails the existing 10 km endpoint screen.</b> Its smaller difference is a diagnostic sensitivity, "
    body+="not an approved replacement estimate. The geometry detector does not capture all vectoring, and detected spans need not encompass complete holds. "
    body+="Neither airport buffers nor a circle shape establish which turns are unrelated to a launch.</p>"
    body+=f"<p>{s['circle_candidates']} candidate episodes were found across {s['scopes_with_circle_candidates']} of {s['measured_source_scopes']} "
    body+=f"observed scopes. The default segment is measurable with every original peer for {s['default_corridor_target_comparisons_available']} of39 targets; "
    body+=f"{s['default_corridor_within_existing_endpoint_tolerance']} meet the existing10km crossing-endpoint screen. "
    body+="Matching geometric gates alone does not guarantee comparable crossing points. All scope/scientific review flags remain false.</p>"
    body+="<h2>Example across gate assumptions</h2>"+example[["variant","signed_difference_km","corridor_difference_km","within_existing_10km_endpoint_tolerance","all_detected_loop_proxy_subtraction_scenario_km"]].to_html(index=False,border=0,float_format=lambda v:f"{v:.2f}")
    body+="<h2>Circling candidates requiring cause review</h2><p>Captured advisories provide context only; applicability is unverified. "
    body+="A candidate on a comparison day can inflate a raw baseline just as a target-day candidate can inflate a target distance.</p>"
    body+=episodes[["callsign","role","origin","destination","start_utc","duration_min","loop_excess_proxy_km","captured_advisory_ids"]].to_html(index=False,border=0,float_format=lambda v:f"{v:.2f}")
    body+="<h2>All target flights</h2><img src='all_target_scope_sensitivity.png' alt='Raw and fixed segment differences for all targets'>"
    body+="<p><a href='all_target_sensitivity.csv'>All39 targets and scope variants</a> · <a href='circle_candidates.csv'>Candidate episodes</a> · "
    body+="<a href='circle_review_context.csv'>Episode context and evidence requests</a> · <a href='corridor_scope_evidence.csv'>Gate evidence and missingness</a> · <a href='all_flight_metrics.csv'>Original and loop metrics</a> · "
    body+="<a href='provenance.json'>Method, assumptions and sources</a></p>"
    css="body{font:16px/1.6 system-ui;max-width:1350px;margin:32px auto;padding:0 22px;color:#213f50}img{max-width:100%}.notice{padding:16px;background:#edf5f3}table{display:block;max-width:100%;overflow:auto;border-collapse:collapse;font-size:12px}td,th{padding:8px;border-bottom:1px solid #ccd;text-align:left}"
    (out/"index.html").write_text("<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Circling and scope sensitivity</title><style>"+css+"</style>"+body)


def add_arguments(p):
    """Register CLI arguments for the circling and fixed-gate sensitivity command."""
    root=Path(__file__).resolve().parents[1]
    p.add_argument("--run",type=Path,required=True);p.add_argument("--diagnosis",type=Path,required=True);p.add_argument("--out",type=Path,required=True)
    p.add_argument("--land",type=Path,default=root/"output/figures/west_coast_routes/source/ne_50m_land.geojson")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);add_arguments(p);run(p.parse_args())
