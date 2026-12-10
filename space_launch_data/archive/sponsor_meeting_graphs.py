"""Source-derived figures for a compact sponsor meeting handout; no new effects."""
import argparse
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.collections import LineCollection
from matplotlib.patches import Polygon,Patch
from matplotlib.lines import Line2D
import numpy as np
import pandas as pd

from memo_common import fresh_output,identity,write_json
from memo_tracks import segment_data
from plot_footprint_flights import land_layer
from two_flight_case_study import published_bars

INK='#213e50';BLUE='#276b92';TEAL='#008979';ORANGE='#bd6e29';GRAY='#e1e8ec';ROSE='#dda5b6'


def region_figure(args,out):
    """Show actual gate geometry, without inventing bounded region polygons."""
    from build_cohort_candidates import airport_lookup
    from circling_analysis import GEOD
    from launch_mechanisms import SITE
    provenance_path=args.coastal/'provenance.json';provenance=json.loads(provenance_path.read_text())
    airports=[r for r in provenance['inputs'] if Path(r['path']).name=='airports.parquet']
    if len(airports)!=1:raise ValueError('Need one recorded airport source')
    source=Path(airports[0]['path'])
    # Verify the recorded airport snapshot SHA-256 and fixed gate geometry before plotting.
    if identity(source)['sha256']!=airports[0]['sha256']:raise ValueError('Airport source changed')
    airports=airport_lookup(pd.read_parquet(source));origin=(airports['LAX']['lon'],airports['LAX']['lat'])
    design=provenance['gate_design'];radius=design['departure_radius_km']
    if radius!=75 or design['primary_exit_longitude']!=-121.:raise ValueError('Update the brief for a changed study design')
    if set(design['exit_sensitivities'])!={-120.,-121.,-122.}:raise ValueError('Study endpoint design changed')
    # Trace the 75 km WGS84 departure circle around LAX at 1-degree azimuth steps.
    azimuths=np.linspace(0,360,361)
    circle=np.array([GEOD.fwd(*origin,float(azimuth),radius*1000)[:2] for azimuth in azimuths])
    definitions=[('Short coastal',-120.,BLUE),('Main coastal',-121.,TEAL),('Longer coastal',-122.,ORANGE)]
    fig,ax=plt.subplots(figsize=(6.4,4.8),layout='constrained')
    land_layer(ax,json.loads(args.land.read_text()),(-122.8,-117.3,32.,36.75))
    for name,longitude,color in definitions:
        ax.axvline(longitude,c=color,ls='--',lw=1.8,zorder=3)
        ax.text(longitude,36.57,name.split()[0]+'\n'+str(int(abs(longitude)))+'W',ha='center',va='top',fontsize=10,color=color,weight='bold',bbox=dict(fc='white',ec='none',alpha=.85,pad=3))
    ax.plot(circle[:,0],circle[:,1],c=INK,ls=':',lw=1.5,zorder=4)
    ax.scatter(*origin,c=INK,s=25,zorder=5)
    ax.annotate('LAX',origin,xytext=(8,8),textcoords='offset points',fontsize=11,weight='bold')
    ax.scatter(*SITE,c='#9b304e',marker='*',s=85,zorder=6)
    ax.annotate('Vandenberg',SITE,xytext=(8,10),textcoords='offset points',fontsize=10,weight='bold',color='#9b304e',bbox=dict(fc='white',ec='none',alpha=.9,pad=2),zorder=7)
    ax.annotate('Start measuring at\nthe 75 km circle',xy=tuple(circle[270]),xytext=(-119.35,32.7),ha='center',fontsize=11,arrowprops=dict(arrowstyle='->',color=INK),bbox=dict(fc='white',ec='none',alpha=.85,pad=3))
    ax.text(-122.55,32.2,'Pacific Ocean',color=BLUE,fontsize=11)
    ax.text(-119.3,35.65,'California',color=INK,fontsize=11)
    ax.set_xticks([]);ax.set_yticks([]);ax.set_xlabel('');ax.set_ylabel('')
    for spine in ax.spines.values():spine.set_visible(False)
    fig.savefig(out/'05_coastal_sections_map.png',dpi=220);plt.close(fig)
    write_json(out/'coastal_section_geometry.json',dict(origin_airport='LAX',origin_longitude=origin[0],origin_latitude=origin[1],
        start_radius_km=radius,start_circle_coordinates=circle.tolist(),endpoints=[dict(label=name,longitude=longitude) for name,longitude,_ in definitions],
        vandenberg_reference_marker=dict(longitude=SITE[0],latitude=SITE[1],basis='Existing project site reference; approximate base location, not a launch-pad or restriction boundary'),
        interpretation='Shared start circle and nested measurement extents; no flight paths or restriction polygons added.',
        gate_design_source=identity(provenance_path),airport_source=identity(source)))
    return [provenance_path,source,Path(__file__).parent/'launch_mechanisms.py']


def run(args):
    """Generate source-derived coverage, route, timeline, and position charts for sponsor handouts."""
    simple=getattr(args,'simple',False)
    paths=[args.study/'observed_segment_measurements.csv',args.study/'fixed_date_distance_comparisons.csv',
        args.cases/'case_summary.csv',args.cases/'case_rich_source_points.parquet',
        args.cases/'cross_source_position_comparisons.csv',args.cases/'case_timeline.csv',
        args.cases/'published_mission_envelopes.csv',args.cases/'published_component_blocks.geojson',
        args.cases/'VALIDATION.json',args.study/'observed_published_intersecting_links.csv',args.land]
    out=fresh_output(args.out,paths)
    plt.rcParams.update({'font.family':'DejaVu Sans','font.size':10,'text.color':INK,'axes.labelcolor':INK,
        'xtick.color':INK,'ytick.color':INK,'axes.edgecolor':'#b8c8d1','figure.facecolor':'white','axes.spines.top':False,'axes.spines.right':False})
    measures=pd.read_csv(paths[0]);comparisons=pd.read_csv(paths[1]);cases=pd.read_csv(paths[2]);points=pd.read_parquet(paths[3])
    residuals=pd.read_csv(paths[4]);timeline=pd.read_csv(paths[5]);envelopes=pd.read_csv(paths[6])
    all_blocks=json.loads(paths[7].read_text())['features'];validation=json.loads(paths[8].read_text());hits=pd.read_csv(paths[9])
    if validation['validation']!='passed':raise ValueError('Use the validated case study')
    variants=['exit_120W','exit_121W','exit_122W'];coverage=[]
    for variant in variants:
        rows=measures[measures.variant.eq(variant)]
        if len(rows)!=16 or rows.flight_key.duplicated().any():raise ValueError('Coverage must retain sixteen distinct original memberships')
        count=int(rows.status.eq('observed_coastal_segment').sum());coverage.append(dict(variant=variant,measurable=count,total=len(rows)))
    if comparisons.signed_difference_km.notna().any():raise ValueError('Update the brief to account for newly supported comparisons')
    pd.DataFrame(coverage).to_csv(out/'coverage_chart_data.csv',index=False)
    fig,ax=plt.subplots(figsize=(4.9,3.25),layout='constrained')
    y=np.arange(3);counts=np.array([r['measurable'] for r in coverage])
    ax.barh(y,counts,color=TEAL,height=.45)
    ax.barh(y,16-counts,left=counts,color=GRAY,height=.45)
    for i,count in enumerate(counts):ax.text(16.25,i,f'{count}/16',ha='left',va='center',weight='bold',fontsize=11)
    ax.set_yticks(y,['Short coastal','Main coastal','Longer coastal'] if simple else ['120W\nCloser to LAX','121W\nPrimary gate','122W\nFarther offshore']);ax.invert_yaxis();ax.set_xlim(0,19)
    ax.set_xticks([0,4,8,12,16]);ax.set_xlabel('Flights (16 total)' if simple else 'Journeys (4 target + 12 control)',labelpad=8)
    ax.spines['left'].set_visible(False);ax.tick_params(axis='y',length=0,pad=8)
    ax.grid(axis='x',alpha=.15);ax.set_axisbelow(True)
    ax.legend(handles=[Patch(fc=TEAL,label='Enough data' if simple else 'Measurable'),Patch(fc=GRAY,label='Not usable for full section' if simple else 'Unavailable')],loc='lower center',bbox_to_anchor=(.45,1.01),ncol=2,frameon=False,fontsize=9)
    fig.savefig(out/'01_segment_coverage.png',dpi=220);plt.close(fig)

    event_id='e09f254f-18bc-4985-963e-6075fa3d7a1c'
    event_blocks=[b for b in all_blocks if b['properties']['event_id']==event_id]
    bars=published_bars(envelopes,event_blocks);a,b=bars[0][1:3]
    # Select published component blocks overlapping the [a, b) mission envelope interval.
    primary=[f for f in event_blocks if pd.Timestamp(f['properties']['start_utc'])<b and pd.Timestamp(f['properties']['end_utc'])>a]
    fig,ax=plt.subplots(figsize=(4.9,3.25),layout='constrained')
    land_layer(ax,json.loads(args.land.read_text()),(-121.0,-118.0,32.35,34.95))
    for block in primary:
        coords=np.asarray(block['geometry']['coordinates'][0]);ax.add_patch(Polygon(coords,fc=ROSE,ec='#ac607a',lw=.9,alpha=.6,zorder=2))
        if block['properties']['area']=='A':ax.text(-120.45,34.4,'Area A',fontsize=9,color='#934260',rotation=-65)
        else:ax.annotate('B',(-119.34,32.35),xytext=(9,14),textcoords='offset points',fontsize=8,color='#934260')
    for case,color in zip(cases.itertuples(),[BLUE,ORANGE]):
        frame=points[points.association_id.eq(case.association_id)]
        f,invalid,_,conflicts,_,_,_,good=segment_data(frame)
        if invalid or conflicts:raise ValueError('Case map source has invalid/conflicting coordinates')
        xy=f[['longitude','latitude']].to_numpy();segments=np.stack([xy[:-1],xy[1:]],axis=1)
        # Plot only QC-accepted links and mark the first rejected jump instead of bridging it.
        ax.add_collection(LineCollection(segments[good],colors=color,linewidths=1.7,zorder=4))
        rejected=np.flatnonzero(~good)
        if len(rejected) and not simple:
            i=int(rejected[0]);ax.scatter(xy[i:i+2,0],xy[i:i+2,1],marker='x',c='#aa2858',s=25,zorder=6)
    ax.text(-118.54,34.08,'LAX',fontsize=9,weight='bold');ax.set_xlabel('Longitude');ax.set_ylabel('Latitude')
    ax.set_xticks([-120.5,-119.5,-118.5])
    if simple:
        ax.set_xlabel('');ax.set_ylabel('');ax.set_xticks([]);ax.set_yticks([])
        for spine in ax.spines.values():spine.set_visible(False)
        ax.text(-120.85,32.7,'Pacific Ocean',fontsize=10,color=BLUE)
    handles=[Line2D([],[],c=BLUE,lw=2,label='United 2390' if simple else 'UAL2390'),Line2D([],[],c=ORANGE,lw=2,label='Delta 443' if simple else 'DAL443'),Patch(fc=ROSE,label='Published areas')]
    ax.legend(handles=handles,loc='upper center',bbox_to_anchor=(.5,1.18),ncol=3,frameon=False,fontsize=8,handlelength=1.2,columnspacing=1.1)
    fig.savefig(out/'02_case_routes.png',dpi=220);plt.close(fig)

    fig,ax=plt.subplots(figsize=(4.9,3.25),layout='constrained')
    plotted_bars=bars[1:] if simple else bars
    for y,(label,start,end,color) in enumerate(plotted_bars):ax.plot([start,end],[y,y],c=color,lw=7,solid_capstyle='butt')
    for row,(case,color) in enumerate(zip(cases.itertuples(),[BLUE,ORANGE]),start=len(plotted_bars)):
        links=hits[hits.association_id.eq(case.association_id)]
        for link in links.itertuples():
            ax.plot([pd.Timestamp(link.source_link_start_utc),pd.Timestamp(link.source_link_end_utc)],[row,row],c=color,lw=6,solid_capstyle='butt')
        first=pd.Timestamp(case.first_intersecting_link_start_utc);ax.scatter(first,row,s=35,c=color,zorder=5)
        label=first.tz_convert('America/Los_Angeles').strftime('%I:%M %p').lstrip('0') if simple else first.strftime('%H:%M')
        ax.annotate(label,(first,row),xytext=(8,-3),textcoords='offset points',fontsize=9,color=color)
    status=pd.Timestamp(cases.iloc[0].reported_launch_publication_utc)
    ax.axvline(status,ls='--',c=INK,lw=1)
    ax.text(status+pd.Timedelta(minutes=2),3.7 if simple else 4.8,'6:32 PM: FAA says\nrocket has launched' if simple else '01:32 FAA:\n"has launched"',va='top',fontsize=8.5,color=INK)
    ax.set_yticks(range(4 if simple else 5),['Area A on notice','Area B on notice','United 2390','Delta 443'] if simple else ['Mission plan','Area A','Area B','UAL2390','DAL443']);ax.set_ylim(4.65 if simple else 5.65,-.6)
    ax.set_xlim(a-pd.Timedelta(minutes=10),b+pd.Timedelta(minutes=9))
    ax.xaxis.set_major_locator(mdates.MinuteLocator(byminute=[0,30]));ax.xaxis.set_major_formatter(mdates.DateFormatter('%I:%M %p',tz=ZoneInfo('America/Los_Angeles')) if simple else mdates.DateFormatter('%H:%M'))
    ax.set_xlabel('July 13, 2026 - California time (Pacific)' if simple else 'July 14 UTC (July 13 Pacific)',labelpad=8);ax.grid(axis='x',alpha=.15)
    ax.spines['left'].set_visible(False);ax.tick_params(axis='y',length=0,pad=8)
    fig.savefig(out/'03_distinct_time_bases.png',dpi=220);plt.close(fig)

    chosen=residuals[residuals.provider_snapshot.eq('production_0')&residuals.flight_key.eq(cases[cases.callsign.eq('UAL2390')].iloc[0].flight_key)&residuals.source_point_role.isin(['first_rejected_before','first_rejected_after'])].copy()
    chosen=chosen.sort_values('timestamp_utc')
    if len(chosen)!=2 or chosen.position_difference_km.isna().any():raise ValueError('Need both original United pair comparisons')
    chosen[['timestamp_utc','source_point_role','position_difference_km','provider_snapshot']].to_csv(out/'position_chart_data.csv',index=False)
    fig,ax=plt.subplots(figsize=(4.9,3.25),layout='constrained')
    values=chosen.position_difference_km.to_numpy();ax.barh([0,1],values,color=[ORANGE,TEAL],height=.38)
    for i,value in enumerate(values):ax.text(value+.08,i,f'{value:.2f} km',va='center',weight='bold',fontsize=12)
    labels=[name+'\n'+pd.Timestamp(row.timestamp_utc).strftime('%H:%M:%S.%f')[:-3]+' UTC' for name,row in zip(['Before jump','After jump'],chosen.itertuples())]
    ax.set_yticks([0,1],labels);ax.invert_yaxis();ax.set_xlim(0,4.6);ax.set_xticks([0,1,2,3,4]);ax.set_xlabel('Position difference from interpolated\nADSB.lol observation brackets (km)',fontsize=9.5,labelpad=8)
    ax.spines['left'].set_visible(False);ax.tick_params(axis='y',length=0,pad=8);ax.grid(axis='x',alpha=.15);ax.set_axisbelow(True)
    fig.savefig(out/'04_position_discrepancy.png',dpi=220);plt.close(fig)
    paths.extend(region_figure(args,out))
    data=dict(prepared_date='2026-11-17',launch_days=8,component_blocks=len(all_blocks),pilot_journeys=16,passing_tests=validation['passing_tests'],
        coverage=coverage,position_differences_km=values.tolist(),case_flight_keys=cases.flight_key.tolist(),causal_effect_established=False,
        source_reports=[str((args.study/'index.html').resolve()),str((args.cases/'index.html').resolve())],
        source_note='Latest captured studies; no new flight acquisition, approvals or historical estimates. Provider replicas are not independent replications.')
    write_json(out/'brief_data.json',data)
    write_json(out/'provenance.json',dict(inputs=[identity(p) for p in paths],implementation=identity(Path(__file__)),
        helpers=[identity(Path(__file__).parent/p) for p in ['memo_tracks.py','plot_footprint_flights.py','two_flight_case_study.py']],
        attribution='ADSB.lol trace-derived position comparisons: ODbL-1.0; raw source license in case snapshot.',
        limitations=['Published polygons and validity do not verify activation/release.','Coverage is measurable observed segments, not approved comparisons or affected-flight counts.',
            'Post-hoc two-flight illustrations retain rejected links as gaps.','Source-position residuals use interpolation, not ground truth; no track repair.']))
    print(json.dumps(data,indent=2))


if __name__=='__main__':
    root=Path(__file__).resolve().parents[1];p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--study',type=Path,default=root/'impact_modeling/coastal_study_2026-11-17')
    p.add_argument('--cases',type=Path,default=root/'impact_modeling/two_flight_cases_2026-11-17')
    p.add_argument('--land',type=Path,default=root/'output/figures/west_coast_routes/source/ne_50m_land.geojson')
    p.add_argument('--coastal',type=Path,default=root/'impact_modeling/coastal_lax_hnl_complete_2026-11-16')
    p.add_argument('--simple',action='store_true',help='Plain-language labels and California local clock')
    p.add_argument('--out',type=Path,required=True);run(p.parse_args())
