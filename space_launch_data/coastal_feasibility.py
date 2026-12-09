"""National-population coastal-segment feasibility; no gap filling or causal approval."""
import argparse
import html
import json
from pathlib import Path
import duckdb
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from build_cohort_candidates import airport_lookup
from circling_analysis import GEOD,_point,first_radius_crossing,circle_candidates,checked_track
from launch_periods import endpoints_comparable
from memo_common import PACIFIC,fresh_output,identity,is_true,write_json
from memo_tracks import segment_data

EVENT='published_e09f254f-18bc-4985-963e-6075fa3d7a1c_slice_1'
PRIMARY_EXIT=-121.
EXITS=[-121.,-120.,-122.]


def coastal_segment(frame,origin,exit_longitude=PRIMARY_EXIT,departure_km=75):
    """Only the first QC-contiguous observed prefix may supply the coastal gates.

    Rejected links beyond the exit do not invalidate a completely observed segment.
    A gap before either gate cannot be repaired by selecting a later block.
    """
    if not np.isfinite([exit_longitude,departure_km]).all() or not -180<exit_longitude<origin[0] or departure_km<=0:
        raise ValueError('Require finite positive radius and a westward non-dateline exit')
    f,invalid,_,conflicts,dt,km,speed,good=segment_data(frame)
    if invalid or conflicts:return dict(status='invalid_or_conflicting_source_points'),None
    if len(f)<3:return dict(status='insufficient_points'),None
    good=good&(np.abs(np.diff(f.longitude))<=180)
    bad=np.flatnonzero(~good)
    prefix=f.iloc[:int(bad[0])+1] if len(bad) else f
    prefix=prefix.reset_index(drop=True)
    metadata=dict(source_rejected_links=int((~good).sum()),prefix_points=len(prefix),source_points=len(f),
        prefix_end_utc=prefix.timestamp_utc.iloc[-1],prefix_end_longitude=float(prefix.longitude.iloc[-1]),prefix_end_latitude=float(prefix.latitude.iloc[-1]),
        first_rejected_gap_seconds=float(dt[bad[0]]) if len(bad) else None,
        first_rejected_speed_knots=float(speed[bad[0]]) if len(bad) else None,
        rejected_next_utc=f.timestamp_utc.iloc[int(bad[0])+1] if len(bad) else None,
        rejected_next_longitude=float(f.longitude.iloc[int(bad[0])+1]) if len(bad) else None,
        rejected_next_latitude=float(f.latitude.iloc[int(bad[0])+1]) if len(bad) else None,
        first_rejected_reason='+'.join(name for name,flag in [('gap',dt[bad[0]]>120),('speed',speed[bad[0]]>750),('dateline',abs(f.longitude.iloc[int(bad[0])+1]-f.longitude.iloc[int(bad[0])])>180)] if flag) if len(bad) else '')
    if GEOD.inv(f.longitude.iloc[0],f.latitude.iloc[0],*origin)[2]/1000>=departure_km:
        return dict(**metadata,status='departure_prefix_missing'),None
    if len(prefix)<3:return dict(**metadata,status='prefix_ends_before_gates'),None
    start=first_radius_crossing(prefix,origin,departure_km,True)
    if start is None:return dict(**metadata,status='departure_gate_not_observed'),None
    end=None
    for i in range(int(start['position']),len(prefix)-1):
        lower=max(0.,start['position']-i)
        if lower>=1:continue
        if not _point(prefix,i,lower)['longitude']>exit_longitude>=prefix.longitude.iloc[i+1]:continue
        low,high=lower,1.
        for _ in range(40):
            mid=(low+high)/2
            if _point(prefix,i,mid)['longitude']>exit_longitude:low=mid
            else:high=mid
        end=_point(prefix,i,(low+high)/2);break
    if end is None:return dict(**metadata,status='exit_gate_not_observed_in_prefix'),None
    mid=prefix[prefix.timestamp_utc.gt(start['timestamp_utc'])&prefix.timestamp_utc.lt(end['timestamp_utc'])]
    clip=pd.concat([pd.DataFrame([start]),mid,pd.DataFrame([end])],ignore_index=True)
    if len(clip)<3:return dict(**metadata,status='insufficient_segment_points'),None
    _,_,distance=checked_track(clip)
    result=dict(**metadata,status='observed_coastal_segment',distance_km=float(distance.sum()),
        start_longitude=start['longitude'],start_latitude=start['latitude'],end_longitude=end['longitude'],end_latitude=end['latitude'],
        start_utc=start['timestamp_utc'],end_utc=end['timestamp_utc'],circle_candidates=len(circle_candidates(clip)),
        scope_reviewed=False,actual_activation_verified=False)
    return result,clip


def fixed_comparison(target,controls,control_ids):
    """Match metadata before distance usability, retaining every peer on each date."""
    base=dict(flight_key=target['flight_key'],control_windows=len(control_ids),causal_effect_estimated=False,scope_reviewed=False)
    if len(set(control_ids))!=len(control_ids) or len(control_ids)<3:
        raise ValueError('Need at least three distinct fixed control windows')
    if pd.isna(target.get('aircraft_type')):return dict(**base,status='target_aircraft_unknown')
    peers=controls[controls.aircraft_type.eq(target['aircraft_type'])&controls.pacific_hour.eq(target['pacific_hour'])]
    if peers.duplicated(['window_id','flight_key']).any():raise ValueError('Duplicate peer journeys')
    base['peer_journeys']=len(peers)
    if set(peers.window_id)!=set(control_ids):return dict(**base,status='missing_fixed_aircraft_hour_control')
    if target.get('status')!='observed_coastal_segment' or not peers.status.eq('observed_coastal_segment').all():
        return dict(**base,status='missing_target_or_fixed_peer_segment')
    if not np.isfinite(target.get('distance_km',np.nan)) or not np.isfinite(peers.distance_km).all():
        return dict(**base,status='nonfinite_segment_distance')
    if not endpoints_comparable(pd.DataFrame([target]),peers,10):return dict(**base,status='endpoint_review_required')
    means=peers.groupby('window_id').distance_km.mean()
    return dict(**base,status='exploratory_segment_comparison',target_distance_km=target['distance_km'],
        equal_date_baseline_km=float(means.mean()),signed_difference_km=float(target['distance_km']-means.mean()))


def run(args):
    """Run national-population coastal-segment feasibility and write audit artifacts."""
    state_path=args.run.resolve()/'pipeline_state.json';state=json.loads(state_path.read_text())
    candidate=Path(state['stages']['cohort_candidates']['artifact'])
    clean=Path(state['stages']['clean']['artifact'])/'cleaning_report.json'
    records=json.loads(clean.read_text())['files'].values()
    airport_path=next(Path(r['output']) for r in records if r.get('kind')=='airports')
    catalog=Path(state['stages']['restrictions']['artifact'])/'restriction_windows.geojson'
    pilot=args.pilot.resolve();population_path=pilot/'population_audit.csv';scope_path=pilot/'scope_review.csv'
    scopes=pd.read_csv(scope_path);population=pd.read_csv(population_path)
    point_paths=[pilot/'points'/f'source_{i:02d}.parquet' for i in range(1,scopes.track_path.nunique()+1)]
    inputs=[state_path,clean,airport_path,catalog,pilot/'manifest.json',population_path,scope_path,candidate/'flight_scope_review.csv',candidate/'window_candidates.csv',candidate/'comparison_candidates.csv']
    out=fresh_output(args.out,[*inputs,*point_paths])
    windows=pd.read_csv(candidate/'window_candidates.csv');proposals=pd.read_csv(candidate/'comparison_candidates.csv')
    controls=proposals[proposals.launch_window_id.eq(EVENT)&proposals.candidate_comparison_eligible.map(is_true)].control_window_id.tolist()
    if len(controls)!=3:raise ValueError('July 13 design requires the original three candidate dates')
    windows=windows[windows.window_id.isin([EVENT,*controls])].copy()
    if len(windows)!=4:raise ValueError('Missing/duplicated fixed windows')
    windows.to_csv(out/'fixed_windows.csv',index=False)
    if not population.Origin.eq('LAX').all() or not population.Dest.eq('HNL').all():raise ValueError('Wrong national route population')
    # All completed BTS journeys in the predeclared windows, not a detour subset.
    rows=[]
    selected=scopes[scopes.selected_scope.map(is_true)].set_index('flight_key')
    if not selected.index.is_unique:raise ValueError('Ambiguous selected source scope')
    times=pd.to_datetime(population.scheduled_departure_utc,utc=True)
    for w in windows.itertuples():
        take=population[population.completed_nondiverted.map(is_true)&times.ge(pd.Timestamp(w.start_utc))&times.lt(pd.Timestamp(w.end_utc))]
        if take.flight_key.duplicated().any():raise ValueError('Duplicate BTS journey keys require population review')
        for r in take.itertuples():
            s=selected.loc[r.flight_key].to_dict() if r.flight_key in selected.index else {}
            rows.append(dict(flight_key=r.flight_key,window_id=w.window_id,role='target' if w.window_id==EVENT else 'control',
                scheduled_departure_utc=r.scheduled_departure_utc,pacific_hour=pd.Timestamp(r.scheduled_departure_utc).tz_convert(PACIFIC).hour,
                association_id=s.get('association_id',''),source_flight_id=s.get('flight_id',''),callsign=s.get('callsign',''),
                aircraft_type=s.get('aircraft_type'),identity_unambiguous=is_true(s.get('identity_unambiguous',False)),
                raw_clock_consistent=is_true(s.get('bts_time_consistent',False)),whole_airborne_eligible=is_true(s.get('candidate_eligible',False))))
    members=pd.DataFrame(rows)
    if members.empty:raise ValueError('No scheduled route population in the fixed windows')
    members.to_csv(out/'national_window_population.csv',index=False)
    alternatives=scopes[scopes.flight_key.isin(members.flight_key)].copy()
    ids=set(alternatives.association_id)-{''}
    for path in point_paths:
        if not {'flight_id','timestamp_utc','longitude','latitude','category'}<=set(pq.read_schema(path).names):raise ValueError('Unexpected national point schema')
    db=duckdb.connect()
    try:
        db.execute("SET TimeZone='UTC'");db.register('needed',pd.DataFrame({'flight_id':sorted(ids)}))
        points=db.execute('SELECT p.* FROM read_parquet(?) p JOIN needed USING(flight_id) ORDER BY p.flight_id,p.timestamp_utc',[[str(p) for p in point_paths]]).fetchdf()
    finally:db.close()
    points.timestamp_utc=pd.to_datetime(points.timestamp_utc,utc=True);points.to_parquet(out/'national_observed_points.parquet',index=False)
    tracks={fid:f for fid,f in points.groupby('flight_id')}
    airports=airport_lookup(pd.read_parquet(airport_path));origin=(airports['LAX']['lon'],airports['LAX']['lat'])
    features=json.loads(catalog.read_text())['features'];component_ids=windows[windows.window_id.eq(EVENT)].iloc[0].source_component_window_ids.split(';')
    parts=[f for f in features if f['properties']['window_id'] in component_ids]
    from shapely.geometry import shape
    west=min(shape(f['geometry']).bounds[0] for f in parts)
    if float(np.floor(west))!=PRIMARY_EXIT:raise ValueError('Restriction geometry no longer matches predeclared primary exit')
    old=pd.read_csv(candidate/'flight_scope_review.csv',usecols=['flight_id','flight_key'])
    old_ids=set(old.flight_id);old_keys=set(old.flight_key.dropna())
    alternative_rows=[]
    for r in alternatives.to_dict('records'):
        if not is_true(r['identity_unambiguous']):result=dict(status='source_identity_unresolved')
        elif not is_true(r['bts_time_consistent']):result=dict(status='raw_clock_check_failed')
        elif r['association_id'] not in tracks:result=dict(status='source_points_missing')
        else:result,_=coastal_segment(tracks[r['association_id']],origin,PRIMARY_EXIT)
        alternative_rows.append(dict(flight_key=r['flight_key'],association_id=r['association_id'],source_flight_id=r['flight_id'],
            selected_scope=is_true(r['selected_scope']),**result))
    alternatives_audit=pd.DataFrame(alternative_rows)
    alternatives_audit.to_csv(out/'all_source_alternatives.csv',index=False)
    measurements=[];clips=[];comparisons=[]
    for exit_lon in EXITS:
        variant=f'exit_{abs(exit_lon):g}W'
        for r in members.to_dict('records'):
            if not r['identity_unambiguous']:result,clip=dict(status='source_identity_unresolved'),None
            elif not r['raw_clock_consistent']:result,clip=dict(status='raw_clock_check_failed'),None
            elif r['association_id'] not in tracks:result,clip=dict(status='source_points_missing'),None
            else:result,clip=coastal_segment(tracks[r['association_id']],origin,exit_lon)
            from launch_mechanisms import partial_footprint_screen
            current=windows[windows.window_id.eq(r['window_id'])].iloc[0]
            shift=pd.Timestamp(windows[windows.window_id.eq(EVENT)].iloc[0].start_utc)-pd.Timestamp(current.start_utc)
            hit=partial_footprint_screen(clip,parts,shift) if clip is not None else dict(intersection=None,component_ids='')
            measurements.append(dict(**r,variant=variant,absent_from_geographic_export=r['source_flight_id'] not in old_ids,
                aligned_horizontal_time_intersection=hit['intersection'],intersecting_components=hit['component_ids'],**result))
            if clip is not None:
                q=clip[['longitude','latitude','timestamp_utc','category']].copy();q['flight_key']=r['flight_key'];q['variant']=variant;clips.append(q)
        block=pd.DataFrame([r for r in measurements if r['variant']==variant])
        for r in block[block.role.eq('target')].to_dict('records'):
            comparisons.append(dict(variant=variant,**fixed_comparison(r,block[block.role.eq('control')],controls)))
    measured=pd.DataFrame(measurements);comparison=pd.DataFrame(comparisons)
    measured.to_csv(out/'segment_scope_audit.csv',index=False);comparison.to_csv(out/'fixed_control_comparisons.csv',index=False)
    clip_frame=pd.concat(clips,ignore_index=True) if clips else pd.DataFrame(columns=['longitude','latitude','timestamp_utc','category','flight_key','variant'])
    clip_frame.to_parquet(out/'coastal_observed_segments.parquet',index=False)
    primary=measured[measured.variant.eq('exit_121W')]
    summary=dict(status='coastal_segment_feasibility',route='LAX-HNL',target_pacific_date='2026-07-13',
        completed_monthly_bts_journeys=int(population.completed_nondiverted.map(is_true).sum()),window_population_journeys=len(members),
        target_journeys=int(members.role.eq('target').sum()),control_journeys=int(members.role.eq('control').sum()),fixed_control_dates=3,
        primary_exit_longitude=PRIMARY_EXIT,primary_segment_statuses=primary.status.value_counts().to_dict(),
        primary_target_comparison_statuses=comparison[comparison.variant.eq('exit_121W')].status.value_counts().to_dict(),
        national_window_journeys_absent_from_old_export=int((~members.flight_key.isin(old_keys)).sum()),
        selected_source_scopes_absent_from_old_export=int((~members.source_flight_id.isin(old_ids)&members.source_flight_id.ne('')).sum()),
        measured_primary_scopes_absent_from_old_export=int((primary.absent_from_geographic_export&primary.status.eq('observed_coastal_segment')).sum()),
        window_journeys_with_any_source_supplying_primary_segment=int(alternatives_audit.loc[alternatives_audit.status.eq('observed_coastal_segment'),'flight_key'].nunique()),
        nonselected_primary_segment_sources=int((~alternatives_audit.selected_scope&alternatives_audit.status.eq('observed_coastal_segment')).sum()),
        selection_basis='Previously prioritized baseline interaction; fixed dates, metadata and geometric gates before inspecting distance outcomes',
        scientific_flags_promoted=False,causal_effect_estimated=False)
    write_json(out/'summary.json',summary)
    requests=[]
    for w in windows.itertuples():
        requests.append(dict(window_id=w.window_id,start_utc=w.start_utc,end_utc=w.end_utc,
            required='Actual component activation/release and amendments; LAX/PHNL surface coverage; coastal/oceanic winds and convection; applicable traffic/reroute revisions; physical identity and intended passage; review original scope-selection alternatives.',reviewed=False))
    pd.DataFrame(requests).to_csv(out/'remaining_evidence_requests.csv',index=False)
    missing=primary[primary.status.ne('observed_coastal_segment')].copy()
    missing['requested_coverage']='Corroborate original observations and physical/source identity around the recorded rejected link. Need an uninterrupted observed segment from the 75km LAX departure crossing through 121W with <=120s gaps and <=750kt implied speed. Do not synthesize a path, drop positions without evidence, or relax QC merely for coverage.'
    missing.to_csv(out/'missing_coastal_track_requests.csv',index=False)
    write_json(out/'provenance.json',dict(inputs=[identity(p) for p in inputs],derived_point_inputs=[identity(p) for p in point_paths],
        implementation=identity(Path(__file__)),helpers=[identity(Path(__file__).parent/n) for n in ['circling_analysis.py','memo_tracks.py','launch_periods.py','memo_common.py','launch_mechanisms.py','build_cohort_candidates.py','plot_footprint_flights.py']],
        gate_design=dict(departure_radius_km=75,primary_exit_longitude=PRIMARY_EXIT,exit_sensitivities=EXITS,
            basis='Primary exit is the next full westward meridian beyond the selected published component west extent. All three gate variants reported; no outcome-based tuning.'),
        selection='Retain national-pilot selected_scope for each BTS key; do not stitch scopes or reselect them by segment distance. Source alternatives remain a review item.',
        limitations=['Scheduled departure membership is not intended passage or airborne exposure.','BTS reporting-carrier population only, not all commercial aviation.','A common meridian does not ensure comparable endpoints; the existing 10km screen is required.','No final effect: geography, actual timing and external factors remain unreviewed.']))
    plot_report(out,members,tracks,clip_frame,parts,windows)
    body='<h1>LAX to Honolulu: coastal-segment feasibility</h1><p>July 13 published-window pilot. National BTS/header population; no geographic route filter, no gap filling and no causal approval.</p>'
    body+='<p>Primary scope: first observed exit from 75km around LAX to first westward crossing of 121W within the initial QC-passing prefix. A rejected link after this exit does not invalidate the observed coastal segment; a rejected link before it cannot be bridged. Sensitivity gates are 120W and 122W. These are exploratory measurement boundaries, not reviewed intended-passage anchors.</p>'
    body+='<img src="coastal_scope_map.png" alt="Observed coastal paths and gate coverage"><pre>'+html.escape(json.dumps(summary,indent=2))+'</pre>'
    body+='<h2>All target comparisons</h2><p>Every same-aircraft/Pacific-hour peer on all three dates must remain usable. Missing peers or incompatible endpoints withhold the comparison. Distances concern coastal segments only; they are not full oceanic journeys or certified launch effects.</p>'+comparison.to_html(index=False,na_rep='unavailable')
    body+='<h2>All flight/scope decisions</h2>'+measured[['flight_key','role','variant','status','absent_from_geographic_export']].to_html(index=False)
    body+='<h2>First rejected links requiring source review</h2><p>A missing acceptable prefix is not proof that no later observations exist. Review the recorded coordinate/time pairs before proposing any source repair. QC thresholds remain unchanged.</p>'+missing[['flight_key','prefix_end_utc','prefix_end_longitude','rejected_next_utc','rejected_next_longitude','first_rejected_gap_seconds','first_rejected_speed_knots','first_rejected_reason']].to_html(index=False)
    body+='<p><a href="national_window_population.csv">National window population</a> | <a href="segment_scope_audit.csv">Scope audit</a> | <a href="all_source_alternatives.csv">All source alternatives</a> | <a href="fixed_control_comparisons.csv">Comparisons</a> | <a href="missing_coastal_track_requests.csv">Exact missing-track requests</a> | <a href="remaining_evidence_requests.csv">Other evidence needed</a> | <a href="provenance.json">Provenance</a></p>'
    (out/'index.html').write_text('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Coastal feasibility</title><style>body{font:16px/1.6 system-ui;max-width:1250px;margin:32px auto;padding:0 24px;color:#244554}img{max-width:100%}table{display:block;overflow:auto;border-collapse:collapse;font-size:12px}td,th{padding:8px;border-bottom:1px solid #ccd;text-align:left}pre{white-space:pre-wrap}</style>'+body)
    print(json.dumps(summary,indent=2));return summary


def plot_report(out,members,tracks,clips,features,windows):
    """Plot observed LAX-HNL coastal tracks, 121W segments, and published notice polygons."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    from matplotlib.lines import Line2D
    from matplotlib.patches import Polygon
    from shapely.geometry import shape
    from plot_footprint_flights import accepted_links,land_layer
    root=Path(__file__).resolve().parents[1]
    fig,ax=plt.subplots(figsize=(11,7),layout='constrained')
    primary=clips[clips.variant.eq('exit_121W')]
    north=max(36.,float(primary.latitude.max())+.4) if not primary.empty else 36.
    land_layer(ax,json.loads((root/'output/figures/west_coast_routes/source/ne_50m_land.geojson').read_text()),(-124,-117,31,north))
    for feature in features:ax.add_patch(Polygon(np.asarray(shape(feature['geometry']).exterior.coords),facecolor='#b9576c',edgecolor='#a23c55',alpha=.2))
    for r in members.itertuples():
        if r.association_id not in tracks:continue
        ax.add_collection(LineCollection(accepted_links(tracks[r.association_id]),colors='#97a4ac',lw=.8,alpha=.5))
        q=clips[clips.flight_key.eq(r.flight_key)&clips.variant.eq('exit_121W')]
        if not q.empty:ax.add_collection(LineCollection(accepted_links(q),colors='#158575' if r.role=='target' else '#426daa',lw=1.9,alpha=.9))
    for x in EXITS:ax.axvline(x,color='#7d536c' if x==PRIMARY_EXIT else '#bec7cd',lw=1.3 if x==PRIMARY_EXIT else .8,ls='--')
    ax.set_title('LAX-HNL | July 13 target / July 6, 20, 27 candidate controls\nNational observed fragments; highlighted 75km departure-to-121W segments',loc='left',fontsize=12)
    ax.legend(handles=[Line2D([0],[0],color=c,lw=2,label=l) for c,l in [('#158575','Target coastal segment'),('#426daa','Control coastal segment'),('#97a4ac','Other accepted observed links'),('#b9576c','Published notice polygons; enforcement unverified')]],fontsize=8,loc='lower right')
    fig.savefig(out/'coastal_scope_map.png',dpi=160);plt.close(fig)


def add_arguments(p):
    """Register CLI arguments for the coastal-segment feasibility command."""
    p.add_argument('--run',type=Path,required=True);p.add_argument('--pilot',type=Path,required=True);p.add_argument('--out',type=Path,required=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);add_arguments(p);run(p.parse_args())
