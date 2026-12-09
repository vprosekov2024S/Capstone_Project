#!/usr/bin/env python3
"""Audit TM3 candidate comparisons using available surface, traffic and FAA evidence."""
import argparse
import html
import json
from pathlib import Path

import numpy as np
import pandas as pd

from launch_periods import endpoints_comparable
from memo_common import PACIFIC, fresh_output, identity, is_true, manifest, utc, write_json

KEYS=["origin","destination","aircraft_category","measurement_scope","scope_id","weekday","hour_block"]


def timestamps(values):
    """Parse timestamp values to UTC datetimes, coercing invalid strings to NaT."""
    return pd.to_datetime(values,utc=True,format="mixed",errors="coerce")


def weather_sample(weather,station,start,end,max_gap_minutes=90):
    """Bracket the interval with real observations; missing is never clear weather."""
    f=weather[weather.station.eq(station)].sort_values("observed_utc")
    before=f[f.observed_utc.le(start)].tail(1)
    after=f[f.observed_utc.ge(end)].head(1)
    inside=f[f.observed_utc.ge(start)&f.observed_utc.lt(end)]
    sample=pd.concat([before,inside,after]).drop_duplicates(["station","observed_utc"]).sort_values("observed_utc")
    coverage=bool(len(before) and len(after) and
        (start-before.iloc[0].observed_utc).total_seconds()<=max_gap_minutes*60 and
        (after.iloc[0].observed_utc-end).total_seconds()<=max_gap_minutes*60 and
        sample.observed_utc.diff().dropna().dt.total_seconds().le(max_gap_minutes*60).all())
    numeric=lambda c:pd.to_numeric(sample[c],errors="coerce")
    speed,direction=numeric("sknt"),numeric("drct")
    direction=direction.where(speed.ne(0),0)
    wind_valid=speed.ge(0)&direction.between(0,360)
    u=-speed*np.sin(np.deg2rad(direction));v=-speed*np.cos(np.deg2rad(direction))
    ceilings=[];clouds_known=[]
    for r in sample.to_dict("records"):
        ceiling=[];known=False;unknown_ceiling=False
        for n in range(1,5):
            cover=str(r.get(f"skyc{n}") or "").strip().upper()
            height=pd.to_numeric(r.get(f"skyl{n}"),errors="coerce")
            if cover in {"CLR","SKC","FEW","SCT"}:known=True
            if cover in {"BKN","OVC","VV"}:
                if pd.notna(height) and height>=0: ceiling.append(height);known=True
                else:unknown_ceiling=True
        ceilings.append(min(ceiling) if ceiling else np.inf)
        clouds_known.append(known and not unknown_ceiling)
    return dict(station=station,station_in_sample=bool(len(f)),observations=len(sample),
        observations_inside=len(inside),first_observation_utc=sample.observed_utc.min(),
        last_observation_utc=sample.observed_utc.max(),bracketed_without_large_gap=coverage,
        wind_complete=bool(len(sample) and wind_valid.all()),visibility_complete=bool(len(sample) and numeric("vsby").ge(0).all()),
        clouds_complete=bool(len(sample) and all(clouds_known)),
        mean_wind_u_knots=float(u[wind_valid].mean()),mean_wind_v_knots=float(v[wind_valid].mean()),
        min_visibility_miles=float(numeric("vsby").min()),max_gust_knots=float(numeric("gust").max()),
        minimum_reported_ceiling_ft=float(min(ceilings,default=np.inf)),
        minimum_ceiling_basis=("incomplete_cloud_fields" if not (len(sample) and all(clouds_known)) else
            "height_reported" if np.isfinite(min(ceilings,default=np.inf)) else "no_ceiling_in_complete_reports"),
        convective_weather_observed=bool(sample.wxcodes.fillna("").str.contains(r"TS|FC",regex=True).any()),
        enroute_weather_available=False,weather_reviewed=False)


def surface_comparison(target,control,wind_limit=10,visibility_limit=3,ceiling_threshold=1000):
    """Compare target and control station surface completeness, wind vector, visibility, and ceilings."""
    complete=lambda s:all(s[k] for k in ["bracketed_without_large_gap","wind_complete","visibility_complete","clouds_complete"])
    vector=float(np.hypot(target["mean_wind_u_knots"]-control["mean_wind_u_knots"],
                          target["mean_wind_v_knots"]-control["mean_wind_v_knots"]))
    visibility=abs(target["min_visibility_miles"]-control["min_visibility_miles"])
    low_target=target["minimum_reported_ceiling_ft"]<ceiling_threshold
    low_control=control["minimum_reported_ceiling_ft"]<ceiling_threshold
    enough=complete(target) and complete(control)
    compatible=bool(enough and vector<=wind_limit and visibility<=visibility_limit and low_target==low_control and
        not target["convective_weather_observed"] and not control["convective_weather_observed"])
    return dict(surface_evidence_complete=bool(enough),wind_vector_difference_knots=vector,
        minimum_visibility_difference_miles=visibility,target_low_ceiling=low_target,control_low_ceiling=low_control,
        surface_pattern_candidate=compatible)


def advisory_hits(records,origin,destination,start,end):
    """Return IDs of captured FAA advisory records matching route/region scope and overlapping [start, end)."""
    hits=[]
    for r in records:
        if r["scope_kind"]=="airport":
            role=r["route_role"]
            if r["airport"] not in ([destination] if role=="destination" else [origin] if role=="origin" else [origin,destination]):continue
        elif r["scope_kind"]!="study_region":
            raise ValueError("Unknown advisory spatial basis")
        basis=r["time_basis"]
        if basis=="regional_schedule_day_unresolved":
            day=pd.Timestamp(r["review_date_utc"],tz="UTC")
            match=start<day+pd.Timedelta(days=1) and end>day
        elif basis=="snapshot":match=start<=utc(r["evidence_time_utc"])<end
        elif basis in {"published_gdp_program_period","reported_active_plan_interval"}:
            a,b=utc(r["start_utc"]),utc(r["end_utc"])
            if b<=a:raise ValueError("Advisory period must have positive duration")
            match=max(start,a)<min(end,b)
        else:raise ValueError("Unknown advisory temporal basis")
        if match:hits.append(r["evidence_id"])
    return hits


def traffic_sample(traffic,scopes,origin,destination,start,end,mapped_carriers):
    """Compute BTS completed-flight retention fractions and scheduled cancellation/diversion counts."""
    route=traffic[traffic.Origin.eq(origin)&traffic.Dest.eq(destination)]
    completed=route[route.completed_nondiverted]
    positive_interval=completed.wheels_on_utc_derived.gt(completed.wheels_off_utc_derived)
    overlap=completed[positive_interval&completed.wheels_off_utc_derived.lt(end)&completed.wheels_on_utc_derived.gt(start)]
    frame=overlap[overlap.Reporting_Airline.isin(mapped_carriers)]
    denominator=set(frame.flight_key)
    observed=scopes[scopes.candidate_origin.eq(origin)&scopes.candidate_destination.eq(destination)&
        scopes.candidate_scope_eligible&scopes.airborne_observed_start_utc.lt(end)&scopes.airborne_observed_end_utc.gt(start)]
    retained=set(observed.flight_key)&denominator
    association=set(scopes.flight_key)&denominator
    scheduled=route[route.scheduled_departure_utc.ge(start)&route.scheduled_departure_utc.lt(end)]
    return dict(bts_overlap_records_all_available_carriers=len(overlap),bts_overlap_records_mapped_subset=len(denominator),
        bts_overlap_records_unmapped_carriers=len(overlap)-len(frame),associated_bts_records=len(association),
        retained_candidate_bts_records=len(retained),retained_fraction_mapped_subset=len(retained)/len(denominator) if denominator else np.nan,
        completed_route_records_with_missing_airborne_bounds=int((completed.wheels_off_utc_derived.isna()|completed.wheels_on_utc_derived.isna()).sum()),
        completed_route_records_with_nonpositive_airborne_interval=int((completed.wheels_on_utc_derived.notna()&
            completed.wheels_off_utc_derived.notna()&~positive_interval).sum()),
        scheduled_departures_in_local_sample=len(scheduled),cancelled_scheduled_records=int(scheduled.Cancelled.sum()),
        diverted_scheduled_records=int(scheduled.Diverted.sum()),traffic_reviewed=False,
        population_basis="Available completed/nondiverted BTS sample with derived airborne overlap; mapped operator subset, not all commercial traffic")


def filter_group(observations,row):
    """Filter observation rows matching all stratum keys of a candidate support record."""
    f=observations
    for k in KEYS:f=f[f[k].eq(row[k])]
    return f


def common_controls(groups,pairs,flag):
    """Intersect all preselected groups, including empty sets; never drop inconvenient groups."""
    rows=[]
    for wid,g in groups.groupby("launch_window_id",sort=True):
        sets=[set(pairs.loc[pairs.group_id.eq(gid)&pairs[flag],"control_window_id"]) for gid in g.group_id]
        common=set.intersection(*sets) if sets else set()
        rows.append(dict(launch_window_id=wid,candidate_groups=len(g),common_control_windows=len(common),
            control_window_ids=";".join(sorted(common)),minimum_three_common_controls=len(common)>=3,
            scientifically_eligible=False))
    return pd.DataFrame(rows)


def plot_review(out,groups,pairs):
    """Plot a matrix of comparison evidence screen statuses across candidate strata and control dates."""
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap,BoundaryNorm
    ids=groups.group_id.tolist()
    dates=sorted(pairs.control_start_utc.dt.strftime("%m-%d").unique())
    cells=np.full((len(ids),len(dates)),np.nan)
    for r in pairs.itertuples():
        code=4 if r.available_evidence_candidate else 3 if r.launch_advisory_evidence_ids or r.control_advisory_evidence_ids else 2 if r.surface_evidence_complete and r.endpoints_comparable else 1
        cells[ids.index(r.group_id),dates.index(r.control_start_utc.strftime("%m-%d"))]=code
    fig,ax=plt.subplots(figsize=(14,13),facecolor="#fbfcfd")
    fig.subplots_adjust(left=.32,right=.95,bottom=.16,top=.87)
    colors=ListedColormap(["#d5dce0","#e3b263","#bf6266","#4e819a"])
    ax.imshow(cells,aspect="auto",cmap=colors,norm=BoundaryNorm([.5,1.5,2.5,3.5,4.5],4),interpolation="nearest")
    ax.set_xticks(range(len(dates)),dates,rotation=45,ha="right")
    labels=[f"{r.launch_start_utc.tz_convert(PACIFIC):%m-%d} · {r.origin}→{r.destination} · {r.aircraft_category} · {r.hour_block*2:02d}h" for r in groups.itertuples()]
    ax.set_yticks(range(len(ids)),labels,fontsize=8)
    ax.set_xlabel("Candidate control start date (UTC); rows retain Pacific reference-time strata")
    fig.text(.06,.96,"TM3 · comparison evidence review",fontsize=24,fontweight="bold",color="#193c50")
    fig.text(.06,.925,"All rows remain provisional: actual activation, intended passage, complete external-factor history and population review are unresolved.",fontsize=10,color="#a14c52")
    from matplotlib.patches import Patch
    fig.legend(handles=[Patch(color=c,label=t) for c,t in zip(colors.colors,["Surface or flight evidence incomplete","Surface pattern or retention needs review","Known FAA issue needs resolution","Available checks pass; unverified"])],
               loc="lower center",bbox_to_anchor=(.5,.04),ncol=2,frameon=False,fontsize=10)
    fig.savefig(out/"comparison_evidence.png",dpi=160);fig.savefig(out/"comparison_evidence.svg")
    plt.close(fig)


def build(args):
    """Build TM3 candidate comparison reviews combining endpoint, weather, retention, and advisory screens."""
    preparation=args.preparation.resolve()
    files={name:preparation/(name+".csv") for name in ["window_candidates","comparison_candidates","flight_scope_review","launch_route_time_support"]}
    observation_path=preparation/"prepared/observations.csv"
    ledger=json.loads(args.advisories.read_text());records=ledger["records"]
    capture_paths=sorted({args.advisories.parent/r["capture_path"] for r in records})
    inputs=[*files.values(),observation_path,args.weather,args.bts,args.advisories,args.carrier_codes,*capture_paths]
    out=fresh_output(args.out,inputs)
    windows=pd.read_csv(files["window_candidates"],keep_default_na=False)
    for c in ["start_utc","end_utc"]:windows[c]=timestamps(windows[c])
    window_lookup=windows.set_index("window_id").to_dict("index")
    proposals=pd.read_csv(files["comparison_candidates"],keep_default_na=False)
    proposals=proposals[proposals.candidate_comparison_eligible.map(is_true)]
    scopes=pd.read_csv(files["flight_scope_review"],keep_default_na=False)
    for c in ["airborne_observed_start_utc","airborne_observed_end_utc"]:scopes[c]=timestamps(scopes[c])
    scopes["candidate_scope_eligible"]=scopes.candidate_scope_eligible.map(is_true)
    support=pd.read_csv(files["launch_route_time_support"],keep_default_na=False)
    support=support[support.planning_support_candidate.map(is_true)].copy()
    support["measurement_scope"]="full_flight"
    support["group_id"]=["group_"+str(i+1).zfill(3) for i in range(len(support))]
    observations=pd.read_csv(observation_path,keep_default_na=False)
    reference=timestamps(observations.reference_time_utc).dt.tz_convert(PACIFIC)
    observations["weekday"],observations["hour_block"]=reference.dt.dayofweek,reference.dt.hour//2
    if observations.duplicated(["window_id","physical_flight_id"]).any():raise ValueError("Duplicate cohort physical-flight membership")
    if not observations.track_quality_ok.map(is_true).all():raise ValueError("Prepared cohort contains failed track measurements")
    for c in ["distance_km","start_longitude","start_latitude","end_longitude","end_latitude"]:
        observations[c]=pd.to_numeric(observations[c],errors="raise")
    weather=pd.read_parquet(args.weather);weather["observed_utc"]=timestamps(weather.observed_utc)
    if weather.duplicated(["station","observed_utc"]).any():raise ValueError("Duplicate station observations require resolution")
    traffic=pd.read_parquet(args.bts,columns=["flight_key","Origin","Dest","Reporting_Airline","completed_nondiverted",
        "wheels_off_utc_derived","wheels_on_utc_derived","scheduled_departure_utc","Cancelled","Diverted"])
    if traffic.flight_key.duplicated().any():raise ValueError("Duplicate BTS physical record keys require resolution")
    for c in ["wheels_off_utc_derived","wheels_on_utc_derived","scheduled_departure_utc"]:traffic[c]=timestamps(traffic[c])
    mapped=set(pd.read_csv(args.carrier_codes).iata)
    weather_cache={};traffic_cache={};evidence_cache={}
    def context(wid,origin,destination):
        """Return cached station weather, BTS traffic retention, and FAA advisory hits for a route window."""
        w=window_lookup[wid];a,b=w["start_utc"],w["end_utc"]
        for station in [origin,destination]:
            key=(wid,station)
            if key not in weather_cache:weather_cache[key]=weather_sample(weather,station,a,b)
        key=(wid,origin,destination)
        if key not in traffic_cache:traffic_cache[key]=traffic_sample(traffic,scopes,origin,destination,a,b,mapped)
        if key not in evidence_cache:evidence_cache[key]=advisory_hits(records,origin,destination,a,b)
        return ([weather_cache[(wid,s)] for s in [origin,destination]],traffic_cache[key],evidence_cache[key])
    pairs=[];profiles=[];sensitivity=[]
    for r in support.to_dict("records"):
        gid,wid=r["group_id"],r["launch_window_id"]
        selected=filter_group(observations,r)
        target=selected[selected.window_id.eq(wid)]
        tw,tt,te=context(wid,r["origin"],r["destination"])
        for p in proposals[proposals.launch_window_id.eq(wid)].itertuples():
            cid=p.control_window_id;control=selected[selected.window_id.eq(cid)]
            endpoint=bool(len(target) and len(control) and endpoints_comparable(target,control,10))
            cw,ct,ce=context(cid,r["origin"],r["destination"])
            patterns=[surface_comparison(a,b) for a,b in zip(tw,cw)]
            enough=all(v["surface_evidence_complete"] for v in patterns)
            surface=all(v["surface_pattern_candidate"] for v in patterns)
            retention=abs(tt["retained_fraction_mapped_subset"]-ct["retained_fraction_mapped_subset"])
            retention_ok=bool(np.isfinite(retention) and retention<=.20)
            pair=dict(group_id=gid,launch_window_id=wid,control_window_id=cid,
                origin=r["origin"],destination=r["destination"],aircraft_category=r["aircraft_category"],
                weekday=r["weekday"],hour_block=r["hour_block"],launch_start_utc=window_lookup[wid]["start_utc"],
                control_start_utc=window_lookup[cid]["start_utc"],candidate_launch_flights=len(target),candidate_control_flights=len(control),
                endpoints_comparable=endpoint,surface_evidence_complete=enough,surface_pattern_candidate=surface,
                retention_share_difference=retention,retention_pattern_candidate=retention_ok,
                launch_advisory_evidence_ids=";".join(te),control_advisory_evidence_ids=";".join(ce),
                advisory_search_complete=False,enroute_weather_available=False,
                available_evidence_candidate=bool(endpoint and surface and retention_ok and not te and not ce),
                comparison_reviewed=False,scientifically_eligible=False)
            for side,pattern in zip(["origin","destination"],patterns):pair.update({side+"_"+k:v for k,v in pattern.items()})
            pairs.append(pair)
            for wind in [5,10,15]:
                for ceiling in [500,1000,2000]:
                    match=all(surface_comparison(a,b,wind_limit=wind,ceiling_threshold=ceiling)["surface_pattern_candidate"] for a,b in zip(tw,cw))
                    sensitivity.append(dict(group_id=gid,control_window_id=cid,wind_difference_limit_knots=wind,
                        low_ceiling_threshold_ft=ceiling,surface_pattern_candidate=match,
                        available_evidence_candidate=bool(endpoint and match and retention_ok and not te and not ce),scientifically_eligible=False))
        for window_id in sorted(set([wid,*proposals.loc[proposals.launch_window_id.eq(wid),"control_window_id"]])):
            block=selected[selected.window_id.eq(window_id)]
            profiles.append(dict(group_id=gid,window_id=window_id,role="published_launch_period" if window_id==wid else "candidate_control",
                scoped_observations=len(block),mean_observed_distance_km=block.distance_km.mean(),
                median_observed_distance_km=block.distance_km.median(),interpretation="Descriptive candidate-scope distribution only; no launch effect or affected-flight inference"))
    pairs=pd.DataFrame(pairs)
    groups=support.copy();groups["launch_start_utc"]=groups.launch_window_id.map(lambda w:window_lookup[w]["start_utc"])
    for label,column in [("endpoint_controls","endpoints_comparable"),("surface_complete_controls","surface_evidence_complete"),
                         ("surface_pattern_controls","surface_pattern_candidate"),("available_evidence_controls","available_evidence_candidate")]:
        groups[label]=groups.group_id.map(pairs.groupby("group_id")[column].sum()).fillna(0).astype(int)
    groups["scientifically_eligible"]=False
    groups.to_csv(out/"group_review.csv",index=False);pairs.to_csv(out/"comparison_review.csv",index=False)
    pd.DataFrame(profiles).to_csv(out/"candidate_distance_profiles.csv",index=False)
    pd.DataFrame(sensitivity).to_csv(out/"surface_screen_sensitivity.csv",index=False)
    structural=common_controls(groups,pairs,"endpoints_comparable")
    screened=common_controls(groups,pairs,"available_evidence_candidate")
    structural.to_csv(out/"common_controls_before_external_review.csv",index=False)
    screened.to_csv(out/"common_controls_after_available_checks.csv",index=False)
    weather_rows=[dict(window_id=w,**r) for (w,s),r in weather_cache.items()]
    pd.DataFrame(weather_rows).replace([np.inf,-np.inf],np.nan).to_csv(out/"surface_weather_review.csv",index=False)
    pd.DataFrame([dict(window_id=w,origin=o,destination=d,**r) for (w,o,d),r in traffic_cache.items()]).to_csv(out/"traffic_population_review.csv",index=False)
    evidence_rows=[dict(window_id=w,origin=o,destination=d,evidence_id=e) for (w,o,d),ids in evidence_cache.items() for e in ids]
    pd.DataFrame(evidence_rows,columns=["window_id","origin","destination","evidence_id"]).to_csv(out/"advisory_relevance.csv",index=False)
    write_json(out/"advisory_evidence.json",ledger)
    requests=[]
    for (wid,origin,destination),ids in evidence_cache.items():
        w=window_lookup[wid]
        for kind,note in [("actual_or_untreated_period_evidence","Actual activation/release for target or complete untreated restriction history for control"),
                          ("enroute_weather","Route/altitude winds and convective conditions, including normal-route corridor"),
                          ("population_and_passage","Physical/commercial identity, retained/missing traffic and independent intended-passage evidence")]:
            requests.append(dict(window_id=wid,origin=origin,destination=destination,start_utc=w["start_utc"],end_utc=w["end_utc"],evidence_kind=kind,note=note))
        if ids:requests.append(dict(window_id=wid,origin=origin,destination=destination,start_utc=w["start_utc"],end_utc=w["end_utc"],
            evidence_kind="resolve_advisory_history",note="Resolve scope/actual operation/revisions for "+";".join(ids)))
    for (wid,station),sample in weather_cache.items():
        if not sample["bracketed_without_large_gap"]:
            w=window_lookup[wid];requests.append(dict(window_id=wid,station=station,start_utc=w["start_utc"],end_utc=w["end_utc"],
                evidence_kind="surface_station_history",note="Missing bracketing observations or excessive observation gap; do not substitute clear weather"))
    pd.DataFrame(requests).to_csv(out/"remaining_evidence_requests.csv",index=False)
    summary=dict(candidate_groups_examined=len(groups),candidate_group_control_pairs=len(pairs),
        groups_with_three_endpoint_compatible_controls=int(groups.endpoint_controls.ge(3).sum()),
        published_slices_with_three_common_structural_controls=int(structural.minimum_three_common_controls.sum()),
        pairs_with_complete_endpoint_surface_samples=int(pairs.surface_evidence_complete.sum()),
        pairs_with_compatible_surface_patterns=int(pairs.surface_pattern_candidate.sum()),
        pairs_with_flagged_faa_evidence=int((pairs.launch_advisory_evidence_ids.ne("")|pairs.control_advisory_evidence_ids.ne("")).sum()),
        pairs_with_retention_difference_over_20_points=int(pairs.retention_share_difference.gt(.20).sum()),
        pairs_passing_available_checks=int(pairs.available_evidence_candidate.sum()),
        groups_with_three_controls_passing_available_checks=int(groups.available_evidence_controls.ge(3).sum()),
        published_slices_with_three_common_controls_passing_available_checks=int(screened.minimum_three_common_controls.sum()),
        scientifically_eligible_events=0,launch_effect_estimated=False)
    write_json(out/"summary.json",summary)
    plot_review(out,groups,pairs)
    report(out,summary,groups,pairs,structural,screened,ledger)
    manifest(out,"comparison_review",inputs,dict(endpoint_tolerance_km=10,weather_bracket_gap_minutes=90,
        surface_wind_vector_difference_knots=10,surface_visibility_difference_miles=3,low_ceiling_threshold_ft=1000,
        retention_share_difference_limit=.20,thresholds_are_exploratory_assumptions=True),
        review_implementation=identity(Path(__file__)),summary=summary,
        notes=["No scientific review fields approved or primary input templates changed.",
        "FAA search/revision history is incomplete; no-hit does not mean no disruption.",
        "Surface compatibility is not full weather review or verified intended passage."])
    print(json.dumps(summary,indent=2));print(out/"review.html")


def report(out,summary,groups,pairs,structural,screened,ledger):
    """Write the HTML TM3 comparison evidence review report detailing screens, thresholds, and limits."""
    body='<h1>TM3 comparison evidence review</h1><p class="note">Published-period candidates only. No launch effect or forecast. Actual activation, intended passage, complete traffic/restriction history and en-route weather remain unverified.</p>'
    body+='<img src="comparison_evidence.png" style="max-width:100%;width:1200px" alt="Comparison evidence matrix">'
    body+='<h2>Results</h2>'+pd.DataFrame(list(summary.items()),columns=["Measure","Value"]).to_html(index=False)
    body+='<h2>Group decisions</h2>'+groups.to_html(index=False)
    body+='<h2>Common event controls before external review</h2>'+structural.to_html(index=False)
    body+='<h2>Common event controls after available checks</h2>'+screened.to_html(index=False)
    body+='<p>Intersections retain all preselected groups, including empty control sets. These groups are a subset of the original traffic, not complete event populations. No subgroup is dropped because its distance difference is inconvenient.</p>'
    body+='<h2>Comparison detail</h2>'+pairs.to_html(index=False)
    body+='<h2>FAA evidence and limits</h2><p>'+html.escape(ledger["capture_note"])+'</p>'
    for r in ledger["records"]:body+='<p><a href="'+html.escape(r["source_url"],quote=True)+'">'+html.escape(r["evidence_id"])+'</a> · '+html.escape(r["note"])+'</p>'
    body+='''<h2>Screen assumptions</h2><p>Observed station samples bracket each interval with no gap over 90 minutes; all four cloud layers are checked. Surface pattern screening uses wind-vector differences of at most 10 knots, minimum-visibility differences of at most 3 miles, matched below-1,000-foot ceiling presence, and no observed thunderstorm/funnel code. These are exploratory study assumptions, not operational aviation criteria or a complete weather assessment. Threshold sensitivity is exported.</p>
    <p>Retention compares the candidate cohort with the locally available completed/nondiverted BTS route sample for the same eight mapped carriers. A 20 percentage-point difference flags selection/completeness review. It is not the percentage of all commercial traffic. Missing BTS airborne fields and unsupported operators are reported separately. No observed-distance or delay outcome is used to choose controls.</p>
    <p>FAA evidence is attached only on the recorded spatial/temporal basis. Arrival GDPs do not automatically apply to outbound flights. Reported-plan intervals, published program validity and snapshots are distinct from actual operation. The LEO/LEO 2 reservation is an unresolved regional/day flag with no invented daily geometry or schedule. Flags require resolution; the audit does not establish that any flight was exposed. Lack of a captured advisory does not establish a disruption-free period.</p>'''
    names=["group_review.csv","comparison_review.csv","surface_weather_review.csv","traffic_population_review.csv","advisory_relevance.csv",
        "common_controls_before_external_review.csv","common_controls_after_available_checks.csv","surface_screen_sensitivity.csv",
        "candidate_distance_profiles.csv","remaining_evidence_requests.csv","summary.json"]
    body+='<h2>Files</h2>'+' '.join('<a href="'+name+'">'+name+'</a>' for name in names)
    css='body{font:15px/1.6 system-ui;color:#193c50;margin:30px;max-width:1600px}.note{background:#fff0dc;padding:18px}table{display:block;overflow:auto;max-height:650px;border-collapse:collapse;font-size:12px}td,th{padding:7px;border-bottom:1px solid #ccd8df;text-align:left}a{margin-right:12px}'
    (out/"review.html").write_text('<!doctype html><meta charset="utf-8"><title>TM3 comparison review</title><style>'+css+'</style>'+body)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--preparation",type=Path,required=True)
    p.add_argument("--bts",type=Path,default=Path(__file__).resolve().parent/"cleaned/2026-07/non_sherlock/flights.parquet")
    p.add_argument("--weather",type=Path,default=Path(__file__).resolve().parent/"cleaned/2026-07/non_sherlock/weather_observations.parquet")
    p.add_argument("--advisories",type=Path,default=Path(__file__).resolve().parent/"review_sources/comparison_advisory_evidence.json")
    p.add_argument("--carrier-codes",type=Path,default=Path(__file__).resolve().parent/"review_sources/carrier_codes.csv")
    p.add_argument("--out",type=Path,required=True)
    build(p.parse_args())
