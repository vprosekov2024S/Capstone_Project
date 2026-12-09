"""Audit every primary target and its fixed controls; never select by outcome.

This extends the five-case evidence inventory using existing local artifacts.
It does not collect raw data, repair tracks or approve scientific comparisons.
"""
from pathlib import Path
import html
import json

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from memo_common import PACIFIC, fresh_output, identity, is_true, utc, write_json
from memo_tracks import track_metrics
from pacific_expanded_review import safe_fixed_comparison, shift_window
from pacific_evidence_followup import passage_brackets, consecutive_brackets
from pacific_case_validation import geometry_metrics
from pacific_case_sources import SITES, PRESSURES

PRIMARY = 'exit_121W'
MEMBER_KEY = ['event_id', 'window_id', 'flight_key', 'variant']
CELL_COLUMNS = ['analysis_utc', 'site', 'pressure_or_level', 'parameter', 'value']


def attach_segments(members, segments):
    """Join original segment distances and endpoints onto memberships while checking unique source IDs."""
    keys = ['flight_key', 'variant']
    if segments.duplicated(keys).any() or members.duplicated(MEMBER_KEY).any():
        raise ValueError('Ambiguous segment or repeated window membership')
    if members.groupby('association_id').flight_key.nunique().gt(1).any():
        raise ValueError('One source association represents multiple reporting journeys')
    fields = keys + ['association_id', 'distance_km', 'start_utc', 'end_utc',
                     'start_longitude', 'start_latitude', 'end_longitude', 'end_latitude']
    joined = members.merge(segments[fields], on=keys, how='left',
                           validate='many_to_one', suffixes=('', '_measurement'), indicator=True)
    if not joined['_merge'].eq('both').all():
        raise ValueError('A primary membership lacks its original measurement row')
    if not joined.association_id.eq(joined.association_id_measurement).all():
        raise ValueError('Selected source differs from the original membership')
    return joined.drop(columns=['_merge', 'association_id_measurement'])


def fixed_case_design(comparisons, members, calendar, windows, surfaces, retention):
    """Keep missing dates and every metadata peer; repeat the original screen."""
    if comparisons.duplicated(['event_id', 'flight_key']).any():
        raise ValueError('Duplicate primary target comparison')
    if windows.event_id.duplicated().any():
        raise ValueError('Ambiguous selected plan window')
    if surfaces.duplicated(['event_id','target_flight_key','control_window_id','control_flight_key','side']).any():
        raise ValueError('Duplicate endpoint evidence')
    retention_keys = ['event_id','Origin','Dest','pacific_hour','control_window_id']
    if retention.duplicated(retention_keys).any():
        raise ValueError('Duplicate population retention check')
    cases, dates, links = [], [], []
    for original in comparisons.to_dict('records'):
        event, key = original['event_id'], original['flight_key']
        case_id = event + '|' + key
        group = members[members.event_id.eq(event)]
        target = group[group.role.eq('target') & group.flight_key.eq(key)]
        if len(target) != 1:
            raise ValueError('Missing/ambiguous original target')
        t = target.iloc[0]
        selected = calendar[calendar.event_id.eq(event) & calendar.fixed_before_distance.map(is_true)]
        if len(selected) != 3 or selected.candidate_date.nunique() != 3:
            raise ValueError('Exactly three distinct original calendar controls required')
        w = windows[windows.event_id.eq(event)]
        if len(w) != 1 or w.iloc[0].status != 'published_plan_interval_available':
            raise ValueError('Target lacks its selected published plan')
        expected_ids = ['control_' + event + '_' + day for day in selected.candidate_date]
        controls = group[group.role.eq('control')]
        if not set(controls.window_id).issubset(expected_ids):
            raise ValueError('An undeclared control date entered the cohort')
        route = controls[controls.Origin.eq(t.Origin) & controls.Dest.eq(t.Dest)]
        repeated = safe_fixed_comparison(t.to_dict(), route, expected_ids)
        if repeated['status'] != original['status']:
            raise ValueError('Original comparison status does not reproduce')
        if original['status'] == 'exploratory_segment_comparison':
            for col in ['target_distance_km','equal_date_baseline_km','signed_difference_km']:
                if not np.isclose(repeated[col], original[col], atol=1e-8, rtol=0):
                    raise ValueError('Original equal-date distance does not reproduce')
        known = route[route.pacific_hour.eq(t.pacific_hour) & route.aircraft_type.eq(t.aircraft_type)]
        for m in pd.concat([target, known]).to_dict('records'):
            links.append(dict(case_id=case_id, case_flight_key=key,
                              **{c:m[c] for c in MEMBER_KEY + ['association_id','role']}))
        for control in selected.to_dict('records'):
            wid = 'control_' + event + '_' + control['candidate_date']
            a,b = shift_window(w.iloc[0].start_utc, w.iloc[0].end_utc, control['candidate_date'])
            all_rows = controls[controls.window_id.eq(wid)]
            if len(all_rows) and (not all_rows.window_start_utc.eq(a).all() or not all_rows.window_end_utc.eq(b).all()):
                raise ValueError('Control clock changed from original equal-duration design')
            peers = known[known.window_id.eq(wid)]
            usable = peers.status.eq('observed_coastal_segment') & peers.measurement_candidate_usable
            s = surfaces[surfaces.event_id.eq(event) & surfaces.target_flight_key.eq(key) &
                         surfaces.control_window_id.eq(wid) & surfaces.control_flight_key.isin(peers.flight_key)]
            expected_surface = {(p,side) for p in peers.flight_key for side in ['origin','destination']}
            available_surface = set(zip(s.control_flight_key,s.side))
            complete = bool(len(peers) and available_surface == expected_surface and
                            s.surface_evidence_complete.map(is_true).all())
            r = retention[retention.event_id.eq(event) & retention.Origin.eq(t.Origin) &
                retention.Dest.eq(t.Dest) & retention.pacific_hour.eq(t.pacific_hour) & retention.control_window_id.eq(wid)]
            retention_complete = bool(len(r)==1 and is_true(r.iloc[0].all_fixed_window_strata_present)
                                      and pd.notna(r.iloc[0].absolute_retention_difference))
            unknown = route[route.window_id.eq(wid) & route.pacific_hour.eq(t.pacific_hour) &
                            route.aircraft_type.isna()]
            dates.append(dict(case_id=case_id,event_id=event,flight_key=key,control_window_id=wid,
                control_pacific_date=control['candidate_date'],start_utc=a,end_utc=b,
                known_metadata_peer_rows=len(peers),measurable_peer_rows=int(usable.sum()),
                missing_fixed_peer=len(peers)==0,unknown_aircraft_route_hour_rows=len(unknown),
                expected_endpoint_checks=2*len(peers),captured_endpoint_checks=len(s),
                all_peer_endpoint_surface_evidence_complete=complete if len(peers) else None,
                all_peer_surface_pattern=bool(complete and s.surface_pattern_candidate.map(is_true).all()) if len(peers) else None,
                retention_evidence_available=retention_complete,
                retention_difference=r.iloc[0].absolute_retention_difference if len(r) else None,
                retention_20pp_flag=r.iloc[0].above_exploratory_20pp_flag if len(r) else None,
                other_catalog_launch_on_control_date=is_true(control['other_completed_catalog_launch']),
                comparison_approved=False))
        cases.append(dict(case_id=case_id,**original,original_status_reproduced=True,
            fixed_control_dates=3,known_control_peer_memberships=len(known),
            target_segment_status=t.status,target_measurement_candidate_usable=bool(t.measurement_candidate_usable)))
    return pd.DataFrame(cases),pd.DataFrame(dates),pd.DataFrame(links)


def complete_wind_cycles(samples):
    """Availability only: all original fixed wind cells, never weather approval."""
    required = {(site,level,parameter) for site,_,_ in SITES
                for level in PRESSURES for parameter in ['UGRD','VGRD']}
    good = set()
    for cycle,frame in samples.groupby('analysis_utc'):
        f=frame[frame.parameter.isin(['UGRD','VGRD'])].copy()
        f['pressure_or_level']=pd.to_numeric(f.pressure_or_level,errors='coerce')
        if f.duplicated(['site','pressure_or_level','parameter']).any():
            raise ValueError('Duplicate cached model cells')
        cells={(r.site,int(r.pressure_or_level),r.parameter) for r in f.itertuples() if pd.notna(r.value) and np.isfinite(r.value)}
        if required <= cells:
            good.add(utc(cycle))
    return good


def member_evidence(members, tracks, features, complete_cycles, warning_days, raw_associations):
    """Audit the full window membership population independently of distance sign."""
    cache, rows, passages = {}, [], []
    for m in members.to_dict('records'):
        aid=m['association_id']
        if aid not in cache:
            base=dict(coastal_segment_measurable=False,clip_qc_status='original_segment_unavailable',
                measured_start_utc=None,measured_end_utc=None,required_wind_cycles='',
                cached_wind_cycles_complete=None,limited_warning_queries_available=None,
                recovered_component_blocks_in_coastal_clock=None,recovered_component_hit_links=None,
                positional_literal_rows_available=aid in raw_associations,
                calibrated_position_accuracy_verified=False,actual_activation_verified=False,
                complete_footprint_or_revision_history=False)
            frames=tracks.get(aid)
            hits=[]
            if m['status']=='observed_coastal_segment' and m['measurement_candidate_usable']:
                if frames is None:
                    base['clip_qc_status']='expected_clip_missing_unassessed'
                elif not track_metrics(frames)['track_quality_ok']:
                    base['clip_qc_status']='clip_failed_original_QC_unassessed'
                else:
                    metric=geometry_metrics(frames)
                    if not np.isclose(metric['distance_km'],m['distance_km'],atol=1e-8,rtol=0):
                        raise ValueError('Selected observed distance does not reproduce')
                    a,b=utc(metric['start_utc']),utc(metric['end_utc'])
                    midpoint=a+(b-a)/2
                    cycles=sorted({midpoint.floor('6h'),midpoint.ceil('6h')})
                    days={d.strftime('%Y-%m-%d') for d in pd.date_range(a.normalize(),(b-pd.Timedelta(nanoseconds=1)).normalize(),freq='D')}
                    base.update(coastal_segment_measurable=True,clip_qc_status='original_clip_QC_and_distance_reproduced',
                        measured_start_utc=a,measured_end_utc=b,required_wind_cycles=';'.join(c.isoformat() for c in cycles),
                        cached_wind_cycles_complete=all(c in complete_cycles for c in cycles),
                        limited_warning_queries_available=all((day,product) in warning_days for day in days for product in ['cwas','sigmets']))
                    active=[f for f in features if utc(f['properties']['start_utc'])<b and utc(f['properties']['end_utc'])>a]
                    base['recovered_component_blocks_in_coastal_clock']=len(active)
                    link_count=0
                    for feature in active:
                        links,status=passage_brackets(frames,feature)
                        if status!='accepted_links_screened':
                            raise ValueError('Accepted source became unassessed during component screen')
                        link_count+=len(links)
                        for bracket in consecutive_brackets(links):
                            p=feature['properties']
                            hits.append(dict(**bracket,component_window_id=p['window_id'],notice_id=p['notice_id'],
                                mission=p['mission'],area=p['area'],vertical_text=p['vertical_text'],
                                published_start_utc=p['start_utc'],published_end_utc=p['end_utc'],source_urls=p['source_urls']))
                    # No recovered component time block means unassessed coverage,
                    # not a zero-exposure observation.
                    base['recovered_component_hit_links']=link_count if active else None
            cache[aid]=(base,hits)
        evidence,hits=cache[aid]
        rows.append(dict(**m,**evidence))
        for hit in hits:
            passages.append(dict(**{k:m[k] for k in MEMBER_KEY+['association_id','role']},**hit,
                exact_entry_exit_times=False,actual_activation_verified=False,request_sent=False))
    return pd.DataFrame(rows),pd.DataFrame(passages)


def enrich_cases(cases, dates, links, evidence):
    """Aggregate member-level coastal, weather, surface, retention, and polygon-hit flags onto primary cases."""
    if evidence.duplicated(MEMBER_KEY).any():
        raise ValueError('Duplicate evidence membership')
    joined=links.merge(evidence,on=MEMBER_KEY+['association_id','role'],how='left',validate='many_to_one',indicator=True)
    if not joined['_merge'].eq('both').all():
        raise ValueError('A fixed case member lost its evidence row')
    records=[]
    for case in cases.to_dict('records'):
        group=joined[joined.case_id.eq(case['case_id'])]
        target=group[group.role.eq('target')].iloc[0]
        peers=group[group.role.eq('control')]
        d=dates[dates.case_id.eq(case['case_id'])]
        all_peers=not d.missing_fixed_peer.any()
        records.append(dict(case,target_coastal_segment_measurable=bool(target.coastal_segment_measurable),
            control_dates_with_known_peers=int(d.known_metadata_peer_rows.gt(0).sum()),
            missing_control_dates=int(d.missing_fixed_peer.sum()),
            all_fixed_members_coastal_segments_measurable=bool(all_peers and group.coastal_segment_measurable.all()),
            all_fixed_peer_surface_evidence_complete=bool(all_peers and d.all_peer_endpoint_surface_evidence_complete.map(is_true).all()),
            all_fixed_peer_surface_pattern=bool(all_peers and d.all_peer_surface_pattern.map(is_true).all()),
            retention_flags=int(d.retention_20pp_flag.map(is_true).sum()),
            retention_records_missing=int((~d.retention_evidence_available).sum()),
            control_dates_with_other_catalog_launch=int(d.other_catalog_launch_on_control_date.sum()),
            memberships_with_published_polygon_hits=int(group.recovered_component_hit_links.fillna(0).gt(0).sum()),
            all_fixed_members_cached_wind_cycles=bool(all_peers and group.cached_wind_cycles_complete.map(is_true).all()),
            all_fixed_members_limited_warning_queries=bool(all_peers and group.limited_warning_queries_available.map(is_true).all()),
            all_fixed_members_literal_accuracy_rows=bool(all_peers and group.positional_literal_rows_available.all()),
            actual_activation_verified=False,physical_identity_reviewed=False,intended_passage_reviewed=False,
            weather_reviewed=False,traffic_reviewed=False,calibrated_position_accuracy_verified=False,
            comparison_approved=False))
    return pd.DataFrame(records),joined.drop(columns='_merge')


def run(args):
    """Run the June/August primary cohort audit across all 223 target records and fixed control-date slots."""
    review,tracks_root,boundaries,sources=args.review.resolve(),args.tracks.resolve(),args.boundaries.resolve(),args.case_sources.resolve()
    inputs=[review/name for name in ['fixed_control_comparisons.csv','planning_window_memberships.parquet',
        'all_calendar_control_candidates.csv','selected_plan_windows.csv','fixed_peer_surface_comparisons.csv',
        'context/retention_comparison_flags.csv']]
    inputs += [review/month/'journey_segments.parquet' for month in ['2026-06','2026-08']]
    point_paths=[tracks_root/month/'observed_segment_points.parquet' for month in ['2026-06','2026-08']]
    extra=[boundaries/'published_component_blocks.geojson',sources/'sources/gfs_samples.csv',
           sources/'sources/weather_advisory_manifest.json',sources/'raw_accuracy/literal_accuracy_fields.csv']
    out=fresh_output(args.out,[*inputs,*point_paths,*extra])
    comparisons=pd.read_csv(inputs[0]);comparisons=comparisons[comparisons.variant.eq(PRIMARY)].copy()
    members=pd.read_parquet(inputs[1]);members=members[members.variant.eq(PRIMARY)].copy()
    segments=pd.concat([pd.read_parquet(p) for p in inputs[6:]],ignore_index=True)
    segments=segments[segments.variant.eq(PRIMARY)]
    enriched=attach_segments(members,segments)
    cases,dates,case_links=fixed_case_design(comparisons,enriched,pd.read_csv(inputs[2]),pd.read_csv(inputs[3]),
        pd.read_csv(inputs[4]),pd.read_csv(inputs[5]))
    wanted=set(members.loc[members.status.eq('observed_coastal_segment')&members.measurement_candidate_usable,'association_id'])
    point_frames=[]
    for path in point_paths:
        schema=pq.read_schema(path)
        if not {'association_id','variant','timestamp_utc','longitude','latitude','category'}<=set(schema.names):
            raise ValueError('Canonical observed clips required')
        point_frames.append(pd.read_parquet(path,filters=[('variant','=',PRIMARY),('association_id','in',sorted(wanted))]))
    points=pd.concat(point_frames,ignore_index=True)
    # Identical replicated points may not be silently pooled across input files.
    if points.duplicated(['association_id','variant','timestamp_utc']).any():
        raise ValueError('Repeated or conflicting source points require review')
    tracks={aid:f for aid,f in points.groupby('association_id')}
    features=json.loads(extra[0].read_text())['features']
    samples=pd.read_csv(extra[1]);complete_cycles=complete_wind_cycles(samples)
    weather=json.loads(extra[2].read_text())
    warning_days={(r['day'],r['product']) for r in weather if r['status']=='retrieved'}
    raw=pd.read_csv(extra[3]);raw_ids=set(raw.association_id)
    evidence,passages=member_evidence(enriched,tracks,features,complete_cycles,warning_days,raw_ids)
    cohort,linked=enrich_cases(cases,dates,case_links,evidence)
    cohort.to_csv(out/'all_primary_case_evidence.csv',index=False)
    dates.to_csv(out/'all_fixed_control_dates.csv',index=False)
    evidence.to_parquet(out/'all_primary_membership_evidence.parquet',index=False)
    evidence.to_csv(out/'all_primary_membership_evidence.csv',index=False)
    linked.to_csv(out/'case_member_evidence.csv',index=False)
    passages.to_csv(out/'published_polygon_passage_requests.csv',index=False)
    passage_keys=['flight_key','association_id','component_window_id','request_start_utc','request_end_utc']
    if len(passages):
        distinct=passages.drop_duplicates(passage_keys).copy()
        distinct['original_window_memberships']=[int(passages[passage_keys].eq(r[passage_keys]).all(axis=1).sum())
                                               for _,r in distinct.iterrows()]
    else:
        distinct=passages.copy()
    distinct.to_csv(out/'distinct_published_passage_requests.csv',index=False)
    inventory=pd.read_csv(inputs[3])
    inventory['primary_target_records']=[int(comparisons.event_id.eq(e).sum()) for e in inventory.event_id]
    inventory['absence_of_targets_is_zero_impact']=False
    inventory.to_csv(out/'all_mission_inventory.csv',index=False)
    requests=[]
    for r in cohort.to_dict('records'):
        gaps=[]
        if not r['target_coastal_segment_measurable']:gaps.append('Target coastal source/gate coverage or identity')
        if r['missing_control_dates']:gaps.append('Original fixed-date route/aircraft/hour peer coverage')
        if not r['all_fixed_members_coastal_segments_measurable']:gaps.append('Contiguous selected target/control coastal segments')
        if r['status']=='endpoint_review_required':gaps.append('Independent crossing-point/endpoint compatibility')
        if not r['all_fixed_peer_surface_evidence_complete']:gaps.append('Missing endpoint surface observations')
        elif not r['all_fixed_peer_surface_pattern']:gaps.append('Endpoint surface pattern differs; investigate, not automatic exclusion')
        if r['retention_flags'] or r['retention_records_missing']:gaps.append('Reporting-population retention/source-selection review')
        if not r['all_fixed_members_cached_wind_cycles']:gaps.append('Missing fixed-date coastal/oceanic modeled wind context')
        if not r['all_fixed_members_limited_warning_queries']:gaps.append('Missing bounded SIGMET/CWA issuance queries')
        gaps += ['Authenticated original component notices, amendments/attempts and actual activation/release',
                 'Calibrated source accuracy, physical identity and independent intended passage',
                 'Complete en-route weather and applicable traffic/advisory revision review']
        requests.append(dict(case_id=r['case_id'],event_id=r['event_id'],flight_key=r['flight_key'],
            original_status=r['status'],remaining_evidence='; '.join(gaps),request_sent=False,comparison_approved=False))
    pd.DataFrame(requests).to_csv(out/'remaining_evidence_requests.csv',index=False)
    summary=dict(status='completed_with_research_gaps',primary_target_records=len(cohort),
        primary_original_statuses=cohort.status.value_counts().to_dict(),fixed_control_date_records=len(dates),
        original_primary_memberships=len(evidence),distinct_reporting_journey_keys=evidence.flight_key.nunique(),
        measurable_target_memberships=int(evidence.loc[evidence.role.eq('target'),'coastal_segment_measurable'].sum()),
        measurable_control_memberships=int(evidence.loc[evidence.role.eq('control'),'coastal_segment_measurable'].sum()),
        distinct_measurable_source_associations=evidence.loc[evidence.coastal_segment_measurable,'association_id'].nunique(),
        cases_with_all_three_fixed_peer_dates=int(cohort.missing_control_dates.eq(0).sum()),
        cases_with_all_members_measurable=int(cohort.all_fixed_members_coastal_segments_measurable.sum()),
        cases_with_complete_peer_endpoint_surface=int(cohort.all_fixed_peer_surface_evidence_complete.sum()),
        cases_with_surface_pattern=int(cohort.all_fixed_peer_surface_pattern.sum()),
        distance_screen_cases_with_complete_surface=int(cohort.loc[cohort.status.eq('exploratory_segment_comparison'),'all_fixed_peer_surface_evidence_complete'].sum()),
        distance_screen_cases_with_surface_pattern=int(cohort.loc[cohort.status.eq('exploratory_segment_comparison'),'all_fixed_peer_surface_pattern'].sum()),
        cases_with_cached_wind_context=int(cohort.all_fixed_members_cached_wind_cycles.sum()),
        cases_with_limited_warning_queries=int(cohort.all_fixed_members_limited_warning_queries.sum()),
        memberships_with_published_polygon_hits=int(evidence.recovered_component_hit_links.fillna(0).gt(0).sum()),
        distinct_candidate_journeys_with_published_polygon_hits=evidence.loc[evidence.recovered_component_hit_links.fillna(0).gt(0),'flight_key'].nunique(),
        distinct_component_passage_requests=len(distinct),
        missions_in_inventory=len(inventory),missions_without_primary_target_records=int(inventory.primary_target_records.eq(0).sum()),
        original_comparisons_reproduced=True,controls_replaced=False,track_points_repaired=False,
        scientific_flags_promoted=False,actual_activation_release_obtained=False,causal_effect_estimated=False)
    write_json(out/'summary.json',summary)
    write_json(out/'provenance.json',dict(inputs=[identity(p) for p in [*inputs,*point_paths,*extra]],
        implementation=[identity(Path(__file__)),*[identity(Path(__file__).with_name(n)) for n in [
            'pacific_evidence_followup.py','pacific_expanded_review.py','coastal_feasibility.py',
            'pacific_case_validation.py','pacific_case_sources.py','memo_tracks.py','published_window_analysis.py','memo_common.py']]],
        source_selection='Original selected association and 75km/121W coastal gates; no source reselection or stitching',
        fixed_controls='Original three calendar dates; equal-date weights; every known aircraft/hour peer retained',
        time_basis='Published mission plans / third-party component notice validity, never actual activation',
        raw_surveillance_files_read=False,network_access=False,request_sent=False))
    report(out,summary,cohort)
    print(json.dumps(summary,indent=2))
    return summary


def report(out,summary,cohort):
    """Plot cohort status counts and write the HTML audit summary for all primary comparisons."""
    import matplotlib.pyplot as plt
    labels={'missing_target_or_fixed_peer_segment':'Target or control segment missing',
        'missing_fixed_aircraft_hour_control':'Fixed control peers missing',
        'endpoint_review_required':'Gate crossing points differ',
        'exploratory_segment_comparison':'Distance screens pass',
        'target_identity_clock_or_route_unresolved':'Target identity/metadata unresolved'}
    counts=cohort.status.value_counts()
    fig,ax=plt.subplots(figsize=(10,4.5))
    ax.barh([labels.get(k,k) for k in counts.index],counts.values,color=['#687f94' if k!='exploratory_segment_comparison' else '#bc793d' for k in counts.index])
    for i,count in enumerate(counts.values):ax.text(count+.7,i,str(count),va='center')
    ax.invert_yaxis();ax.set_xlim(0,max(counts.values)*1.18)
    ax.set_xlabel('Target/window records (each counted once)');ax.set_title('All '+str(len(cohort))+' original primary comparisons')
    ax.spines[['top','right']].set_visible(False)
    fig.text(.5,.015,'These are data and comparison screens. No verified launch effect has been estimated.',ha='center',fontsize=9)
    fig.tight_layout(rect=(0,.04,1,1));fig.savefig(out/'cohort_status.png',dpi=160);plt.close(fig)
    body='<!doctype html><meta charset="utf-8"><title>Full Pacific cohort evidence audit</title><style>body{font:17px system-ui;max-width:1050px;margin:40px auto;padding:0 20px}img{width:100%}table{border-collapse:collapse}td,th{border:1px solid #ddd;padding:8px}</style>'
    body+='<h1>Evidence audit: all primary comparisons</h1><p>Every original June/August primary target/window record is retained. July is the existing separate study; this audit does not claim a completed three-month impact analysis.</p><img src="cohort_status.png" alt="Original comparison status counts">'
    body+='<h2>What is now checked?</h2><p>'+str(summary['primary_target_records'])+' target/window records; '+str(summary['fixed_control_date_records'])+' explicitly retained control-date slots; '+str(summary['original_primary_memberships'])+' original window memberships representing '+str(summary['distinct_reporting_journey_keys'])+' reporting-journey keys. Reused memberships are not extra physical flights. Original comparison statuses and available equally weighted date differences reproduce.</p>'
    metrics=[('Targets with measurable coastal segments',summary['measurable_target_memberships']),
        ('Cases with peers on all three fixed dates',summary['cases_with_all_three_fixed_peer_dates']),
        ('Cases with all target/control coastal segments measurable',summary['cases_with_all_members_measurable']),
        ('Cases with complete peer endpoint surface samples',summary['cases_with_complete_peer_endpoint_surface']),
        ('Cases passing the exploratory surface pattern',summary['cases_with_surface_pattern']),
        ('Cases with all required cached modeled wind cycles',summary['cases_with_cached_wind_context']),
        ('Cases with limited warning queries on every member coast date',summary['cases_with_limited_warning_queries'])]
    body+=pd.DataFrame(metrics,columns=['Evidence screen (overlapping, not a funnel)','Records']).to_html(index=False)
    body+='<p>These checks overlap and do not certify comparable en-route conditions. Surface weather alone is insufficient. Cached wind products are modeled context. Warning-query availability does not establish clear weather, full coverage or complete cancellation history.</p>'
    body+='<p>Among the five cases passing the distance/endpoint screens, '+str(summary['distance_screen_cases_with_complete_surface'])+' have complete peer surface samples and '+str(summary['distance_screen_cases_with_surface_pattern'])+' passes the exploratory surface pattern. The broader surface counts do not create additional distance-eligible cases.</p>'
    body+='<h2>Published polygons: partial coverage</h2><p>'+str(summary['memberships_with_published_polygon_hits'])+' window memberships / '+str(summary['distinct_candidate_journeys_with_published_polygon_hits'])+' distinct candidate journeys have accepted links intersecting recovered published component polygons and validity. These are not verified active encounters or affected-flight counts. Missing component records, absent hits and missing tracks are not zero impact. Source-link brackets are requests, not exact entry/exit times.</p>'
    body+='<h2>What remains?</h2><p>No case is scientifically approved. Original notice authentication and actual activation/release, physical identity, independent passage anchors, calibrated position accuracy, en-route weather and applicable traffic revisions still need evidence. The original controls, gates, QC and track points remain unchanged. Missing peers have explicit date slots; no control is silently replaced.</p>'
    for name,label in [('all_primary_case_evidence.csv','All target records and evidence checks'),('all_fixed_control_dates.csv','Every fixed control-date slot, including missing peers'),('all_primary_membership_evidence.csv','Every original target/control window membership'),('case_member_evidence.csv','Exact target-to-peer membership links'),('all_mission_inventory.csv','All missions, including ones without target records'),('distinct_published_passage_requests.csv','Distinct component passage requests (unsent)'),('published_polygon_passage_requests.csv','All passage memberships, including reuse'),('remaining_evidence_requests.csv','Specific remaining requests for every target'),('summary.json','Counts and limitations'),('provenance.json','Inputs and code')]:
        body+='<p><a href="'+name+'">'+html.escape(label)+'</a></p>'
    (out/'index.html').write_text(body)


def add_arguments(parser):
    """Register CLI arguments for the full Pacific cohort evidence audit."""
    for name in ['review','tracks','boundaries','case-sources','out']:
        parser.add_argument('--'+name,type=Path,required=True)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__);add_arguments(parser);run(parser.parse_args())
