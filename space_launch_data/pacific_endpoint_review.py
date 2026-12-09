"""Diagnose fixed endpoint failures and a declared common-section sensitivity.

Recorded plans are context, not flown paths or no-launch counterfactuals. The
120W–121W test changes measurement scope; it does not correct original tracks.
"""
from pathlib import Path
import html
import json
import re

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from circling_analysis import GEOD, _point
from memo_common import fresh_output, identity, is_true, utc, write_json
from memo_tracks import segment_data, track_metrics
from pacific_expanded_review import stable_gate_point

ICAO={'LAX':'KLAX','HNL':'PHNL','OGG':'PHOG','KOA':'PHKO','LIH':'PHLI','ITO':'PHTO'}


def endpoint_pair(target,peer):
    """Compute airport-gate and offshore-gate geodesic separations in km between target and peer segments."""
    distances={}
    for end in ['start','end']:
        coordinates=[target[end+'_longitude'],target[end+'_latitude'],peer[end+'_longitude'],peer[end+'_latitude']]
        if not np.isfinite(coordinates).all():
            raise ValueError('Endpoint diagnosis requires measured endpoints')
        distances[end+'_separation_km']=GEOD.inv(*coordinates)[2]/1000
    outbound=target['Origin']=='LAX'
    return dict(**distances,airport_gate_separation_km=distances['start_separation_km' if outbound else 'end_separation_km'],
                offshore_gate_separation_km=distances['end_separation_km' if outbound else 'start_separation_km'])


def diagnose(cases,links):
    """Diagnose endpoint_review_required cases by locating whether separation exceeds 10 km at airport or offshore gates."""
    failures=cases[cases.status.eq('endpoint_review_required')]
    pairs=[];summaries=[]
    for case in failures.to_dict('records'):
        block=links[links.case_id.eq(case['case_id'])]
        target=block[block.role.eq('target')];peers=block[block.role.eq('control')]
        if len(target)!=1 or peers.window_id.nunique()!=3 or not block.coastal_segment_measurable.map(is_true).all():
            raise ValueError('Original endpoint failure lost a fixed measurable member')
        for peer in peers.to_dict('records'):
            pairs.append(dict(case_id=case['case_id'],target_flight_key=case['flight_key'],
                control_flight_key=peer['flight_key'],control_window_id=peer['window_id'],
                target_association_id=target.iloc[0].association_id,control_association_id=peer['association_id'],
                **endpoint_pair(target.iloc[0],peer)))
        current=pd.DataFrame([p for p in pairs if p['case_id']==case['case_id']])
        airport=float(current.airport_gate_separation_km.max());offshore=float(current.offshore_gate_separation_km.max())
        category='both_gates' if airport>10 and offshore>10 else 'airport_gate_only' if airport>10 else 'offshore_gate_only'
        if not airport>10 and not offshore>10:
            raise ValueError('Original endpoint failure no longer reproduces')
        summaries.append(dict(case_id=case['case_id'],event_id=case['event_id'],flight_key=case['flight_key'],
            Origin=case['Origin'],Dest=case['Dest'],control_peer_memberships=len(peers),fixed_control_dates=3,
            max_airport_gate_separation_km=airport,max_offshore_gate_separation_km=offshore,
            original_failure_location=category,endpoint_tolerance_km=10,comparison_approved=False))
    return pd.DataFrame(summaries),pd.DataFrame(pairs)


def route_key(text,destination):
    """Normalize route text whitespace, case, and trailing destination ETA while keeping fixes literal."""
    if text is None or pd.isna(text) or str(text).strip() in ['', '?', '-99']:
        return None
    value=' '.join(str(text).upper().split())
    dest=ICAO[destination]
    # Only an explicit destination's trailing ETA is normalized. Coordinates,
    # interior slash fields, fixes and procedures remain literal context.
    return re.sub(r'(?<![A-Z0-9])('+dest+'|'+destination+r')/\d{4}(?:\d{2})?$',r'\1',value)


def route_snapshot(messages,cutoff,origin,destination):
    """Summarize the latest eligible pre-cutoff route message and procedure tokens while flagging conflicts."""
    result=dict(cutoff_utc=cutoff,messages_strictly_before=0,latest_message_utc=None,
        route_context_available=False,latest_route_conflict=False,latest_route_missing=False,
        last_usable_route_text=None,last_usable_route_key=None,last_usable_route_utc=None,
        last_usable_route_age_minutes=None,arrival_procedure_token=None,departure_procedure_token=None,
        route_origin_destination_metadata_match=None,current_clearance_verified=False,intended_passage_reviewed=False)
    if pd.isna(cutoff):return result
    before=messages[messages.timestamp_utc.lt(utc(cutoff))].copy()
    result['messages_strictly_before']=len(before)
    if before.empty:return result
    before['normalized_route_key']=before.route.map(lambda value:route_key(value,destination))
    latest=before[before.timestamp_utc.eq(before.timestamp_utc.max())]
    result.update(latest_message_utc=latest.timestamp_utc.iloc[0],
        latest_route_conflict=latest.normalized_route_key.nunique(dropna=False)>1,
        latest_route_missing=bool(latest.normalized_route_key.isna().any()))
    usable=before[before.normalized_route_key.notna()]
    if usable.empty:return result
    last=usable[usable.timestamp_utc.eq(usable.timestamp_utc.max())]
    result.update(last_usable_route_utc=last.timestamp_utc.iloc[0],
        last_usable_route_age_minutes=(utc(cutoff)-last.timestamp_utc.iloc[0]).total_seconds()/60)
    if last.normalized_route_key.nunique()!=1:return result
    result.update(last_usable_route_text=last.route.iloc[0],last_usable_route_key=last.normalized_route_key.iloc[0])
    available=not result['latest_route_conflict'] and not result['latest_route_missing']
    result['route_context_available']=available
    if available:
        key=result['last_usable_route_key']
        arrival=re.search(r'(?:^|\.)([A-Z]+\d[A-Z0-9]*)\.(?:'+ICAO[destination]+'|'+destination+r')$',key)
        departure=re.match(r'(?:'+ICAO[origin]+'|'+origin+r')\.([A-Z]+\d[A-Z0-9]*)(?:\.|$)',key)
        result['arrival_procedure_token']=arrival[1] if arrival else None
        result['departure_procedure_token']=departure[1] if departure else None
        # This is message metadata, not approval of the associated physical flight.
        result['route_origin_destination_metadata_match']=bool(
            last.origin_iata.eq(origin).all() and last.destination_iata.eq(destination).all())
    return result


def common_section(frame,outbound):
    """Within the unchanged primary clip: original 121W gate to/from first 120W."""
    metric=track_metrics(frame)
    if not metric['track_quality_ok']:
        return dict(status='original_clip_QC_failed',common_section_measurable=False),None
    f=segment_data(frame)[0].reset_index(drop=True)
    original=f.iloc[-1 if outbound else 0]
    if abs(original.longitude+121)>1e-7:
        raise ValueError('Input is not the original 121W primary coastal clip')
    crossing=None
    for i in range(len(f)-1):
        a,b=f.longitude.iloc[i],f.longitude.iloc[i+1]
        if not ((a>-120>=b) if outbound else (a<-120<=b)):
            continue
        low,high=0.,1.
        for _ in range(40):
            mid=(low+high)/2
            lon=_point(f,i,mid)['longitude']
            if (lon>-120) if outbound else (lon<-120):low=mid
            else:high=mid
        crossing=stable_gate_point(f,_point(f,i,(low+high)/2))
        break
    if crossing is None:return dict(status='120W_crossing_not_observed',common_section_measurable=False),None
    gate=dict(longitude=original.longitude,latitude=original.latitude,
              timestamp_utc=original.timestamp_utc,category=original.category)
    start,end=(crossing,gate) if outbound else (gate,crossing)
    if end['timestamp_utc']<=start['timestamp_utc']:
        return dict(status='nonpositive_common_section',common_section_measurable=False),None
    inside=f[f.timestamp_utc.gt(start['timestamp_utc'])&f.timestamp_utc.lt(end['timestamp_utc'])]
    clip=pd.concat([pd.DataFrame([start]),inside,pd.DataFrame([end])],ignore_index=True)
    measured=track_metrics(clip)
    if not measured['track_quality_ok']:
        return dict(status='common_section_QC_or_point_count_failed',common_section_measurable=False),None
    return dict(status='observed_120W_121W_section',common_section_measurable=True,
        start_utc=start['timestamp_utc'],end_utc=end['timestamp_utc'],
        start_longitude=start['longitude'],start_latitude=start['latitude'],
        end_longitude=end['longitude'],end_latitude=end['latitude'],distance_km=measured['distance_km'],
        points=measured['points'],original_distance_replaced=False,scope_reviewed=False),clip


def common_feasibility(cases,links,dates,metrics):
    """Screen all 223 primary cases for 10 km endpoint compatibility on the declared 120W-121W section."""
    if metrics.association_id.duplicated().any():raise ValueError('Ambiguous common source metric')
    data=links.merge(metrics,on='association_id',how='left',validate='many_to_one',suffixes=('','_common'))
    results=[]
    for case in cases.to_dict('records'):
        block=data[data.case_id.eq(case['case_id'])]
        target=block[block.role.eq('target')];peers=block[block.role.eq('control')]
        if len(target)!=1:raise ValueError('Original target lost in common-section audit')
        fixed=dates[dates.case_id.eq(case['case_id'])].control_window_id
        if len(fixed)!=3 or fixed.nunique()!=3:raise ValueError('Three fixed slots required')
        airport=offshore=None
        if set(peers.window_id)!=set(fixed):status='fixed_metadata_peers_missing'
        elif not block.coastal_segment_measurable.map(is_true).all():status='original_selected_coastal_clip_unavailable'
        elif not block.common_section_measurable.map(is_true).all():status='declared_common_section_unavailable'
        else:
            # Use new endpoints only for this feasibility screen, never to replace
            # the original gates/results. The 121W endpoint is exactly reused.
            t=target.iloc[0].copy()
            for c in ['start_longitude','start_latitude','end_longitude','end_latitude']:t[c]=t[c+'_common']
            pair=[]
            for p in peers.to_dict('records'):
                p.update({c:p[c+'_common'] for c in ['start_longitude','start_latitude','end_longitude','end_latitude']})
                pair.append(endpoint_pair(t,p))
            airport=max(p['airport_gate_separation_km'] for p in pair)
            offshore=max(p['offshore_gate_separation_km'] for p in pair)
            status='common_section_endpoint_screen_pass' if max(airport,offshore)<=10 else 'common_section_endpoint_review_required'
        results.append(dict(case_id=case['case_id'],event_id=case['event_id'],flight_key=case['flight_key'],
            original_status=case['status'],fixed_control_dates=3,status=status,
            max_120W_gate_separation_km=airport,max_121W_gate_separation_km=offshore,
            endpoint_tolerance_km=10,scope_reviewed=False,comparison_approved=False,
            original_comparison_replaced=False,new_signed_distance_difference_estimated=False))
    return pd.DataFrame(results)


def load_routes(selected):
    """Load cleaned IFF flight-plan messages for selected scopes and mark matching callsign and category."""
    messages=[];source_rows=[]
    for source,group in selected.groupby('plan_path',sort=False):
        path=Path(source)
        if not path.is_file():
            source_rows.append(dict(path=str(path),status='missing_plan_table',selected_scopes=len(group)))
            continue
        schema=pq.read_schema(path)
        required={'flight_id','timestamp_utc','callsign','route','category','source_file','origin_iata','destination_iata'}
        if not required<=set(schema.names):raise ValueError('Unsupported cleaned plan schema')
        source_rows.append(dict(**identity(path),status='existing_cleaned_plan_table',selected_scopes=len(group)))
        frame=pd.read_parquet(path,filters=[('flight_id','in',list(group.original_flight_id))])
        for s in group.to_dict('records'):
            f=frame[frame.flight_id.eq(s['original_flight_id'])].copy()
            f['association_id']=s['association_id'];f['plan_path']=str(path)
            f['callsign_matches_selected']=f.callsign.eq(s['callsign'])
            f['source_file_matches_selected']=f.source_file.eq(s['source_file'])
            f['eligible_snapshot_message']=f.callsign_matches_selected&f.source_file_matches_selected&f.category.astype(str).isin(['1','4'])
            messages.append(f)
    columns=['flight_id','timestamp_utc','callsign','route','category','source_file','origin_iata','destination_iata',
        'association_id','plan_path','callsign_matches_selected','source_file_matches_selected','eligible_snapshot_message']
    return pd.concat(messages,ignore_index=True) if messages else pd.DataFrame(columns=columns),source_rows


def route_context(links,selected,messages):
    """Build pre-plan and pre-wheels-off recorded route snapshots and peer text comparisons for endpoint failures."""
    if selected.association_id.duplicated().any():raise ValueError('Ambiguous selected route source')
    metadata=selected.set_index('association_id')
    snapshots=[]
    for m in links.to_dict('records'):
        s=metadata.loc[m['association_id']]
        f=messages[messages.association_id.eq(m['association_id'])&messages.eligible_snapshot_message]
        for basis,cutoff in [('before_assigned_published_plan',m['window_start_utc']),('before_derived_wheels_off',s['wheels_off_utc_derived'])]:
            snapshots.append(dict(case_id=m['case_id'],flight_key=m['flight_key'],association_id=m['association_id'],
                role=m['role'],window_id=m['window_id'],snapshot_basis=basis,
                **route_snapshot(f,pd.to_datetime(cutoff,utc=True),m['Origin'],m['Dest'])))
    snapshots=pd.DataFrame(snapshots)
    pairs=[]
    for (case,basis),block in snapshots.groupby(['case_id','snapshot_basis'],sort=False):
        target=block[block.role.eq('target')]
        if len(target)!=1:raise ValueError('Missing route-context target')
        t=target.iloc[0]
        for p in block[block.role.eq('control')].to_dict('records'):
            available=bool(t.route_context_available and p['route_context_available'])
            arrival=available and pd.notna(t.arrival_procedure_token) and pd.notna(p['arrival_procedure_token'])
            departure=available and pd.notna(t.departure_procedure_token) and pd.notna(p['departure_procedure_token'])
            pairs.append(dict(case_id=case,snapshot_basis=basis,target_flight_key=t.flight_key,
                control_flight_key=p['flight_key'],control_window_id=p['window_id'],
                both_route_contexts_available=available,
                same_recorded_route_text=(t.last_usable_route_key==p['last_usable_route_key']) if available else None,
                target_arrival_procedure_token=t.arrival_procedure_token,control_arrival_procedure_token=p['arrival_procedure_token'],
                same_arrival_procedure_token=(t.arrival_procedure_token==p['arrival_procedure_token']) if arrival else None,
                same_departure_procedure_token=(t.departure_procedure_token==p['departure_procedure_token']) if departure else None,
                actual_route_or_cause_verified=False,current_clearance_verified=False))
    return snapshots,pd.DataFrame(pairs)


def route_requests(selected,messages):
    """Build unsent route-history requests summarizing captured pre-departure messages for selected scopes."""
    rows=[]
    for s in selected.to_dict('records'):
        f=messages[messages.association_id.eq(s['association_id'])&messages.eligible_snapshot_message]
        cutoff=pd.to_datetime(s['wheels_off_utc_derived'],utc=True)
        before=f[f.timestamp_utc.lt(cutoff)] if pd.notna(cutoff) else f.iloc[:0]
        rows.append(dict(association_id=s['association_id'],original_flight_id=s['original_flight_id'],
            callsign=s['callsign'],source_file=s['source_file'],plan_path=s['plan_path'],
            derived_wheels_off_utc=cutoff,eligible_captured_messages=len(f),
            first_captured_message_utc=f.timestamp_utc.min() if len(f) else None,
            captured_messages_strictly_before_derived_off=len(before),
            first_captured_message_minutes_after_derived_off=(f.timestamp_utc.min()-cutoff).total_seconds()/60 if len(f) and pd.notna(cutoff) else None,
            request='Complete filed/amended/cleared route history with message timestamps before the original derived departure and assigned published clocks; verify physical identity/source association. Captured first-message time is not route filing time. Do not stitch scopes using callsign alone.',
            request_sent=False,complete_route_history_verified=False))
    return pd.DataFrame(rows)


def run(args):
    """Run endpoint diagnosis, recorded route-context audit, 120W-121W feasibility screen, and report output."""
    cohort,tracks_root=args.cohort.resolve(),args.tracks.resolve()
    declaration=args.declaration.resolve()
    inputs=[cohort/name for name in ['all_primary_case_evidence.csv','case_member_evidence.csv',
        'all_fixed_control_dates.csv','all_primary_membership_evidence.parquet','distinct_published_passage_requests.csv']]
    scope_paths=[tracks_root/month/'scope_review.parquet' for month in ['2026-06','2026-08']]
    point_paths=[tracks_root/month/'observed_segment_points.parquet' for month in ['2026-06','2026-08']]
    out=fresh_output(args.out,[*inputs,*scope_paths,*point_paths,declaration])
    write_json(out/'scope_declaration.json',json.loads(declaration.read_text()))
    cases=pd.read_csv(inputs[0]);links=pd.read_csv(inputs[1]);dates=pd.read_csv(inputs[2])
    diagnosis,pairs=diagnose(cases,links)
    diagnosis.to_csv(out/'original_endpoint_case_diagnosis.csv',index=False)
    pairs.to_csv(out/'original_endpoint_peer_separations.csv',index=False)
    failures=links[links.case_id.isin(diagnosis.case_id)].copy()
    fields=['association_id','original_flight_id','flight_id','track_path','callsign','source_file','fltKey',
            'wheels_off_utc_derived','wheels_on_utc_derived','selected_scope']
    scopes=pd.concat([pd.read_parquet(p,columns=fields) for p in scope_paths],ignore_index=True)
    selected=scopes[scopes.association_id.isin(failures.association_id)].copy()
    if selected.association_id.duplicated().any() or set(selected.association_id)!=set(failures.association_id):
        raise ValueError('Missing/ambiguous original selected route source')
    if not selected.selected_scope.map(is_true).all():raise ValueError('Route review cannot substitute another source')
    selected['plan_path']=selected.track_path.map(lambda path:str(Path(path).with_name('flight_plans.parquet')))
    selected.to_csv(out/'selected_route_sources.csv',index=False)
    messages,plan_sources=load_routes(selected)
    messages.to_parquet(out/'recorded_plan_messages.parquet',index=False)
    snapshots,route_pairs=route_context(failures,selected,messages)
    snapshots.to_csv(out/'recorded_route_snapshots.csv',index=False)
    route_pairs.to_csv(out/'fixed_peer_recorded_route_context.csv',index=False)
    route_requests(selected,messages).to_csv(out/'planned_route_history_requests.csv',index=False)
    route_case_rows=[]
    for (case,basis),block in snapshots.groupby(['case_id','snapshot_basis'],sort=False):
        route_case_rows.append(dict(case_id=case,snapshot_basis=basis,fixed_control_dates=block.loc[block.role.eq('control'),'window_id'].nunique(),
            all_fixed_members_route_context_available=bool(block.route_context_available.all()),
            current_clearance_or_cause_verified=False))
    route_cases=pd.DataFrame(route_case_rows)
    route_cases.to_csv(out/'fixed_case_route_history_support.csv',index=False)
    members=pd.read_parquet(inputs[3])
    wanted=set(members.loc[members.coastal_segment_measurable,'association_id'])
    frames=[]
    for p in point_paths:
        schema=pq.read_schema(p)
        if not {'association_id','variant','timestamp_utc','longitude','latitude','category'}<=set(schema.names):raise ValueError('Canonical observed clips required')
        frames.append(pd.read_parquet(p,filters=[('variant','=','exit_121W'),('association_id','in',sorted(wanted))]))
    points=pd.concat(frames,ignore_index=True)
    if points.duplicated(['association_id','timestamp_utc']).any():raise ValueError('Repeated source points require review')
    track_map={aid:f for aid,f in points.groupby('association_id')}
    sources=members.drop_duplicates('association_id')
    metrics=[];clips=[]
    for s in sources.to_dict('records'):
        aid=s['association_id']
        if not s['coastal_segment_measurable'] or aid not in track_map:
            metric=dict(status='original_selected_coastal_clip_unavailable',common_section_measurable=False)
        else:
            metric,clip=common_section(track_map[aid],s['Origin']=='LAX')
            if clip is not None:
                clip['association_id']=aid;clips.append(clip)
        metrics.append(dict(association_id=aid,**metric))
    metrics=pd.DataFrame(metrics)
    metrics.to_csv(out/'common_section_source_metrics.csv',index=False)
    if clips:pd.concat(clips,ignore_index=True).to_parquet(out/'common_section_observed_clips.parquet',index=False)
    feasibility=common_feasibility(cases,links,dates,metrics)
    feasibility.to_csv(out/'all_primary_common_section_feasibility.csv',index=False)
    # These requests are drafts. No agency or sponsor message is sent.
    source_requests=pd.read_csv(inputs[4])
    source_requests.to_csv(out/'distinct_component_timing_requests.csv',index=False)
    draft_requests(out,source_requests)
    summary=dict(status='completed_with_research_gaps',original_primary_records=len(cases),
        original_endpoint_failure_cases=len(diagnosis),fixed_endpoint_peer_pairs=len(pairs),
        endpoint_failure_locations=diagnosis.original_failure_location.value_counts().to_dict(),
        endpoint_case_memberships=len(failures),distinct_selected_route_scopes=len(selected),
        plan_tables_available=sum(p['status']=='existing_cleaned_plan_table' for p in plan_sources),
        cleaned_plan_message_rows=len(messages),route_snapshot_records=len(snapshots),
        route_context_available_by_basis=snapshots.groupby('snapshot_basis').route_context_available.sum().to_dict(),
        complete_fixed_case_route_context_by_basis=route_cases.groupby('snapshot_basis').all_fixed_members_route_context_available.sum().to_dict(),
        both_peer_route_context_available_by_basis=route_pairs.groupby('snapshot_basis').both_route_contexts_available.sum().to_dict(),
        common_section_statuses_all_primary=feasibility.status.value_counts().to_dict(),
        common_section_statuses_original_endpoint_failures=feasibility.loc[feasibility.original_status.eq('endpoint_review_required'),'status'].value_counts().to_dict(),
        distinct_component_timing_requests=len(source_requests),new_signed_distance_difference_estimated=False,
        controls_replaced=False,original_analysis_replaced=False,scientific_flags_promoted=False,
        actual_activation_release_obtained=False,calibrated_accuracy_obtained=False,request_sent=False)
    write_json(out/'summary.json',summary)
    write_json(out/'provenance.json',dict(inputs=[identity(p) for p in [*inputs,*scope_paths,*point_paths,declaration]],
        plan_table_sources=plan_sources,implementation=[identity(Path(__file__)),*[identity(Path(__file__).with_name(n)) for n in [
            'memo_tracks.py','circling_analysis.py','pacific_expanded_review.py','memo_common.py']]],
        raw_surveillance_files_read=False,network_access=False,source_selection_changed=False,
        planned_route_is_context_only=True,gate_change_is_scope_sensitivity_not_correction=True))
    report(out,summary,diagnosis,feasibility)
    print(json.dumps(summary,indent=2))
    return summary


def draft_requests(out,requests):
    """Write unsent draft FAA/sponsor and NASA/source-custodian data request text to disk."""
    body='FAA/sponsor draft — not sent\n\nPlease help obtain authenticated original notices and all actual activation/release intervals for the attached 14 separate candidate-journey passage brackets (distinct_component_timing_requests.csv). These are not verified active encounters. Preserve each component, amendment, alternate attempt, cancellation and reactivation; do not replace actual release with published validity or successful launch time.\n\nAlso needed: missing near-coastal Starlink15-20 and all Starlink15-22 airspace components, and USSF-366 component/status records covering the AS804 control coastal passage on August15,2026 about11:27–11:42UTC.\n\nNASA/source-custodian draft — not sent\n\nFor the previously audited August IFF2.15 files produced by ATAC SkyViewer Flight Processor4.9.184, please define coord1Accur/coord2Accur units and whether0.5/5.0 are measured uncertainties, defaults or sentinels. Clarify blank altAccur and numeric/blank trackPtStatus, source handoff/coast behavior and calibrated horizontal uncertainty. Generic coordinate units alone do not establish the accuracy of small distance differences. The exact63 source rows and11 headers are preserved in the earlier five-case/timing reports; this does not establish the same build or accuracy for every cohort scope.\n'
    (out/'sponsor_and_NASA_requests.txt').write_text(body)


def report(out,summary,diagnosis,feasibility):
    """Plot endpoint separation diagnostics and render the HTML endpoint and recorded-route report."""
    import matplotlib.pyplot as plt
    fig,axes=plt.subplots(1,2,figsize=(12,4.5))
    labels={'airport_gate_only':'75km airport gate only','offshore_gate_only':'121W offshore gate only','both_gates':'Both gates'}
    colors={'airport_gate_only':'#287ba6','offshore_gate_only':'#b77e35','both_gates':'#8e5a77'}
    for kind,group in diagnosis.groupby('original_failure_location'):
        axes[0].scatter(group.max_airport_gate_separation_km,group.max_offshore_gate_separation_km,
            color=colors[kind],label=labels[kind],s=36,alpha=.7)
    axes[0].axvline(10,color='#555',ls='--');axes[0].axhline(10,color='#555',ls='--')
    axes[0].set_xlabel('Largest 75km-gate peer separation (km)');axes[0].set_ylabel('Largest 121W-gate peer separation (km)')
    axes[0].set_title('Where do the original endpoints differ?');axes[0].legend(fontsize=8)
    counts=diagnosis.original_failure_location.value_counts()
    axes[1].barh([labels[k] for k in counts.index],counts.values,color=[colors[k] for k in counts.index])
    for i,n in enumerate(counts.values):axes[1].text(n+.3,i,str(n),va='center')
    axes[1].set_xlim(0,max(counts.values)*1.2);axes[1].invert_yaxis();axes[1].set_xlabel('Original endpoint-failure cases')
    axes[1].set_title('All '+str(len(diagnosis))+' cases retained')
    fig.text(.5,.015,'Distances locate the comparison mismatch; they do not identify its cause or justify a correction.',ha='center',fontsize=9)
    fig.tight_layout(rect=(0,.04,1,1));fig.savefig(out/'endpoint_diagnosis.png',dpi=160);plt.close(fig)
    body='<!doctype html><meta charset="utf-8"><title>Endpoint and recorded-route review</title><style>body{font:17px system-ui;max-width:1100px;margin:40px auto;padding:0 20px}img{width:100%}table{border-collapse:collapse}td,th{border:1px solid #ddd;padding:8px}</style>'
    body+='<h1>Why the coastal sections are not yet comparable</h1><p>All 59 original endpoint failures and their fixed controls remain. This review locates geometric mismatches and reviews recorded plan text. It does not identify a launch effect, a forced reroute or an unrelated nuisance turn.</p><img src="endpoint_diagnosis.png" alt="Airport and offshore gate endpoint separation for all original endpoint failures">'
    body+='<p>Every original failure exceeds 10km at the offshore 121W gate. Fifty-three also exceed it at the airport gate; six fail only offshore. The declared 120W–121W section leaves all 59 failing the endpoint screen. Further gate tuning was not performed.</p>'
    body+='<h2>Recorded plans</h2><p>'+str(summary['distinct_selected_route_scopes'])+' selected source scopes, '+str(summary['plan_tables_available'])+' existing cleaned IFF plan tables and '+str(summary['cleaned_plan_message_rows'])+' captured messages. Snapshots use exact selected source/callsign and strictly earlier timestamps. Missing or tied conflicting latest messages remain unknown. A recorded procedure token is text context, not proof of the procedure actually flown, current clearance, full plan history or a no-launch route.</p>'
    body+=pd.DataFrame(list(summary['route_context_available_by_basis'].items()),columns=['Snapshot basis','Available membership contexts']).to_html(index=False)
    body+='<p>Each basis has 250 retained target/control memberships. Only '+str(summary['route_context_available_by_basis'].get('before_derived_wheels_off',0))+' has usable captured route text strictly before derived takeoff. Missing earlier messages do not mean a plan was not filed. Later captured plans cannot establish the original intended route.</p>'
    body+=pd.DataFrame(list(summary['complete_fixed_case_route_context_by_basis'].items()),columns=['Snapshot basis','Cases with every fixed member available']).to_html(index=False)
    body+='<h2>A declared common section: 120W to 121W</h2><p>Both meridians were already defined in the study. This separate feasibility test reuses the original 121W crossing and finds the first direction-consistent 120W crossing within the same accepted coastal clip. It preserves the 10km endpoint screen, 120s/750kt QC and all fixed peers. It may exclude part of a launch footprint; it is a changed measurement scope, not a corrected original track.</p>'
    original_labels={'missing_fixed_aircraft_hour_control':'Fixed peers missing','missing_target_or_fixed_peer_segment':'Target/control clip missing',
        'endpoint_review_required':'Original endpoint failures','exploratory_segment_comparison':'Original distance-screen passes',
        'target_identity_clock_or_route_unresolved':'Target identity/metadata unresolved'}
    common_labels={'original_selected_coastal_clip_unavailable':'Original clip unavailable','fixed_metadata_peers_missing':'Fixed peers missing',
        'common_section_endpoint_review_required':'Common endpoints differ','common_section_endpoint_screen_pass':'Common endpoint screen passes',
        'declared_common_section_unavailable':'Common section unavailable'}
    table=pd.crosstab(feasibility.original_status.map(original_labels),feasibility.status.map(common_labels))
    table.index.name='Original screen';table.columns.name='Declared common-section screen'
    body+=table.to_html()
    body+='<p>All 223 original primary records remain in the feasibility ledger, including missing cases. No new signed distance differences were estimated and no common-section screen is a scientific approval. No controls, observations, original gates or comparison results were replaced.</p>'
    body+='<h2>Outside evidence still needed</h2><p>The 14 component timing requests and the source-accuracy clarification are prepared for forwarding. No sponsor, NASA or FAA message has been sent. Actual component status, complete notices, source accuracy and weather/traffic causes remain unresolved.</p>'
    for name,label in [('original_endpoint_case_diagnosis.csv','All59 original mismatch diagnoses'),('original_endpoint_peer_separations.csv','Every fixed peer separation'),('recorded_route_snapshots.csv','Recorded route snapshots, including missing/conflicting context'),('fixed_peer_recorded_route_context.csv','All fixed route-text/procedure comparisons'),('planned_route_history_requests.csv','Missing earlier route-history requests (unsent)'),('fixed_case_route_history_support.csv','Complete fixed-case route-history support'),('selected_route_sources.csv','Exact selected source scopes'),('recorded_plan_messages.parquet','Captured cleaned IFF plan messages'),('all_primary_common_section_feasibility.csv','Common-section feasibility for all223 records'),('common_section_source_metrics.csv','Common-section source measurements (not corrected originals)'),('distinct_component_timing_requests.csv','14 separate timing requests'),('sponsor_and_NASA_requests.txt','Unsent sponsor/FAA and NASA drafts'),('scope_declaration.json','Prior scope declaration'),('provenance.json','Sources and implementation')]:
        body+='<p><a href="'+name+'">'+html.escape(label)+'</a></p>'
    (out/'index.html').write_text(body)


def add_arguments(parser):
    """Register CLI arguments for the endpoint and recorded-route review."""
    for name in ['cohort','tracks','declaration','out']:parser.add_argument('--'+name,type=Path,required=True)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__);add_arguments(parser);run(parser.parse_args())
