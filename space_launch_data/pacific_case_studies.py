"""Dated maps/timelines for every recovered published-polygon crossing journey.

This is an illustrative subset of the unchanged primary cohort, selected by
published-polygon intersection, never by the sign of a distance difference.
"""
from pathlib import Path
import html
import json

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from shapely.geometry import shape

from memo_common import fresh_output, identity, is_true, utc, write_json
from memo_tracks import track_metrics
from coastal_evidence_checks import observed_links_in_window
from plot_footprint_flights import land_layer

COLORS=['#6c83a4','#79959b','#977c9c']
TARGET='#175d9c'
PUBLISHED='#d09a32'
STATUS_LABELS={
    'missing_fixed_aircraft_hour_control':'Fixed aircraft/hour peers missing',
    'endpoint_review_required':'Measurement endpoints differ',
    'exploratory_segment_comparison':'Distance/endpoint screens pass; evidence unresolved',
    'missing_target_or_fixed_peer_segment':'A target/control coastal segment is missing',
    'target_identity_clock_or_route_unresolved':'Identity/metadata unresolved',
}


def overlaps(a,b,c,d):
    """Return True if two UTC [start, end) intervals overlap."""
    return max(utc(a),utc(c))<min(utc(b),utc(d))


def select_cases(requests,cases,links,dates):
    """A deduplicated request's first role/event need not be its own target case."""
    if requests.duplicated(['association_id','component_window_id','request_start_utc','request_end_utc']).any():
        raise ValueError('Duplicate distinct passage request')
    selected=[];selected_links=[];selected_dates=[]
    # Several independent components/passages may belong to one journey: one
    # page, all component/time records, no promotion to extra physical flights.
    for number,((key,aid),group) in enumerate(requests.groupby(['flight_key','association_id'],sort=True),1):
        target=links[links.role.eq('target')&links.flight_key.eq(key)&links.association_id.eq(aid)]
        if len(target)!=1:raise ValueError('Missing/ambiguous canonical target case')
        case=cases[cases.case_id.eq(target.iloc[0].case_id)]
        if len(case)!=1:raise ValueError('Canonical case is missing or duplicated')
        row=case.iloc[0].to_dict();case_id=row['case_id'];slug=f'case_{number:02d}'
        fixed=dates[dates.case_id.eq(case_id)]
        if len(fixed)!=3 or fixed.control_window_id.nunique()!=3:
            raise ValueError('Keep all three original fixed control-date slots')
        members=links[links.case_id.eq(case_id)].copy()
        if members.duplicated(['window_id','flight_key']).any():raise ValueError('Duplicate case membership')
        if not set(members.loc[members.role.eq('control'),'window_id']).issubset(set(fixed.control_window_id)):
            raise ValueError('A replacement control entered the case study')
        selected.append(dict(row,slug=slug,target_association_id=aid,
            passage_request_records=len(group),request_first_context_event_ids=';'.join(sorted(set(group.event_id)))))
        selected_links.append(members.assign(slug=slug))
        selected_dates.append(fixed.assign(slug=slug))
    return pd.DataFrame(selected),pd.concat(selected_links,ignore_index=True),pd.concat(selected_dates,ignore_index=True)


def target_components(features,missions,start,end):
    """Filter published component features matching target missions and overlapping the target window."""
    return [f for f in features if f['properties']['mission'] in missions and
            overlaps(start,end,f['properties']['start_utc'],f['properties']['end_utc'])]


def native_components(features,start,end,observed_start=None,observed_end=None):
    """Keep notice clocks on their real dates; do not shift the target notice."""
    result=[]
    for feature in features:
        p=feature['properties']
        in_plan=overlaps(start,end,p['start_utc'],p['end_utc'])
        in_observation=(pd.notna(observed_start) and pd.notna(observed_end) and
                        overlaps(observed_start,observed_end,p['start_utc'],p['end_utc']))
        if in_plan or in_observation:result.append(feature)
    return result


def validated_tracks(points,members):
    """Validate observed coastal point clips against original QC rules and reproduced segment distances."""
    if points.duplicated(['association_id','timestamp_utc']).any():raise ValueError('Repeated source points require review')
    tracks={aid:f.sort_values('timestamp_utc') for aid,f in points.groupby('association_id')}
    expected=members.drop_duplicates('association_id')
    for m in expected.to_dict('records'):
        if not is_true(m['coastal_segment_measurable']):continue
        frame=tracks.get(m['association_id'])
        if frame is None:raise ValueError('Expected selected coastal clip is missing')
        metric=track_metrics(frame)
        if not metric['track_quality_ok'] or not np.isclose(metric['distance_km'],m['distance_km'],atol=1e-8,rtol=0):
            raise ValueError('Original QC/distance failed to reproduce')
    return tracks


def draw_polygons(ax,features):
    """Draw unique published polygon geometries on a matplotlib axis without altering shapes."""
    from matplotlib.patches import Polygon
    seen=set()
    for feature in features:
        key=json.dumps(feature['geometry'],sort_keys=True)
        if key in seen:continue
        seen.add(key)
        geometry=shape(feature['geometry'])
        if geometry.geom_type!='Polygon':raise ValueError('Unsupported display geometry; do not repair')
        ax.add_patch(Polygon(np.asarray(geometry.exterior.coords),facecolor=PUBLISHED,edgecolor='#a87821',
                             alpha=.35,lw=1,zorder=2))


def source_label(member):
    """Format a concise carrier-flight and route label for a case member record."""
    parts=member['flight_key'].split('|')
    return f'{parts[1]}{parts[2]} · {member["Origin"]}→{member["Dest"]}'


def plot_map(folder,case,members,fixed,tracks,parts,requests,land):
    """Plot coastal and full-component maps showing observed clips, published polygons, and crossing brackets."""
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    from matplotlib.patches import Patch
    from matplotlib.lines import Line2D
    target=members[members.role.eq('target')].iloc[0]
    track_ids=set(members.loc[members.coastal_segment_measurable.map(is_true),'association_id'])
    frames=[tracks[aid] for aid in track_ids]
    coords=np.concatenate([f[['longitude','latitude']].to_numpy() for f in frames])
    hit_geometries=[shape(f['geometry']) for f in parts if f['properties']['window_id'] in set(requests.component_window_id)]
    hit_coords=np.concatenate([np.asarray(g.exterior.coords) for g in hit_geometries])
    local=np.concatenate([coords,hit_coords,np.asarray([[-118.407,33.943],[-120.601,34.742]])])
    coast=(float(local[:,0].min())-.45,float(local[:,0].max())+.6,
           float(local[:,1].min())-.45,float(local[:,1].max())+.45)
    vertices=np.concatenate([np.asarray(shape(f['geometry']).exterior.coords) for f in parts]+[coords])
    full=(float(vertices[:,0].min())-2,float(vertices[:,0].max())+2,
          float(vertices[:,1].min())-3,float(vertices[:,1].max())+3)
    fig,axes=plt.subplots(1,2,figsize=(12,5.6),gridspec_kw={'width_ratios':[1.25,1]})
    color_by_window={r.control_window_id:COLORS[i] for i,r in enumerate(fixed.itertuples())}
    for ax,bounds in zip(axes,[coast,full]):
        land_layer(ax,land,bounds);draw_polygons(ax,parts)
        for m in members.sort_values('role').to_dict('records'):
            if not is_true(m['coastal_segment_measurable']):continue
            f=tracks[m['association_id']]
            target_row=m['role']=='target'
            ax.plot(f.longitude,f.latitude,color=TARGET if target_row else color_by_window[m['window_id']],
                    lw=2 if target_row else 1.1,alpha=1 if target_row else .75,zorder=4 if target_row else 3)
            if target_row:
                ax.scatter(f.longitude.iloc[[0,-1]],f.latitude.iloc[[0,-1]],color=TARGET,s=18,zorder=5)
        for request in requests.to_dict('records'):
            links=observed_links_in_window(tracks[target.association_id],request['request_start_utc'],request['request_end_utc'])
            if not len(links):raise ValueError('Requested target bracket has no accepted source links')
            ax.add_collection(LineCollection(links,colors='#b54e31',linewidths=3,zorder=6))
    axes[0].scatter([-118.407,-120.601],[33.943,34.742],marker='x',s=25,color='#222',zorder=8)
    axes[0].annotate('LAX',(-118.407,33.943),xytext=(5,-10),textcoords='offset points',fontsize=9)
    axes[0].annotate('Vandenberg',(-120.601,34.742),xytext=(5,5),textcoords='offset points',fontsize=8)
    axes[0].set_title('Observed coastal sections')
    axes[1].set_title('All recovered target-interval components\nPartial footprint; separate time blocks',fontsize=11)
    legend=[Line2D([0],[0],color=TARGET,lw=2,label='Target coastal section'),
            Patch(facecolor=PUBLISHED,alpha=.35,label='Target-date published polygons'),
            Line2D([0],[0],color='#b54e31',lw=3,label='Crossing-link brackets')]
    for i,r in enumerate(fixed.itertuples()):
        available=int(members.loc[members.window_id.eq(r.control_window_id),'coastal_segment_measurable'].map(is_true).sum())
        legend.append(Line2D([0],[0],color=COLORS[i],lw=1.4,label=f'Control {r.control_pacific_date}: {available} coastal section(s)'))
    fig.suptitle(source_label(target)+' · service date '+target.flight_key.split('|')[0],fontsize=14)
    fig.legend(handles=legend,loc='lower center',ncol=3,fontsize=8)
    fig.text(.5,.11,'Controls are other dates, overlaid for geometry only. No target notice is shifted to a control date.',ha='center',fontsize=9)
    fig.tight_layout(rect=(0,.14,1,.93));fig.savefig(folder/'map.png',dpi=160);plt.close(fig)


def timeline_rows(members,fixed):
    """Build ordered timeline display rows for the target and all three original fixed control-date slots."""
    rows=[]
    target=members[members.role.eq('target')]
    if len(target)!=1:raise ValueError('Exactly one target timeline required')
    rows.append(dict(target.iloc[0],display_role='Target',color=TARGET))
    for i,date in enumerate(fixed.to_dict('records')):
        peers=members[members.role.eq('control')&members.window_id.eq(date['control_window_id'])]
        if peers.empty:
            rows.append(dict(window_id=date['control_window_id'],window_start_utc=date['start_utc'],window_end_utc=date['end_utc'],
                flight_key=None,association_id=None,display_role='Missing fixed peer',color=COLORS[i],
                coastal_segment_measurable=False,measured_start_utc=None,measured_end_utc=None))
        else:
            rows.extend(dict(r,display_role='Candidate control',color=COLORS[i]) for r in peers.to_dict('records'))
    return rows


def plot_timeline(folder,members,fixed,parts,features,passages):
    """Plot target component validity blocks and native-date member timelines with observed passages."""
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.ticker import FuncFormatter
    rows=timeline_rows(members,fixed)
    fig,axes=plt.subplots(2,1,figsize=(12,2.1+.48*(len(parts)+len(rows))),gridspec_kw={'height_ratios':[max(len(parts),2),max(len(rows),3)]})
    target=members[members.role.eq('target')].iloc[0]
    origin=utc(target.window_start_utc).normalize()
    def hour(stamp,base):
        """Return hours elapsed from a UTC date base to a timestamp."""
        return (utc(stamp)-base).total_seconds()/3600
    def clock(value,_):
        """Format fractional UTC hours as HH:MM with an optional day offset prefix."""
        minutes=int(round(value*60));day,minute=divmod(minutes,1440)
        return (f'{day:+}d ' if day else '')+f'{minute//60:02d}:{minute%60:02d}'
    labels=[]
    for i,feature in enumerate(parts):
        p=feature['properties']
        axes[0].plot([hour(p['start_utc'],origin),hour(p['end_utc'],origin)],[i,i],color=PUBLISHED,lw=7)
        labels.append(p['notice_id']+' · '+p['area'])
    axes[0].set_yticks(range(len(parts)),labels,fontsize=8);axes[0].invert_yaxis()
    axes[0].set_title('Recovered target-interval component validity · '+origin.strftime('%Y-%m-%d')+' UTC',fontsize=11)
    labels=[]
    for i,row in enumerate(rows):
        base=utc(row['window_start_utc']).normalize()
        axes[1].plot([hour(row['window_start_utc'],base),hour(row['window_end_utc'],base)],[i+.18,i+.18],color='#bcc2c8',lw=4)
        observed=is_true(row['coastal_segment_measurable'])
        start,end=row.get('measured_start_utc'),row.get('measured_end_utc')
        own=native_components(features,row['window_start_utc'],row['window_end_utc'],start,end)
        # Row-level near-coastal Area A notices stay on this row's native dates.
        for f in own:
            p=f['properties']
            if p['area']=='A':axes[1].plot([hour(p['start_utc'],base),hour(p['end_utc'],base)],[i,i],color=PUBLISHED,lw=4,alpha=.75)
        if observed:
            axes[1].plot([hour(start,base),hour(end,base)],[i-.18,i-.18],color=row['color'],lw=5)
            hit=passages[passages.event_id.eq(row['event_id'])&passages.window_id.eq(row['window_id'])&passages.flight_key.eq(row['flight_key'])]
            for r in hit.itertuples():axes[1].plot([hour(r.request_start_utc,base),hour(r.request_end_utc,base)],[i-.18,i-.18],color='#b54e31',lw=6)
        else:
            axes[1].text(hour(row['window_start_utc'],base)+.08,i-.18,
                         'No matching fixed peer' if row['flight_key'] is None else 'Coastal section unavailable',fontsize=8,va='center')
        label=row['display_role']+' · '+base.strftime('%m-%d')+' UTC'
        if row['flight_key'] is not None:label+=' · '+source_label(row)
        labels.append(label)
    axes[1].set_yticks(range(len(rows)),labels,fontsize=8);axes[1].invert_yaxis()
    axes[1].set_title('Each row uses its own labeled UTC date · target notices are not copied to control dates',fontsize=10)
    for ax in axes:
        ax.xaxis.set_major_formatter(FuncFormatter(clock));ax.set_xlabel('UTC clock on the row’s date (+1d means next UTC day)',fontsize=9)
        ax.spines[['top','right','left']].set_visible(False);ax.grid(axis='x',alpha=.2)
    legend=[Line2D([0],[0],color='#bcc2c8',lw=4,label='Assigned mission-plan/control clock'),
        Line2D([0],[0],color=PUBLISHED,lw=4,label='Recovered published validity'),
        Line2D([0],[0],color=TARGET,lw=4,label='Observed coastal section'),
        Line2D([0],[0],color='#b54e31',lw=4,label='Polygon-crossing link brackets')]
    fig.legend(handles=legend,loc='lower center',ncol=2,fontsize=8)
    fig.suptitle('Published clocks and observed passages · actual activation/release unknown',fontsize=12)
    fig.tight_layout(rect=(0,.10,1,.95));fig.savefig(folder/'timeline.png',dpi=160);plt.close(fig)


def component_records(parts,slug):
    """Extract unverified component metadata dictionaries for a case study's published polygon blocks."""
    return [dict(slug=slug,**{key:f['properties'][key] for key in ['window_id','mission','notice_id','area','start_utc','end_utc','vertical_text','source_urls']},
        actual_activation_verified=False,complete_mission_footprint=False) for f in parts]


def case_page(folder,case,members,fixed,parts,requests):
    """Render the per-case HTML report with maps, timelines, control slots, and unsent passage requests."""
    status=STATUS_LABELS.get(case['status'],case['status'])
    body='<p><a href="../index.html">All case studies</a></p><h1>'+html.escape(source_label(members[members.role.eq('target')].iloc[0]))+'</h1>'
    body+='<p><strong>'+html.escape(status)+'</strong>. Service date '+html.escape(case['flight_key'].split('|')[0])+'. UTC notice and observation dates are shown below.</p>'
    body+='<p>This page shows accepted coastal observations and published notice transcriptions. It does not show a verified forced reroute, normal/no-launch path, airspace violation or active restriction encounter. Footprint/history coverage is partial. Only observed coastal sections are drawn; the oceanic gaps remain missing.</p>'
    body+='<img src="map.png" alt="Observed target and original controls with dated published polygons and full recovered component overview">'
    body+='<p>Gold polygons are target-interval inventory, not a simultaneous continuous closure. Controls on the map are other dates, shown only for geographic comparison. Timeline notices stay on their native dates. Blank/missing notice coverage is unknown.</p>'
    body+='<img src="timeline.png" alt="Independent component validity blocks and native-date target/control passages">'
    body+='<h2>All three original control dates</h2>'+fixed[['control_pacific_date','known_metadata_peer_rows','measurable_peer_rows','missing_fixed_peer']].to_html(index=False)
    body+='<h2>Target component blocks</h2>'+pd.DataFrame(component_records(parts,case['slug'])).drop(columns='slug').to_html(index=False,escape=True)
    body+='<h2>Target passage requests (unsent)</h2>'+requests[['notice_id','request_start_utc','request_end_utc','accepted_hit_links']].to_html(index=False)
    body+='<p>Request intervals bracket accepted source links, not exact entry/exit times. Notice validity, mission planning, liftoff and actual activation/release are distinct. Actual status and original-source authentication remain unresolved.</p>'
    if case['status']=='exploratory_segment_comparison':
        body+='<p>Original signed coastal difference: '+f'{case["signed_difference_km"]:+.3f}'+' km against equally weighted fixed dates. This is descriptive, with unresolved accuracy, weather, identity and activation evidence; it is not a launch saving.</p>'
    else:body+='<p>The original comparison remains unavailable. No distance difference was manufactured for this page.</p>'
    body+='<p><a href="components.geojson">Source-defined target component geometry/time blocks</a> · <a href="case_members.csv">Original case memberships</a> · <a href="native_component_context.csv">Native-date component context for each member/slot</a></p>'
    write_html(folder/'index.html',source_label(members[members.role.eq('target')].iloc[0]),body)


def write_html(path,title,body):
    """Write a styled HTML5 page to disk with an escaped document title."""
    css='body{font:16px/1.5 system-ui;max-width:1200px;margin:35px auto;padding:0 20px;color:#24384a}img{width:100%}table{border-collapse:collapse;display:block;overflow:auto;font-size:13px}td,th{padding:7px;border:1px solid #ddd;text-align:left}article{border-top:1px solid #ddd;padding-top:20px;margin-top:30px}a{color:#175d9c}.note{background:#fff2d9;padding:14px}'
    path.write_text('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+html.escape(title)+'</title><style>'+css+'</style>'+body)


def run(args):
    """Generate dated maps, native-date timelines, and HTML case-study pages for crossing candidate journeys."""
    root,tracks_root,boundaries=args.cohort.resolve(),args.tracks.resolve(),args.boundaries.resolve()
    names=['distinct_published_passage_requests.csv','all_primary_case_evidence.csv','case_member_evidence.csv',
        'all_fixed_control_dates.csv','published_polygon_passage_requests.csv']
    inputs=[root/name for name in names]
    point_paths=[tracks_root/month/'observed_segment_points.parquet' for month in ['2026-06','2026-08']]
    catalog=boundaries/'published_component_blocks.geojson'
    out=fresh_output(args.out,[*inputs,*point_paths,catalog,args.land])
    requests=pd.read_csv(inputs[0]);cases=pd.read_csv(inputs[1]);links=pd.read_csv(inputs[2]);dates=pd.read_csv(inputs[3]);passages=pd.read_csv(inputs[4])
    selected,members,fixed=select_cases(requests,cases,links,dates)
    wanted=sorted(set(members.loc[members.coastal_segment_measurable.map(is_true),'association_id']))
    frames=[]
    for path in point_paths:
        if not {'association_id','variant','timestamp_utc','longitude','latitude','category'}<=set(pq.read_schema(path).names):
            raise ValueError('Canonical observed clips required')
        frames.append(pd.read_parquet(path,filters=[('variant','=','exit_121W'),('association_id','in',wanted)]))
    points=pd.concat(frames,ignore_index=True);tracks=validated_tracks(points,members)
    features=json.loads(catalog.read_text())['features'];land=json.loads(args.land.read_text())
    selected.to_csv(out/'case_inventory.csv',index=False);members.to_csv(out/'original_case_memberships.csv',index=False)
    fixed.to_csv(out/'original_fixed_control_slots.csv',index=False)
    points.to_parquet(out/'selected_observed_coastal_clips.parquet',index=False)
    write_json(out/'source_component_blocks.geojson',dict(type='FeatureCollection',features=features))
    all_components=[];native_rows=[]
    body='<h1>Published-polygon crossing case studies</h1><p class="note">'+str(len(selected))+' distinct candidate journeys from the unchanged 223-record primary cohort. These are source-link/published-validity illustrations, not confirmed affected flights or launch-caused reroutes. The selection uses polygon intersection, not shorter/longer distance.</p>'
    body+='<p>Each page retains the target and all original fixed controls, including missing peer dates. Maps show only observed coastal sections; controls are other dates. Component validity is not actual activation/release. Remote pieces and independent clocks remain visible. Footprint/history coverage is partial.</p>'
    body+='<p><a href="case_inventory.csv">All case statuses</a> · <a href="original_fixed_control_slots.csv">Every fixed control-date slot</a> · <a href="source_component_blocks.geojson">Full recovered source catalog (all attempts)</a> · <a href="provenance.json">Sources/code</a></p>'
    for case in selected.to_dict('records'):
        slug=case['slug'];folder=out/slug;folder.mkdir()
        own=members[members.case_id.eq(case['case_id'])];control=fixed[fixed.case_id.eq(case['case_id'])]
        target=own[own.role.eq('target')].iloc[0]
        requested=requests[requests.association_id.eq(case['target_association_id'])&requests.flight_key.eq(case['flight_key'])]
        parts=target_components(features,set(requested.mission),target.window_start_utc,target.window_end_utc)
        if not set(requested.component_window_id)<=set(f['properties']['window_id'] for f in parts):
            raise ValueError('A requested target component is missing from its dated map')
        all_components.extend(component_records(parts,slug))
        own.to_csv(folder/'case_members.csv',index=False)
        pd.DataFrame(timeline_rows(own,control)).to_csv(folder/'timeline_rows.csv',index=False)
        write_json(folder/'components.geojson',dict(type='FeatureCollection',features=parts))
        # Keep member and component window identities separate in the context file.
        context=[]
        for row in timeline_rows(own,control):
            native=native_components(features,row['window_start_utc'],row['window_end_utc'],row.get('measured_start_utc'),row.get('measured_end_utc'))
            if not native:
                context.append(dict(slug=slug,member_window_id=row['window_id'],flight_key=row['flight_key'],
                    display_role=row['display_role'],component_window_id=None,coverage='No recovered block in these clocks; unknown restrictions'))
            for f in native:
                p=f['properties']
                context.append(dict(slug=slug,member_window_id=row['window_id'],flight_key=row['flight_key'],display_role=row['display_role'],
                    component_window_id=p['window_id'],notice_id=p['notice_id'],mission=p['mission'],area=p['area'],
                    start_utc=p['start_utc'],end_utc=p['end_utc'],vertical_text=p['vertical_text'],source_urls=p['source_urls'],
                    coverage='Partial native-date source inventory; not actual activation'))
        pd.DataFrame(context).to_csv(folder/'native_component_context.csv',index=False);native_rows.extend(context)
        plot_map(folder,case,own,control,tracks,parts,requested,land)
        plot_timeline(folder,own,control,parts,features,passages)
        case_page(folder,case,own,control,parts,requested)
        body+='<article><h2><a href="'+slug+'/index.html">'+html.escape(source_label(target))+' · '+case['flight_key'].split('|')[0]+'</a></h2><p>'+html.escape(STATUS_LABELS.get(case['status'],case['status']))+'</p><a href="'+slug+'/index.html"><img loading="lazy" src="'+slug+'/map.png" alt="Case map and full recovered-component overview"></a></article>'
    pd.DataFrame(all_components).to_csv(out/'case_target_component_blocks.csv',index=False)
    pd.DataFrame(native_rows).to_csv(out/'native_component_context.csv',index=False)
    summary=dict(status='completed_with_research_gaps',case_studies=len(selected),distinct_candidate_journeys=selected.flight_key.nunique(),
        original_primary_population=223,case_statuses=selected.status.value_counts().to_dict(),
        case_member_rows=len(members),distinct_case_member_journey_keys=members.flight_key.nunique(),
        fixed_control_date_slots=len(fixed),missing_fixed_peer_slots=int(fixed.missing_fixed_peer.sum()),
        observed_source_associations=len(tracks),target_component_block_memberships=len(all_components),
        source_component_blocks_preserved=len(features),maps=len(selected),timelines=len(selected),
        controls_shifted_to_target_notice=False,oceanic_gaps_filled=False,scientific_flags_promoted=False,
        actual_activation_release_obtained=False,causal_effect_estimated=False)
    write_json(out/'summary.json',summary)
    write_json(out/'provenance.json',dict(inputs=[identity(p) for p in [*inputs,*point_paths,catalog,args.land]],
        implementation=[identity(Path(__file__)),*[identity(Path(__file__).with_name(n)) for n in [
            'memo_common.py','memo_tracks.py','coastal_evidence_checks.py','circling_analysis.py','plot_footprint_flights.py',
            'pipeline.py','pipeline_commands.py']]],
        selection='All distinct source-link/published-component crossing journeys, not a sign-selected subset; original primary population unchanged',
        time_basis='Native UTC published component validity and original planning/control clocks; actual activation unknown',
        map_context_points='Approximate LAX and Vandenberg site markers for orientation only; not restriction boundaries',
        network_access=False,raw_surveillance_files_read=False))
    write_html(out/'index.html','Pacific case studies',body)
    print(json.dumps(summary,indent=2));return summary


def add_arguments(parser):
    """Register CLI arguments for generating Pacific crossing case-study reports."""
    for name in ['cohort','tracks','boundaries','out']:parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--land',type=Path,default=Path(__file__).resolve().parents[1]/'output/figures/west_coast_routes/source/ne_50m_land.geojson')


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__);add_arguments(parser);run(parser.parse_args())
