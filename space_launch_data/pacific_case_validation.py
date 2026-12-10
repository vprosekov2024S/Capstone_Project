"""Validate all five fixed primary comparisons without changing their population.

Geometry decomposition, source spacing and thinning are diagnostics, not track
corrections, statistical error bars, circling removal or causal estimates.
"""
import argparse
from datetime import datetime, timezone
import html
import json
from pathlib import Path
import re

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from circling_analysis import GEOD
from memo_common import PACIFIC, fresh_output, identity, write_json
from memo_tracks import segment_data, track_metrics


def case_memberships(comparisons, members):
    """Extract fixed target and three control memberships for primary comparisons passing the distance screen."""
    passed=comparisons[comparisons.variant.eq('exit_121W')&comparisons.status.eq('exploratory_segment_comparison')]
    rows=[]
    for case in passed.to_dict('records'):
        same=members[members.event_id.eq(case['event_id'])&members.variant.eq('exit_121W')]
        target=same[same.role.eq('target')&same.flight_key.eq(case['flight_key'])]
        if len(target)!=1:raise ValueError('Missing/ambiguous fixed target')
        t=target.iloc[0]
        controls=same[same.role.eq('control')&same.Origin.eq(t.Origin)&same.Dest.eq(t.Dest)&
            same.aircraft_type.eq(t.aircraft_type)&same.pacific_hour.eq(t.pacific_hour)]
        if controls.window_id.nunique()!=3:raise ValueError('Original three control dates must remain')
        if controls.duplicated(['window_id','flight_key']).any():raise ValueError('Duplicate peer journey')
        for row in pd.concat([target,controls]).to_dict('records'):
            rows.append(dict(case_id=case['event_id']+'|'+case['flight_key'],case_flight_key=case['flight_key'],**row))
    return pd.DataFrame(rows)


def geometry_metrics(frame):
    """Compute distance, gate chord, path excess, and sample-spacing diagnostics for an accepted clip."""
    metrics=track_metrics(frame)
    if not metrics['track_quality_ok']:raise ValueError('Geometry diagnostics require accepted observed clips')
    f,_,_,_,dt,km,speed,good=segment_data(frame)
    chord=GEOD.inv(f.longitude.iloc[0],f.latitude.iloc[0],f.longitude.iloc[-1],f.latitude.iloc[-1])[2]/1000
    return dict(distance_km=metrics['distance_km'],gate_chord_km=chord,
        observed_path_excess_km=metrics['distance_km']-chord,points=len(f),
        median_sample_seconds=float(np.median(dt)),max_sample_seconds=float(np.max(dt)),
        median_link_km=float(np.median(km)),max_link_km=float(np.max(km)),
        start_longitude=float(f.longitude.iloc[0]),start_latitude=float(f.latitude.iloc[0]),
        end_longitude=float(f.longitude.iloc[-1]),end_latitude=float(f.latitude.iloc[-1]),
        start_utc=f.timestamp_utc.iloc[0],end_utc=f.timestamp_utc.iloc[-1],
        used_to_correct_distance=False,position_accuracy_verified=False)


def equal_date_decomposition(members, measurements):
    """Decompose signed distance differences into gate-chord and path-excess parts using equal date weights."""
    if measurements.association_id.duplicated().any():raise ValueError('Duplicate source measurements')
    data=members.merge(measurements,on='association_id',validate='many_to_one')
    rows=[]
    for case,group in data.groupby('case_id',sort=False):
        target=group[group.role.eq('target')]
        peers=group[group.role.eq('control')]
        if len(target)!=1 or peers.window_id.nunique()!=3:raise ValueError('Missing fixed member/date')
        if peers.duplicated(['window_id','flight_key']).any():raise ValueError('Duplicate fixed peer')
        fields=['distance_km','gate_chord_km','observed_path_excess_km']
        if not np.isfinite(group[fields]).all().all():raise ValueError('Missing geometry cannot be dropped')
        # Equal date weights: average peers within each control window first, then average across the 3 dates.
        base=peers.groupby('window_id')[fields].mean().mean()
        t=target.iloc[0];delta=t[fields]-base
        # Verify exact conservation: total difference equals gate-chord shift plus path-excess shift.
        if abs(delta.distance_km-delta.gate_chord_km-delta.observed_path_excess_km)>1e-8:
            raise ValueError('Geometry decomposition does not conserve the original difference')
        start_sep=[GEOD.inv(t.start_longitude,t.start_latitude,p.start_longitude,p.start_latitude)[2]/1000 for p in peers.itertuples()]
        end_sep=[GEOD.inv(t.end_longitude,t.end_latitude,p.end_longitude,p.end_latitude)[2]/1000 for p in peers.itertuples()]
        rows.append(dict(case_id=case,flight_key=t.case_flight_key,
            signed_distance_difference_km=float(delta.distance_km),
            signed_gate_chord_difference_km=float(delta.gate_chord_km),
            signed_path_excess_difference_km=float(delta.observed_path_excess_km),
            max_control_start_separation_km=max(start_sep),max_control_end_separation_km=max(end_sep),
            controls=peers.window_id.nunique(),peer_memberships=len(peers),
            chord_is_diagnostic_only=True,distance_correction_applied=False,causal_effect_estimated=False))
    return pd.DataFrame(rows)


def thinning_metrics(frame,step):
    """Re-measure segment QC and distance after keeping every nth point plus endpoints as a sampling check."""
    if step not in [1,2,4]:raise ValueError('Use the declared 1/2/4 thinning factors')
    base=track_metrics(frame)
    if not base['track_quality_ok']:raise ValueError('Original clip is not accepted')
    f=frame.sort_values('timestamp_utc').reset_index(drop=True)
    indices=sorted(set([*range(0,len(f),step),len(f)-1]))
    metric=track_metrics(f.iloc[indices])
    return dict(thinning_step=step,retained_points=len(indices),quality_ok=metric['track_quality_ok'],
        distance_km=metric['distance_km'],difference_from_original_km=metric['distance_km']-base['distance_km'] if metric['track_quality_ok'] else None,
        rejected_segments=metric['rejected_segments'],original_distance_replaced=False,formal_uncertainty_bound=False)


def gfs_cycles(start,end):
    """Return the 6-hourly UTC GFS analysis cycles bracketing an observation interval."""
    start,end=pd.Timestamp(start),pd.Timestamp(end)
    if start.tzinfo is None or end.tzinfo is None or end<=start:raise ValueError('Positive aware observation interval required')
    return list(pd.date_range(start.floor('6h'),end.ceil('6h'),freq='6h'))


def prepare(args):
    """Prepare five-case memberships, geometry decomposition, sampling sensitivity, gate brackets, and requests."""
    review=args.review.resolve();out=fresh_output(args.out,[review,args.sources])
    comparisons=pd.read_csv(review/'fixed_control_comparisons.csv')
    members=case_memberships(comparisons,pd.read_parquet(review/'planning_window_memberships.parquet'))
    if len(members.case_id.unique())!=5:raise ValueError('Expected the original five cases; review changed inputs explicitly')
    members.to_csv(out/'fixed_case_memberships.csv',index=False)
    write_json(out/'scope_declaration.json',dict(recorded_utc=datetime.now(timezone.utc).isoformat(),
        population='All five existing primary distance-screen passes and their original three fixed controls; a diagnostic subset of the retained 223 primary records, not a new impact-model population.',
        selected_by_distance_sign=False,new_control_selection=False,new_scope_selection=False,
        distance_correction_applied=False,scientific_approval=False))
    provenance=json.loads((review/'provenance.json').read_text());prior=Path(provenance['original_departure_analysis']).parent
    seg=pd.concat([pd.read_parquet(review/m/'journey_segments.parquet') for m in ['2026-06','2026-08']],ignore_index=True)
    selected=seg[seg.variant.eq('exit_121W')&seg.association_id.isin(members.association_id)].copy()
    if selected.association_id.duplicated().any():raise ValueError('Duplicate selected source identity')
    scopes=pd.concat([pd.read_parquet(prior/m/'scope_review.parquet') for m in ['2026-06','2026-08']],ignore_index=True)
    wanted=set(members.association_id);scopes=scopes[scopes.association_id.isin(wanted)].copy()
    if scopes.association_id.duplicated().any():raise ValueError('Ambiguous source scope')
    selected.to_parquet(out/'fixed_segments.parquet',index=False);scopes.to_parquet(out/'fixed_source_scopes.parquet',index=False)
    clips=[];inputs=[identity(review/'fixed_control_comparisons.csv'),identity(review/'planning_window_memberships.parquet'),identity(review/'provenance.json')]
    for month in ['2026-06','2026-08']:
        path=prior/month/'observed_segment_points.parquet';file=pq.ParquetFile(path)
        if not {'association_id','variant','timestamp_utc'}<=set(file.schema_arrow.names):raise ValueError('Unexpected clip schema')
        f=pd.read_parquet(path,filters=[('association_id','in',list(wanted)),('variant','==','exit_121W')]);clips.append(f);inputs.append(identity(path))
    points=pd.concat(clips,ignore_index=True);points.to_parquet(out/'fixed_observed_clips.parquet',index=False)
    measurements=[];thinning=[];requests=[];brackets=[];raw_requests=[]
    source_points={}
    for track,group in scopes.groupby('track_path'):
        path=Path(track);schema=pq.read_schema(path)
        fields=['flight_id','fltKey','timestamp_utc','longitude','latitude','category','altitude_ft','source_file','fileset']
        if not set(fields)<=set(schema.names):raise ValueError('Raw-derived source fields unavailable')
        raw=pd.read_parquet(path,columns=fields,filters=[('flight_id','in',group.original_flight_id.tolist())]);inputs.append(identity(path))
        for fid,f in raw.groupby('flight_id'):source_points[(track,fid)]=f
    month_report=json.loads((Path(__file__).resolve().parents[1]/'space_launch_data/sherlock_months/2026-08/month_report.json').read_text())
    for aid,frame in points.groupby('association_id',sort=False):
        metric=geometry_metrics(frame);measurements.append(dict(association_id=aid,**metric))
        for step in [1,2,4]:thinning.append(dict(association_id=aid,**thinning_metrics(frame,step)))
        for cycle in gfs_cycles(metric['start_utc'],metric['end_utc']):requests.append(dict(association_id=aid,analysis_utc=cycle))
        scope=scopes[scopes.association_id.eq(aid)].iloc[0]
        raw=source_points[(scope.track_path,scope.original_flight_id)].copy()
        raw.timestamp_utc=pd.to_datetime(raw.timestamp_utc,utc=True)
        raw=raw[raw.timestamp_utc.ge(pd.Timestamp(scope.wheels_off_utc_derived))&raw.timestamp_utc.le(pd.Timestamp(scope.wheels_on_utc_derived))].sort_values('timestamp_utc')
        normalized,invalid,_,conflicts,dt,km,speed,good=segment_data(raw)
        if invalid or conflicts:raise ValueError('Unexpected invalid source in a selected accepted segment')
        for side,clock in [('start',metric['start_utc']),('end',metric['end_utc'])]:
            before=raw[raw.timestamp_utc.le(clock)].tail(1);after=raw[raw.timestamp_utc.ge(clock)].head(1)
            if before.empty or after.empty:raise ValueError('Gate lacks bracketing source observations')
            lower,upper=before.iloc[0],after.iloc[0]
            gap=(upper.timestamp_utc-lower.timestamp_utc).total_seconds()
            distance=GEOD.inv(lower.longitude,lower.latitude,upper.longitude,upper.latitude)[2]/1000
            # Refuse gate interpolation across a 120s/750kt QC-rejected source gap.
            if gap>120 or (gap and distance/1.852*3600/gap>750):raise ValueError('Gate interpolates a rejected source link')
            brackets.append(dict(association_id=aid,flight_key=scope.flight_key,gate=side,gate_utc=clock,
                lower_utc=lower.timestamp_utc,upper_utc=upper.timestamp_utc,bracket_seconds=gap,
                bracket_link_km=distance,source_position_accuracy_verified=False,bracket_is_error_bound=False))
            for _,row in pd.concat([before,after]).drop_duplicates(['flight_id','timestamp_utc']).iterrows():
                fileset=str(row.fileset);day=re.search(r'(202608\d{2})',fileset)
                if not day:raise ValueError('Cannot identify exact source fileset')
                job=month_report['jobs'][day[1][-2:]+'/IFF'];sources=[Path(p) for p in job['source_files'] if Path(p).name==str(row.source_file)]
                if len(sources)!=1:raise ValueError('Ambiguous raw gzip source')
                raw_requests.append(dict(association_id=aid,gate=side,fltKey=str(row.fltKey),timestamp_utc=row.timestamp_utc,
                    longitude=row.longitude,latitude=row.latitude,raw_path=str(sources[0]),source_altitude_ft=row.altitude_ft))
    measurements=pd.DataFrame(measurements);measurements.to_csv(out/'segment_geometry.csv',index=False)
    decomposition=equal_date_decomposition(members,measurements);decomposition.to_csv(out/'distance_geometry_decomposition.csv',index=False)
    for row in decomposition.itertuples():
        original=comparisons[comparisons.event_id.eq(row.case_id.split('|')[0])&comparisons.flight_key.eq(row.flight_key)&comparisons.variant.eq('exit_121W')]
        if len(original)!=1 or abs(original.signed_difference_km.iloc[0]-row.signed_distance_difference_km)>1e-8:raise ValueError('Original numerical difference changed')
    pd.DataFrame(thinning).to_csv(out/'sampling_sensitivity.csv',index=False)
    pd.DataFrame(requests).to_csv(out/'gfs_cycle_requests.csv',index=False)
    pd.DataFrame(brackets).to_csv(out/'gate_source_brackets.csv',index=False)
    pd.DataFrame(raw_requests).drop_duplicates(['association_id','gate','timestamp_utc']).to_csv(out/'raw_accuracy_requests.csv',index=False)
    write_json(out/'prepared.json',dict(review=str(review),sources=str(args.sources.resolve()),original_matching=str(prior),
        cases=members.case_id.nunique(),memberships=len(members),unique_journeys=members.flight_key.nunique(),
        original_primary_population=223,scientific_approval=False))
    write_json(out/'preparation_provenance.json',dict(inputs=inputs,implementation=identity(Path(__file__)),
        helpers=[identity(Path(__file__).parent/n) for n in ['memo_tracks.py','circling_analysis.py','memo_common.py']]))
    print('Prepared five fixed cases, source brackets, geometry and weather requests.',flush=True)
    return out


def add_arguments(p):
    """Register CLI arguments for preparing five-case validation inputs."""
    p.add_argument('--review',type=Path,default=Path('impact_modeling/pacific_lax_clock_review_2026-11-30'))
    p.add_argument('--sources',type=Path,default=Path('impact_modeling/pacific_faa_context_complete_2026-11-30'))
    p.add_argument('--out',type=Path,required=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);add_arguments(p);prepare(p.parse_args())
