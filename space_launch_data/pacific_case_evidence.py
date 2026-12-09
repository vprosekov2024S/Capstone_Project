"""Combine five-case measurement, wind, advisory and restriction evidence.

All five cases and original peers remain. No numerical sensitivity is a new
approved distance, no planning overlap proves activation, and no empty advisory
screen establishes unrestricted or clear airspace.
"""
import argparse
import html
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd
from shapely.geometry import LineString,Polygon,MultiPolygon,mapping

from coastal_evidence_checks import observed_links_in_window
from memo_common import fresh_output,identity,write_json
from pacific_case_sources import SITES,PRESSURES


def interval_overlap(a,b,c,d):
    """Return True if two positive timezone-aware [start, end) intervals overlap."""
    a,b,c,d=map(pd.Timestamp,[a,b,c,d])
    if any(pd.isna(t) or t.tzinfo is None for t in [a,b,c,d]) or b<=a or d<=c:
        raise ValueError('Positive aware intervals required')
    return max(a,c)<min(b,d)


def sampling_comparisons(members,samples):
    """Recompute signed target-minus-control distance differences across thinning factors 1, 2, and 4."""
    if samples.duplicated(['association_id','thinning_step']).any():raise ValueError('Duplicate thinning record')
    results=[]
    for step in [1,2,4]:
        data=members.merge(samples[samples.thinning_step.eq(step)],on='association_id',how='left',validate='many_to_one')
        for case,group in data.groupby('case_id',sort=False):
            target=group[group.role.eq('target')];peers=group[group.role.eq('control')]
            complete=len(target)==1 and peers.window_id.nunique()==3 and group.quality_ok.eq(True).all() and group.distance_km.notna().all()
            difference=float(target.distance_km.iloc[0]-peers.groupby('window_id').distance_km.mean().mean()) if complete else None
            results.append(dict(case_id=case,flight_key=group.case_flight_key.iloc[0],thinning_step=step,
                all_fixed_members_measurable=complete,signed_difference_km=difference,
                original_distance_replaced=False,formal_uncertainty_bound=False))
    return pd.DataFrame(results)


def plan_overlap_review(members,geometry,history,calendar):
    """Screen observed coastal-clip intervals against published FAA plan intervals and same-day missions."""
    h=history.copy()
    for col in ['start_utc','end_utc','issued_utc']:h[col]=pd.to_datetime(h[col],utc=True,errors='coerce')
    h=h[h.issued_utc.notna()&h.issued_utc.le(h.start_utc)]
    date_by_event=calendar.set_index('launch_id').pacific_date.to_dict()
    rows=[];summaries=[]
    for member in members.to_dict('records'):
        observed=geometry[geometry.association_id.eq(member['association_id'])]
        if len(observed)!=1:raise ValueError('Missing/ambiguous fixed geometry')
        start,end=pd.Timestamp(observed.iloc[0].start_utc),pd.Timestamp(observed.iloc[0].end_utc)
        matched=[];other_completed=set()
        for (event,label,a,b), versions in h.groupby(['event_id','attempt_label','start_utc','end_utc'],sort=False):
            if not interval_overlap(start,end,a,b):continue
            catalog_date=date_by_event.get(event)
            on_catalog=a.tz_convert('America/Los_Angeles').strftime('%Y-%m-%d')==catalog_date
            if event!=member['event_id'] and on_catalog:other_completed.add(event)
            matched.append(event)
            rows.append(dict(case_id=member['case_id'],flight_key=member['flight_key'],role=member['role'],association_id=member['association_id'],
                observed_start_utc=start,observed_end_utc=end,plan_event_id=event,plan_name=versions.name.iloc[0],attempt_label=label,
                plan_start_utc=a,plan_end_utc=b,plan_start_matches_catalog_pacific_day=on_catalog,
                other_mission=event!=member['event_id'],source_urls=';'.join(sorted(set(versions.url))),
                source_revisions=len(versions),actual_activation_verified=False,actual_control_exposure_verified=False))
        local=start.tz_convert('America/Los_Angeles').strftime('%Y-%m-%d')
        missing=[]
        for r in calendar[calendar.pacific_date.eq(local)].itertuples():
            if not h.event_id.eq(r.launch_id).any():missing.append(r.launch_id)
        summaries.append(dict(case_id=member['case_id'],flight_key=member['flight_key'],role=member['role'],
            overlapping_published_plan_events=';'.join(sorted(set(matched))),other_catalog_day_plan_events=';'.join(sorted(other_completed)),
            other_catalog_day_plan_overlap=bool(other_completed),same_day_missions_without_plan=';'.join(missing),
            control_review_required=member['role']=='control' and bool(other_completed or missing),
            no_recovered_overlap_does_not_prove_unaffected=True,actual_activation_verified=False))
    return pd.DataFrame(rows),pd.DataFrame(summaries)


def parse_weather_kml(path,product):
    """Parse KML weather advisory polygons and issuance/expiration times, logging unresolved records separately."""
    ns={'k':'http://www.opengis.net/kml/2.2'};tree=ET.parse(path);features=[];gaps=[]
    for mark in tree.findall('.//k:Placemark',ns):
        props={x.attrib['name']:x.text for x in mark.findall('.//k:SimpleData',ns)}
        start=pd.to_datetime(props.get('ISSUE'),utc=True,errors='coerce');end=pd.to_datetime(props.get('EXPIRE'),utc=True,errors='coerce')
        polygons=[];invalid=False
        for polygon in mark.findall('.//k:Polygon',ns):
            rings=[]
            for ring in polygon.findall('.//k:LinearRing/k:coordinates',ns):
                coords=[tuple(map(float,token.split(',')[:2])) for token in (ring.text or '').split()]
                if len(coords)<4 or any(abs(b[0]-a[0])>180 for a,b in zip(coords,coords[1:])) or any(not (-180<=lon<=180 and -90<=lat<=90) for lon,lat in coords):invalid=True;break
                rings.append(coords)
            if invalid:break
            if rings:
                geom=Polygon(rings[0],rings[1:])
                if not geom.is_valid:invalid=True;break
                polygons.append(geom)
        if invalid or not polygons or pd.isna(start) or pd.isna(end) or end<=start:
            gaps.append(dict(source_path=str(path),product=product,product_id=props.get('PROD_ID'),reason='Geometry/date unresolved; not treated as no warning'));continue
        geometry=polygons[0] if len(polygons)==1 else MultiPolygon(polygons)
        features.append(dict(type='Feature',geometry=mapping(geometry),properties=dict(props,product=product,start_utc=start.isoformat(),end_utc=end.isoformat(),
            source_path=str(path),geometry_checked_against_original_text=False,weather_reviewed=False,airspace_restriction=False)))
    return features,gaps


def warning_hits(frame,feature):
    """Count accepted observed track links overlapping a weather advisory in time and intersecting horizontally."""
    from shapely.geometry import shape
    p=feature['properties'];links=observed_links_in_window(frame,p['start_utc'],p['end_utc'])
    return sum(LineString(link).intersects(shape(feature['geometry'])) for link in links)


def wind_comparisons(members,geometry,samples):
    """Compute target minus equal-date control GFS wind-vector differences across sites, levels, and cycles."""
    frame=samples[samples.parameter.isin(['UGRD','VGRD'])].copy()
    if not frame.units.eq('m s**-1').all():raise ValueError('Unexpected wind units')
    frame.analysis_utc=pd.to_datetime(frame.analysis_utc,utc=True)
    keys=['analysis_utc','site','pressure_or_level','parameter']
    if frame.duplicated(keys).any():raise ValueError('Duplicate model field cannot silently average')
    lookup=frame.set_index(keys).value.to_dict();geo=geometry.set_index('association_id')
    rows=[]
    for case,group in members.groupby('case_id',sort=False):
        for phase in ['before_midpoint','after_midpoint']:
            for site,_,_ in SITES:
                for pressure in PRESSURES:
                    values=[]
                    for member in group.to_dict('records'):
                        metric=geo.loc[member['association_id']]
                        midpoint=pd.Timestamp(metric.start_utc)+(pd.Timestamp(metric.end_utc)-pd.Timestamp(metric.start_utc))/2
                        cycle=midpoint.floor('6h') if phase=='before_midpoint' else midpoint.ceil('6h')
                        u=lookup.get((cycle,site,pressure,'UGRD'),np.nan);v=lookup.get((cycle,site,pressure,'VGRD'),np.nan)
                        values.append(dict(role=member['role'],window_id=member['window_id'],cycle=cycle,u=u,v=v))
                    t=[r for r in values if r['role']=='target'];peers=pd.DataFrame([r for r in values if r['role']=='control'])
                    complete=len(t)==1 and peers.window_id.nunique()==3 and np.isfinite([r[k] for r in values for k in ['u','v']]).all()
                    mean=peers.groupby('window_id')[['u','v']].mean().mean() if complete else pd.Series({'u':np.nan,'v':np.nan})
                    delta=float(np.hypot(t[0]['u']-mean.u,t[0]['v']-mean.v)*3600/1852) if complete else None
                    rows.append(dict(case_id=case,phase=phase,site=site,pressure_hpa=pressure,all_fixed_members_and_dates_available=bool(complete),
                        target_cycle=t[0]['cycle'],control_cycles=';'.join(str(r['cycle']) for r in values if r['role']=='control'),
                        target_u_ms=t[0]['u'],target_v_ms=t[0]['v'],equal_date_control_u_ms=mean.u,equal_date_control_v_ms=mean.v,
                        modeled_vector_difference_knots=delta,model_not_direct_observation=True,used_to_correct_distance=False,weather_reviewed=False))
    return pd.DataFrame(rows)


def advisory_facts(manifest,members,geometry):
    """Extract literal FAA advisory lines mentioning Pacific or launch keywords near observed coast times."""
    rows=[];geo=geometry.set_index('association_id')
    for record in manifest['records']:
        if record['status']!='retrieved':continue
        issue=pd.to_datetime(record.get('issued_utc'),utc=True,errors='coerce')
        if pd.isna(issue):continue
        text=Path(record['text_path']).read_text()
        for member in members.to_dict('records'):
            metric=geo.loc[member['association_id']];start,end=pd.Timestamp(metric.start_utc),pd.Timestamp(metric.end_utc)
            if not start-pd.Timedelta(hours=6)<=issue<=end+pd.Timedelta(hours=6):continue
            for number,line in enumerate(text.splitlines(),1):
                if re.search(r'\b(?:LAX|HNL|KOA|ZLA|ZOA|ZAK)\b|ALTRV|VANDENBERG|SPACE.?X|STARLINK|NROL|USSF',line,re.I):
                    rows.append(dict(case_id=member['case_id'],flight_key=member['flight_key'],role=member['role'],issued_utc=issue,
                        relation_to_observed_coast='before' if issue<start else 'during' if issue<end else 'after',
                        title=record['title'],source_url=record['url'],source_line=number,literal_text=line,
                        actual_route_applicability_reviewed=False,actual_activation_verified=False))
    return pd.DataFrame(rows)


def plot(out,decomp,sampling,winds):
    """Render sensitivity and modeled coastal wind context figures for the five preliminary comparisons."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    labels=[k.split('|')[1]+' '+k.split('|')[2]+' · '+k.split('|')[0][5:] for k in decomp.flight_key]
    fig,axes=plt.subplots(1,2,figsize=(12,5.4));y=np.arange(len(labels))
    axes[0].scatter(decomp.signed_distance_difference_km*1000,y,label='Original measured difference',color='#247b83',s=40)
    axes[0].scatter(decomp.signed_gate_chord_difference_km*1000,y,label='Gate-to-gate geometry contribution',marker='s',color='#db9b42',s=35)
    axes[0].scatter(decomp.signed_path_excess_difference_km*1000,y,label='Observed path-excess contribution',marker='x',color='#785c95',s=40)
    axes[0].axvline(0,color='#888',linewidth=.8);axes[0].set_yticks(y,labels);axes[0].invert_yaxis()
    axes[0].set_xlabel('Difference vs fixed equal-date baseline (metres)');axes[0].set_title('Geometry decomposition — no distance correction');axes[0].legend(fontsize=7,loc='upper left',bbox_to_anchor=(0,-.19))
    for step,marker,offset in [(1,'o',-.12),(2,'s',0),(4,'^',.12)]:
        data=sampling[sampling.thinning_step.eq(step)].set_index('case_id').reindex(decomp.case_id)
        axes[1].scatter(data.signed_difference_km*1000,y+offset,marker=marker,label='Original points' if step==1 else f'Every {step}th point',s=35)
    axes[1].axvline(0,color='#888',linewidth=.8);axes[1].set_yticks(y,labels);axes[1].invert_yaxis();axes[1].set_xlabel('Descriptive difference (metres)')
    axes[1].set_title('Sampling sensitivity — not an accuracy bound');axes[1].legend(fontsize=7,loc='upper left',bbox_to_anchor=(0,-.19))
    fig.suptitle('Five preliminary comparisons: small differences require caution')
    fig.text(.5,.02,'Same five cases, same three control dates and same source scopes.\nChord/path-excess decomposition and thinning are diagnostics; original distances, circling and review flags are unchanged.',ha='center',fontsize=9)
    fig.tight_layout(rect=(0,.15,1,.94));fig.savefig(out/'measurement_sensitivity.png',dpi=160);plt.close(fig)
    fig,ax=plt.subplots(figsize=(10,4.5))
    for i,(case,group) in enumerate(winds[winds.site.isin(['coastal_entry','coastal_mid','LAX_coast'])].groupby('case_id',sort=False)):
        values=group.modeled_vector_difference_knots.dropna()
        if len(values):ax.scatter(values,np.full(len(values),i),alpha=.5,s=22)
    ax.set_yticks(np.arange(len(labels)),labels);ax.invert_yaxis();ax.set_xlabel('GFS modeled target vs equal-date wind-vector difference (knots)')
    ax.set_title('Regional coastal wind context: 3 sites × 4 pressure levels × 2 bracketing cycles')
    fig.text(.5,.015,'Model analyses, not direct wind observations or weather approval. Different levels/cells are not independent flight replications.',ha='center',fontsize=8)
    fig.tight_layout(rect=(0,.06,1,1));fig.savefig(out/'modeled_wind_context.png',dpi=160);plt.close(fig)


def boundary_review(directory,members,points,out):
    """Screen fixed coastal clips against archived published component polygons and plot recovered boundaries."""
    features=json.loads((directory/'published_component_blocks.geojson').read_text())['features']
    rows=[];tracks={aid:f for aid,f in points.groupby('association_id')}
    for member in members.to_dict('records'):
        hit=False
        for feature in features:
            p=feature['properties']
            if p.get('notice_version_conflict_unresolved'):continue
            count=warning_hits(tracks[member['association_id']],feature)
            if count:
                hit=True;rows.append(dict(case_id=member['case_id'],flight_key=member['flight_key'],role=member['role'],
                    component_mission=p['mission'],notice_id=p['notice_id'],component_window_id=p['window_id'],
                    published_start_utc=p['start_utc'],published_end_utc=p['end_utc'],source_urls=p['source_urls'],
                    accepted_link_intersections=count,actual_activation_verified=False,actual_exposure_verified=False))
        if not hit:rows.append(dict(case_id=member['case_id'],flight_key=member['flight_key'],role=member['role'],accepted_link_intersections=0,
            status='No hit in recovered subset; missing components/attempt histories remain unknown',actual_activation_verified=False,actual_exposure_verified=False))
    data=pd.DataFrame(rows);data.to_csv(out/'archived_component_link_screen.csv',index=False)
    # Map spatially identical notices once; individual component/time records
    # remain separate in the source GeoJSON/CSV and are not counted as launches.
    import matplotlib.pyplot as plt
    from plot_footprint_flights import land_layer
    land=json.loads((Path(__file__).resolve().parents[1]/'output/figures/west_coast_routes/source/ne_50m_land.geojson').read_text())
    fig,axes=plt.subplots(1,2,figsize=(11,5));colors={'17-49':'#c06a36','17-50':'#9556a0','15-20':'#d29d28'}
    for ax,bounds in zip(axes,[(-125,-117,28,36),(-165,-112,-35,38)]):
        land_layer(ax,land,bounds);seen=set()
        for feature in features:
            p=feature['properties'];key=(p['mission'],json.dumps(feature['geometry'],sort_keys=True))
            if key in seen:continue
            seen.add(key);polygon=np.array(feature['geometry']['coordinates'][0])
            ax.fill(polygon[:,0],polygon[:,1],facecolor=colors[p['mission']],alpha=.16,edgecolor='none')
            ax.plot(polygon[:,0],polygon[:,1],color=colors[p['mission']],linewidth=.9,alpha=.9,
                    linestyle='--' if p['mission']=='17-50' else '-')
        for aid,frame in points.groupby('association_id'):
            ax.plot(frame.longitude,frame.latitude,color='#247b83',linewidth=.8,alpha=.6)
        ax.scatter([-118.4085,-120.6],[33.9416,34.74],s=12,c='black');ax.set_xlabel('Longitude');ax.set_ylabel('Latitude')
    axes[0].text(-118.4,34.05,'LAX',fontsize=8);axes[0].text(-120.55,34.85,'Vandenberg',fontsize=8)
    axes[0].set_title('Recovered near-coastal pieces and fixed clips');axes[1].set_title('Recovered extent, including remote Pacific pieces')
    from matplotlib.patches import Patch
    axes[1].legend(handles=[Patch(facecolor=c,alpha=.5,label='Starlink '+m) for m,c in colors.items()],fontsize=8,
                   loc='upper left',bbox_to_anchor=(1.02,1.))
    fig.suptitle('Partial archived published boundaries — activation and complete footprint unverified')
    fig.text(.5,.015,'Different notices and dates are displayed together for inventory. Gaps between pieces are not a continuous closure.\nBlue: 16 fixed observed coastal clips. No scope/route is repaired or classified as a forced reroute.',ha='center',fontsize=8)
    fig.tight_layout(rect=(0,.08,1,.94));fig.savefig(out/'partial_published_boundaries.png',dpi=160);plt.close(fig)
    return data


def finish(args):
    """Combine measurement diagnostics, modeled winds, weather/advisory screens, and unsent requests into the report."""
    root=args.case.resolve();prepared=json.loads((root/'prepared.json').read_text());review=Path(prepared['review']);sources=Path(prepared['sources'])
    out=fresh_output(args.out,[root]);members=pd.read_csv(root/'fixed_case_memberships.csv')
    geometry=pd.read_csv(root/'segment_geometry.csv');decomp=pd.read_csv(root/'distance_geometry_decomposition.csv')
    sampling=sampling_comparisons(members,pd.read_csv(root/'sampling_sensitivity.csv'));sampling.to_csv(out/'fixed_sampling_comparisons.csv',index=False)
    history=pd.read_csv(review/'faa_plan_interval_history.csv');calendar=pd.read_csv(prepared['original_matching']+'/launch_calendar.csv')
    overlaps,control_summary=plan_overlap_review(members,geometry,history,calendar)
    overlaps.to_csv(out/'all_published_plan_overlaps.csv',index=False);control_summary.to_csv(out/'fixed_control_plan_review.csv',index=False)
    manifest=json.loads((sources/'source_manifest.json').read_text());facts=advisory_facts(manifest,members,geometry)
    facts.to_csv(out/'flight_time_advisory_facts.csv',index=False)
    weather_root=root/'sources';weather_manifest=json.loads((weather_root/'weather_advisory_manifest.json').read_text())
    features=[];gaps=[]
    for record in weather_manifest:
        if record['status']!='retrieved':gaps.append(record);continue
        f,g=parse_weather_kml(Path(record['path']),record['product']);features.extend(f);gaps.extend(g)
    write_json(out/'weather_advisory_polygons.geojson',dict(type='FeatureCollection',features=features))
    write_json(out/'weather_advisory_gaps.json',gaps)
    points=pd.read_parquet(root/'fixed_observed_clips.parquet');tracks={aid:f for aid,f in points.groupby('association_id')}
    warning_rows=[]
    for member in members.to_dict('records'):
        count=0
        for feature in features:
            p=feature['properties'];metric=geometry[geometry.association_id.eq(member['association_id'])].iloc[0]
            if not interval_overlap(metric.start_utc,metric.end_utc,p['start_utc'],p['end_utc']):continue
            hit=warning_hits(tracks[member['association_id']],feature)
            if hit:
                count+=1;warning_rows.append(dict(case_id=member['case_id'],flight_key=member['flight_key'],role=member['role'],
                    product=p['product'],product_id=p.get('PROD_ID'),issue=p['start_utc'],expire=p['end_utc'],
                    accepted_link_intersections=hit,source_path=p['source_path'],original_warning_geometry_reviewed=False,
                    actual_flight_disruption_verified=False))
        if not count:warning_rows.append(dict(case_id=member['case_id'],flight_key=member['flight_key'],role=member['role'],
            product=None,product_id=None,accepted_link_intersections=0,interpretation='No recovered processed-polygon hit; not proof of clear weather or complete archive coverage.',
            actual_flight_disruption_verified=False))
    warnings=pd.DataFrame(warning_rows);warnings.to_csv(out/'coastal_weather_warning_screen.csv',index=False)
    samples=pd.read_csv(weather_root/'gfs_samples.csv');winds=wind_comparisons(members,geometry,samples)
    winds.to_csv(out/'fixed_date_modeled_wind_comparisons.csv',index=False)
    samples[samples.parameter.isin(['CAPE','REFC'])].to_csv(out/'model_convective_context.csv',index=False)
    accuracy=root/'raw_accuracy';accuracy_summary=json.loads((accuracy/'summary.json').read_text())
    literal=pd.read_csv(accuracy/'literal_accuracy_fields.csv',keep_default_na=False)
    accuracy_values={col:literal[col].astype(str).value_counts().to_dict() for col in ['coord1_accuracy_literal','coord2_accuracy_literal','altitude_accuracy_literal']}
    source_brackets=pd.read_csv(root/'gate_source_brackets.csv')
    requests=[]
    for member in members.to_dict('records'):
        metric=geometry[geometry.association_id.eq(member['association_id'])].iloc[0]
        state=control_summary[control_summary.case_id.eq(member['case_id'])&control_summary.flight_key.eq(member['flight_key'])].iloc[0]
        requests.append(dict(case_id=member['case_id'],flight_key=member['flight_key'],role=member['role'],observed_coast_start_utc=metric.start_utc,
            observed_coast_end_utc=metric.end_utc,assigned_planning_start_utc=member['window_start_utc'],assigned_planning_end_utc=member['window_end_utc'],
            other_mission_plan_events=state.other_catalog_day_plan_events,same_day_missions_without_plan=state.same_day_missions_without_plan,
            request='Original airspace-notice IDs/text with vertices, altitude limits, each independent UTC validity block, amendments and attempt/cancellation history; actual activation/release covering these coast times separately.',
            request_sent=False,actual_activation_verified=False))
    pd.DataFrame(requests).to_csv(out/'focused_restriction_requests.csv',index=False)
    write_json(out/'position_accuracy_request.json',dict(request_sent=False,
        request='NASA/source custodian: define coord1Accur/coord2Accur/altAccur units, missing/default sentinels and calibrated horizontal position uncertainty for the exact listed IFF files/lines; confirm numeric trackPtStatus/source transitions. Do not infer metre accuracy from populated literals.',
        literal_fields=accuracy_values,source_rows=str(accuracy/'literal_accuracy_fields.csv'),position_accuracy_verified=False))
    cases=[]
    for row in decomp.to_dict('records'):
        case=row['case_id'];controls=control_summary[control_summary.case_id.eq(case)&control_summary.role.eq('control')]
        values=winds[winds.case_id.eq(case)&winds.site.isin(['coastal_entry','coastal_mid','LAX_coast'])].modeled_vector_difference_knots
        thin=sampling[sampling.case_id.eq(case)].set_index('thinning_step')
        cases.append(dict(case_id=case,flight_key=row['flight_key'],original_difference_m=row['signed_distance_difference_km']*1000,
            geometry_contribution_m=row['signed_gate_chord_difference_km']*1000,path_excess_contribution_m=row['signed_path_excess_difference_km']*1000,
            every_second_point_difference_m=thin.loc[2,'signed_difference_km']*1000,every_fourth_point_difference_m=thin.loc[4,'signed_difference_km']*1000,
            control_memberships_with_other_catalog_day_plan_overlap=int(controls.other_catalog_day_plan_overlap.sum()),
            control_memberships_with_missing_same_day_plan=int(controls.same_day_missions_without_plan.fillna('').ne('').sum()),
            median_coastal_model_wind_difference_knots=float(values.median()),max_coastal_model_wind_difference_knots=float(values.max()),
            position_accuracy_verified=False,actual_activation_verified=False,weather_reviewed=False,traffic_reviewed=False,
            causal_effect_estimated=False,fully_validated_comparison=False))
    case_summary=pd.DataFrame(cases);case_summary.to_csv(out/'five_case_summary.csv',index=False)
    boundary_root=getattr(args,'boundaries',None)
    boundary_summary={};boundary_inputs=[]
    if boundary_root is not None:
        boundary_root=boundary_root.resolve();boundary_summary=json.loads((boundary_root/'summary.json').read_text())
        boundary_hits=boundary_review(boundary_root,members,points,out)
        boundary_inputs=[boundary_root/'summary.json',boundary_root/'published_component_blocks.geojson',boundary_root/'provenance.json']
        boundary_count=int(boundary_hits.loc[boundary_hits.accepted_link_intersections.gt(0),['case_id','flight_key']].drop_duplicates().shape[0])
    else:boundary_count=None
    summary=dict(status='completed_with_research_gaps',cases=len(cases),fixed_memberships=len(members),unique_candidate_journeys=members.flight_key.nunique(),
        original_primary_population_retained=223,model_cells=len(samples),modeled_wind_comparison_cells=len(winds),
        missing_modeled_wind_comparison_cells=int((~winds.all_fixed_members_and_dates_available).sum()),
        raw_gate_rows_requested=accuracy_summary['requested_rows'],raw_gate_rows_matched=accuracy_summary['matched_rows'],literal_accuracy_values=accuracy_values,
        gate_source_bracket_max_seconds=float(source_brackets.bracket_seconds.max()),gate_source_bracket_max_km=float(source_brackets.bracket_link_km.max()),
        other_catalog_day_plan_overlap_control_memberships=int(control_summary.loc[control_summary.role.eq('control'),'other_catalog_day_plan_overlap'].sum()),
        cases_with_other_catalog_day_plan_overlap=int(case_summary.control_memberships_with_other_catalog_day_plan_overlap.gt(0).sum()),
        weather_advisory_polygons=len(features),weather_advisory_geometry_or_source_gaps=len(gaps),
        recovered_warning_hit_memberships=warnings.loc[warnings.accepted_link_intersections.gt(0),['case_id','flight_key']].drop_duplicates().shape[0],
        advisory_context_facts=len(facts),partial_archived_boundary_recovery=boundary_summary,
        fixed_memberships_intersecting_recovered_published_blocks=boundary_count,actual_activation_release_obtained=False,position_accuracy_verified=False,
        distance_correction_applied=False,weather_reviewed=False,traffic_reviewed=False,scientific_approval=False,causal_effect_estimated=False)
    write_json(out/'summary.json',summary)
    plot(out,decomp,sampling,winds)
    inputs=[root/n for n in ['prepared.json','preparation_provenance.json','fixed_case_memberships.csv','segment_geometry.csv','distance_geometry_decomposition.csv','sampling_sensitivity.csv','gate_source_brackets.csv']]
    inputs.extend([weather_root/'source_manifest.json',weather_root/'weather_advisory_manifest.json',weather_root/'gfs_samples.csv',accuracy/'summary.json',accuracy/'literal_accuracy_fields.csv',sources/'source_manifest.json',review/'faa_plan_interval_history.csv',*boundary_inputs])
    write_json(out/'provenance.json',dict(inputs=[identity(p) for p in inputs],implementation=identity(Path(__file__)),
        helpers=[identity(Path(__file__).parent/n) for n in ['pacific_case_validation.py','pacific_case_sources.py','pacific_raw_accuracy.py','memo_tracks.py','coastal_evidence_checks.py']],
        direct_weather_observations_complete=False,actual_activation_verified=False))
    body='<!doctype html><meta charset="utf-8"><title>Five-case validation</title><style>body{font:16px Arial;max-width:1180px;margin:35px auto;line-height:1.5}img{width:100%}table{border-collapse:collapse;font-size:13px}th,td{border:1px solid #ccc;padding:6px}pre{white-space:pre-wrap}</style><h1>Checking the five preliminary comparisons</h1>'
    body+='<p>All five cases and their original three control dates remain. This is a diagnostic follow-up, not a replacement for the full 223-record primary population. No comparison is fully validated as a launch impact.</p><img src="measurement_sensitivity.png" alt="Geometry contributions and sampling sensitivity">'
    body+='<p>Original distances are unchanged. Gate-to-gate chord and path-excess values describe geometry only; they do not remove circling or supply corrected distances. Point thinning shows sampling dependence, not true position error or a statistical confidence interval. Gate brackets and literal accuracy fields do not by themselves establish metre-level accuracy.</p>'
    body+='<h2>Weather and control-day context</h2><img src="modeled_wind_context.png" alt="Regional modeled wind comparisons"><p>GFS analyses are model estimates at fixed sites/pressure levels, not direct wind observations along complete Pacific flights. Archived SIGMET/CWA polygons have processing and completeness limits; an empty intersection screen does not establish clear weather. IEM documents incomplete CWA cancellation handling. Published launch-plan overlaps flag control review, not actual closure exposure. All primary/backup revisions remain separate.</p>'
    body+='<h2>What remains unresolved</h2><pre>'+html.escape(json.dumps(summary,indent=2))+'</pre><ul>'
    for name,label in [('five_case_summary.csv','Five-case results'),('fixed_control_plan_review.csv','All fixed controls and other mission plans'),('all_published_plan_overlaps.csv','Exact overlapping planning intervals and sources'),('fixed_date_modeled_wind_comparisons.csv','All wind comparisons including missing cells'),('coastal_weather_warning_screen.csv','Limited warning-polygon screen'),('flight_time_advisory_facts.csv','FAA facts near observed flight times'),('focused_restriction_requests.csv','Exact unsent boundary/activation requests'),('position_accuracy_request.json','Unsent position-accuracy clarification'),('provenance.json','Sources and code')]:body+='<li><a href="'+name+'">'+label+'</a></li>'
    body+='</ul><p>The original component boundaries, activation/release, physical identity, passage anchors and complete en-route conditions still require evidence. No source point was repaired, no controls were replaced and no review flags were promoted.</p>'
    if boundary_root is not None:
        body+='<h2>Partial boundary recovery</h2><img src="partial_published_boundaries.png" alt="Partial published component inventory"><p>Captured third-party source transcriptions now supply some independent component/time blocks, including daily schedules and remote Pacific pieces. They are not authenticated original notices, complete mission footprints or activation/release evidence. <a href="archived_component_link_screen.csv">Observed-link screen against this recovered subset</a>; a missing hit does not mean no launch effect.</p>'
    (out/'index.html').write_text(body);print(json.dumps(summary,indent=2));return summary


def add_arguments(p):
    """Register CLI arguments for five-case evidence integration."""
    p.add_argument('--case',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--boundaries',type=Path)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);add_arguments(p);finish(p.parse_args())
