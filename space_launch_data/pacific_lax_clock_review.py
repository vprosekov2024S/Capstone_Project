"""Preserved departure-clock comparison plus a schedule-only LAX-endpoint sensitivity.

Inbound flights take hours to reach the measured coast. Their scheduled LAX
arrival is a useful independent timing proxy, not a verified hazard passage.
Original populations, selected source scopes, gates and three-date rule remain.
"""
import argparse
from datetime import datetime, timezone
import html
import json
from pathlib import Path

import numpy as np
import pandas as pd

from build_cohort_candidates import raw_clock_minutes, stamps
from circling_analysis import circle_candidates
from memo_common import PACIFIC, fresh_output, identity, write_json
from pacific_comparison_context import augment
from pacific_expanded_review import review_comparisons, source_review


def scheduled_lax_anchor(frame):
    """Derive scheduled LAX endpoint anchors, checking inbound scheduled arrivals against CRSArrTime."""
    f=frame.copy()
    departure=stamps(f.scheduled_departure_utc)
    duration=pd.to_numeric(f.CRSElapsedTime,errors='coerce')
    arrival=departure+pd.to_timedelta(duration.where(duration.gt(0)&duration.le(24*60)),unit='m')
    raw=f.CRSArrTime.map(raw_clock_minutes)
    local=arrival.dt.tz_convert(PACIFIC)
    delta=(raw-(local.dt.hour*60+local.dt.minute)).abs()
    consistent=np.minimum(delta,1440-delta).le(1)&arrival.notna()
    inbound=f.Dest.eq('LAX');outbound=f.Origin.eq('LAX')
    if not (inbound^outbound).all():
        raise ValueError('Every route must have exactly one LAX endpoint')
    f['scheduled_lax_arrival_utc_derived']=arrival.where(inbound)
    f['scheduled_lax_arrival_raw_clock_consistent']=consistent.where(inbound)
    f['lax_schedule_anchor_utc']=departure.where(outbound,arrival.where(consistent))
    f['lax_schedule_anchor_basis']=np.where(outbound,'BTS scheduled LAX departure','BTS scheduled LAX arrival: departure + scheduled elapsed; raw arrival clock checked')
    f['lax_schedule_anchor_available']=f.lax_schedule_anchor_utc.notna()
    f['intended_passage_reviewed']=False
    return f


def timing_review(members,segments):
    """Check whether each measurable coastal segment overlaps its assigned planning or control clock window."""
    keys=['flight_key','variant']
    if segments.duplicated(keys).any():
        raise ValueError('Duplicate journey/variant measurement')
    fields=keys+['start_utc','end_utc']
    data=members.merge(segments[fields],on=keys,how='left',validate='many_to_one')
    a,b=stamps(data.start_utc),stamps(data.end_utc)
    x,y=stamps(data.window_start_utc),stamps(data.window_end_utc)
    measurable=data.status.eq('observed_coastal_segment')&data.measurement_candidate_usable
    overlap=pd.Series(pd.NA,index=data.index,dtype='boolean')
    overlap.loc[measurable]=(a.lt(y)&b.gt(x)).loc[measurable]
    data['measured_segment_overlaps_assigned_plan_clock']=overlap
    data['actual_activation_verified']=False
    data['planned_window_overlap_is_exposure_proof']=False
    return data


def plot_comparisons(out,comparisons):
    """Plot primary comparison status counts and signed descriptive differences for passing records."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    primary=comparisons[comparisons.variant.eq('exit_121W')]
    supported=primary[primary.status.eq('exploratory_segment_comparison')].copy()
    fig,axes=plt.subplots(1,2,figsize=(12,5.8),gridspec_kw={'width_ratios':[1,1.4]})
    statuses=primary.status.value_counts()
    labels={'missing_target_or_fixed_peer_segment':'Missing target/control segment',
        'endpoint_review_required':'Gate endpoints differ',
        'missing_fixed_aircraft_hour_control':'Missing fixed aircraft/hour peers',
        'target_identity_clock_or_route_unresolved':'Identity/clock/route unresolved',
        'unresolved_peer_aircraft_population':'Unknown peer aircraft',
        'exploratory_segment_comparison':'Distance screen passes',
        'target_aircraft_unknown':'Target aircraft unknown'}
    axes[0].barh([labels.get(k,k) for k in statuses.index],statuses.values,color=['#287c83' if k=='exploratory_segment_comparison' else '#b9c2c7' for k in statuses.index])
    axes[0].invert_yaxis();axes[0].set_xlabel('Target journey/window records');axes[0].set_title('All primary comparison outcomes')
    if len(supported):
        supported=supported.sort_values(['flight_key','event_id'])
        y=np.arange(len(supported));axes[1].scatter(supported.signed_difference_km,y,color='#287c83',s=35)
        names=[key.replace('|',' ') for key in supported.flight_key]
        axes[1].set_yticks(y,names,fontsize=7);axes[1].invert_yaxis();axes[1].axvline(0,color='#777',linewidth=.8)
        for i,value in enumerate(supported.signed_difference_km):axes[1].annotate(f'{value:+.2f}',(value,i),xytext=(5,4),textcoords='offset points',fontsize=7)
        axes[1].margins(x=.25)
    else:
        axes[1].text(.5,.5,'No supported primary differences',ha='center',va='center',transform=axes[1].transAxes)
    axes[1].set_xlabel('Coastal distance difference vs equal-date baseline (km)')
    axes[1].set_title(f'{len(supported)} of {len(primary)} primary records pass distance screens')
    fig.suptitle('Published FAA planning windows — descriptive comparisons only',fontsize=13)
    fig.text(.5,.025,'Schedule at the LAX endpoint; fixed 75 km / 121°W gates. Negative = shorter observed segment.\nNo verified activation, forced reroutes, causal savings, or complete weather/traffic approval.',ha='center',fontsize=9)
    fig.tight_layout(rect=(0,.095,1,.94));fig.savefig(out/'planning_window_comparisons.png',dpi=160);plt.close(fig)


def run(args):
    """Run the scheduled-LAX-endpoint timing sensitivity while retaining original controls and gates."""
    prior=args.review.resolve();sources=args.sources.resolve();notices=args.notices.resolve()
    out=fresh_output(args.out,[prior,sources,notices])
    write_json(out/'selection_predeclaration.json',dict(recorded_utc=datetime.now(timezone.utc).isoformat(),
        rationale='The inbound coastal section occurs hours after Hawaii departure. Evaluate a LAX endpoint scheduled-clock sensitivity, retaining the original departure-clock analysis.',
        anchor='Scheduled departure at LAX outbound; scheduled LAX arrival from departure + CRS elapsed inbound, checked against raw CRSArrTime local clock.',
        actual_delay_used_for_membership=False,scope_or_gate_selection_changed=False,control_date_rule_changed=False,
        chosen_using_distance_sign=False,intended_passage_reviewed=False))
    events=pd.read_csv(prior/'launch_calendar.csv')
    windows,manifest,inputs=source_review(events,sources,notices,out)
    old=pd.read_csv(prior/'selected_plan_windows.csv')
    changes=old[['event_id','source_id']].merge(windows[['event_id','source_id']],on='event_id',suffixes=('_original','_retry'))
    changes['changed']=changes.source_id_original.fillna('').ne(changes.source_id_retry.fillna(''))
    changes.to_csv(out/'planning_window_retry_changes.csv',index=False)
    if changes.changed.any():
        raise ValueError('Recovered source changes a selected planning clock; review revision history first')
    populations=[];segments=[];weather=[];source_ids=[identity(prior/'provenance.json'),*inputs]
    prior_prov=json.loads((prior/'provenance.json').read_text())
    # Exact weather inputs from the previous matching manifest, not a broad glob.
    weather_paths={r['path'] for r in prior_prov['inputs'] if Path(r['path']).name=='weather_observations.parquet'}
    for p in sorted(weather_paths):
        frame=pd.read_parquet(p);frame.observed_utc=stamps(frame.observed_utc);weather.append(frame);source_ids.append(identity(p))
    for month in ['2026-06','2026-08']:
        pop_path=prior/month/'population.parquet';seg_path=prior/month/'journey_segments.parquet'
        pop=scheduled_lax_anchor(pd.read_parquet(pop_path));seg=scheduled_lax_anchor(pd.read_parquet(seg_path))
        folder=out/month;folder.mkdir();pop.to_parquet(folder/'population.parquet',index=False)
        pop.to_csv(folder/'population_audit.csv',index=False)
        seg.to_parquet(folder/'journey_segments.parquet',index=False)
        populations.append(pop);segments.append(seg);source_ids.extend([identity(pop_path),identity(seg_path)])
    pop=pd.concat(populations,ignore_index=True);seg=pd.concat(segments,ignore_index=True)
    all_weather=pd.concat(weather,ignore_index=True).drop_duplicates()
    if all_weather.duplicated(['station','observed_utc']).any():
        raise ValueError('Conflicting weather sources')
    comparisons,support,surfaces=review_comparisons(events,windows,pop,seg,all_weather,manifest,out,
        anchor_column='lax_schedule_anchor_utc',anchor_basis='BTS scheduled LAX endpoint: departure outbound, arrival inbound')
    members=pd.read_parquet(out/'planning_window_memberships.parquet')
    current_timing=timing_review(members,seg);current_timing.to_csv(out/'measured_segment_timing.csv',index=False)
    original=pd.read_parquet(prior/'planning_window_memberships.parquet')
    original_timing=timing_review(original,seg);original_timing.to_csv(out/'original_departure_clock_timing.csv',index=False)
    # Context denominator uses exactly the same scheduled endpoint clock and hour.
    for month in ['2026-06','2026-08']:
        p=out/month/'population.parquet';f=pd.read_parquet(p)
        f['departure_pacific_hour']=f.pacific_hour
        f['pacific_hour']=f.lax_schedule_anchor_utc.dt.tz_convert(PACIFIC).dt.hour
        f.to_parquet(p,index=False)
    context=augment(out,sources,out/'context',anchor_column='lax_schedule_anchor_utc')
    primary=comparisons[comparisons.variant.eq('exit_121W')]
    passing=primary[primary.status.eq('exploratory_segment_comparison')]
    target_timing=current_timing[current_timing.variant.eq('exit_121W')&current_timing.role.eq('target')]
    passing_timing=target_timing.merge(passing[['event_id','flight_key']],on=['event_id','flight_key'],how='inner')
    circle_rows=[]
    for month in ['2026-06','2026-08']:
        path=prior/month/'observed_segment_points.parquet';points=pd.read_parquet(path)
        selected=seg[seg.month.eq(month)&seg.variant.eq('exit_121W')&seg.measurement_candidate_usable]
        wanted=set(selected.association_id.dropna())
        for aid,track in points[points.variant.eq('exit_121W')&points.association_id.isin(wanted)].groupby('association_id'):
            for episode in circle_candidates(track):
                # Do not export/use chord subtraction as a nuisance correction.
                episode.pop('loop_excess_proxy_km',None);episode.pop('endpoint_chord_km',None)
                circle_rows.append(dict(month=month,association_id=aid,**episode,correction_applied=False))
    pd.DataFrame(circle_rows).to_csv(out/'coastal_circle_candidates.csv',index=False)
    summary=dict(status='completed_with_research_gaps',reporting_rows=len(pop),
        candidate_identity_supported_journeys=int(pop.identity_supported.sum()),
        measurable_primary_candidates=int((seg.variant.eq('exit_121W')&seg.status.eq('observed_coastal_segment')&seg.measurement_candidate_usable).sum()),
        scheduled_lax_anchor_missing=int((~pop.lax_schedule_anchor_available).sum()),events=len(events),
        published_planning_windows=int(windows.status.eq('published_plan_interval_available').sum()),
        primary_target_records=len(primary),primary_statuses=primary.status.value_counts().to_dict(),
        primary_distance_screen_passes=len(passing),
        passing_primary_targets_with_segment_clock_overlap=int(passing_timing.measured_segment_overlaps_assigned_plan_clock.fillna(False).sum()),
        all_gate_comparison_records=len(comparisons),all_gate_distance_screen_passes=int(comparisons.status.eq('exploratory_segment_comparison').sum()),
        measured_primary_target_segments_with_clock_overlap=int(target_timing.measured_segment_overlaps_assigned_plan_clock.fillna(False).sum()),
        retained_circle_candidates=len(circle_rows),circling_correction_applied=False,
        weather_pair_endpoint_checks=len(surfaces),complete_surface_pair_endpoint_checks=int(surfaces.surface_evidence_complete.sum()) if len(surfaces) else 0,
        comparison_context=context,new_component_geometries_recovered=len(json.loads((out/'restriction_component_blocks.geojson').read_text())['features']),actual_activation_release_obtained=False,
        physical_identity_reviewed=False,intended_passage_reviewed=False,weather_reviewed=False,traffic_reviewed=False,
        causal_effect_estimated=False,forecast_estimated=False)
    write_json(out/'summary.json',summary)
    helpers=['pacific_lax_clock_review.py','pacific_expanded_review.py','pacific_comparison_context.py',
             'coastal_feasibility.py','circling_analysis.py','review_comparisons.py','memo_tracks.py','build_cohort_candidates.py','memo_common.py']
    write_json(out/'provenance.json',dict(inputs=source_ids,implementation=[identity(Path(__file__).parent/n) for n in helpers],
        original_departure_analysis=str(prior/'index.html'),source_retrieval_complete_for_bounded_title_screen=all(r['status']=='retrieved' for r in manifest['records']),
        scientific_approval=False))
    plot_comparisons(out,comparisons)
    body='<!doctype html><meta charset="utf-8"><title>Expanded Pacific progress</title><style>body{font:16px Arial;max-width:1150px;margin:35px auto;line-height:1.5}img{width:100%}td,th{padding:6px;border:1px solid #ccc}table{border-collapse:collapse}</style><h1>June/August: flight and launch-period review</h1>'
    body+='<p>Four work areas advanced: candidate flight matching, comparable coastal segments, FAA planning records, and fixed three-date comparisons. The original departure-clock analysis remains available. This sensitivity uses the scheduled time at LAX: departure outbound and arrival inbound. Actual delay and observed distance do not assign membership.</p>'
    body+='<img src="planning_window_comparisons.png" alt="All primary distance-screen outcomes and signed descriptive comparisons">'
    body+='<p>These are descriptive coastal-distance comparisons during published FAA mission-plan clocks. The distance screen checks fixed peers and endpoints only. It does not establish complete weather/traffic comparability, a verified intended passage, forced reroutes or launch-caused savings. Planning clocks are not component closure, activation, reopening or liftoff times. A measured segment/clock overlap is not proof of an active restriction encounter.</p>'
    body+='<h2>Actual progress and remaining gaps</h2><pre>'+html.escape(json.dumps(summary,indent=2))+'</pre>'
    body+=f'<p>All {len(pop):,} reporting rows remain. Three nearest same-month weekday controls are fixed before distance inspection, including days with other catalog launches as unresolved context. Missing peers remain missing; dates have equal weight. The fixed 75 km LAX / 121°W gates and 120°W/122°W sensitivity are exploratory measurement gates, not hazard boundaries. No source scopes are stitched and no oceanic gap is filled. Circling is flagged and retained.</p>'
    body+=f'<p>June 1 surveillance remains unavailable. USSF-366 has no matching published planning interval in captured records. New-month component boundary/time blocks and actual activation/release records remain unresolved; see the boundary inventory. The FAA source bundle contains {len(manifest["index_manifest"])} UTC-day index records and {sum(r["status"]=="retrieved" for r in manifest["records"]):,} captured advisories; this bounded title screen does not certify complete applicability or revision history.</p><ul>'
    for name,label in [('fixed_control_comparisons.csv','Every comparison and failure'),('comparison_population_support.csv','Reporting-population support'),('measured_segment_timing.csv','Actual measured-segment timing vs assigned clock'),('original_departure_clock_timing.csv','Original departure-clock timing diagnosis'),('selected_plan_windows.csv','Published planning clocks and source URLs'),('faa_plan_interval_history.csv','All planning revisions'),('restriction_boundary_coverage.csv','Missing component boundary evidence'),('restriction_evidence_requests.csv','Exact unsent restriction requests'),('coastal_circle_candidates.csv','Retained circling intervals'),('context/index.html','Traffic programs and population-retention flags'),('selection_predeclaration.json','Timing-sensitivity rationale'),('provenance.json','Source and code identities')]:
        body+='<li><a href="'+name+'">'+label+'</a></li>'
    body+='</ul><p><a href="../'+prior.name+'/index.html">Original matching, gate map and departure-clock report</a></p>'
    (out/'index.html').write_text(body)
    print(json.dumps(summary,indent=2));return summary


def add_arguments(p):
    """Register CLI arguments for the LAX-clock sensitivity review."""
    p.add_argument('--review',type=Path,required=True)
    p.add_argument('--sources',type=Path,required=True)
    p.add_argument('--notices',type=Path,default=Path('impact_modeling/expanded_notice_sources_2026-11-30'))
    p.add_argument('--out',type=Path,required=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);add_arguments(p);run(p.parse_args())
