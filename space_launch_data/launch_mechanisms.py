#!/usr/bin/env python3
"""Diagnose where observed routing differences occur; do not infer their cause."""
import argparse
import html
import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from pyproj import Geod

from build_cohort_candidates import airport_lookup
from memo_common import PACIFIC, fresh_output, identity, is_true, manifest, write_json
from memo_tracks import segment_data
from published_window_analysis import members, footprint_intersections
from review_comparisons import advisory_hits, weather_sample, surface_comparison

GEOD=Geod(ellps="WGS84")
ZONES=["origin_terminal_km","destination_terminal_km","launch_vicinity_km","other_enroute_km"]
SITE=(-120.601,34.742)


def partial_footprint_screen(frame, features, shift=pd.Timedelta(0)):
    """Screen accepted links only; unknown missing sections never become clearance."""
    f,invalid,_,conflicts,dt,_,_,good=segment_data(frame)
    if invalid or conflicts:
        return dict(status="invalid_or_conflicting_points_unassessed",intersection=None,component_ids="",
                    observed_valid_link_seconds=0.,rejected_links=int((~good).sum()))
    hit_ids=[]
    for feature in features:
        p=feature["properties"];a,b=pd.Timestamp(p["start_utc"]),pd.Timestamp(p["end_utc"])
        from shapely.geometry import shape
        minx,miny,maxx,maxy=shape(feature["geometry"]).bounds
        if maxx-minx>180:
            raise ValueError("Dateline-spanning polygons need explicit normalization")
        times=f.timestamp_utc+shift
        times_ns=times.dt.as_unit("ns").astype("int64").to_numpy()
        lon,lat=f.longitude.to_numpy(),f.latitude.to_numpy()
        candidate=(good & (times_ns[:-1]<b.value) & (times_ns[1:]>a.value) &
            (np.minimum(lon[:-1],lon[1:])<=maxx)&(np.maximum(lon[:-1],lon[1:])>=minx)&
            (np.minimum(lat[:-1],lat[1:])<=maxy)&(np.maximum(lat[:-1],lat[1:])>=miny))
        for i in np.flatnonzero(candidate):
            if footprint_intersections(f.iloc[i:i+2],[feature],shift):hit_ids.append(p["window_id"]);break
    return dict(status="observed_links_screened" if good.any() else "no_usable_links",intersection=bool(hit_ids) if good.any() else None,
        component_ids=";".join(hit_ids),observed_valid_link_seconds=float(dt[good].sum()),rejected_links=int((~good).sum()))


def baseline_interaction_inventory(scopes, windows, proposals, tracks, features, out):
    """Prioritize corridors using baseline links, never the sign of target differences."""
    source=scopes[scopes.selected_scope_for_bts_key.map(is_true)].copy()
    proposals=proposals[proposals.candidate_comparison_eligible.map(is_true)]
    lookup={f["properties"]["window_id"]:f for f in features}
    rows=[]
    for wid,w in windows.items():
        if w["kind"]!="launch" or int(w["event_slice_count"])!=1:continue
        parts=[lookup[k] for k in w["source_component_window_ids"].split(";")]
        for cid in proposals.loc[proposals.launch_window_id.eq(wid),"control_window_id"]:
            c=windows[cid];block=members(source,c["start_utc"],c["end_utc"])
            for r in block.to_dict("records"):
                if r["flight_id"] not in tracks:
                    result=dict(status="no_observed_points",intersection=None,component_ids="",observed_valid_link_seconds=0.,rejected_links=0)
                else:
                    result=partial_footprint_screen(tracks[r["flight_id"]],parts,w["start_utc"]-c["start_utc"])
                rows.append(dict(launch_window_id=wid,control_window_id=cid,origin=r["candidate_origin"],destination=r["candidate_destination"],
                    flight_key=r["flight_key"],flight_id=r["flight_id"],whole_airborne_scope_candidate=is_true(r["candidate_scope_eligible"]),
                    actual_exposure_verified=False,**result))
    f=pd.DataFrame(rows)
    f.to_csv(out/"baseline_interaction_inventory.csv",index=False)
    if f.empty:return f,pd.DataFrame()
    groups=[]
    for key,g in f.groupby(["launch_window_id","origin","destination"]):
        hits=g[g.intersection.eq(True)]
        groups.append(dict(launch_window_id=key[0],origin=key[1],destination=key[2],baseline_scope_memberships=len(g),
            intersecting_observed_scope_memberships=len(hits),intersecting_control_dates=hits.control_window_id.nunique(),
            partial_scope_intersections=int((~hits.whole_airborne_scope_candidate).sum()),
            unassessed_memberships=int(g.intersection.isna().sum()),priority_basis="Observed baseline interaction and source coverage only; no target distance/sign used"))
    groups=pd.DataFrame(groups).sort_values(["intersecting_control_dates","intersecting_observed_scope_memberships","origin","destination"],ascending=[False,False,True,True])
    groups.to_csv(out/"baseline_corridor_priority.csv",index=False)
    return f,groups


def zone_distances(frame, origin, destination, radius_km=50):
    """Assign each accepted geodesic link by midpoint to one exclusive zone.

    Nearest airport wins if airport zones overlap; destination breaks exact ties.
    The 100km launch-site diagnostic circle is not a restriction boundary.
    """
    if not np.isfinite(radius_km) or radius_km<=0:raise ValueError("Positive terminal radius required")
    f,invalid,_,conflicts,dt,km,_,good=segment_data(frame)
    if len(f)<3 or invalid or conflicts or not good.all():raise ValueError("Complete QC-passing scope required")
    lon,lat=f.longitude.to_numpy(),f.latitude.to_numpy()
    az,_,meters=GEOD.inv(lon[:-1],lat[:-1],lon[1:],lat[1:])
    midlon,midlat,_=GEOD.fwd(lon[:-1],lat[:-1],az,meters/2)
    def distance(point):
        """Return geodesic distances in kilometers from all segment midpoints to `point`."""
        return np.asarray(GEOD.inv(midlon,midlat,np.full(len(km),point[0]),np.full(len(km),point[1]))[2])/1000
    od,dd,sd=distance(origin),distance(destination),distance(SITE)
    labels=np.full(len(km),3)
    labels[sd<=100]=2
    labels[(od<=radius_km)&(od<dd)]=0
    labels[(dd<=radius_km)&(dd<=od)]=1
    result={name:float(km[labels==i].sum()) for i,name in enumerate(ZONES)}
    result["distance_km"]=float(km.sum())
    result["observed_span_min"]=float(dt.sum()/60)
    if not np.isclose(sum(result[k] for k in ZONES),result["distance_km"],atol=1e-8):raise ValueError("Distance partition mismatch")
    return result


def standardized_components(frame, controls):
    """Keep target strata/counts; equal weights for each control date."""
    if len(set(controls))!=len(controls) or not controls:raise ValueError("Distinct controls required")
    target=frame[frame.role.eq("target")]
    total={k:0. for k in [*ZONES,"distance_km"]}
    n=len(target)
    if n==0:raise ValueError("No target journeys")
    for key,t in target.groupby(["aircraft_type","pacific_hour"]):
        blocks=[]
        for cid in controls:
            c=frame[frame.window_id.eq(cid)&frame.aircraft_type.eq(key[0])&frame.pacific_hour.eq(key[1])]
            if c.empty:raise ValueError("Fixed stratum lacks a control date")
            blocks.append(c)
        for col in total:
            baseline=float(np.mean([b[col].mean() for b in blocks]))
            total[col]+=len(t)*(float(t[col].mean())-baseline)/n
    if not np.isclose(sum(total[k] for k in ZONES),total["distance_km"],atol=1e-8):raise ValueError("Standardized component mismatch")
    return {"difference_"+k:v for k,v in total.items()}


def published_envelope_audit(records, windows):
    """Compare distinct published sources without changing either time basis."""
    rows=[]
    for r in records:
        if r.get("kind")!="published_mission_plan" or not r.get("event_id"):continue
        for wid,w in windows.items():
            if w["kind"]!="launch" or w["event_id"]!=r["event_id"]:continue
            rows.append(dict(mission=r["mission"],evidence_id=r["evidence_id"],component_union_window_id=wid,
                plan_start_utc=r["planned_start_utc"],plan_end_utc=r["planned_end_utc"],
                component_union_start_utc=w["start_utc"],component_union_end_utc=w["end_utc"],
                end_difference_minutes=(pd.Timestamp(r["planned_end_utc"])-w["end_utc"]).total_seconds()/60,
                actual_activation_verified=False,interpretation="Different published source scopes; reconcile rather than overwrite"))
    return pd.DataFrame(rows)


def build_cases(comparisons, scopes, windows):
    """Reconstruct every previously supported comparison without selecting by sign."""
    cases=[];membership=[]
    for i,r in enumerate(comparisons.to_dict("records"),1):
        case_id=f"case_{i:02d}"
        wid=r["launch_window_id"];controls=r["control_window_ids"].split(";")
        route=scopes[scopes.candidate_origin.eq(r["origin"])&scopes.candidate_destination.eq(r["destination"])]
        w=windows[wid];target=members(route,w["start_utc"],w["end_utc"])
        blocks={cid:members(route,windows[cid]["start_utc"],windows[cid]["end_utc"]) for cid in controls}
        strata=[]
        for key,_ in target.groupby(["aircraft_type","pacific_hour"]):
            if all((b.aircraft_type.eq(key[0])&b.pacific_hour.eq(key[1])).any() for b in blocks.values()):strata.append(key)
        target=target[[(x.aircraft_type,x.pacific_hour) in strata for x in target.itertuples()]]
        if len(target)!=int(r["target_journeys"]):raise ValueError("Previously defined target population changed")
        for key,b in [(wid,target),*blocks.items()]:
            b=b[[(x.aircraft_type,x.pacific_hour) in strata for x in b.itertuples()]]
            for f in b.to_dict("records"):
                membership.append(dict(case_id=case_id,window_id=key,role="target" if key==wid else "control",
                    origin=r["origin"],destination=r["destination"],flight_id=f["flight_id"],flight_key=f["flight_key"],
                    callsign=f["callsign"],aircraft_type=f["aircraft_type"],pacific_hour=f["pacific_hour"],
                    scheduled_departure_utc=f["scheduled_departure_utc"],wheels_off_utc_derived=f["wheels_off_utc_derived"],
                    wheels_on_utc_derived=f["wheels_on_utc_derived"],distance_km=float(f["distance_km"])))
        cases.append(dict(case_id=case_id,**r))
    m=pd.DataFrame(membership)
    if m.duplicated(["case_id","window_id","flight_key"]).any():raise ValueError("Duplicate physical journey within a comparison window")
    return pd.DataFrame(cases),m


def run(args):
    """Reconstruct descriptive comparisons, decompose distances by diagnostic zone, collect context, and write reports."""
    state_path=args.run.resolve()/"pipeline_state.json"
    state=json.loads(state_path.read_text())
    root=Path(state["stages"]["cohort_candidates"]["artifact"])
    clean=Path(state["stages"]["clean"]["artifact"])/"cleaning_report.json"
    files=json.loads(clean.read_text())["files"].values()
    table=lambda kind:next(Path(r["output"]) for r in files if r.get("kind")==kind)
    restrictions=Path(state["stages"]["restrictions"]["artifact"])/"restriction_windows.geojson"
    inputs=[state_path,clean,args.analysis/"regional_route_comparisons.csv",args.analysis/"manifest.json",
        root/"flight_scope_review.csv",root/"window_candidates.csv",root/"airborne_track_points.parquet",root/"comparison_candidates.csv",
        table("airports"),table("flights"),table("weather_observations"),restrictions,args.advisories,args.land]
    ledger=json.loads(args.advisories.read_text())
    inputs.extend(sorted({args.advisories.parent/r["capture_path"] for r in ledger["records"]}))
    out=fresh_output(args.out,inputs)
    comparisons=pd.read_csv(inputs[2],keep_default_na=False)
    comparisons=comparisons[comparisons.status.eq("descriptive_comparison")].copy()
    if comparisons.empty:raise ValueError("No prior descriptive comparisons")
    for col in ["target_journeys","signed_mean_difference_km","retained_strata","common_control_windows"]:
        comparisons[col]=pd.to_numeric(comparisons[col],errors="raise")
    scopes=pd.read_csv(root/"flight_scope_review.csv",keep_default_na=False)
    for c in ["scheduled_departure_utc","wheels_off_utc_derived","wheels_on_utc_derived"]:
        scopes[c]=pd.to_datetime(scopes[c],utc=True)
    all_scopes=scopes.copy()
    scopes=scopes[scopes.candidate_scope_eligible.map(is_true)].copy()
    if scopes.flight_key.duplicated().any():raise ValueError("Duplicate physical flight candidates")
    scopes["distance_km"]=pd.to_numeric(scopes.distance_km,errors="raise")
    wf=pd.read_csv(root/"window_candidates.csv",keep_default_na=False)
    for c in ["start_utc","end_utc"]:wf[c]=pd.to_datetime(wf[c],utc=True)
    windows=wf.set_index("window_id").to_dict("index")
    cases,memberships=build_cases(comparisons,scopes,windows)
    cases.to_csv(out/"case_inventory.csv",index=False)
    memberships.to_csv(out/"flight_memberships.csv",index=False)
    db=duckdb.connect()
    try:
        db.register("needed",pd.DataFrame({"flight_id":sorted(set(all_scopes.loc[all_scopes.selected_scope_for_bts_key.map(is_true),"flight_id"])|set(memberships.flight_id))}))
        points=db.execute("""SELECT t.flight_id,t.timestamp_utc,t.longitude,t.latitude,t.category
            FROM read_parquet(?) t JOIN needed n USING(flight_id) ORDER BY t.flight_id,t.timestamp_utc""",
            [str(root/"airborne_track_points.parquet")]).fetchdf()
    finally:db.close()
    points.to_parquet(out/"observed_points.parquet",index=False)
    tracks={fid:g for fid,g in points.groupby("flight_id")}
    if not set(memberships.flight_id)<=set(tracks):raise ValueError("Missing observed track for a comparison member")
    airports=airport_lookup(pd.read_parquet(table("airports")))
    features=json.loads(restrictions.read_text())["features"]
    component_lookup={f["properties"]["window_id"]:f for f in features}
    inventory,priorities=baseline_interaction_inventory(all_scopes,windows,pd.read_csv(root/"comparison_candidates.csv",keep_default_na=False),tracks,features,out)
    measures=[];spatial=[];decomposition=[];surface_rows=[];advisory_rows=[]
    weather=pd.read_parquet(table("weather_observations"));weather["observed_utc"]=pd.to_datetime(weather.observed_utc,utc=True)
    if weather.duplicated(["station","observed_utc"]).any():raise ValueError("Ambiguous weather observations")
    for case in cases.to_dict("records"):
        cid,wid=case["case_id"],case["launch_window_id"]
        block=memberships[memberships.case_id.eq(cid)]
        controls=case["control_window_ids"].split(";")
        component_ids=windows[wid]["source_component_window_ids"].split(";")
        parts=[component_lookup[k] for k in component_ids]
        origin,destination=airports[case["origin"]],airports[case["destination"]]
        target=block[block.role.eq("target")]
        for r in block.to_dict("records"):
            frame=tracks[r["flight_id"]]
            shift=windows[wid]["start_utc"]-windows[r["window_id"]]["start_utc"]
            hits=footprint_intersections(frame,parts,shift)
            spatial.append(dict(case_id=cid,window_id=r["window_id"],flight_key=r["flight_key"],role=r["role"],
                component_ids=";".join(hits),horizontal_time_intersection=bool(hits),time_shift_seconds=shift.total_seconds(),
                altitude_screened=False,actual_activation_verified=False))
            for radius in [25,50,75]:
                values=zone_distances(frame,(origin["lon"],origin["lat"]),(destination["lon"],destination["lat"]),radius)
                if not np.isclose(values["distance_km"],r["distance_km"],atol=1e-6):raise ValueError("Observed distance changed from prior analysis")
                measures.append(dict(**{k:r[k] for k in ["case_id","window_id","role","flight_id","flight_key","aircraft_type","pacific_hour"]},terminal_radius_km=radius,**values))
        local=pd.DataFrame([r for r in measures if r["case_id"]==cid])
        for radius in [25,50,75]:
            effects=standardized_components(local[local.terminal_radius_km.eq(radius)],controls)
            if not np.isclose(effects["difference_distance_km"],float(case["signed_mean_difference_km"]),atol=1e-6):raise ValueError("Prior baseline estimator changed")
            decomposition.append(dict(case_id=cid,origin=case["origin"],destination=case["destination"],
                launch_window_id=wid,terminal_radius_km=radius,target_journeys=len(target),**effects))
        contexts={}
        for key,g in block.groupby("window_id"):
            # Observed departure/arrival context, not an exogenous matching approval.
            context=[]
            for station,clock in [(case["origin"],"wheels_off_utc_derived"),(case["destination"],"wheels_on_utc_derived")]:
                sample=weather_sample(weather,station,g[clock].min(),g[clock].max())
                context.append(sample)
                surface_rows.append(dict(case_id=cid,window_id=key,**sample))
            a,b=g.wheels_off_utc_derived.min(),g.wheels_on_utc_derived.max()
            hits=advisory_hits(ledger["records"],case["origin"],case["destination"],a,b)
            advisory_rows.append(dict(case_id=cid,window_id=key,observed_airborne_start_utc=a,observed_airborne_end_utc=b,
                captured_advisory_ids=";".join(hits),actual_applicability_verified=False,search_complete=False))
            contexts[key]=context
        for key in controls:
            tests=[surface_comparison(a,b) for a,b in zip(contexts[wid],contexts[key])]
            advisory_rows.append(dict(case_id=cid,window_id=key,surface_evidence_complete=all(x["surface_evidence_complete"] for x in tests),
                surface_pattern_candidate=all(x["surface_pattern_candidate"] for x in tests),row_kind="control_surface_comparison",
                actual_applicability_verified=False,search_complete=False))
        print(f"Diagnosed {cid}/{len(cases)}",flush=True)
    measures=pd.DataFrame(measures);spatial=pd.DataFrame(spatial);decomposition=pd.DataFrame(decomposition)
    measures.to_csv(out/"flight_distance_zones.csv",index=False)
    spatial.to_csv(out/"component_footprint_screen.csv",index=False)
    decomposition.to_csv(out/"distance_decomposition.csv",index=False)
    pd.DataFrame(surface_rows).to_csv(out/"observed_endpoint_weather.csv",index=False)
    pd.DataFrame(advisory_rows).to_csv(out/"advisory_and_surface_context.csv",index=False)
    # Investigate every comparison; the largest absolute difference is a post-hoc
    # explanatory example, not a newly chosen effect-estimation population.
    example=cases.loc[pd.to_numeric(cases.signed_mean_difference_km).abs().idxmax()].to_dict()
    example_rows=memberships[memberships.case_id.eq(example["case_id"])]
    bts=pd.read_parquet(table("flights"))
    if bts.flight_key.duplicated().any():raise ValueError("Ambiguous BTS record keys")
    detail=example_rows.merge(bts[["flight_key","DepDelay","ArrDelay","TaxiOut","AirTime","NASDelay","CarrierDelay","WeatherDelay"]],on="flight_key",how="left",validate="many_to_one")
    detail["wheels_off_minus_published_end_minutes"]=[(r.wheels_off_utc_derived+(windows[example["launch_window_id"]]["start_utc"]-windows[r.window_id]["start_utc"])-windows[example["launch_window_id"]]["end_utc"]).total_seconds()/60 for r in detail.itertuples()]
    detail.to_csv(out/"example_flight_context.csv",index=False)
    plot_decomposition(out,cases,decomposition)
    plot_example(out,example,example_rows,tracks,airports,component_lookup,windows,args.land)
    plot_timeline(out,example,detail,windows)
    corridor=plot_baseline_corridor(out,priorities,inventory,all_scopes,tracks,airports,windows,component_lookup,args.land)
    example_zones=decomposition[(decomposition.case_id.eq(example["case_id"]))&decomposition.terminal_radius_km.eq(50)].iloc[0]
    summary=dict(status="descriptive_mechanism_diagnosis",comparisons=len(cases),positive_comparisons=int((pd.to_numeric(cases.signed_mean_difference_km)>0).sum()),
        negative_comparisons=int((pd.to_numeric(cases.signed_mean_difference_km)<0).sum()),single_target_journey_comparisons=int((pd.to_numeric(cases.target_journeys)==1).sum()),
        target_memberships=int(spatial.role.eq("target").sum()),control_memberships=int(spatial.role.eq("control").sum()),
        target_footprint_time_intersections=int(spatial.loc[spatial.role.eq("target"),"horizontal_time_intersection"].sum()),
        control_footprint_time_intersections=int(spatial.loc[spatial.role.eq("control"),"horizontal_time_intersection"].sum()),
        unique_comparison_scope_ids=memberships.flight_id.nunique(),loaded_scope_ids_for_baseline_screen=len(tracks),
        baseline_scope_memberships_screened=len(inventory),baseline_intersecting_scope_memberships=int(inventory.intersection.eq(True).sum()),
        baseline_intersecting_partial_scope_memberships=int((inventory.intersection.eq(True)&~inventory.whole_airborne_scope_candidate).sum()),
        baseline_intersecting_unique_journeys=inventory.loc[inventory.intersection.eq(True),"flight_key"].nunique(),
        baseline_routes_with_observed_interaction=len(priorities.loc[priorities.intersecting_observed_scope_memberships.gt(0),["origin","destination"]].drop_duplicates()),
        next_corridor=corridor,
        example_case_id=example["case_id"],example_route=example["origin"]+" → "+example["destination"],
        example_mean_difference_km=float(example["signed_mean_difference_km"]),
        example_destination_zone_difference_km=float(example_zones.difference_destination_terminal_km),
        example_launch_vicinity_difference_km=float(example_zones.difference_launch_vicinity_km),
        example_target_takeoff_after_published_end_minutes=float(detail.loc[detail.role.eq("target"),"wheels_off_minus_published_end_minutes"].min()),
        verified_launch_effect=False,scientific_flags_promoted=False)
    envelope_audit=published_envelope_audit(ledger["records"],windows)
    envelope_audit.to_csv(out/"atcscc_component_envelope_audit.csv",index=False)
    summary["atcscc_evidence_records"]=len(ledger["records"])
    summary["published_source_envelope_comparisons"]=len(envelope_audit)
    write_json(out/"summary.json",summary)
    write_report(out,summary,cases,decomposition,spatial,detail,ledger,priorities,envelope_audit)
    manifest(out,"launch_mechanism_diagnosis",inputs,dict(terminal_radii_km=[25,50,75],launch_site_diagnostic_radius_km=100,
        distance_allocation="geodesic segment midpoint, exclusive nearest-airport terminal zones then launch vicinity then other enroute",
        exposure="horizontal/time component screen, controls clock aligned; no altitude or actual activation verification",
        example_selection="largest absolute prior difference, explicitly post-hoc; every supported comparison diagnosed"),
        implementation_extra=[identity(Path(__file__)),identity(Path(__file__).parent/"published_window_analysis.py"),identity(Path(__file__).parent/"review_comparisons.py")],summary=summary,
        limitations=["Descriptive decomposition cannot identify the cause of route differences.","Regional geographic selection and incomplete flight populations remain.",
            "A flight may avoid a footprint or be affected indirectly; no crossing does not prove no launch effect.",
            "25/50/75km terminal and100km site zones are diagnostic assumptions, not airspace boundaries.",
            "Endpoint weather is observed context, not en-route weather or approved exogenous matching.",
            "Memberships repeat across cases; not independent or unique affected-flight counts."])
    print(json.dumps(summary,indent=2));return summary


def plot_decomposition(out,cases,data):
    """Plot signed 50 km terminal, 100 km launch-vicinity, and enroute distance-difference components across comparisons."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    d=data[data.terminal_radius_km.eq(50)].set_index("case_id").loc[cases.case_id].copy()
    fig,ax=plt.subplots(figsize=(12,10),layout="constrained")
    y=np.arange(len(d));left_pos=np.zeros(len(d));left_neg=np.zeros(len(d))
    colors=["#cfad62","#6588b6","#be626b","#5f9b88"]
    for key,color in zip(ZONES,colors):
        values=d["difference_"+key].to_numpy();left=np.where(values>=0,left_pos,left_neg)
        ax.barh(y,values,left=left,color=color,label=key.replace("_km","").replace("_"," "))
        left_pos+=np.maximum(values,0);left_neg+=np.minimum(values,0)
    ax.scatter(d.difference_distance_km,y,color="#183a49",s=18,zorder=5,label="total difference")
    labels=[f"{r.origin}→{r.destination} · {pd.Timestamp(r.published_start_pacific):%m-%d} · n={int(r.target_journeys)}" for r in cases.itertuples()]
    ax.set_yticks(y,labels,fontsize=8);ax.invert_yaxis();ax.axvline(0,color="#445",lw=.7)
    ax.set_xlabel("Signed mean distance difference (km / target journey)")
    ax.set_title("Where the observed routing differences occur\n50 km terminal zones and 100 km launch-site vicinity are diagnostic assumptions",loc="left",fontsize=14)
    ax.legend(loc="lower right",fontsize=8)
    fig.savefig(out/"distance_locations.png",dpi=160);fig.savefig(out/"distance_locations.svg");plt.close(fig)


def plot_example(out,case,rows,tracks,airports,components,windows,land_path):
    """Plot target and control observed routes alongside a post-hoc deviation inset and published component footprints."""
    import matplotlib.pyplot as plt
    from matplotlib.patches import Polygon
    from matplotlib.lines import Line2D
    from shapely.geometry import shape,box
    origin,dest=airports[case["origin"]],airports[case["destination"]]
    lon0,lon1=min(origin["lon"],dest["lon"])-1.3,max(origin["lon"],dest["lon"])+1.3
    lat0,lat1=min(origin["lat"],dest["lat"])-.6,max(origin["lat"],dest["lat"])+.8
    from shapely.geometry import Point,LineString
    from shapely.ops import unary_union
    # This local approximation positions the inset only; it measures no effect.
    scale=np.cos(np.deg2rad((origin["lat"]+dest["lat"])/2))
    reference=unary_union([LineString(np.column_stack([tracks[r.flight_id].longitude*scale,tracks[r.flight_id].latitude]))
        for r in rows[rows.role.eq("control")].itertuples()])
    target_frame=tracks[rows.loc[rows.role.eq("target"),"flight_id"].iloc[0]]
    deviation=np.asarray([reference.distance(Point(lo*scale,la)) for lo,la in zip(target_frame.longitude,target_frame.latitude)])
    center=target_frame.iloc[int(deviation.argmax())]
    bounds=[(lon0,lon1,lat0,lat1),(center.longitude-.65,center.longitude+.65,center.latitude-.6,center.latitude+.6)]
    fig,axes=plt.subplots(1,2,figsize=(12,7),layout="constrained")
    land=json.loads(land_path.read_text())
    for ax,b in zip(axes,bounds):
        region=box(b[0],b[2],b[1],b[3]);ax.set_facecolor("#edf5f9")
        for f in land["features"]:
            g=shape(f["geometry"]).intersection(region)
            if g.is_empty:continue
            for poly in list(g.geoms) if hasattr(g,"geoms") else [g]:
                if poly.geom_type=="Polygon":ax.add_patch(Polygon(np.asarray(poly.exterior.coords),fc="#e8e7dc",ec="#999",lw=.5))
        for key in windows[case["launch_window_id"]]["source_component_window_ids"].split(";"):
            polygon=shape(components[key]["geometry"])
            if polygon.geom_type=="Polygon":ax.add_patch(Polygon(np.asarray(polygon.exterior.coords),fc="#c65a70",ec="#a33951",alpha=.3))
        for r in rows.sort_values("role").itertuples():
            f=tracks[r.flight_id];color="#c1632c" if r.role=="target" else "#337dad"
            ax.plot(f.longitude,f.latitude,color=color,lw=1.8 if r.role=="target" else 1.,alpha=.9 if r.role=="target" else .55)
        for name,a in [(case["origin"],origin),(case["destination"],dest)]:
            ax.scatter(a["lon"],a["lat"],color="#183a49",s=20);ax.annotate(name,(a["lon"],a["lat"]),xytext=(5,6),textcoords="offset points",fontsize=9)
        az=np.linspace(0,360,181);lo,la,_=GEOD.fwd(np.full(len(az),dest["lon"]),np.full(len(az),dest["lat"]),az,np.full(len(az),50000))
        ax.plot(lo,la,color="#747982",ls=":",lw=1)
        ax.set(xlim=b[:2],ylim=b[2:],xlabel="Longitude",ylabel="Latitude");ax.set_aspect(1/np.cos(np.deg2rad(dest["lat"])));ax.grid(alpha=.2)
    axes[0].set_title("Full observed routing and published footprint",loc="left")
    axes[1].set_title("Largest visible deviation · post-hoc inset",loc="left")
    fig.suptitle(f"{case['origin']} → {case['destination']} · {pd.Timestamp(case['published_start_pacific']):%B %d}\nPost-hoc example of the largest observed difference; cause unverified",fontsize=14)
    fig.legend(handles=[Line2D([0],[0],color="#c1632c",lw=2,label="Target journey"),Line2D([0],[0],color="#337dad",lw=2,label="Matched control journeys")],loc="outside lower center",ncol=2,frameon=False)
    fig.savefig(out/"example_routing.png",dpi=170);fig.savefig(out/"example_routing.svg");plt.close(fig)


def plot_timeline(out,case,detail,windows):
    """Plot Pacific-aligned scheduled departures and BTS airborne intervals against the recovered published reservation block."""
    import matplotlib.pyplot as plt
    import matplotlib.dates as mdates
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    from zoneinfo import ZoneInfo
    w=windows[case["launch_window_id"]]
    fig,ax=plt.subplots(figsize=(12,4.3),layout="constrained")
    ax.axvspan(w["start_utc"],w["end_utc"],color="#c65a70",alpha=.2)
    labels=[]
    for i,r in enumerate(detail.itertuples()):
        shift=w["start_utc"]-windows[r.window_id]["start_utc"]
        scheduled=r.scheduled_departure_utc+shift
        a,b=r.wheels_off_utc_derived+shift,r.wheels_on_utc_derived+shift
        color="#c1632c" if r.role=="target" else "#337dad"
        ax.plot([a,b],[i,i],color=color,lw=5,solid_capstyle="round")
        ax.scatter([scheduled],[i],marker="*",s=90,color=color,zorder=4)
        delay=pd.to_numeric(r.DepDelay,errors="coerce")
        if pd.notna(delay):ax.scatter([scheduled+pd.Timedelta(minutes=delay)],[i],marker="s",s=30,color=color,zorder=4)
        labels.append(f"{r.role.title()} · {r.callsign} · {r.scheduled_departure_utc.tz_convert(PACIFIC):%m-%d}")
    ax.set_yticks(range(len(labels)),labels);ax.invert_yaxis();ax.grid(axis="x",alpha=.2)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M",tz=ZoneInfo(PACIFIC)))
    ax.set_xlabel("Pacific clock aligned to target date; airborne intervals are BTS-derived/raw-clock checked")
    ax.set_title("Published reservation timing versus flight timing\nA scheduled-window association does not establish actual airborne exposure",loc="left",fontsize=13)
    fig.legend(handles=[Patch(color="#c65a70",alpha=.2,label="Recovered component validity (activation unknown)"),
        Line2D([0],[0],color="#647b88",lw=4,label="Airborne interval"),Line2D([0],[0],color="#647b88",marker="*",lw=0,label="Scheduled departure"),
        Line2D([0],[0],color="#647b88",marker="s",lw=0,label="Derived gate departure")],loc="outside lower center",ncol=2,fontsize=8,frameon=False)
    fig.savefig(out/"example_timing.png",dpi=160);fig.savefig(out/"example_timing.svg");plt.close(fig)


def plot_baseline_corridor(out,priorities,inventory,scopes,tracks,airports,windows,components,land_path):
    """Show the top baseline-interaction corridor; never draw across a missing link."""
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    from matplotlib.patches import Polygon,Patch
    from matplotlib.lines import Line2D
    from shapely.geometry import shape,box
    hits=priorities[priorities.intersecting_observed_scope_memberships.gt(0)]
    if hits.empty:return None
    top=hits.iloc[0];wid=top.launch_window_id;w=windows[wid]
    baseline=inventory[inventory.launch_window_id.eq(wid)&inventory.origin.eq(top.origin)&inventory.destination.eq(top.destination)]
    chosen=scopes[scopes.selected_scope_for_bts_key.map(is_true)&scopes.candidate_origin.eq(top.origin)&scopes.candidate_destination.eq(top.destination)]
    target=members(chosen,w["start_utc"],w["end_utc"])
    parts=[components[k] for k in w["source_component_window_ids"].split(";")]
    fig,ax=plt.subplots(figsize=(11,7),layout="constrained")
    region=box(-126,31,-117.3,36.7);ax.set_facecolor("#edf5f9")
    for f in json.loads(land_path.read_text())["features"]:
        g=shape(f["geometry"]).intersection(region)
        if g.is_empty:continue
        for poly in list(g.geoms) if hasattr(g,"geoms") else [g]:
            if poly.geom_type=="Polygon":ax.add_patch(Polygon(np.asarray(poly.exterior.coords),fc="#e8e7dc",ec="#999",lw=.6))
    for part in parts:
        poly=shape(part["geometry"]);p=part["properties"]
        ax.add_patch(Polygon(np.asarray(poly.exterior.coords),fc="#c65a70",ec="#a33951",alpha=.25,zorder=2))
        center=poly.representative_point()
        a,b=pd.Timestamp(p["start_utc"]).tz_convert(PACIFIC),pd.Timestamp(p["end_utc"]).tz_convert(PACIFIC)
        ax.text(center.x,center.y,f"{p['area']} · {a:%H:%M}–{b:%H:%M} PDT\n{p['vertical_text']}",ha="right",fontsize=8,zorder=5)
    records=[]
    def draw(fid,color,width):
        """Plot only QC-accepted geodesic segments for `fid` without bridging rejected links."""
        if fid not in tracks:return
        f,invalid,_,conflicts,_,_,_,good=segment_data(tracks[fid])
        if invalid or conflicts:return
        xy=f[["longitude","latitude"]].to_numpy()
        links=np.stack([xy[:-1],xy[1:]],axis=1)[good]
        if len(links):ax.add_collection(LineCollection(links,colors=color,linewidths=width,alpha=.8,zorder=3))
    for r in baseline.itertuples():
        draw(r.flight_id,"#a73e67" if r.intersection is True or r.intersection==True else "#367eaa",1.1)
    for r in target.to_dict("records"):
        draw(r["flight_id"],"#cf722b",1.8)
        screen=partial_footprint_screen(tracks[r["flight_id"]],parts) if r["flight_id"] in tracks else dict(intersection=None,status="no_points")
        records.append(dict(flight_key=r["flight_key"],flight_id=r["flight_id"],role="target",**screen))
    pd.DataFrame(records).to_csv(out/"next_corridor_target_screen.csv",index=False)
    airport=airports[top.origin];ax.scatter(airport["lon"],airport["lat"],s=25,color="#183a49",zorder=5)
    ax.annotate(top.origin,(airport["lon"],airport["lat"]),xytext=(6,6),textcoords="offset points")
    ax.set(xlim=(-126,-117.3),ylim=(31,36.7),xlabel="Longitude",ylabel="Latitude")
    ax.set_aspect(1/np.cos(np.deg2rad(34)));ax.grid(alpha=.2)
    ax.set_title(f"{top.origin} → {top.destination} · candidate overwater corridor · {w['start_utc'].tz_convert(PACIFIC):%B %d}\n"
        "Observed valid links only; control clock aligned; missing oceanic sections remain unknown",loc="left",fontsize=13)
    fig.legend(handles=[Line2D([0],[0],color="#cf722b",lw=2,label=f"Target fragments (n={len(target)})"),
        Line2D([0],[0],color="#a73e67",lw=2,label=f"Controls with footprint/time intersection (n={int(top.intersecting_observed_scope_memberships)})"),
        Line2D([0],[0],color="#367eaa",lw=2,label="Other control fragments"),Patch(fc="#c65a70",alpha=.25,label="Published component footprints")],
        loc="outside lower center",ncol=2,fontsize=8,frameon=False)
    fig.savefig(out/"baseline_overwater_corridor.png",dpi=170);fig.savefig(out/"baseline_overwater_corridor.svg");plt.close(fig)
    return dict(origin=top.origin,destination=top.destination,launch_window_id=wid,
        baseline_intersecting_control_dates=int(top.intersecting_control_dates),
        baseline_intersecting_scope_memberships=int(top.intersecting_observed_scope_memberships),target_candidate_scopes=len(target),
        selection_basis="Baseline interaction/control coverage; not target difference or sign")


def write_report(out,summary,cases,decomp,spatial,detail,ledger,priorities,envelope_audit):
    """Write `FINDINGS.md`, `atcscc_source_review.csv`, and the HTML mechanism-diagnosis report without assigning launch causality."""
    s=summary;table=lambda f:f.to_html(index=False,escape=True,border=0,float_format=lambda x:f"{x:.2f}")
    findings=(f"Across {s['comparisons']} supported descriptive comparisons, {s['positive_comparisons']} have longer routes and "
        f"{s['negative_comparisons']} shorter routes. {s['single_target_journey_comparisons']} comparisons contain just one target journey. "
        f"The horizontal/time screen finds {s['target_footprint_time_intersections']}/{s['target_memberships']} target memberships and "
        f"{s['control_footprint_time_intersections']}/{s['control_memberships']} aligned control memberships intersecting published component blocks.")
    example=(f"The post-hoc {s['example_route']} example differs by {s['example_mean_difference_km']:+.1f}km per journey. "
        f"The 50km destination zone contributes {s['example_destination_zone_difference_km']:+.1f}km and the 100km launch-site vicinity "
        f"contributes {s['example_launch_vicinity_difference_km']:+.1f}km. Target takeoff was {s['example_target_takeoff_after_published_end_minutes']:.0f} "
        "minutes after the recovered component validity ended. These locations/times do not establish the operational cause.")
    (out/"FINDINGS.md").write_text("# Understanding observed routing differences\n\n"+findings+"\n\n"+example+"\n\n"
        f"Expanded screening found {s['baseline_intersecting_scope_memberships']} baseline scope/window intersections "
        f"({s['baseline_intersecting_unique_journeys']} distinct candidate control journeys) across "
        f"{s['baseline_routes_with_observed_interaction']} routes. All intersecting memberships lack eligible whole-airborne "
        "coverage. These are corridor candidates, not affected flights or verified exposure.\n\n"
        "Longer flights are not automatically launch detours, and shorter flights are not launch-caused savings. "
        "Direct diversion, advance avoidance, ground delay and indirect traffic effects are different hypotheses. "
        "Only routing geometry and observed distance location are assessed here. Flight-specific ATC instructions, "
        "actual launch activation, complete program revisions, en-route weather and population review remain unknown.\n")
    body="<h1>Understanding the routing differences</h1><p>Observed July 2026 routes · descriptive mechanism diagnosis</p>"
    body+="<div class='finding'><p>"+html.escape(findings)+"</p><p>"+html.escape(example)+"</p></div>"
    body+="<h2>Where distance changes occur</h2><img src='distance_locations.png' alt='Decomposition of all prior route differences'>"
    body+="<p>Each accepted segment is assigned by its geodesic midpoint to the nearest airport within25/50/75km, "
    body+="then to within100km of Vandenberg, then elsewhere. These exclusive diagnostic zones sum to the original observed "
    body+="distance. Circles are not restriction boundaries. Positive and negative components are retained; the dot marks "
    body+="their signed sum. All prior comparisons are included, not only longer flights.</p>"
    body+="<h2>A close look at the largest difference</h2><img src='example_routing.png' alt='Target and control routes with arrival inset'>"
    body+="<img src='example_timing.png' alt='Published component interval and scheduled versus observed flight timing'>"
    body+="<p>This example was selected after examining differences, to explain a pattern. It is not a new preselected "
    body+="launch-effect population. Visible turns do not by themselves establish holding, ATC vectors, runway configuration or cause.</p>"
    body+=table(detail[["role","callsign","aircraft_type","scheduled_departure_utc","wheels_off_utc_derived","wheels_on_utc_derived","distance_km","DepDelay","ArrDelay","AirTime","NASDelay"]])
    body+="<p>BTS delay fields are reported categories, not launch attribution. Actual airborne bounds are BTS-derived and raw-clock checked.</p>"
    body+="<h2>Terminal-zone sensitivity for the example</h2>"+table(decomp[decomp.case_id.eq(s["example_case_id"])])
    body+="<h2>What this says about space-launch effects</h2><ul><li>A direct geographic avoidance hypothesis needs a "
    body+="credible baseline path/footprint/time interaction and a compatible change near that corridor.</li><li>" 
    body+="Distance near an arrival airport is an alternative location to investigate; it cannot be assigned to a GDP, "
    body+="weather or launch without flight-specific evidence.</li><li>Advance airline avoidance and indirect traffic effects "
    body+="can occur without a realized footprint crossing.</li><li>Airborne distance alone does not measure ground waiting, "
    body+="fuel, cancellations or cost. No values for these effects are inferred here.</li></ul>"
    body+="<h2>Captured traffic context</h2><p>FAA planning/status records are incomplete and do not establish program execution, "
    body+="cancellation times or individual applicability. Endpoint weather is sampled around observed wheels-off/on times; "
    body+="this is context, not approved exogenous matching or en-route weather.</p>"
    records=[r for r in ledger["records"] if r["evidence_id"].startswith(("FAA_0716_081","FAA_0716_112","FAA_0714_006","FAA_0713_071"))]
    pd.DataFrame(ledger["records"]).to_csv(out/"atcscc_source_review.csv",index=False)
    body+="<p><b>Why ATCSCC matters:</b> mission plans corroborate launch context; reported completion is distinct from "
    body+="component reopening. The July 16 20:00 plan anticipated a SFO GDP cancellation, while the later 22:00 plan still "
    body+="listed the program. Neither a forecast of cancellation nor omission can be used as its exact end time. "
    body+="The July 13 mission plan's 01:16–02:59 UTC envelope differs from the recovered component end at 02:39 UTC; "
    body+="these distinct source scopes need reconciliation and must not be silently merged.</p>"
    if records:body+=table(pd.DataFrame(records)[["evidence_id","kind","source_url","note"]])
    if not envelope_audit.empty:
        body+="<h3>Mission plans versus component validity</h3>"+table(envelope_audit)
        body+="<p><a href='atcscc_component_envelope_audit.csv'>Source-envelope comparison</a></p>"
    body+="<h2>Baseline interaction including partial overwater coverage</h2>"
    if s["next_corridor"]:body+="<img src='baseline_overwater_corridor.png' alt='Observed valid fragments on the next baseline-interaction corridor'>"
    body+=f"<p>The expanded screen examined {s['baseline_scope_memberships_screened']} baseline scope/window memberships, "
    body+=f"finding {s['baseline_intersecting_scope_memberships']} horizontal/time intersections, including "
    body+=f"{s['baseline_intersecting_partial_scope_memberships']} scopes that fail the whole-airborne screen. "
    body+="Only accepted observed links were screened; rejected gaps were never connected. Missing portions remain unknown. "
    body+="These are candidate corridor interactions, not affected flights or eligible distance estimates. Only independently "
    body+="comparable common segments could support a partial-track distance analysis.</p>"
    body+=table(priorities.head(15))
    body+="<p><a href='baseline_corridor_priority.csv'>All baseline corridor priorities</a> · "
    body+="<a href='baseline_interaction_inventory.csv'>All baseline scope/window screens</a></p>"
    body+="<h2>Next useful research</h2><p>Choose the next corridor using baseline interaction and coverage, not observed "
    body+="positive distance. Obtain independently defined intended routes/common segments for overwater corridors, where "
    body+="full-airborne surveillance may be incomplete. Review weather, runway/arrival configuration and ATC traffic initiatives "
    body+="for all target/control periods before attribution. Ground-delay questions require a separate schedule/operations comparison.</p>"
    body+="<p><a href='FINDINGS.md'>Meeting findings</a> · <a href='distance_decomposition.csv'>All distance components</a> · "
    body+="<a href='atcscc_source_review.csv'>ATCSCC source review</a> · "
    body+="<a href='component_footprint_screen.csv'>All footprint/time screens</a> · <a href='observed_endpoint_weather.csv'>Weather context</a> · "
    body+="<a href='advisory_and_surface_context.csv'>Advisory/context audit</a> · <a href='manifest.json'>Method and sources</a></p>"
    css="body{max-width:1250px;margin:36px auto;padding:0 20px;font:16px/1.6 system-ui;color:#213f50}img{max-width:100%}.finding{background:#edf4f8;padding:18px}table{display:block;max-width:100%;overflow:auto;border-collapse:collapse;font-size:12px}td,th{padding:8px;border-bottom:1px solid #ccd}h2{margin-top:36px}"
    (out/"index.html").write_text("<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Launch routing mechanisms</title><style>"+css+"</style>"+body)


def add_arguments(p):
    """Register CLI arguments for pipeline run, descriptive analysis directory, output path, advisories, and land GeoJSON."""
    p.add_argument("--run",type=Path,required=True)
    p.add_argument("--analysis",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--advisories",type=Path,default=Path(__file__).parent/"review_sources/atcscc_advisory_evidence.json")
    p.add_argument("--land",type=Path,default=Path(__file__).resolve().parents[1]/"output/figures/west_coast_routes/source/ne_50m_land.geojson")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);add_arguments(p);run(p.parse_args())
