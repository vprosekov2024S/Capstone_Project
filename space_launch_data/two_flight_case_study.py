"""Two diagnostic published-overlap cases, with route chronology and source evidence.

Post-hoc illustration, not a replacement population, causal estimate or track repair.
"""
import argparse
import csv
import html
import json
from pathlib import Path
import re

import duckdb
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from adsb_case_review import chosen_trace,trace_json,decode_trace,compare_positions,link_quality,SCHEMA_URL
from jump_source_review import raw_point
from memo_common import fresh_output,identity,is_true,write_json
from memo_tracks import segment_data
from plan_route_review import route_key,snapshot


FOCUS=['2026-07-13|UA|2390|LAX|HNL|1845','2026-07-13|DL|443|LAX|HNL|1837']


def route_evolution(frame,callsign):
    """Track chronological normalized Field-10 route-text versions and timestamp conflicts for a callsign."""
    f=frame.copy();f['timestamp_utc']=pd.to_datetime(f.timestamp_utc,utc=True,format='mixed')
    f=f.sort_values(['timestamp_utc','raw_line']);f['normalized_route_key']=f.route.map(route_key)
    f['exact_callsign_route_available']=f.callsign.eq(callsign)&f.category.astype(str).isin(['1','4'])&f.normalized_route_key.notna()
    eligible=f[f.exact_callsign_route_available]
    conflicts=set(eligible.groupby('timestamp_utc').normalized_route_key.nunique().loc[lambda x:x>1].index)
    previous=None;number=0;versions=[];changed=[]
    for r in f.itertuples():
        usable=r.exact_callsign_route_available and r.timestamp_utc not in conflicts
        change=bool(usable and r.normalized_route_key!=previous)
        if change:number+=1;previous=r.normalized_route_key
        versions.append(number if usable else None);changed.append(change)
    f['recorded_route_version']=versions;f['changed_nonempty_recorded_text']=changed;f['same_time_route_conflict']=f.timestamp_utc.isin(conflicts)
    f['current_clearance_verified']=False;f['launch_caused_reroute_verified']=False
    return f


def rich_points(scopes,points):
    """Join altitude, ground speed, source, and track status from cleaned tracks onto case points."""
    rows=[]
    for path,group in scopes.groupby('track_path'):
        columns=['flight_id','timestamp_utc','latitude','longitude','altitude_ft','ground_speed_knots','source','track_status','category','source_file','fltKey']
        if not set(columns)<=set(pq.read_schema(path).names):raise ValueError('Enriched source point schema incomplete')
        db=duckdb.connect()
        try:
            db.execute("SET TimeZone='UTC'");db.register('wanted',group[['flight_id','association_id']])
            selected=db.execute('SELECT t.*,w.association_id FROM read_parquet(?) t JOIN wanted w USING(flight_id)',[str(path)]).fetchdf()
        finally:db.close()
        selected['timestamp_utc']=pd.to_datetime(selected.timestamp_utc,utc=True)
        rows.append(selected)
    rich=pd.concat(rows,ignore_index=True)
    original=points.rename(columns={'flight_id':'association_id'})[['association_id','timestamp_utc','latitude','longitude']]
    return original.merge(rich,on=['association_id','timestamp_utc','latitude','longitude'],how='left',validate='one_to_one')


def point_lineage(frame,raw_paths):
    """Match case track points back to line numbers in preserved raw IFF type-3 excerpts."""
    lookup={}
    for path in raw_paths:
        source_name=path.name.replace('.lines.txt','.csv.gz')
        for text in path.read_text().splitlines():
            line,record=text.split(':',1);r=next(csv.reader([record]))
            if r[0]!='3':continue
            point=raw_point(r);key=(source_name,r[2],point['timestamp_utc'].value)
            lookup.setdefault(key,[]).append((int(line),point['longitude'],point['latitude']))
    rows=[]
    for r in frame.itertuples():
        values=lookup.get((r.source_file,str(int(r.fltKey)),pd.Timestamp(r.timestamp_utc).value),[])
        matching=[line for line,lon,lat in values if abs(lon-r.longitude)<1e-8 and abs(lat-r.latitude)<1e-8]
        rows.append(dict(association_id=r.association_id,timestamp_utc=r.timestamp_utc,longitude=r.longitude,latitude=r.latitude,
            source_file=r.source_file,fltKey=r.fltKey,raw_matching_rows=len(matching),raw_line_numbers=';'.join(map(str,matching))))
    result=pd.DataFrame(rows)
    if result.raw_matching_rows.eq(0).any():raise ValueError('Case point lacks matching preserved original row')
    return result


def mission_evidence(study):
    """Extract Starlink 15-14 status lines, release-keyword contexts, and primary/backup plan envelopes."""
    capture=pd.read_csv(study/'advisory_capture_review.csv');rows=[];search=[];envelopes=[]
    for r in capture.itertuples():
        if not str(r.issued_utc).startswith(('2026-07-13','2026-07-14')) or not is_true(r.raw_text_available):continue
        path=study/'advisory_text'/(r.capture_id+'.txt');lines=path.read_text().splitlines()
        for i,line in enumerate(lines):
            if not re.search(r'STARLINK\s*15-14',line,re.I):continue
            context=lines[max(0,i-2):min(len(lines),i+5)]
            rows.append(dict(capture_id=r.capture_id,issued_utc=r.issued_utc,line_number=i+1,literal_text=line.strip(),url=r.url,
                evidence_kind='reported_launched' if re.search(r'HAS LAUNCHED',line,re.I) else 'published_mission_plan',
                actual_activation_or_release_verified=False))
            search.append(dict(capture_id=r.capture_id,issued_utc=r.issued_utc,line_number=i+1,url=r.url,context='\n'.join(context),
                release_keyword_near_mission=bool(re.search(r'RELEASE|REOPEN|TERMINAT|CANCEL', '\n'.join(context),re.I)),
                actual_component_release_obtained=False,search_scope='Captured mission-near text only; incomplete archive/applicability search'))
            for j in range(i+1,min(i+4,len(lines))):
                match=re.fullmatch(r'\s*(PRIMARY|BACKUP):\s*(\d{2}/\d{2}/\d{2})\s+(\d{4})Z-(\d{4})Z\s*',lines[j])
                if not match:continue
                kind,day,start,end=match.groups();date=pd.to_datetime(day,format='%m/%d/%y',utc=True)
                a=date+pd.Timedelta(hours=int(start[:2]),minutes=int(start[2:]));b=date+pd.Timedelta(hours=int(end[:2]),minutes=int(end[2:]))
                if b<=a:raise ValueError('Mission envelope needs explicit cross-date handling')
                envelopes.append(dict(capture_id=r.capture_id,issued_utc=r.issued_utc,attempt_basis=kind,start_utc=a,end_utc=b,
                    literal_text=lines[j].strip(),url=r.url,actual_activation_verified=False))
    return pd.DataFrame(rows),pd.DataFrame(search),pd.DataFrame(envelopes)


def published_bars(envelopes,blocks):
    """Distinct source time bases; never infer release from the plan envelope."""
    primary=envelopes[envelopes.attempt_basis.eq('PRIMARY')][['start_utc','end_utc']].drop_duplicates()
    if len(primary)!=1:raise ValueError('Conflicting or missing primary mission envelopes require revision review')
    row=primary.iloc[0]
    bars=[('Mission plan envelope',pd.Timestamp(row.start_utc),pd.Timestamp(row.end_utc),'#7d8993')]
    for block in sorted(blocks,key=lambda b:b['properties']['area']):
        p=block['properties'];a=pd.Timestamp(p['start_utc']);b=pd.Timestamp(p['end_utc'])
        if a<bars[0][2] and b>bars[0][1]:bars.append(('Area '+p['area']+' published validity',a,b,'#c58499'))
    return bars


def run(args):
    """Build the two-flight diagnostic case study with lineage, route evolution, timelines, and ADS-B checks."""
    inputs=[args.study/'summary.json',args.study/'observed_published_intersecting_links.csv',args.study/'published_component_blocks.geojson',
        args.study/'advisory_capture_review.csv',args.coastal/'national_window_population.csv',args.coastal/'national_observed_points.parquet',
        args.coastal/'missing_coastal_track_requests.csv',args.coastal/'fixed_windows.csv',args.plans/'all_route_messages.csv',
        args.pilot/'scope_review.csv',args.jumps/'provenance.json']
    population=pd.read_csv(inputs[4]);scopes=pd.read_csv(inputs[9]);focus=population[population.flight_key.isin(FOCUS)]
    if len(focus)!=2 or len(population)!=16:raise ValueError('Keep the predeclared two diagnostic cases and all sixteen parent memberships')
    chosen=focus.merge(scopes[['association_id','flight_id','mode_s','Tail_Number','track_path','wheels_off_utc_derived','wheels_on_utc_derived','DepDelay','TaxiOut']],on='association_id',validate='one_to_one')
    if not set(['flight_id','timestamp_utc','latitude','longitude','category'])<=set(pq.read_schema(inputs[5]).names):raise ValueError('Source points schema changed')
    points=pd.read_parquet(inputs[5]);points['timestamp_utc']=pd.to_datetime(points.timestamp_utc,utc=True);case_points=points[points.flight_id.isin(chosen.association_id)]
    jump_provenance=json.loads(inputs[10].read_text());raw_excerpts=[Path(r['path']) for r in jump_provenance['raw_excerpt_identities']]
    for r in jump_provenance['raw_excerpt_identities']:
        if identity(Path(r['path']))['sha256']!=r['sha256']:raise ValueError('Preserved raw excerpt changed')
    inputs.extend(raw_excerpts);inputs.extend(sorted({Path(p) for p in chosen.track_path}))
    inputs.append(args.land)
    inputs.extend(sorted((args.study/'advisory_text').glob('capture_*.txt')))
    schema=args.adsb/'readsb_trace_schema_snapshot.md'
    if schema.is_file():inputs.append(schema)
    out=fresh_output(args.out,inputs)
    membership=population.copy();membership['diagnostic_case_selected']=membership.flight_key.isin(FOCUS);membership['selection_basis']='Post-hoc published-overlap illustration; not an effect-estimation population'
    membership.to_csv(out/'parent_population_and_case_selection.csv',index=False)
    rich=rich_points(chosen,case_points);rich.to_parquet(out/'case_rich_source_points.parquet',index=False)
    lineage=point_lineage(rich,raw_excerpts);lineage.to_csv(out/'point_raw_lineage.csv',index=False)
    messages=pd.read_csv(inputs[8]);links=pd.read_csv(inputs[1]);requests=pd.read_csv(inputs[6]);windows=pd.read_csv(inputs[7])
    blocks=json.loads(inputs[2].read_text())['features'];event_blocks=[f for f in blocks if f['properties']['event_id']=='e09f254f-18bc-4985-963e-6075fa3d7a1c']
    write_json(out/'published_component_blocks.geojson',dict(type='FeatureCollection',features=blocks))
    evidence,release_search,envelopes=mission_evidence(args.study)
    evidence.to_csv(out/'mission_status_evidence.csv',index=False);release_search.to_csv(out/'component_release_search.csv',index=False);envelopes.to_csv(out/'published_mission_envelopes.csv',index=False)
    status=evidence[evidence.evidence_kind.eq('reported_launched')].sort_values('issued_utc')
    if status.empty:raise ValueError('Need the preserved reported-launch evidence, not an assumed liftoff')
    publication=pd.Timestamp(status.iloc[0].issued_utc)
    bars=published_bars(envelopes,event_blocks)
    timeline=[];summaries=[];route_tables=[];source_comparisons=[];source_availability=[];adsb_frames={};source_ids=[]
    for r in chosen.to_dict('records'):
        key=r['flight_key'];call=r['callsign'];source=rich[rich.association_id.eq(r['association_id'])].copy()
        hit=links[links.association_id.eq(r['association_id'])].copy();hit['source_link_start_utc']=pd.to_datetime(hit.source_link_start_utc,utc=True,format='mixed');hit['source_link_end_utc']=pd.to_datetime(hit.source_link_end_utc,utc=True,format='mixed')
        first=hit.source_link_start_utc.min();last_pre=hit[hit.before_first_rejected_link].source_link_end_utc.max()
        jump=requests[requests.association_id.eq(r['association_id'])]
        if len(jump)!=1:raise ValueError('Case needs its exact rejected pair')
        jump=jump.iloc[0];window=windows[windows.window_id.eq(r['window_id'])].iloc[0]
        history=route_evolution(messages[messages.association_id.eq(r['association_id'])],call);route_tables.append(history)
        # Keep unavailable messages and conflicting ties in the snapshot audit.
        selected_messages=history[history.callsign.eq(call)&history.category.astype(str).isin(['1','4'])]
        latest=snapshot(selected_messages,first);pre=snapshot(selected_messages,pd.Timestamp(window.start_utc))
        def event(label,time,end=None,basis='',source_ref=''):
            """Append one UTC/Pacific timeline entry with explicit time basis and unverified activation flag."""
            when=pd.Timestamp(time);timeline.append(dict(flight_key=key,callsign=call,label=label,start_utc=when,end_utc=pd.Timestamp(end) if end is not None else None,
                start_pacific=when.tz_convert('America/Los_Angeles').isoformat(),end_pacific=pd.Timestamp(end).tz_convert('America/Los_Angeles').isoformat() if end is not None else None,
                time_basis=basis,source_reference=source_ref,actual_activation_verified=False))
        event('Scheduled departure',r['scheduled_departure_utc'],basis='BTS schedule')
        event('Wheels off (derived)',r['wheels_off_utc_derived'],basis='BTS derived, raw clock consistency previously checked')
        event('FAA reports rocket has launched',publication,basis='FAA plan issuance; not liftoff or release',source_ref=status.iloc[0].url)
        for (attempt,a,b),versions in envelopes.groupby(['attempt_basis','start_utc','end_utc']):
            event(attempt+' mission-plan envelope',a,b,basis='Published mission plan; not component validity or activation',source_ref=';'.join(versions.url.unique()))
        for f in event_blocks:
            p=f['properties'];event('Area '+p['area']+' published validity',p['start_utc'],p['end_utc'],basis='Published notice, activation/release unverified',source_ref=';'.join(p['source_urls']))
        for x in history[history.changed_nonempty_recorded_text].itertuples():event('Recorded route version '+str(int(x.recorded_route_version)),x.timestamp_utc,basis='IFF message received; not clearance validity',source_ref=x.source_file+':'+str(x.raw_line))
        for x in hit.itertuples():event('Intersecting accepted link'+(' before source rejection' if x.before_first_rejected_link else ' in later separate block'),x.source_link_start_utc,x.source_link_end_utc,basis='Accepted source-link bounds, not exact entry/exit',source_ref=x.component_window_id)
        event('First rejected source link',jump.prefix_end_utc,jump.rejected_next_utc,basis='Unchanged 750-knot/120-second QC',source_ref=str(jump.source_flight_id))
        summary=dict(flight_key=key,callsign=call,association_id=r['association_id'],mode_s=r['mode_s'],bts_tail=r['Tail_Number'],aircraft_type=r['aircraft_type'],
            scheduled_departure_utc=r['scheduled_departure_utc'],derived_wheels_off_utc=r['wheels_off_utc_derived'],reported_launch_publication_utc=publication,
            first_intersecting_link_start_utc=first,last_pre_rejection_intersecting_link_end_utc=last_pre,
            minutes_from_status_publication_to_first_link=(first-publication).total_seconds()/60,
            pre_rejection_intersecting_links=int(hit.before_first_rejected_link.sum()),later_intersecting_links=int((~hit.before_first_rejected_link).sum()),
            first_rejected_link_start_utc=jump.prefix_end_utc,first_rejected_link_end_utc=jump.rejected_next_utc,
            pre_clock_recorded_route=pre['last_usable_route_key'],latest_recorded_route_before_overlap=latest['last_usable_route_key'],
            last_nonempty_route_receipt_before_overlap=latest['last_usable_route_utc'],newer_unavailable_route_message_before_overlap=latest['newer_unavailable_route_message'],
            route_text_changed_since_preclock=pre['last_usable_route_key']!=latest['last_usable_route_key'],diagnostic_post_hoc_case=True,
            physical_identity_reviewed=False,current_clearance_verified=False,actual_component_release_obtained=False,launch_caused_reroute_verified=False)
        summaries.append(summary)
        selected_points=source.copy();selected_points['source_point_role']='case_context'
        selected_points.loc[selected_points.timestamp_utc.eq(pd.Timestamp(jump.prefix_end_utc)),'source_point_role']='first_rejected_before'
        selected_points.loc[selected_points.timestamp_utc.eq(pd.Timestamp(jump.rejected_next_utc)),'source_point_role']='first_rejected_after'
        for snapshot_name,folder in [('production_0',args.adsb),('staging_0',args.adsb_fallback)]:
            record=dict(flight_key=key,callsign=call,provider_snapshot=snapshot_name,source_available=False,case_period_points=0,errors_independent_verified=False,physical_identity_reviewed=False)
            if not folder or not (folder/'source_manifest.json').is_file():record['availability_status']='snapshot_unavailable';source_availability.append(record);continue
            inputs.append(folder/'source_manifest.json');path=chosen_trace(folder,str(r['mode_s']).lower())
            if path is None:record['availability_status']='aircraft_trace_unavailable';source_availability.append(record);continue
            inputs.append(path);manifest=json.loads((folder/'source_manifest.json').read_text());trace_record=next(x for x in manifest.get('direct_traces',[])+manifest.get('extracted_traces',[]) if x['hex']==str(r['mode_s']).lower())
            for captured in manifest['records']:
                if 'path' not in captured:continue
                saved=Path(captured['path']);inputs.append(saved)
                if saved.stat().st_size!=captured['bytes']:raise ValueError('Captured provider source size changed')
                if saved.stat().st_size<20_000_000 and identity(saved)['sha256']!=captured['sha256']:raise ValueError('Captured provider reference changed')
            if identity(path)['sha256']!=trace_record['snapshot']['sha256']:raise ValueError('Aircraft trace snapshot changed')
            metadata,all_points=decode_trace(trace_json(path),str(r['mode_s']));period=all_points[all_points.timestamp_utc.ge(pd.Timestamp(window.start_utc))&all_points.timestamp_utc.lt(pd.Timestamp(window.end_utc))]
            metadata_path=out/(call+'_'+snapshot_name+'_metadata.json');write_json(metadata_path,metadata)
            all_points.to_parquet(out/(call+'_'+snapshot_name+'_decoded.parquet'),index=False)
            comparison,quality=compare_positions(selected_points,period,call);comparison['provider_snapshot']=snapshot_name;comparison['flight_key']=key;source_comparisons.append(comparison)
            record.update(source_available=True,availability_status=quality['status'],case_period_points=len(period),trace_day_points=len(all_points),
                trace_first_utc=all_points.timestamp_utc.min(),trace_last_utc=all_points.timestamp_utc.max(),registration_metadata=metadata.get('r'),
                registration_metadata_matches_bts=metadata.get('r')==r['Tail_Number'],**{k:v for k,v in quality.items() if k!='status'})
            source_availability.append(record);adsb_frames[(key,snapshot_name)]=period;source_ids.append(identity(path))
    case_summary=pd.DataFrame(summaries);case_summary.to_csv(out/'case_summary.csv',index=False)
    pd.DataFrame(timeline).to_csv(out/'case_timeline.csv',index=False);pd.concat(route_tables,ignore_index=True).to_csv(out/'recorded_route_evolution.csv',index=False)
    availability=pd.DataFrame(source_availability);availability.to_csv(out/'other_provider_availability.csv',index=False)
    compared=pd.DataFrame([row for table in source_comparisons for row in table.to_dict('records')])
    compared.to_csv(out/'cross_source_position_comparisons.csv',index=False)
    requests=case_summary[['flight_key','mode_s','first_intersecting_link_start_utc','last_pre_rejection_intersecting_link_end_utc']].copy()
    requests['needed']='Actual activation/release and amendment/attempt log for Area A CARF notice/component; do not substitute liftoff or advisory publication. Independent positions and IFF status/handoff semantics around original rejected pair.'
    requests['sent']=False;requests.to_csv(out/'unsent_case_evidence_requests.csv',index=False)
    raw_manifest_paths=sorted(set(inputs))
    write_json(out/'provenance.json',dict(inputs=[identity(p,content_hash=p.stat().st_size<20_000_000) for p in raw_manifest_paths],
        source_trace_identities=source_ids,schema_url=SCHEMA_URL,implementation=identity(Path(__file__)),helpers=[identity(Path(__file__).parent/n) for n in ['pipeline.py','adsb_case_review.py','collect_case_adsb.py','plot_footprint_flights.py','jump_source_review.py','plan_route_review.py','memo_tracks.py','circling_analysis.py','memo_common.py']],
        selection='Two post-hoc published-overlap examples; original sixteen-journey population and controls unchanged',
        assumptions=['Reported completion publication is not actual liftoff or component release.',
            'Received route text is not confirmed current clearance; present-position/radial tokens are not guessed.',
            'Other-provider position interpolation uses adjacent eligible broadcast points only; <=120 seconds and <=750 knots.',
            'Provider replicas are not independent replications; common broadcast/sensor errors are possible.',
            'Large original tracks and release archives have metadata-only current identities; recorded download SHA-256 checks do not assert unchanged whole-file contents now.',
            'No positions are spliced into Sherlock, no circling is subtracted and no distance effect is estimated.']))
    plot_cases(out,case_summary,rich,links,args,adsb_frames,route_tables,event_blocks,bars)
    summary=dict(status='completed_with_research_gaps',diagnostic_cases=2,parent_journeys_retained=16,
        source_points_with_raw_lineage=len(lineage),route_message_rows=sum(len(t) for t in route_tables),
        different_provider_case_windows_with_points=int(availability.case_period_points.gt(0).sum()),
        component_release_obtained=False,scientific_flags_promoted=False,tracks_repaired=False,causal_effect_estimated=False)
    write_json(out/'summary.json',summary);write_report(out,summary,case_summary,availability,compared)
    print(json.dumps(summary,indent=2));return summary


def plot_cases(out,summary,rich,links,args,adsb_frames,histories,blocks,bars):
    """Render annotated case maps and the combined chronological timeline for both diagnostic cases."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import matplotlib.dates as mdates
    from matplotlib.collections import LineCollection
    from matplotlib.patches import Polygon
    from plot_footprint_flights import accepted_links,land_layer
    land=json.loads(args.land.read_text())
    for r in summary.itertuples():
        frame=rich[rich.association_id.eq(r.association_id)];hit=links[links.association_id.eq(r.association_id)];f,_,_,_,_,_,_,good=segment_data(frame)
        bad=np.flatnonzero(~good);end=int(bad[0])+1 if len(bad) else len(f)
        zoom_points=hit[['start_longitude','start_latitude']].to_numpy().tolist()+hit[['end_longitude','end_latitude']].to_numpy().tolist()
        if len(bad):zoom_points.extend(f[['longitude','latitude']].iloc[int(bad[0]):int(bad[0])+2].to_numpy().tolist())
        xy=np.asarray(zoom_points);lo=xy.min(axis=0);hi=xy.max(axis=0);pad=np.maximum((hi-lo)*.45,.08)
        zoom=(lo[0]-pad[0],hi[0]+pad[0],lo[1]-pad[1],hi[1]+pad[1])
        fig,axes=plt.subplots(1,2,figsize=(14,7),layout='constrained')
        for ax,limits in zip(axes,[(-123.,-117.5,31.,35.7),zoom]):
            land_layer(ax,land,limits)
            for b in blocks:
                p=b['properties']
                if not (pd.Timestamp(p['start_utc'])<bars[0][2] and pd.Timestamp(p['end_utc'])>bars[0][1]):continue
                xy=np.asarray(b['geometry']['coordinates'][0]);ax.add_patch(Polygon(xy,fc='#dba2b1',ec='#ac536d',lw=1.2,alpha=.4,zorder=2))
            ax.add_collection(LineCollection(accepted_links(frame),colors='#aeb9c3',linewidths=1,zorder=3))
            ax.add_collection(LineCollection(accepted_links(f.iloc[:end]),colors='#244f83',linewidths=1.6,zorder=4))
            for x in hit.itertuples():ax.plot([x.start_longitude,x.end_longitude],[x.start_latitude,x.end_latitude],c='#c16e1e' if x.before_first_rejected_link else '#d5ad5f',lw=3,zorder=6)
            for name,color in [('production_0','#14947f'),('staging_0','#693f9b')]:
                other=adsb_frames.get((r.flight_key,name))
                if other is None or other.empty:continue
                a,g,_=link_quality(other,r.callsign);xy=a[['longitude','latitude']].to_numpy()
                if len(xy)>1:ax.add_collection(LineCollection(np.stack([xy[:-1],xy[1:]],axis=1)[g],colors=color,linewidths=1,linestyles='solid' if name=='production_0' else 'dashed',alpha=.9,zorder=5))
            if len(bad):
                i=int(bad[0]);ax.scatter(f.longitude.iloc[i:i+2],f.latitude.iloc[i:i+2],marker='x',c='#be3157',s=45,zorder=7)
            if ax==axes[1]:
                first=hit.iloc[0];ax.annotate('First intersecting link\n'+pd.Timestamp(first.source_link_start_utc).strftime('%H:%M:%S UTC'),(first.start_longitude,first.start_latitude),xytext=(8,22),textcoords='offset points',fontsize=8,arrowprops=dict(arrowstyle='->'))
                if len(bad):ax.annotate('Rejected source pair\n(no connecting line)',(f.longitude.iloc[int(bad[0])],f.latitude.iloc[int(bad[0])]),xytext=(5,18),textcoords='offset points',fontsize=8,color='#8a2542')
        fig.suptitle(r.callsign+' | '+r.flight_key+'\nBlue: original accepted prefix; orange: published-overlap links; green/purple: other-provider snapshots\nRose: published polygons, not verified active airspace. Red crosses: rejected pair; gaps retained.',fontsize=11)
        fig.savefig(out/(r.callsign+'_annotated_map.png'),dpi=145);plt.close(fig)
    fig,ax=plt.subplots(figsize=(14,8),layout='constrained')
    start=min(a for _,a,_,_ in bars)-pd.Timedelta(minutes=21);end=max(b for _,_,b,_ in bars)+pd.Timedelta(minutes=6)
    for y,(label,a,b,color) in enumerate(bars):ax.plot([a,b],[y,y],lw=8,c=color)
    labels=[label for label,_,_,_ in bars]
    for k,r in enumerate(summary.itertuples()):
        y=len(bars)+k*3;labels.extend([r.callsign+' recorded route messages',r.callsign+' accepted intersecting links',r.callsign+' derived takeoff / source rejection'])
        history=next(h for h in histories if h.flight_key.eq(r.flight_key).all())
        for x in history[history.changed_nonempty_recorded_text].itertuples():
            if start<=x.timestamp_utc<=end:ax.scatter(x.timestamp_utc,y,marker='^',c='#328f85',s=45)
        case_links=links[links.flight_key.eq(r.flight_key)]
        for x in case_links.itertuples():ax.plot([pd.Timestamp(x.source_link_start_utc),pd.Timestamp(x.source_link_end_utc)],[y+1,y+1],lw=6,c='#b76a24' if x.before_first_rejected_link else '#d8b568')
        ax.scatter(pd.Timestamp(r.derived_wheels_off_utc),y+2,marker='|',s=160,c='#244f83',linewidths=2)
        ax.plot([pd.Timestamp(r.first_rejected_link_start_utc),pd.Timestamp(r.first_rejected_link_end_utc)],[y+2,y+2],c='#be3157',lw=6)
    publication=pd.Timestamp(summary.iloc[0].reported_launch_publication_utc);ax.axvline(publication,c='#363f49',ls='--',lw=1)
    ax.annotate(publication.strftime('%H:%M UTC')+': FAA reports rocket has launched\nNot a component-release timestamp',(publication,-.25),xytext=(10,-8),textcoords='offset points',fontsize=9)
    ax.set_yticks(range(len(labels)),labels,fontsize=9);ax.invert_yaxis();ax.set_xlim(start,end);ax.xaxis.set_major_locator(mdates.MinuteLocator(byminute=[0,15,30,45]));ax.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M',tz=__import__('datetime').timezone.utc));ax.grid(axis='x',alpha=.2)
    ax.set_xlabel(start.strftime('%B %d UTC')+' ('+start.tz_convert('America/Los_Angeles').strftime('%B %d Pacific')+') | actual activation/release remains unknown')
    ax.set_title('Two diagnostic cases: distinct published times, reported status, received routes and observed links\nLink bars bracket source observations; no exact entry/exit or launch-caused effect is estimated',fontsize=12)
    fig.savefig(out/'case_timeline.png',dpi=145);plt.close(fig)


def write_report(out,summary,cases,availability,compared):
    """Write the HTML two-flight case-study report summarizing timelines, route text, and ADS-B checks."""
    body='<h1>UAL2390 and DAL443: two diagnostic case studies</h1><p>Selected after published-footprint overlaps were found. All sixteen original journeys and three control dates remain in the parent study. This is a case illustration, not a causal sample or distance-impact estimate.</p>'
    body+='<img src="case_timeline.png" alt="Case chronology with distinct time bases"><p>At 01:32 UTC, the FAA published that the rocket “has launched”; the accepted-link overlaps follow about 39–42 minutes later. That publication does not establish the actual liftoff timestamp or Area A reopening. Published A/B end times and the broader mission-plan envelope remain separate. The chart shows the primary attempt; the next-day backup remains in the envelope and event ledgers. All 42 original component/time blocks remain in the GeoJSON export.</p>'
    for r in cases.itertuples():
        body+='<h2>'+html.escape(r.callsign)+'</h2><img src="'+r.callsign+'_annotated_map.png" alt="Annotated case map">'
        body+='<p>Pre-clock recorded route: <code>'+html.escape(str(r.pre_clock_recorded_route))+'</code></p><p>Latest nonempty route received before the overlap: <code>'+html.escape(str(r.latest_recorded_route_before_overlap))+'</code>. Receipt time: '+html.escape(str(r.last_nonempty_route_receipt_before_overlap))+'. This is not a confirmed current clearance. Present-position/radial tokens remain unresolved; no shortcut distance is inferred.</p>'
    display_columns=['callsign','provider_snapshot','availability_status','case_period_points','trace_first_utc','registration_metadata']
    body+='<h2>Different-provider corroboration</h2><p>ADSB.lol production and fallback snapshots are reported separately. They may share receiver/broadcast errors and are not independent replications. Positions are compared only at original UTC times using exact points or adjacent eligible broadcast brackets, with unchanged 120-second/750-knot limits. Stale, ground, unknown-altitude, conflicting or recent contradictory callsign points break links, as do new-leg boundaries. Missing callsign context remains a conditional hex-only association, not approved physical identity. No ADS-B positions replace Sherlock or become model inputs.</p>'+availability[display_columns].to_html(index=False,na_rep='unknown')
    if not compared.empty:
        key=compared[compared.source_point_role.isin(['first_rejected_before','first_rejected_after'])]
        cols=['flight_key','provider_snapshot','source_point_role','timestamp_utc','source','track_status','other_provider_comparison_status','position_difference_km']
        body+='<h3>Original rejected-pair position differences</h3>'+key[cols].to_html(index=False,na_rep='unavailable')
    body+='<p>Source discrepancies support further review of the original points; they do not establish a trustworthy automatic correction, physical-flight identity or verified active restriction. Missing other-provider coverage remains unknown.</p>'
    body+='<h2>Evidence and limits</h2><p>Actual component activation/release, clearance history, source status semantics and complete comparison tracks remain unresolved. Route message text can change as the flight progresses; a changed Field-10 string alone does not prove a launch-driven diversion. Source-link bounds are not exact entry/exit times. No circling distance is subtracted and no fuel/time/cost effect is estimated.</p>'
    for name,label in [('case_summary.csv','Case summary and timing'),('case_timeline.csv','UTC/Pacific event ledger'),('recorded_route_evolution.csv','All received route messages and literal source lines'),('point_raw_lineage.csv','Original IFF point line references'),('cross_source_position_comparisons.csv','All source-position comparisons'),('other_provider_availability.csv','Provider snapshot coverage and missingness'),('mission_status_evidence.csv','Captured launch planning/status'),('component_release_search.csv','Release-search scope and unknowns'),('published_mission_envelopes.csv','Distinct primary/backup plan envelopes'),('published_component_blocks.geojson','All 42 parent component/time blocks'),('unsent_case_evidence_requests.csv','Exact unsent evidence requests'),('parent_population_and_case_selection.csv','All parent journeys / post-hoc case flag'),('provenance.json','Inputs and provenance')]:body+=f'<p><a href="{name}">{label}</a></p>'
    body+='<p>Other-provider data: <a href="https://www.adsb.lol/docs/open-data/historical">ADSB.lol historical archive</a>, ODbL-1.0. <a href="'+SCHEMA_URL+'">Readsb trace schema</a>. Raw data/license snapshots stay local; errors are not assumed independent.</p>'
    body+='<pre>'+html.escape(json.dumps(summary,indent=2))+'</pre>'
    (out/'index.html').write_text('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Two-flight case study</title><style>body{font:16px/1.6 system-ui;max-width:1300px;margin:32px auto;padding:0 24px;color:#244554}img{max-width:100%}code{overflow-wrap:anywhere}pre{white-space:pre-wrap;font-size:13px;background:#eef4f6;padding:18px}table{display:block;overflow:auto;font-size:12px;border-collapse:collapse}td,th{padding:8px;border-bottom:1px solid #ccd;text-align:left}</style>'+body)


def add_arguments(p):
    """Register CLI arguments for the two-flight diagnostic case study."""
    root=Path(__file__).resolve().parents[1]
    defaults=dict(study='impact_modeling/coastal_study_2026-11-17',coastal='impact_modeling/coastal_lax_hnl_complete_2026-11-16',
        plans='impact_modeling/coastal_plan_routes_2026-11-16_complete',pilot='impact_modeling/pilot_lax_hnl_national_2026-11-16',
        jumps='impact_modeling/source_jump_review_2026-11-16',
        adsb='impact_modeling/case_adsb_sources_2026-11-17',adsb_fallback='impact_modeling/case_adsb_fallback_sources_2026-11-17',land='output/figures/west_coast_routes/source/ne_50m_land.geojson')
    for name,value in defaults.items():p.add_argument('--'+name.replace('_','-'),type=Path,default=root/value)
    p.add_argument('--out',type=Path,required=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);add_arguments(p);run(p.parse_args())
