"""Run all four coastal follow-ups without changing scientific evidence gates."""
import argparse
import html
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from shapely.geometry import LineString,shape,box,mapping

from build_cohort_candidates import airport_lookup
from coastal_evidence_checks import corroboration,advisory_review,wind_context,recompute_distances,common_coastal_anchors,observed_links_in_window,observed_published_passage
from historical_navigation import build_navigation
from memo_common import fresh_output,identity,write_json


def overlapping_components(features,start,end):
    """Return published restriction features overlapping the [start, end) UTC interval."""
    start,end=pd.Timestamp(start),pd.Timestamp(end)
    if end<=start:raise ValueError('Positive study interval required')
    # Half-open [start, end) overlap check: block starts before end and ends after start.
    return [f for f in features if pd.Timestamp(f['properties']['start_utc'])<end and pd.Timestamp(f['properties']['end_utc'])>start]


def checked_identity(item):
    """Verify a captured source file's SHA-256 hash matches its recorded manifest entry."""
    current=identity(Path(item.get('path',item.get('identity',{}).get('path'))))
    expected=item.get('sha256',item.get('identity',{}).get('sha256'))
    if expected and current['sha256']!=expected:raise ValueError('Captured source content changed: '+current['path'])
    return current


def validate_weather_snapshot(root,samples,out):
    """Re-decode preserved byte ranges with current time/level/lead checks."""
    from coastal_gfs import decode
    manifest=json.loads((root/'source_manifest.json').read_text());rows=[];checks=[]
    import re
    for record in manifest['records']:
        if record.get('status')!='retrieved' or 'range' not in record:continue
        match=re.search(r'gfs\.(\d{8})/(\d{2})/',record['url'])
        if not match:raise ValueError('Unknown archived weather URL layout')
        day,hour=match.groups();r=record['range'];chunk=decode(Path(record['path']),day,hour,r['parameters'],r['level'])
        rows.extend(chunk);checks.append(dict(path=record['path'],day_utc=day,cycle_hour_utc=hour,level=r['level'],parameters=';'.join(r['parameters']),
            decoded_samples=len(chunk),time_level_and_zero_lead_checked=True))
    keys=['day_utc','cycle_hour_utc','site','parameter','pressure_or_level']
    decoded=pd.DataFrame(rows,columns=samples.columns)
    def normalize(frame):
        """Coerce key columns to numeric, enforce uniqueness, and sort by cell index."""
        frame=frame.copy()
        for key in ['day_utc','cycle_hour_utc','pressure_or_level']:frame[key]=pd.to_numeric(frame[key],errors='raise')
        if frame.duplicated(keys).any():raise ValueError('Duplicate weather cell identity')
        return frame.set_index(keys).sort_index()
    a,b=normalize(samples),normalize(decoded)
    if not a.index.equals(b.index):raise ValueError('Weather cell identities differ from captured GRIB chunks')
    for field in ['value','grid_latitude','grid_longitude','grid_distance_km','requested_latitude','requested_longitude']:
        if not np.allclose(a[field],b[field],equal_nan=True,rtol=0,atol=1e-7):raise ValueError('Weather decoded field mismatch: '+field)
    for field in ['units','level_type']:
        if not a[field].equals(b[field]):raise ValueError('Weather unit/level metadata mismatch')
    if not pd.to_datetime(a.analysis_utc,utc=True).equals(pd.to_datetime(b.analysis_utc,utc=True)):
        raise ValueError('Weather analysis validity timestamp mismatch')
    # Reject any pre-marked approval flag; f000 model output cannot establish weather clearance.
    if samples.weather_reviewed.map(__import__('memo_common').is_true).any():raise ValueError('Model collection cannot establish weather review')
    pd.DataFrame(checks).to_csv(out/'gfs_decode_validation.csv',index=False)
    return len(checks)


def run(args):
    """Execute the integrated four-part coastal study follow-up and write report outputs."""
    root=Path(__file__).resolve().parents[1]
    inputs=[args.coastal/'national_window_population.csv',args.coastal/'fixed_windows.csv',args.coastal/'national_observed_points.parquet',
        args.coastal/'all_source_alternatives.csv',args.coastal/'missing_coastal_track_requests.csv',args.coastal/'segment_scope_audit.csv',
        args.coastal/'provenance.json',args.plans/'route_snapshots.csv',args.plans/'flight_window_timing.csv',
        args.evidence/'summary.json',args.evidence/'flight_endpoint_surface_samples.csv',args.land]
    state_path=args.run/'pipeline_state.json';state=json.loads(state_path.read_text());inputs.append(state_path)
    catalog=Path(state['stages']['restrictions']['artifact'])/'restriction_windows.geojson';inputs.append(catalog)
    coastal_provenance=json.loads((args.coastal/'provenance.json').read_text())
    airport_path=next(Path(r['path']) for r in coastal_provenance['inputs'] if Path(r['path']).name=='airports.parquet');inputs.append(airport_path)
    out=fresh_output(args.out,inputs)
    if args.collect:
        from coastal_sources import acquire
        from coastal_advisory_sources import run as collect_advisories
        from coastal_gfs import run as collect_gfs
        args.sources=out/'collected_navigation';acquire(SimpleNamespace(out=args.sources))
        args.advisories=out/'collected_advisories';collect_advisories(SimpleNamespace(out=args.advisories))
        args.gfs=out/'collected_gfs';collect_gfs(SimpleNamespace(out=args.gfs))
    source_identities=[]
    for source in [args.sources,args.advisories,args.gfs]:
        path=source/'source_manifest.json';inputs.append(path);record=json.loads(path.read_text())
        for r in record['records']:
            if r.get('status')=='unavailable':continue
            source_identities.append(checked_identity(r))
    inputs.append(args.gfs/'gfs_fixed_site_samples.csv')
    population=pd.read_csv(inputs[0]);windows=pd.read_csv(inputs[1])
    if len(population)!=16 or population.flight_key.duplicated().any():raise ValueError('Original sixteen-journey population required')
    if not {'flight_id','timestamp_utc','longitude','latitude','category'}<=set(pq.read_schema(inputs[2]).names):raise ValueError('Unexpected scoped point schema')
    points=pd.read_parquet(inputs[2]);points['timestamp_utc']=pd.to_datetime(points.timestamp_utc,utc=True)
    surface_summary=json.loads((args.evidence/'summary.json').read_text())
    surface=pd.read_csv(args.evidence/'flight_endpoint_surface_samples.csv')
    if len(surface)!=32 or set(surface.flight_key)!=set(population.flight_key) or surface.duplicated(['flight_key','station']).any():
        raise ValueError('Original sixteen-journey endpoint weather population changed')
    surface.to_csv(out/'endpoint_surface_samples.csv',index=False)
    cases,features,tokens=build_navigation(args.plans,args.sources,out)
    anchors=common_coastal_anchors(cases,tokens,population,windows);anchors.to_csv(out/'common_coastal_anchor_screen.csv',index=False)
    alternatives=pd.read_csv(inputs[3]);requests=pd.read_csv(inputs[4])
    cor,candidate_points=corroboration(requests,alternatives,points)
    cor.to_csv(out/'source_corroboration_availability.csv',index=False);candidate_points.to_csv(out/'contemporaneous_alternative_points.csv',index=False)
    captures,facts=advisory_review(args.advisories,windows,out)
    gfs=pd.read_csv(args.gfs/'gfs_fixed_site_samples.csv');checked_chunks=validate_weather_snapshot(args.gfs,gfs,out)
    winds=wind_context(gfs);winds.to_csv(out/'fixed_date_wind_context.csv',index=False)
    gfs.to_csv(out/'gfs_fixed_site_samples.csv',index=False)
    origin_record=airport_lookup(pd.read_parquet(airport_path))['LAX'];origin=(origin_record['lon'],origin_record['lat'])
    measurements,comparisons,endpoints=recompute_distances(population,windows,points,origin)
    measurements.to_csv(out/'observed_segment_measurements.csv',index=False);comparisons.to_csv(out/'fixed_date_distance_comparisons.csv',index=False)
    endpoints.to_csv(out/'endpoint_separations.csv',index=False)
    original=pd.read_csv(args.coastal/'segment_scope_audit.csv')
    verification=measurements.merge(original[['flight_key','variant','status','distance_km']],on=['flight_key','variant'],suffixes=('','_previous'),validate='one_to_one')
    if not verification.status.eq(verification.status_previous).all() or not np.allclose(verification.distance_km,verification.distance_km_previous,equal_nan=True,rtol=0,atol=1e-6):
        raise ValueError('Recomputed original segment results changed; inspect this new run before interpretation')
    blocks=json.loads(catalog.read_text())['features'];write_json(out/'published_component_blocks.geojson',dict(type='FeatureCollection',features=blocks))
    passage,passage_links=observed_published_passage(population,windows,points,blocks)
    passage.to_csv(out/'observed_published_passage_memberships.csv',index=False)
    passage_links.to_csv(out/'observed_published_intersecting_links.csv',index=False)
    interactions=[];window_rows=[];timing=pd.read_csv(args.plans/'flight_window_timing.csv')
    for w in windows.itertuples():
        active=overlapping_components(blocks,w.start_utc,w.end_utc)
        window_rows.append(dict(window_id=w.window_id,kind=w.kind,start_utc=w.start_utc,end_utc=w.end_utc,
            overlapping_published_component_blocks=len(active),source_window_ids=';'.join(f['properties']['window_id'] for f in active),
            restriction_coverage_complete=False,actual_activation_verified=False))
        for c in [c for c in cases if c['window_id']==w.window_id]:
            legs=[f for f in features if f['properties']['case_id']==c['case_id']]
            for f in active:
                intersects=any(LineString(l['geometry']['coordinates']).intersects(shape(f['geometry'])) for l in legs)
                interactions.append(dict(case_id=c['case_id'],flight_key=c['flight_key'],snapshot_basis=c['snapshot_basis'],
                    component_window_id=f['properties']['window_id'],published_start_utc=f['properties']['start_utc'],published_end_utc=f['properties']['end_utc'],
                    mapped_partial_plan_horizontal_intersection=intersects,route_passage_time_known=False,geometry_complete=False,
                    actual_activation_verified=False,affected_flight_verified=False))
    pd.DataFrame(window_rows).to_csv(out/'study_clock_component_context.csv',index=False)
    pd.DataFrame(interactions).to_csv(out/'recorded_plan_horizontal_interactions.csv',index=False)
    flight_context=[]
    for r in timing.itertuples():
        if pd.isna(r.derived_wheels_off_utc) or pd.isna(r.derived_wheels_on_utc):continue
        for f in overlapping_components(blocks,r.derived_wheels_off_utc,r.derived_wheels_on_utc):
            p=f['properties'];flight_context.append(dict(flight_key=r.flight_key,role=r.role,component_window_id=p['window_id'],launch_name=p['launch_name'],
                published_start_utc=p['start_utc'],published_end_utc=p['end_utc'],scope_basis='BTS-derived whole-airborne temporal overlap only',
                spatial_or_altitude_applicability_reviewed=False,actual_exposure_verified=False))
    pd.DataFrame(flight_context,columns=['flight_key','role','component_window_id','launch_name','published_start_utc','published_end_utc','scope_basis','spatial_or_altitude_applicability_reviewed','actual_exposure_verified']).to_csv(out/'whole_airborne_published_window_context.csv',index=False)
    source_requests=cor[['flight_key','association_id','prefix_end_utc','rejected_next_utc']].copy()
    source_requests['request']='Obtain independently time-stamped positions and accuracy/identity metadata around preserved pairs; IFF 2.15 numeric status/source handoff definitions. Same-provider duplicate scopes do not establish independence.'
    source_requests['sent']=False;source_requests.to_csv(out/'unsent_source_requests.csv',index=False)
    source_paths=[args.sources/'raw/nasr'/cycle/(group+'.zip') for cycle in ['2026-06-11','2026-07-09'] for group in ['FIX','NAV','AWY','DP','STAR','APT']]
    inputs.extend(source_paths)
    summary=dict(status='completed_with_research_gaps',retained_target_journeys=int(population.role.eq('target').sum()),
        retained_control_journeys=int(population.role.eq('control').sum()),fixed_control_dates=3,
        navigation_cycles=['2026-06-11','2026-07-09'],route_snapshot_cases=len(cases),mapped_partial_planned_legs=len(features),
        rejected_navigation_member_snapshots=int(pd.read_csv(out/'navigation_source_date_audit.csv').status.str.startswith('rejected').sum()),
        target_journeys_with_published_accepted_link_intersection=int((passage.role.eq('target')&passage.observed_component_intersection.eq(True)).sum()),
        target_journeys_partially_screened=int((passage.role.eq('target')&passage.status.eq('partial_observed_links_screened')).sum()),
        target_journeys_without_accepted_clock_links=int((passage.role.eq('target')&passage.status.eq('no_accepted_links_in_study_clock')).sum()),
        resolved_coordinate_token_instances=sum(p['longitude'] is not None for p in tokens),
        ambiguous_token_instances=sum(p['status']=='ambiguous_navigation_id' for p in tokens),
        source_jump_cases=len(cor),jump_cases_with_contemporaneous_alternative_points=int(cor.contemporaneous_alternative_points.gt(0).sum()),
        source_repairs_supported=0,advisory_captures=len(captures),advisory_captures_with_raw_text=int(captures.raw_text_available.sum()),
        advisory_context_facts=len(facts),gfs_model_cell_samples=len(gfs),gfs_chunks_redecoded=checked_chunks,fixed_site_wind_comparisons=len(winds),
        endpoint_surface_samples=len(surface),complete_endpoint_surface_samples=surface_summary['complete_endpoint_samples'],
        fixed_flight_pairs_complete_at_both_surface_endpoints=surface_summary['pairs_complete_at_both_endpoints'],
        control_journeys_with_whole_airborne_published_window_overlap=len({r['flight_key'] for r in flight_context if r['role']=='control'}),
        wind_comparisons_with_all_fixed_dates=int(winds.all_fixed_dates_available.sum()),
        recomputed_segment_records=len(measurements),primary_measurable_journeys=int((measurements.variant.eq('exit_121W')&measurements.status.eq('observed_coastal_segment')).sum()),
        fixed_distance_comparison_statuses=comparisons.groupby(['variant','status']).size().rename('targets').reset_index().to_dict('records'),
        supported_descriptive_distance_comparisons=int(comparisons.status.eq('exploratory_segment_comparison').sum()),
        complete_restriction_coverage_certified=False,scientific_flags_promoted=False,causal_effect_estimated=False,forecast_estimated=False)
    write_json(out/'summary.json',summary)
    write_json(out/'provenance.json',dict(inputs=[identity(p) for p in inputs if p.is_file()],missing_input_paths=[str(p) for p in inputs if not p.is_file()],captured_public_source_identities=source_identities,
        implementation=identity(Path(__file__)),helpers=[identity(Path(__file__).parent/n) for n in ['historical_navigation.py','coastal_evidence_checks.py','coastal_gfs.py','coastal_sources.py','coastal_advisory_sources.py','coastal_feasibility.py','circling_analysis.py','memo_tracks.py','memo_common.py','plot_footprint_flights.py','pipeline.py']],
        libraries=dict(pandas=pd.__version__,numpy=np.__version__),qc=dict(max_gap_seconds=120,max_implied_knots=750,endpoint_screen_km=10),
        limits=['Partial filed-route geometry is not current clearance, a no-launch counterfactual or observed flight distance.',
            'Procedure/vector/runway gaps and ambiguous navigation IDs are not bridged.',
            'Contemporaneous source availability does not establish provider independence or approve point removal.',
            'GFS analysis/model instability is not direct weather observation or confirmed convection.',
            'ATCSCC planning/status and published component validity do not establish activation/release or flight applicability.',
            'All original journeys, three dates and primary/sensitivity gates are retained. No outcome-based selection.']))
    make_maps(out,cases,features,tokens,points,population,windows,blocks,args.land)
    wind_plot(out,winds)
    write_report(out,summary,cases,measurements,comparisons,cor,winds,anchors,pd.DataFrame(window_rows),passage,args)
    print(json.dumps(summary,indent=2));return summary


def make_maps(out,cases,features,tokens,points,population,windows,blocks,land_path):
    """Render per-case and four-date summary maps of partial plans and observed links."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    from matplotlib.patches import Polygon
    from plot_footprint_flights import land_layer,accepted_links
    land=json.loads(land_path.read_text());cache={};images=out/'maps';images.mkdir()
    reference=[f for f in blocks if f['properties']['event_id']=='e09f254f-18bc-4985-963e-6075fa3d7a1c']
    lookup=population.set_index('flight_key').to_dict('index');tracks={k:f for k,f in points.groupby('flight_id')}
    bycase={c['case_id']:[f for f in features if f['properties']['case_id']==c['case_id']] for c in cases}
    def draw(ax,c,limits,labels=False):
        """Draw land, published footprint blocks, observed track links, and partial plan legs."""
        if limits not in cache:
            region=box(limits[0],limits[2],limits[1],limits[3]);pieces=[]
            for f in land['features']:
                clipped=shape(f['geometry']).intersection(region)
                if not clipped.is_empty:pieces.append(dict(type='Feature',geometry=mapping(clipped),properties={}))
            cache[limits]=dict(type='FeatureCollection',features=pieces)
        land_layer(ax,cache[limits],limits)
        w=windows[windows.window_id.eq(c['window_id'])].iloc[0];active=overlapping_components(blocks,w.start_utc,w.end_utc)
        selected=active if active else reference
        shown=set()
        for f in selected:
            p=f['properties'];key=p['component_id']
            if key in shown:continue
            shown.add(key);polygon=shape(f['geometry'])
            ax.add_patch(Polygon(np.asarray(polygon.exterior.coords),fc='#b95873' if active else 'none',ec='#ac6372' if active else '#929ba4',
                lw=1,alpha=.22 if active else .6,ls='-' if active else '--',zorder=2))
        source=lookup[c['flight_key']]['association_id']
        if source in tracks:
            ax.add_collection(LineCollection(accepted_links(tracks[source]),colors='#9ba9b6',linewidths=.8,alpha=.65,zorder=3))
            ax.add_collection(LineCollection(observed_links_in_window(tracks[source],w.start_utc,w.end_utc),colors='#234f83',linewidths=1.4,alpha=.95,zorder=4))
        for f in bycase[c['case_id']]:
            xy=np.array(f['geometry']['coordinates']);ax.plot(xy[:,0],xy[:,1],color='#199d88',ls='--',lw=1.1,zorder=3)
        if labels:
            seen=set()
            for p in [p for p in tokens if p['case_id']==c['case_id'] and p['longitude'] is not None]:
                lon,lat=p['longitude'],p['latitude']
                if p['token'] in seen or not limits[0]<lon<limits[1] or not limits[2]<lat<limits[3]:continue
                seen.add(p['token']);ax.scatter(lon,lat,s=12,c='#176c62',zorder=5);ax.annotate(p['token'],(lon,lat),xytext=(3,3),textcoords='offset points',fontsize=7,zorder=5)
        ax.set_title(c['flight_key']+'\n'+('Published blocks valid in this study clock' if active else 'Dashed grey: target-date footprint reference only'),fontsize=9)
    for c in cases:
        fig,axes=plt.subplots(1,2,figsize=(13,6),layout='constrained')
        draw(axes[0],c,(-125.,-117.,30.,38.),True);draw(axes[1],c,(-160.5,-116.5,18.,38.),False)
        fig.suptitle('Blue: accepted links within study clock | grey: other accepted links | teal: partial recorded plan\n'+c['snapshot_basis']+' | NASR '+c['navigation_cycle']+' | current clearance unverified; gaps retained',fontsize=11)
        fig.savefig(images/(c['case_id']+'.png'),dpi=120);plt.close(fig)
    for basis in ['before_published_clock_start','before_bts_derived_wheels_off']:
        fig,axes=plt.subplots(2,2,figsize=(13,10),layout='constrained')
        for ax,w in zip(axes.flat,windows.itertuples()):
            subset=[c for c in cases if c['window_id']==w.window_id and c['snapshot_basis']==basis]
            for i,c in enumerate(subset):draw(ax,c,(-125.,-117.,30.,38.),False) if i==0 else overlay(ax,c,bycase,lookup,tracks,w)
            ax.set_title(pd.Timestamp(w.start_utc).tz_convert('America/Los_Angeles').strftime('%B %d Pacific')+f' | {len(subset)} retained journeys',fontsize=11)
        fig.suptitle('Partial plans (teal) | accepted observed links: study clock (blue), other times (grey)\n'+basis+' | rose = published clock blocks; grey dashed = target footprint reference',fontsize=12)
        fig.savefig(out/(basis+'.png'),dpi=140);plt.close(fig)


def overlay(ax,c,bycase,lookup,tracks,window):
    """Overlay a case's observed links and partial planned legs onto an existing map axis."""
    from matplotlib.collections import LineCollection
    from plot_footprint_flights import accepted_links
    source=lookup[c['flight_key']]['association_id']
    if source in tracks:
        ax.add_collection(LineCollection(accepted_links(tracks[source]),colors='#9ba9b6',linewidths=.8,alpha=.6,zorder=3))
        ax.add_collection(LineCollection(observed_links_in_window(tracks[source],window.start_utc,window.end_utc),colors='#234f83',linewidths=1.2,alpha=.9,zorder=4))
    for f in bycase[c['case_id']]:
        xy=np.array(f['geometry']['coordinates']);ax.plot(xy[:,0],xy[:,1],color='#199d88',ls='--',lw=1,alpha=.8,zorder=3)


def wind_plot(out,winds):
    """Plot a heatmap of 300 hPa GFS model wind-vector differences across sites and hours."""
    import matplotlib.pyplot as plt
    from coastal_gfs import SITES,HOURS
    subset=winds[winds.pressure_hpa.eq(300)]
    grid=subset.pivot(index='cycle_hour_utc',columns='site',values='wind_vector_difference_knots')
    grid=grid.reindex(index=[int(h) for h in HOURS],columns=[s[0] for s in SITES])
    fig,ax=plt.subplots(figsize=(11,4),layout='constrained');im=ax.imshow(grid.to_numpy(),cmap='YlGnBu',aspect='auto')
    ax.set_xticks(range(len(grid.columns)),grid.columns,rotation=15,ha='right');ax.set_yticks(range(len(grid)),[f'{h:02d}:00 UTC' for h in grid.index])
    ax.set_title('300 hPa model wind-vector difference | July 14 vs equal-date July 7/21/28\nFixed nearest-grid sites; GFS analysis context, not observed wind or weather approval',fontsize=11)
    for y in range(len(grid)):
        for x in range(len(grid.columns)):
            value=grid.iloc[y,x];ax.text(x,y,'unknown' if pd.isna(value) else f'{value:.1f}',ha='center',va='center',fontsize=10)
    fig.colorbar(im,ax=ax,label='Vector difference (knots)');fig.savefig(out/'model_wind_context.png',dpi=140);plt.close(fig)


def write_report(out,summary,cases,measurements,comparisons,cor,winds,anchors,windows,passage,args):
    """Generate the interactive HTML report summarizing all four coastal follow-up checks."""
    primary=measurements[measurements.variant.eq('exit_121W')]
    body='<h1>Four-part coastal launch study follow-up</h1><p>July 13 target and July 6/20/27 Pacific controls. All 4 target and 12 comparison journeys remain. Published-window descriptive work; no verified activation effect or forecast.</p>'
    body+='<ol><li><b>Map recorded routes:</b> June 11 and July 9 FAA NASR cycles; partial direct/airway legs, explicit procedure and ambiguous-ID gaps.</li>'
    body+='<li><b>Investigate source jumps:</b> all twelve cases checked against available alternative scopes near their exact UTC pairs. No supported repair.</li>'
    body+=f'<li><b>Review context:</b> {summary["advisory_captures"]} captured ATCSCC pages and {summary["gfs_model_cell_samples"]} GFS model-cell samples; planning and modeled conditions remain distinct from actual flight applicability.</li>'
    body+=f'<li><b>Calculate where supported:</b> all {summary["recomputed_segment_records"]} original segment records recomputed; fixed three-date and 10 km endpoint screens retained. Unsupported differences are withheld.</li></ol>'
    body+='<h2>Routes, published footprints and observed links</h2><p>Dashed teal lines are resolved parts of recorded plans, not verified current clearances or normal routes without a launch. Blue links pass unchanged 120-second / 750-knot QC and overlap the assigned study clock; grey links pass QC at other times. Neither set is summed across disjoint pieces as a complete flight. Grey dashed polygons on control dates show target-footprint reference only. Procedure/unknown gaps remain disconnected.</p>'
    body+=f'<p>Navigation-date checks rejected {summary["rejected_navigation_member_snapshots"]} member snapshots. Several June-labelled airway/procedure files contain May effective dates, including the combined June CSV archive; they are withheld. Independently dated June FIX/NAV/APT data remain usable. <a href="navigation_source_date_audit.csv">Source-date audit</a>.</p>'
    body+='<label for="case">Journey / record cutoff </label><select id="case"></select><p id="case-note"></p><img id="route-map" alt="Selected journey: dated partial plan and observed links">'
    body+='<details><summary>All four study dates before published-clock start</summary><img src="before_published_clock_start.png" alt="Four date route overview"></details>'
    body+='<h2>Observed links and published component times</h2>'
    body+=f'<p>{summary["target_journeys_with_published_accepted_link_intersection"]} of the four retained target journeys have accepted-link intersections with recovered published component footprints/times. {summary["target_journeys_partially_screened"]} targets have partial accepted observations to screen; {summary["target_journeys_without_accepted_clock_links"]} has no accepted clock-period observations and remains unknown. These are not verified active-restriction encounters, complete flight exposure classifications or forced reroutes.</p>'
    body+='<p>The UAL2390 and DAL443 Area A intersections include links before their first rejected source jump. The linked CSV preserves raw link bounds, not exact entry/exit times. Their approximately 02:11–02:15 UTC link bounds follow the FAA 01:32 UTC plan reporting launch completed; actual component release remains unknown. Other accepted links after a rejected link remain separate diagnostics and do not repair the primary distance segment.</p>'
    body+=passage[['flight_key','status','observed_component_intersection','intersecting_accepted_links','pre_rejection_intersecting_links']].to_html(index=False,na_rep='unknown')
    body+='<p><a href="observed_published_intersecting_links.csv">Exact accepted-link UTC bounds and component IDs</a> · <a href="observed_published_passage_memberships.csv">All sixteen memberships and missingness</a></p>'
    body+=f'<h2>Distance comparison result</h2><p>{summary["primary_measurable_journeys"]} of sixteen primary coastal segments are measurable; {summary["supported_descriptive_distance_comparisons"]} target/variant comparisons pass the existing segment and endpoint screens. A missing signed difference means unavailable evidence, not zero impact. A screen pass would still require passage, timing and external-factor review.</p>'
    body+=comparisons[['variant','flight_key','status','signed_difference_km']].to_html(index=False,na_rep='withheld')
    body+='<details><summary>All sixteen primary measurements</summary>'+primary[['flight_key','role','status','distance_km']].to_html(index=False,na_rep='unavailable')+'</details>'
    body+='<h2>Recorded-route anchor feasibility</h2><p>Common named coastal points are screened using the fixed route texts and an independently specified coastal box. They are candidates for review, not approved measurement gates.</p>'+anchors.to_html(index=False,na_rep='unknown')
    body+=f'<h2>Source corroboration</h2><p>The national alternative-scope search uses four minutes before/after each preserved rejected pair. {summary["jump_cases_with_contemporaneous_alternative_points"]} cases have additional contemporaneous observations in those available extracts. Same-provider alternatives would not establish independence by themselves. Source status semantics and repairs remain unverified; requests are unsent.</p>'+cor[['flight_key','other_candidate_associations','contemporaneous_alternative_points','repair_supported']].to_html(index=False)
    body+='<h2>Weather and ATCSCC context</h2><p>GFS f000 analyses at 00/06/12 UTC provide fixed-site upper-air winds and modeled CAPE/reflectivity. These are not direct observations or confirmed storms; no wind correction is applied to track distance. All three control dates must be available for a model-vector comparison.</p><img src="model_wind_context.png" alt="Fixed-site model wind context">'
    body+=f'<p>The retained surface evidence has {summary["complete_endpoint_surface_samples"]}/{summary["endpoint_surface_samples"]} complete endpoint field/time samples, with {summary["fixed_flight_pairs_complete_at_both_surface_endpoints"]} fixed flight pairs complete at both endpoints under the existing numeric-vector screen. Target HNL variable-wind reports do not supply a numeric direction. GFS context does not replace those observations or approve weather comparability.</p>'
    body+='<p>ATCSCC source text and line-level context are preserved. Regional thunderstorm/reservation entries need geographic review; generic oceanic plans are not automatically Pacific restrictions. Third-airport GDPs are not assigned to LAX–HNL. Planned launch envelopes, reported launch status and published component blocks remain separate time bases.</p>'
    body+='<p>Whole-airborne temporal overlap with other published blocks is exported separately from the coastal study-clock scope. It is not proof of spatial/altitude exposure or actual activation.</p>'+windows.to_html(index=False)
    body+=f'<p>{summary["control_journeys_with_whole_airborne_published_window_overlap"]} control journeys have a published-block overlap somewhere in their BTS-derived airborne interval. The context table identifies the missions and blocks; this does not establish coastal-period exposure or invalidate a control automatically.</p>'
    body+='<h2>Evidence downloads</h2>'
    for name,label in [('resolved_route_tokens.csv','Dated waypoint resolution'),('route_geometry_gaps.csv','Unconnected procedure/ambiguous sections'),('recorded_plan_partial_legs.geojson','Mapped partial plan legs'),('published_component_blocks.geojson','All 42 independent published component/time blocks'),('source_corroboration_availability.csv','Twelve corroboration searches'),('advisory_context_facts.csv','Advisory facts with literal lines and issuance times'),('advisory_capture_review.csv','All advisory capture statuses'),('endpoint_surface_samples.csv','Retained endpoint surface evidence'),('gfs_fixed_site_samples.csv','Model samples and units'),('fixed_date_wind_context.csv','Fixed-date model wind comparisons'),('observed_segment_measurements.csv','All measured/unavailable segment records'),('endpoint_separations.csv','Pairwise endpoint compatibility'),('whole_airborne_published_window_context.csv','Published windows during derived airborne periods'),('unsent_source_requests.csv','Exact source follow-up requests'),('provenance.json','Inputs, source identities and limits')]:body+=f'<p><a href="{name}">{label}</a></p>'
    body+='<details><summary>Full run summary</summary><pre>'+html.escape(json.dumps(summary,indent=2))+'</pre></details>'
    data=json.dumps(cases).replace('<','\\u003c')
    body+='<script type="application/json" id="cases">'+data+'</script><script>const cases=JSON.parse(document.getElementById("cases").textContent),select=document.getElementById("case");cases.forEach((c,i)=>{let o=document.createElement("option");o.value=i;o.textContent=c.flight_key+" | "+c.snapshot_basis;select.append(o)});function show(){let c=cases[+select.value];document.getElementById("route-map").src="maps/"+c.case_id+".png";document.getElementById("case-note").textContent="NASR cycle "+c.navigation_cycle+" | resolved coordinate tokens "+c.resolved_coordinate_tokens+"/"+c.tokens+" | omitted procedure/unresolved items "+c.omitted_procedure_or_unresolved_items+" | newer unavailable route message: "+c.newer_unavailable_route_message+". Current clearance and passage time unverified."}select.onchange=show;show();</script>'
    css='body{font:16px/1.6 system-ui;max-width:1300px;margin:32px auto;padding:0 24px;color:#244554}img{max-width:100%}select{max-width:100%;padding:9px}pre{white-space:pre-wrap;font-size:13px;background:#eef4f6;padding:18px}table{display:block;overflow:auto;font-size:12px;border-collapse:collapse}td,th{padding:8px;border-bottom:1px solid #ccd;text-align:left}h2{margin-top:35px}'
    (out/'index.html').write_text('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Four-part coastal follow-up</title><style>'+css+'</style>'+body)


def add_arguments(p):
    """Register CLI arguments for the integrated coastal study review command."""
    root=Path(__file__).resolve().parents[1]
    defaults=dict(run='impact_modeling/pipeline_july_2026_complete_2026-11-05',coastal='impact_modeling/coastal_lax_hnl_complete_2026-11-16',
        plans='impact_modeling/coastal_plan_routes_2026-11-16_complete',evidence='impact_modeling/coastal_evidence_followup_2026-11-16_complete',
        sources='impact_modeling/coastal_sources_2026-11-17_validated',advisories='impact_modeling/coastal_advisory_sources_2026-11-17_reviewed',
        gfs='impact_modeling/coastal_gfs_2026-11-17',land='output/figures/west_coast_routes/source/ne_50m_land.geojson')
    for name,value in defaults.items():p.add_argument('--'+name,type=Path,default=root/value)
    p.add_argument('--collect',action='store_true',help='Fetch fresh public navigation, advisory and GFS snapshots into this new output before review')
    p.add_argument('--out',type=Path,required=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);add_arguments(p);run(p.parse_args())
