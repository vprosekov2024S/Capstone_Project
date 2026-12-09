"""Evidence and distance checks for the unchanged four-date coastal study."""
import html
import json
from pathlib import Path
import re

import numpy as np
import pandas as pd
from circling_analysis import GEOD
from coastal_feasibility import coastal_segment,fixed_comparison,EXITS
from memo_common import is_true,write_json
from memo_tracks import segment_data


def observed_links_in_window(frame,start,end):
    """Clip accepted links for display only; never cross a rejected link."""
    from circling_analysis import _point
    start,end=pd.Timestamp(start),pd.Timestamp(end)
    if end<=start:raise ValueError('Positive display interval required')
    f,invalid,_,conflicts,_,_,_,good=segment_data(frame)
    links=[]
    if invalid or conflicts:return np.empty((0,2,2))
    for i in np.flatnonzero(good):
        a,b=f.timestamp_utc.iloc[i],f.timestamp_utc.iloc[i+1]
        if not a<end or not b>start or abs(f.longitude.iloc[i+1]-f.longitude.iloc[i])>180:continue
        duration=(b-a).total_seconds();low=(max(a,start)-a).total_seconds()/duration;high=(min(b,end)-a).total_seconds()/duration
        p,q=_point(f,i,low),_point(f,i,high)
        links.append([[p['longitude'],p['latitude']],[q['longitude'],q['latitude']]])
    return np.asarray(links).reshape((-1,2,2))


def observed_published_passage(population,windows,points,features):
    """All memberships retained; link/notice overlap is not active exposure."""
    from published_window_analysis import footprint_intersections
    tracks={key:f for key,f in points.groupby('flight_id')};members=[];hits=[]
    for r in population.to_dict('records'):
        w=windows[windows.window_id.eq(r['window_id'])]
        if len(w)!=1:raise ValueError('Missing/ambiguous fixed window')
        start,end=pd.Timestamp(w.iloc[0].start_utc),pd.Timestamp(w.iloc[0].end_utc)
        active=[]
        for feature in features:
            p=feature['properties'];a=max(start,pd.Timestamp(p['start_utc']));b=min(end,pd.Timestamp(p['end_utc']))
            if a<b:active.append(dict(feature,properties=dict(p,start_utc=a.isoformat(),end_utc=b.isoformat())))
        base=dict(flight_key=r['flight_key'],association_id=r['association_id'],role=r['role'],window_id=r['window_id'],
            recovered_clock_component_blocks=len(active),observed_component_intersection=None,
            status='no_recovered_component_blocks_in_study_clock',accepted_links_in_study_clock=None,
            intersecting_component_window_ids='',intersecting_accepted_links=0,pre_rejection_intersecting_links=0,
            actual_activation_verified=False,actual_exposure_verified=False,cohort_changed=False)
        if r['association_id'] not in tracks:base['status']='source_points_missing';members.append(base);continue
        frame=tracks[r['association_id']]
        f,invalid,_,conflicts,_,_,_,good=segment_data(frame)
        if invalid or conflicts:base['status']='invalid_or_conflicting_points_unassessed';members.append(base);continue
        count=len(observed_links_in_window(frame,start,end));base['accepted_links_in_study_clock']=count
        if not count:base['status']='no_accepted_links_in_study_clock';members.append(base);continue
        if not active:members.append(base);continue
        rejected=np.flatnonzero(~good);first_bad=int(rejected[0]) if len(rejected) else len(good)
        component_ids=set();link_ids=set();before_bad=set()
        for i in np.flatnonzero(good):
            ids=footprint_intersections(f.iloc[i:i+2],active)
            for component in ids:
                component_ids.add(component);link_ids.add(int(i))
                if i<first_bad:before_bad.add(int(i))
                hits.append(dict(flight_key=r['flight_key'],association_id=r['association_id'],role=r['role'],window_id=r['window_id'],
                    component_window_id=component,accepted_link_index=int(i),source_link_start_utc=f.timestamp_utc.iloc[i],source_link_end_utc=f.timestamp_utc.iloc[i+1],
                    start_longitude=f.longitude.iloc[i],start_latitude=f.latitude.iloc[i],end_longitude=f.longitude.iloc[i+1],end_latitude=f.latitude.iloc[i+1],
                    before_first_rejected_link=bool(i<first_bad),time_basis='Accepted observed-link / published component-validity intersection within assigned study clock',
                    exact_entry_exit_times_estimated=False,actual_activation_verified=False,actual_exposure_verified=False))
        base.update(status='partial_observed_links_screened',observed_component_intersection=bool(component_ids),
            intersecting_component_window_ids=';'.join(sorted(component_ids)),intersecting_accepted_links=len(link_ids),pre_rejection_intersecting_links=len(before_bad))
        members.append(base)
    return pd.DataFrame(members),pd.DataFrame(hits)


def corroboration(requests,alternatives,points):
    """Search same-extract alternative flight scopes around rejected track links."""
    rows=[];candidates=[]
    for r in requests.to_dict('records'):
        other=alternatives[alternatives.flight_key.eq(r['flight_key'])&alternatives.association_id.ne(r['association_id'])]
        a=pd.Timestamp(r['prefix_end_utc'])-pd.Timedelta(minutes=4);b=pd.Timestamp(r['rejected_next_utc'])+pd.Timedelta(minutes=4)
        nearby=points[points.flight_id.isin(other.association_id)&points.timestamp_utc.ge(a)&points.timestamp_utc.le(b)]
        rows.append(dict(flight_key=r['flight_key'],association_id=r['association_id'],prefix_end_utc=r['prefix_end_utc'],
            rejected_next_utc=r['rejected_next_utc'],query_start_utc=a,query_end_utc=b,
            other_candidate_associations=len(other),other_associations_with_any_observed_points=int(other.association_id.isin(points.flight_id).sum()),
            contemporaneous_alternative_points=len(nearby),contemporaneous_alternative_scopes=nearby.flight_id.nunique(),
            provider_independence_verified=False,status_semantics_verified=False,repair_supported=False,scope_promoted=False,
            interpretation='Availability search in recorded national extracts only; same-provider alternatives are not independent validation'))
        for p in nearby.to_dict('records'):candidates.append(dict(request_association_id=r['association_id'],flight_key=r['flight_key'],**p,independence_verified=False))
    return pd.DataFrame(rows),pd.DataFrame(candidates,columns=['request_association_id','flight_key',*points.columns,'independence_verified'])


def captured_text(path):
    """Extract and unescape the <pre> advisory body text from a captured HTML file."""
    raw=Path(path).read_text(errors='replace');match=re.search(r'<pre\b[^>]*>(.*?)</pre>',raw,re.I|re.S)
    return html.unescape(re.sub(r'<[^>]*>','',match.group(1))) if match else None


def fact_kind(line):
    """Classify an advisory text line into a bounded operational-context category."""
    upper=line.upper()
    if re.search(r'\bLAX\b|\bHNL\b|HONOLULU',upper):return 'endpoint_context_calendar_applicability_unreviewed'
    if 'ALTRV' in upper:return 'regional_reservation_footprint_and_repetitions_unresolved'
    if 'STARLINK' in upper or 'TRANSPORTER' in upper or 'LAUNCH' in upper:return 'launch_planning_or_reported_status_not_activation'
    if 'OCEANIC' in upper:return 'generic_oceanic_plan_not_confirmed_Pacific_application'
    if re.search(r'\b(?:ZLA|ZOA|ZAK|ZHN)\b',upper):return 'regional_context_not_flight_specific'
    return None


def advisory_review(root,windows,out):
    """Extract text from captured advisories and associate context lines with study windows."""
    manifest=json.loads((root/'source_manifest.json').read_text());capture_rows=[];facts=[]
    folder=out/'advisory_text';folder.mkdir()
    for i,r in enumerate(manifest['records'],1):
        text=captured_text(r['path']) if r['status']=='retrieved' else None
        capture_rows.append(dict(capture_id=f'capture_{i:03d}',title=r['title'],control_element=r['control_element'],issued_utc=r['issued_utc'],
            url=r['url'],source_status=r['status'],raw_text_available=text is not None,source_path=r.get('path'),
            actual_flight_applicability_reviewed=False,search_and_revision_history_complete=False))
        if text is None:continue
        (folder/f'capture_{i:03d}.txt').write_text(text)
        for line_number,line in enumerate(text.splitlines(),1):
            kind=fact_kind(line)
            if kind is None:continue
            for w in windows.itertuples():
                issued=pd.Timestamp(r['issued_utc']);start=pd.Timestamp(w.start_utc);end=pd.Timestamp(w.end_utc)
                if not start-pd.Timedelta(hours=9)<=issued<=end+pd.Timedelta(hours=11):continue
                facts.append(dict(window_id=w.window_id,capture_id=f'capture_{i:03d}',issued_utc=issued,
                    issue_relation_to_study_clock='before' if issued<start else 'during' if issued<end else 'after',
                    source_text_line=line_number,literal_text=line.strip(),fact_kind=kind,source_url=r['url'],
                    time_basis='Plan/status message receipt; literal embedded clocks preserved, not expanded into actual intervals',
                    actual_flight_applicability_reviewed=False,actual_activation_verified=False))
    captures=pd.DataFrame(capture_rows);facts=pd.DataFrame(facts)
    captures.to_csv(out/'advisory_capture_review.csv',index=False);facts.to_csv(out/'advisory_context_facts.csv',index=False)
    return captures,facts


def wind_context(samples):
    """Compare target-date GFS wind vectors against fixed-control-date means by site and level."""
    from coastal_gfs import SITES,HOURS,PRESSURES
    wind=samples[samples.parameter.isin(['UGRD','VGRD'])].copy()
    if not wind.units.eq('m s**-1').all():raise ValueError('Unexpected wind units')
    indexes=['day_utc','cycle_hour_utc','site','pressure_or_level']
    wide=wind.pivot(index=indexes,columns='parameter',values='value').reset_index()
    wide=wide.reindex(columns=[*indexes,'UGRD','VGRD'])
    controls=['20260707','20260721','20260728'];rows=[]
    # Keep every independent site/time/level cell, including missing targets.
    design=[dict(cycle_hour_utc=int(h),site=s[0],pressure_or_level=p) for h in HOURS for s in SITES for p in PRESSURES]
    for cell in design:
        target=wide[wide.day_utc.astype(str).eq('20260714')&wide.cycle_hour_utc.eq(cell['cycle_hour_utc'])&
            wide.site.eq(cell['site'])&wide.pressure_or_level.eq(cell['pressure_or_level'])]
        t={**cell,'UGRD':np.nan,'VGRD':np.nan} if target.empty else target.iloc[0].to_dict()
        peers=wide[wide.day_utc.astype(str).isin(controls)&wide.cycle_hour_utc.eq(t['cycle_hour_utc'])&
            wide.site.eq(t['site'])&wide.pressure_or_level.eq(t['pressure_or_level'])].copy()
        complete=set(peers.day_utc.astype(str))==set(controls) and len(peers)==3 and peers[['UGRD','VGRD']].notna().all().all() and pd.notna(t['UGRD']) and pd.notna(t['VGRD'])
        bu=float(peers.UGRD.mean()) if complete else None;bv=float(peers.VGRD.mean()) if complete else None
        delta=float(np.hypot(t['UGRD']-bu,t['VGRD']-bv)) if complete else None
        rows.append(dict(site=t['site'],cycle_hour_utc=t['cycle_hour_utc'],pressure_hpa=t['pressure_or_level'],
            target_u_ms=t['UGRD'],target_v_ms=t['VGRD'],fixed_control_dates=';'.join(controls),all_fixed_dates_available=bool(complete),
            equal_date_control_u_ms=bu,equal_date_control_v_ms=bv,wind_vector_difference_ms=delta,
            wind_vector_difference_knots=delta*3600/1852 if delta is not None else None,
            weather_reviewed=False,observed_convection_verified=False,used_to_correct_distance=False))
    return pd.DataFrame(rows)


def recompute_distances(population,windows,points,origin):
    """Recompute coastal-segment distances, fixed-control comparisons, and endpoint separations."""
    if population.flight_key.duplicated().any():raise ValueError('Duplicate journey in fixed population')
    controls=windows[windows.kind.eq('control')].window_id.tolist()
    if len(controls)!=3 or len(set(controls))!=3:raise ValueError('Original three distinct controls required')
    tracks={k:f for k,f in points.groupby('flight_id')};measurements=[];comparisons=[];endpoints=[]
    for longitude in EXITS:
        variant=f'exit_{abs(longitude):g}W';rows=[]
        for r in population.to_dict('records'):
            if not is_true(r['identity_unambiguous']):result=dict(status='source_identity_unresolved')
            elif not is_true(r['raw_clock_consistent']):result=dict(status='raw_clock_check_failed')
            elif r['association_id'] not in tracks:result=dict(status='source_points_missing')
            else:result,_=coastal_segment(tracks[r['association_id']],origin,longitude)
            rows.append(dict(**r,variant=variant,**result))
        frame=pd.DataFrame(rows);measurements.extend(rows)
        for t in frame[frame.role.eq('target')].to_dict('records'):
            peers=frame[frame.role.eq('control')&frame.aircraft_type.eq(t['aircraft_type'])&frame.pacific_hour.eq(t['pacific_hour'])]
            comparisons.append(dict(variant=variant,**fixed_comparison(t,frame[frame.role.eq('control')],controls)))
            for c in peers.to_dict('records'):
                measured=t['status']==c['status']=='observed_coastal_segment'
                start=float(GEOD.inv(t['start_longitude'],t['start_latitude'],c['start_longitude'],c['start_latitude'])[2]/1000) if measured else None
                end=float(GEOD.inv(t['end_longitude'],t['end_latitude'],c['end_longitude'],c['end_latitude'])[2]/1000) if measured else None
                endpoints.append(dict(variant=variant,target_flight_key=t['flight_key'],control_flight_key=c['flight_key'],control_window_id=c['window_id'],
                    both_segments_measurable=measured,start_separation_km=start,end_separation_km=end,
                    endpoint_screen_candidate=bool(measured and start<=10 and end<=10),scope_reviewed=False))
    comparison=pd.DataFrame(comparisons)
    if 'signed_difference_km' not in comparison:comparison['signed_difference_km']=np.nan
    return pd.DataFrame(measurements),comparison,pd.DataFrame(endpoints)


def common_coastal_anchors(cases,tokens,population,windows):
    """Find common resolved coastal route-text tokens across each target and its fixed peers."""
    # Same fixed peers and predeclared coastal bounding box, not observed outcomes.
    selected=pd.DataFrame(cases);point_frame=pd.DataFrame(tokens,columns=['case_id','longitude','latitude','token'])
    controls=set(windows[windows.kind.eq('control')].window_id)
    rows=[]
    for basis,block in selected.groupby('snapshot_basis'):
        for t in population[population.role.eq('target')].to_dict('records'):
            peers=population[population.role.eq('control')&population.aircraft_type.eq(t['aircraft_type'])&population.pacific_hour.eq(t['pacific_hour'])]
            keys=[t['flight_key'],*peers.flight_key]
            token_sets=[];available=True
            for key in keys:
                case=block[block.flight_key.eq(key)]
                if len(case)!=1 or pd.isna(case.iloc[0].recorded_route_text):available=False;token_sets.append(set());continue
                pts=point_frame[point_frame.case_id.eq(case.iloc[0].case_id)&point_frame.longitude.between(-125,-117)&point_frame.latitude.between(30,38)]
                token_sets.append(set(pts.token)-{'LAX','KLAX'})
            common=set.intersection(*token_sets) if token_sets else set()
            rows.append(dict(target_flight_key=t['flight_key'],snapshot_basis=basis,
                all_fixed_control_dates_present=set(peers.window_id)==controls,all_recorded_route_texts_available=available,
                common_resolved_coastal_tokens=';'.join(sorted(common)),common_token_count=len(common),
                passage_anchors_reviewed=False,used_to_change_primary_gates=False))
    return pd.DataFrame(rows)
