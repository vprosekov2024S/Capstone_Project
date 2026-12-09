#!/usr/bin/env python3
"""Choose a coverage-supported route pilot before inspecting distance outcomes."""
import argparse
import html
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

from launch_periods import endpoints_comparable
from memo_common import PACIFIC, fresh_output, identity, is_true, manifest, write_json
from review_comparisons import advisory_hits, surface_comparison, weather_sample


def common_candidate_sets(support, windows):
    """Retain strata by control availability, including empty intersections in the audit.

    This narrows the pilot population explicitly; no outcome/distance enters this rule.
    """
    rows=[]
    for wid, group in support.groupby("launch_window_id"):
        w=windows.loc[windows.window_id.eq(wid)].iloc[0]
        keep=group[group.three_candidate_controls.map(is_true)]
        sets=[set(str(v).split(";")) for v in keep.control_window_ids]
        common=set.intersection(*sets) if sets else set()
        rows.append(dict(launch_window_id=wid,start_utc=w.start_utc,
            single_interval=int(w.event_slice_count)==1,
            source_window_extent_available=is_true(w.within_observed_source_bounds),
            launch_strata=len(group),retained_strata=len(keep),excluded_strata=len(group)-len(keep),
            retained_launch_flights=int(keep.launch_flights.sum()),common_control_windows=len(common),
            control_window_ids=";".join(sorted(common)),
            structural_pilot_candidate=bool(len(common)>=3 and int(w.event_slice_count)==1 and
                                             is_true(w.within_observed_source_bounds))))
    return pd.DataFrame(rows)


def scheduled_retention(population, start, end, mapped):
    """Use the predeclared schedule anchor consistently for numerator/denominator."""
    scheduled=population[population.scheduled_departure_utc.ge(start)&population.scheduled_departure_utc.lt(end)]
    completed=scheduled[scheduled.completed_nondiverted.map(is_true)]
    mapped_completed=completed[completed.Reporting_Airline.isin(mapped)]
    retained=mapped_completed[mapped_completed.candidate_scope_eligible.map(is_true)]
    n=mapped_completed.flight_key.nunique()
    return dict(scheduled_reporting_records=len(scheduled),completed_mapped_journeys=n,
        completed_unmapped_journeys=completed.flight_key.nunique()-n,
        retained_journeys=retained.flight_key.nunique(),
        retained_fraction=retained.flight_key.nunique()/n if n else np.nan,
        cancelled_or_diverted_records=len(scheduled)-len(completed))


def run(args):
    """Select the coverage-supported route pilot by structural support and compile surface and advisory context."""
    pilot=args.pilot.resolve()
    summary=json.loads((pilot/"summary.json").read_text())
    source=json.loads((pilot/"manifest.json").read_text())
    state_path=Path(next(i["path"] for i in source["inputs"] if Path(i["path"]).name=="pipeline_state.json"))
    state=json.loads(state_path.read_text())
    clean=Path(state["stages"]["clean"]["artifact"])/"cleaning_report.json"
    records=json.loads(clean.read_text())["files"].values()
    weather_path=next(Path(r["output"]) for r in records if r.get("kind")=="weather_observations")
    inputs=[pilot/n for n in ["summary.json","manifest.json","comparison_support.csv","window_candidates.csv",
        "population_audit.csv","scope_review.csv","scheduled_memberships.csv"]]
    ledger=json.loads(args.advisories.read_text())
    captures=sorted({args.advisories.parent/r["capture_path"] for r in ledger["records"]})
    out=fresh_output(args.out,[*inputs,args.advisories,weather_path,*captures])
    support=pd.read_csv(pilot/"comparison_support.csv",keep_default_na=False)
    windows=pd.read_csv(pilot/"window_candidates.csv",keep_default_na=False)
    for c in ["start_utc","end_utc"]:windows[c]=pd.to_datetime(windows[c],utc=True)
    population=pd.read_csv(pilot/"population_audit.csv",keep_default_na=False)
    population["scheduled_departure_utc"]=pd.to_datetime(population.scheduled_departure_utc,utc=True,format="mixed",errors="coerce")
    scopes=pd.read_csv(pilot/"scope_review.csv",keep_default_na=False)
    members=pd.read_csv(pilot/"scheduled_memberships.csv",keep_default_na=False)
    for c in ["start_longitude","start_latitude","end_longitude","end_latitude"]:
        scopes[c]=pd.to_numeric(scopes[c],errors="coerce")
    events=common_candidate_sets(support,windows)
    candidates=events[events.structural_pilot_candidate].sort_values(
        ["retained_launch_flights","start_utc","launch_window_id"],ascending=[False,True,True])
    events["selected_for_followup"]=False
    if candidates.empty:
        events.to_csv(out/"event_selection.csv",index=False)
        result=dict(status="completed_with_research_gaps",selected_pilot=None,impact_estimated=False,
                    reason="No single-interval source-covered event has three common candidate controls")
        write_json(out/"summary.json",result)
        (out/"index.html").write_text("<h1>Pilot selection</h1><p>"+html.escape(result["reason"])+"</p>"+events.to_html(index=False))
        manifest(out,"pilot_route_context",[*inputs,args.advisories,weather_path,*captures],{},summary=result,
                 pilot_implementation=identity(Path(__file__)))
        return result
    chosen=candidates.iloc[0]
    wid=chosen.launch_window_id
    events.loc[events.launch_window_id.eq(wid),"selected_for_followup"]=True
    events.to_csv(out/"event_selection.csv",index=False)
    retained=support[support.launch_window_id.eq(wid)&support.three_candidate_controls.map(is_true)].copy()
    retained.to_csv(out/"retained_strata.csv",index=False)
    controls=chosen.control_window_ids.split(";")
    lookup=windows.set_index("window_id").to_dict("index")
    weather=pd.read_parquet(weather_path)
    weather["observed_utc"]=pd.to_datetime(weather.observed_utc,utc=True)
    if weather.duplicated(["station","observed_utc"]).any():
        raise ValueError("Duplicate station observations require resolution")
    origin,destination=summary["route"].split(" → ")
    mapped=set(pd.read_csv(args.carrier_codes).iata)
    contexts={};weather_rows=[];traffic_rows=[];advisory_rows=[];program_rows=[]
    for key in [wid,*controls]:
        w=lookup[key]; a,b=w["start_utc"],w["end_utc"]
        surface=[weather_sample(weather,station,a,b) for station in [origin,destination]]
        for row in surface:weather_rows.append(dict(window_id=key,**row))
        traffic=scheduled_retention(population,a,b,mapped)
        traffic_rows.append(dict(window_id=key,start_utc=a,end_utc=b,**traffic))
        # Flight-level schedule arrival context may extend past departure selection.
        flight_rows=population[population.scheduled_departure_utc.ge(a)&population.scheduled_departure_utc.lt(b)]
        elapsed=pd.to_numeric(flight_rows.CRSElapsedTime,errors="coerce")
        arrivals=flight_rows.scheduled_departure_utc+pd.to_timedelta(elapsed,unit="m")
        context_end=max([b,*arrivals.dropna().tolist()])
        hits=advisory_hits(ledger["records"],origin,destination,a,context_end)
        for record in ledger["records"]:
            if record["evidence_id"] in hits:
                program_rows.append(dict(window_id=key,**record,actual_applicability_reviewed=False))
        advisory_rows.append(dict(window_id=key,departure_selection_start_utc=a,departure_selection_end_utc=b,
            possible_operation_context_end_utc=context_end,evidence_ids=";".join(hits),
            advisory_search_complete=False,actual_flight_applicability_reviewed=False,
            interpretation="Captured possible route context only; planned arrival is not actual GDP applicability"))
        contexts[key]=(surface,traffic,hits)
    pairs=[]
    def block(key,r):
        """Return observed scope rows for one window, aircraft type, and Pacific hour stratum."""
        f=members[members.window_id.eq(key)&members.aircraft_type.eq(r.aircraft_type)&members.pacific_hour.eq(r.pacific_hour)]
        return scopes[scopes.association_id.isin(f.association_id)]
    for r in retained.itertuples():
        target=block(wid,r)
        for cid in controls:
            control=block(cid,r)
            patterns=[surface_comparison(a,b) for a,b in zip(contexts[wid][0],contexts[cid][0])]
            endpoint=bool(len(target) and len(control) and endpoints_comparable(target,control,10))
            retention=abs(contexts[wid][1]["retained_fraction"]-contexts[cid][1]["retained_fraction"])
            rows=dict(launch_window_id=wid,control_window_id=cid,aircraft_type=r.aircraft_type,pacific_hour=r.pacific_hour,
                launch_journeys=target.flight_key.nunique(),control_journeys=control.flight_key.nunique(),
                endpoints_comparable=endpoint,surface_evidence_complete=all(p["surface_evidence_complete"] for p in patterns),
                surface_pattern_candidate=all(p["surface_pattern_candidate"] for p in patterns),
                retention_share_difference=retention,retention_pattern_candidate=bool(np.isfinite(retention) and retention<=.2),
                launch_advisory_evidence_ids=";".join(contexts[wid][2]),control_advisory_evidence_ids=";".join(contexts[cid][2]),
                actual_activation_verified=False,enroute_weather_reviewed=False,advisory_reviewed=False,
                comparison_reviewed=False,scientifically_eligible=False)
            for station,p in zip([origin,destination],patterns):rows.update({station+"_"+k:v for k,v in p.items()})
            pairs.append(rows)
    pairs=pd.DataFrame(pairs)
    pairs.to_csv(out/"comparison_review.csv",index=False)
    pd.DataFrame(weather_rows).to_csv(out/"surface_weather_review.csv",index=False)
    pd.DataFrame(traffic_rows).to_csv(out/"scheduled_population_review.csv",index=False)
    pd.DataFrame(advisory_rows).to_csv(out/"advisory_context.csv",index=False)
    pd.DataFrame(program_rows).to_csv(out/"captured_program_context.csv",index=False)
    requests=[dict(evidence=e,required_detail=d,status="unresolved") for e,d in [
        ("Actual component activation/reopening","See actual_closure_request.md: AJR-1800/AJR-G records and complete amendments/attempts"),
        ("Intended passage / exposure design","Review scheduled-departure estimand against intended route/passage; no realized-entry requirement"),
        ("Physical identity and full-airborne measurement","Review independent callsign/carrier/flight/route/times, tail evidence, surveillance tails and missing journeys"),
        ("En-route winds and weather","Compare three-dimensional weather along corridor and alternative routes for all four periods"),
        ("FAA GDP / reroute revisions","Resolve captured SFO program context, actual intervals, exemptions and runway configuration; absent hit is unknown"),
        ("Common controls / selection","Retained aircraft/hour strata chosen only by support; assess omitted strata and differential retention before approval")]]
    pd.DataFrame(requests).to_csv(out/"remaining_evidence_requests.csv",index=False)
    (out/"actual_closure_request.md").write_text((Path(__file__).parent/"review_sources/actual_closure_request.md").read_text())
    result=dict(status="completed_with_research_gaps",route=summary["route"],selected_pilot=wid,
        published_window_start_utc=lookup[wid]["start_utc"],published_window_end_utc=lookup[wid]["end_utc"],
        retained_strata=int(chosen.retained_strata),excluded_strata=int(chosen.excluded_strata),
        retained_launch_journeys=int(chosen.retained_launch_flights),common_candidate_controls=len(controls),
        candidate_comparison_pairs=len(pairs),surface_complete_pairs=int(pairs.surface_evidence_complete.sum()),
        surface_pattern_pairs=int(pairs.surface_pattern_candidate.sum()),endpoint_comparable_pairs=int(pairs.endpoints_comparable.sum()),
        retention_pattern_pairs=int(pairs.retention_pattern_candidate.sum()),
        pairs_with_captured_advisory_context=int((pairs.launch_advisory_evidence_ids.ne("")|pairs.control_advisory_evidence_ids.ne("")).sum()),
        actual_activation_verified=False,scientifically_eligible=False,impact_estimated=False)
    write_json(out/"summary.json",result)
    program_table=pd.DataFrame([dict(period_date=lookup[r["window_id"]]["start_utc"].strftime("%Y-%m-%d"),
        published_start_utc=r.get("start_utc",""),published_end_utc=r.get("end_utc",""),
        published_rate=r.get("published_program_rate","not transcribed"),
        departure_scope=r.get("published_departure_scope","not transcribed"),source=r["source_url"])
        for r in program_rows if r["kind"]=="published_ground_delay_program"])
    relative_pilot=html.escape(os.path.relpath(pilot,out))
    (out/"index.html").write_text("<!doctype html><meta charset='utf-8'><title>LAX–SFO pilot evidence</title>"
        "<style>body{max-width:1150px;margin:40px auto;font:16px system-ui;line-height:1.5}td,th{padding:7px;border:1px solid #ccd}"
        "table{border-collapse:collapse}pre{white-space:pre-wrap}</style><h1>LAX → SFO pilot evidence review</h1>"
        "<p><b>No historical launch impact estimated.</b> The pilot is selected for evidence follow-up, not approved analysis.</p>"
        f"<p><a href='{relative_pilot}/index.html'>National-track population audit</a></p>"
        f"<p>Selected published reservation: {lookup[wid]['start_utc'].tz_convert(PACIFIC):%B %d, %Y, %H:%M}–"
        f"{lookup[wid]['end_utc'].tz_convert(PACIFIC):%H:%M %Z}. Actual closure timing remains unverified.</p>"
        "<p>Selection rule: among single-interval, source-covered events, retain only aircraft/hour strata with at least three "
        "candidate controls; require three common controls across those strata. Rank by retained launch journey count, "
        "then earliest date. Distance outcomes never enter selection. Omitted strata narrow the target population.</p>"
        f"<pre>{html.escape(json.dumps({k:str(v) if isinstance(v,pd.Timestamp) else v for k,v in result.items()},indent=2))}</pre>"
        "<h2>Event selection</h2>"+events.to_html(index=False,escape=True)+
        "<h2>Selected common control periods</h2>"+pd.DataFrame(traffic_rows).to_html(index=False,escape=True)+
        "<h2>Published SFO delay programs</h2><p>All four periods have a captured GDP publication. Matching program "
        "rates do not establish matching weather, actual program execution, revision history or applicability. "
        "July 14 also has a regional LEO/LEO 2 reservation issue with unknown route applicability.</p>"+
        program_table.to_html(index=False,escape=True,render_links=True)+
        "<h2>External evidence</h2><p>Surface thresholds are exploratory (wind vector 10 kt, visibility 3 mi, matched "
        "ceiling below 1,000 ft, no reported TS/FC); en-route weather remains unreviewed. "
        "Retention differences above 20 percentage points need review. Captured FAA evidence requires resolution; "
        "a GDP record is not an automatic exclusion or proof of applicability.</p>"+
        pairs[["control_window_id","aircraft_type","pacific_hour","endpoints_comparable","surface_evidence_complete",
               "surface_pattern_candidate","retention_share_difference"]].to_html(index=False,escape=True)+
        "<h2>Required evidence</h2>"+pd.DataFrame(requests).to_html(index=False,escape=True)+
        "<p><a href='actual_closure_request.md'>FAA request draft (not sent)</a> · <a href='comparison_review.csv'>Full comparisons</a> · "
        "<a href='surface_weather_review.csv'>Weather evidence</a> · <a href='advisory_context.csv'>FAA context</a> · "
        "<a href='captured_program_context.csv'>Source program facts</a> · "
        "<a href='manifest.json'>Provenance</a></p>")
    manifest(out,"pilot_route_context",[*inputs,args.advisories,args.carrier_codes,weather_path,*captures],
        dict(selection_rule="coverage and common candidate support; most retained journeys, then earliest date; no distance selection",
             wind_knots=10,visibility_miles=3,low_ceiling_ft=1000,retention_share_difference=.2),
        pilot_implementation=identity(Path(__file__)),summary=result)
    print(json.dumps({k:str(v) if isinstance(v,pd.Timestamp) else v for k,v in result.items()},indent=2))
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pilot",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--advisories",type=Path,default=Path(__file__).parent/"review_sources/pilot_advisory_evidence.json")
    p.add_argument("--carrier-codes",type=Path,default=Path(__file__).parent/"review_sources/carrier_codes.csv")
    run(p.parse_args())
