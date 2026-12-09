"""Native-date model-weather and FAA context for the unchanged case studies.

Every original control date remains. Modeled winds, warning screens and captured
advisory wording are context, not actual flight-level weather or causal approval.
"""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import hashlib
import html
import json
import re
from urllib.request import Request,urlopen

import numpy as np
import pandas as pd
from shapely.geometry import LineString,shape
from shapely.strtree import STRtree

from circling_analysis import _point
from collect import HTTP
from coastal_gfs import indexed_ranges,range_bytes
from memo_common import fresh_output,identity,is_true,utc,write_json
from memo_tracks import segment_data,track_metrics
from pacific_case_sources import decode,SITES,PRESSURES
from pacific_comparison_context import airport_program,destination_time_candidate,dated_clock
from published_window_analysis import footprint_intersections

ANCHORS=['offshore_gate','coastal_midpoint','airport_gate']
AIRPORTS={'LAX','HNL','OGG','KOA','LIH','ITO','SFO','SAN','LAS','SEA','OAK','BUR','SNA','ONT','SMF','RNO'}
REGIONS={'ZLA','ZOA','ZAK','KZAK','ZHN','ZAN'}
NAMES={'SAN FRANCISCO':'SFO','SAN DIEGO':'SAN','LOS ANGELES':'LAX','HONOLULU':'HNL',
       'KAHULUI':'OGG','LIHUE':'LIH','KONA':'KOA'}


def airport_mentions(text):
    """Resolve full names before codes: SAN FRANCISCO must not become SAN."""
    normalized=' '.join(text.upper().split())
    for name,code in NAMES.items():
        normalized=re.sub(r'\b'+name+r'\b',code,normalized)
    return sorted(set(re.findall(r'\b(?:'+'|'.join(sorted(AIRPORTS))+r')\b',normalized)))


def observed_anchors(points,members):
    """Extract airport-gate, coastal-midpoint, and offshore-gate locations and GFS cycles for measurable clips."""
    sources=members.drop_duplicates('association_id').set_index('association_id')
    rows=[]
    if points.duplicated(['association_id','timestamp_utc']).any():raise ValueError('Repeated source points require review')
    for aid,frame in points.groupby('association_id'):
        m=sources.loc[aid]
        metric=track_metrics(frame)
        if not is_true(m.coastal_segment_measurable) or not metric['track_quality_ok']:
            raise ValueError('Native wind sampling requires an original accepted coastal clip')
        if not np.isclose(metric['distance_km'],m.distance_km,atol=1e-8,rtol=0):raise ValueError('Original distance changed')
        f=segment_data(frame)[0].reset_index(drop=True)
        midpoint=f.timestamp_utc.iloc[0]+(f.timestamp_utc.iloc[-1]-f.timestamp_utc.iloc[0])/2
        i=int(f.timestamp_utc.searchsorted(midpoint,side='right'))-1
        middle=(f.iloc[i].to_dict() if f.timestamp_utc.iloc[i]==midpoint else
                _point(f,i,(midpoint-f.timestamp_utc.iloc[i])/(f.timestamp_utc.iloc[i+1]-f.timestamp_utc.iloc[i])))
        outbound=m.Origin=='LAX'
        locations={'offshore_gate':f.iloc[-1 if outbound else 0],
                   'airport_gate':f.iloc[0 if outbound else -1],'coastal_midpoint':middle}
        for anchor,point in locations.items():
            rows.append(dict(association_id=aid,flight_key=m.flight_key,anchor=anchor,
                sample_site_id=aid+'|'+anchor,latitude=point['latitude'],longitude=point['longitude'],
                anchor_time_utc=point['timestamp_utc'],coastal_midpoint_utc=midpoint,
                before_cycle=midpoint.floor('6h'),after_cycle=midpoint.ceil('6h'),
                position_basis='Original gate / accepted-link midpoint; not repaired source data'))
    return pd.DataFrame(rows)


def collect_missing(cycles,existing,out):
    """Only missing requested cycle/range pairs; never accept a full GRIB file."""
    http=HTTP(out/'raw',timeout_seconds=40,attempts=2)
    records=[]
    for cycle in sorted(cycles):
        labels={label for c,label in existing if c==cycle}
        if len(labels)==6:continue
        url=f'https://noaa-gfs-bdp-pds.s3.amazonaws.com/gfs.{cycle:%Y%m%d}/{cycle:%H}/atmos/gfs.t{cycle:%H}z.pgrb2.0p25.f000'
        try:
            index=http.fetch(f'{cycle:%Y%m%d_%H}/index.idx',url+'.idx')
            wanted=[r for r in indexed_ranges(index.read_text()) if r['label'] not in labels]
            def fetch(chunk):
                """Download one declared GFS GRIB2 byte-range slice and return its SHA-256 identity record."""
                path=out/'raw'/f'{cycle:%Y%m%d_%H}'/(chunk['label']+'.grib2')
                request=Request(url,headers={'Range':f"bytes={chunk['start']}-{chunk['end']}",'User-Agent':'Capstone-Research/1.0'})
                with urlopen(request,timeout=50) as response:
                    data=range_bytes(response,chunk['start'],chunk['end']);etag=response.headers.get('ETag')
                path.write_bytes(data)
                return dict(status='retrieved',analysis_utc=cycle,url=url,byte_range=chunk,identity=identity(path),
                    etag=etag,retrieved_utc=datetime.now(timezone.utc).isoformat())
            with ThreadPoolExecutor(max_workers=3) as pool:records.extend(pool.map(fetch,wanted))
        except Exception as exc:
            records.append(dict(status='unavailable',analysis_utc=cycle,url=url,error=f'{type(exc).__name__}: {exc}'))
    write_json(out/'collection_manifest.json',dict(records=records,index_records=http.records,
        only_missing_declared_cycle_ranges=True,actual_weather_observation=False))
    return records


def range_inventory(manifests,cycles):
    """Merge retrieved GFS byte-range payloads across manifests for requested cycles while rejecting hash conflicts."""
    selected={}
    for manifest in manifests:
        for r in manifest['records']:
            if r.get('status')!='retrieved' or 'byte_range' not in r:continue
            cycle=utc(r['analysis_utc'])
            if cycle not in cycles:continue
            key=(cycle,r['byte_range']['label'])
            if key in selected and selected[key]['identity']['sha256']!=r['identity']['sha256']:
                raise ValueError('Conflicting cached model payload versions require review')
            selected[key]=r
    return selected


def sample_native(anchors,ranges,out):
    """Decode cached GFS GRIB2 slices at each observed coastal anchor site and bracketing cycle."""
    samples=[];sources=[]
    for (cycle,label),r in sorted(ranges.items()):
        path=Path(r['identity']['path'])
        if identity(path)['sha256']!=r['identity']['sha256']:raise ValueError('Cached model payload changed')
        selected=anchors[anchors.before_cycle.eq(cycle)|anchors.after_cycle.eq(cycle)]
        sites=[(row.sample_site_id,row.latitude,row.longitude) for row in selected.itertuples()]
        chunk=r['byte_range']
        rows=decode(path,cycle,chunk['parameters'],chunk['level'],sites=sites)
        for row in rows:
            aid,anchor=row.pop('site').split('|',1)
            row.update(association_id=aid,anchor=anchor,source_path=str(path),source_sha256=r['identity']['sha256'])
        samples.extend(rows);sources.append(r)
    columns=['analysis_utc','association_id','anchor','parameter','pressure_or_level','units','value']
    data=pd.DataFrame(samples) if samples else pd.DataFrame(columns=columns)
    data.to_csv(out/'native_anchor_model_samples.csv',index=False)
    write_json(out/'model_payload_sources.json',sources)
    return data


def fixed_grid_samples(cached,ranges,cycles):
    """Filter cached fixed-grid GFS samples to requested cycles and append non-conflicting decoded cells."""
    data=cached.copy();data.analysis_utc=pd.to_datetime(data.analysis_utc,utc=True)
    data=data[data.analysis_utc.isin(cycles)].copy()
    additions=[]
    for (cycle,label),r in sorted(ranges.items()):
        chunk=r['byte_range'];level=int(chunk['level'].split()[0]) if chunk['level'].endswith(' mb') else 0
        present=data[data.analysis_utc.eq(cycle)&data.parameter.isin(chunk['parameters'])&data.pressure_or_level.eq(level)]
        required={(site,parameter) for site,_,_ in SITES for parameter in chunk['parameters']}
        if set(zip(present.site,present.parameter))==required:continue
        # Retain cached values; conflicting partial cells cannot silently choose
        # the newer decode. The stage records every payload used.
        decoded=pd.DataFrame(decode(Path(r['identity']['path']),cycle,chunk['parameters'],chunk['level']))
        old=present.set_index(['site','parameter']).value.to_dict()
        for row in decoded.to_dict('records'):
            key=(row['site'],row['parameter'])
            if key in old:
                a=np.nan if pd.isna(old[key]) else float(old[key])
                b=np.nan if pd.isna(row['value']) else float(row['value'])
                if not np.isclose(a,b,equal_nan=True):raise ValueError('Conflicting fixed model cells')
            else:additions.append(row)
    if additions:data=pd.concat([data,pd.DataFrame(additions)],ignore_index=True)
    return data


def wind_contrasts(members,dates,samples,*,native):
    """Compute target minus equal-date control GFS wind-vector differences on native anchors or fixed sites."""
    f=samples[samples.parameter.isin(['UGRD','VGRD'])].copy()
    if len(f) and not f.units.eq('m s**-1').all():raise ValueError('Unexpected vector units')
    f.analysis_utc=pd.to_datetime(f.analysis_utc,utc=True)
    keys=(['association_id','anchor','analysis_utc','pressure_or_level','parameter'] if native else
          ['site','analysis_utc','pressure_or_level','parameter'])
    if f.duplicated(keys).any():raise ValueError('Duplicate model cells cannot silently average')
    lookup=f.set_index(keys).value.to_dict()
    rows=[]
    for case,group in members.groupby('case_id',sort=False):
        fixed=list(dates[dates.case_id.eq(case)].control_window_id)
        if len(fixed)!=3 or len(set(fixed))!=3:raise ValueError('Three original control dates required')
        target=group[group.role.eq('target')]
        if len(target)!=1:raise ValueError('Exactly one original target required')
        for phase in ['before','after']:
            for site in (ANCHORS if native else [s[0] for s in SITES]):
                for pressure in PRESSURES:
                    values=[]
                    for m in group.to_dict('records'):
                        if is_true(m['coastal_segment_measurable']):
                            midpoint=utc(m['measured_start_utc'])+(utc(m['measured_end_utc'])-utc(m['measured_start_utc']))/2
                            cycle=midpoint.floor('6h') if phase=='before' else midpoint.ceil('6h')
                        else:cycle=pd.NaT
                        prefix=(m['association_id'],site,cycle,pressure) if native else (site,cycle,pressure)
                        u,v=lookup.get((*prefix,'UGRD'),np.nan),lookup.get((*prefix,'VGRD'),np.nan)
                        values.append(dict(role=m['role'],window_id=m['window_id'],u=u,v=v,cycle=cycle))
                    t=next(r for r in values if r['role']=='target')
                    controls=[r for r in values if r['role']=='control']
                    complete_dates={r['window_id'] for r in controls}==set(fixed)
                    finite=all(pd.notna(r[k]) and np.isfinite(r[k]) for r in values for k in ['u','v'])
                    complete=complete_dates and finite
                    mean=pd.DataFrame(controls).groupby('window_id')[['u','v']].mean().mean() if complete else {'u':np.nan,'v':np.nan}
                    rows.append(dict(case_id=case,phase=phase,anchor_or_site=site,pressure_hpa=pressure,
                        all_original_peer_dates_present=complete_dates,all_fixed_members_and_cells_available=complete,
                        target_cycle=t['cycle'],target_u_ms=t['u'],target_v_ms=t['v'],
                        equal_date_control_u_ms=mean['u'],equal_date_control_v_ms=mean['v'],
                        modeled_vector_difference_knots=float(np.hypot(t['u']-mean['u'],t['v']-mean['v'])*3600/1852) if complete else None,
                        model_basis='Native observed anchors' if native else 'Original fixed regional grid sites',
                        actual_flight_pressure_level_known=False,used_to_correct_distance=False,weather_reviewed=False))
    return pd.DataFrame(rows)


def complete_cell_summary(values,expected):
    """Return median and maximum across expected model cells, or (None, None) if any cell is missing."""
    values=pd.to_numeric(pd.Series(values),errors='coerce')
    if len(values)!=expected or not values.notna().all() or not np.isfinite(values).all():
        return None,None
    return float(values.median()),float(values.max())


def warning_context(members,points,features):
    """Screen observed coastal clips against processed weather warning polygons in time and horizontal space."""
    geometries=[shape(f['geometry']) for f in features];tree=STRtree(geometries)
    tracks={aid:f for aid,f in points.groupby('association_id')}
    cache={};rows=[];hits=[]
    for m in members.to_dict('records'):
        aid=m['association_id']
        if aid not in cache:
            found=[]
            if is_true(m['coastal_segment_measurable']):
                frame=tracks[aid]
                if not track_metrics(frame)['track_quality_ok']:raise ValueError('Warning screen cannot bridge a rejected link')
                line=LineString(frame.sort_values('timestamp_utc')[['longitude','latitude']].to_numpy())
                for i in tree.query(line):
                    feature=features[int(i)];p=feature['properties']
                    if not (utc(p['start_utc'])<utc(m['measured_end_utc']) and utc(p['end_utc'])>utc(m['measured_start_utc'])):continue
                    feature_id='weather_'+str(int(i))
                    screened=dict(feature,properties=dict(p,window_id=feature_id))
                    if footprint_intersections(frame,[screened]):
                        found.append(dict(feature_id=feature_id,product=p['product'],product_id=p.get('PROD_ID'),
                            start_utc=p['start_utc'],end_utc=p['end_utc'],source_path=p['source_path']))
            cache[aid]=found
        found=cache[aid]
        rows.append(dict(case_id=m['case_id'],flight_key=m['flight_key'],association_id=aid,role=m['role'],
            recovered_horizontal_validity_hits=len(found) if is_true(m['coastal_segment_measurable']) else None,
            complete_weather_or_cancellation_history=False,weather_reviewed=False))
        hits.extend(dict(case_id=m['case_id'],flight_key=m['flight_key'],role=m['role'],**f,
            vertical_and_original_text_reviewed=False,actual_weather_disruption_verified=False) for f in found)
    return pd.DataFrame(rows),pd.DataFrame(hits)


def regional_lines(text):
    """Extract FAA advisory lines mentioning study airports, oceanic regions, or Vandenberg with section tags."""
    section='SUMMARY';rows=[];lines=text.splitlines()
    for number,line in enumerate(lines,1):
        stripped=line.strip()
        if not stripped:continue
        if stripped.endswith(':') and not re.search(r'\d',stripped):section=stripped[:-1]
        entity_text=stripped
        if number<len(lines):
            for name in NAMES:
                words=name.split()
                if len(words)==2 and re.search(r'\b'+words[0]+r'$',stripped,re.I) and re.match(r'\s*'+words[1]+r'\b',lines[number],re.I):
                    entity_text=re.sub(r'\b'+words[0]+r'$',name,stripped,flags=re.I)
        airports=airport_mentions(entity_text)
        regions=sorted(set(re.findall(r'\b(?:'+'|'.join(sorted(REGIONS))+r')\b',stripped.upper())))
        if not airports and not regions and not re.search(r'VANDENBERG',stripped,re.I):continue
        weather=bool(re.search(r'TSTM|THUNDERSTORM|CIGS|CEILING|WIND|VCTS|WEATHER',stripped,re.I))
        reservation=bool(re.search(r'ALTRV|STARLINK|VANDENBERG|NROL|USSF',stripped,re.I))
        rows.append(dict(source_line=number,section=section,literal_text=stripped,
            airport_mentions=';'.join(airports),regional_mentions=';'.join(regions),
            fact_kind='regional_weather_wording' if weather else 'reservation_or_launch_context' if reservation else 'airport_or_traffic_context',
            literal_time_qualifier=';'.join(re.findall(r'\b(?:AFTER|UNTIL)\s+\d{4}',stripped,re.I))))
    return rows


def traffic_context(manifest,members,dates,population):
    """Attach captured FAA regional lines and airport program arrival overlaps to members and control slots."""
    records=[];programs=[]
    if population.flight_key.duplicated().any():raise ValueError('Ambiguous reporting journey clock')
    arrival=population.set_index('flight_key').wheels_on_utc_derived.to_dict()
    for r in manifest['records']:
        if r.get('status')!='retrieved':continue
        path=Path(r['text_path'])
        if identity(path)['sha256']!=r['text_identity']['sha256']:raise ValueError('Captured FAA text changed')
        text=path.read_text()
        row=dict(r,text=text,facts=regional_lines(text))
        records.append(row)
        p=airport_program(r,text,airports=AIRPORTS)
        if p is not None:programs.append(p)
    facts=[];summaries=[];program_candidates=[]
    contexts=[]
    for m in members.to_dict('records'):
        contexts.append(dict(context_id='member|'+m['case_id']+'|'+m['window_id']+'|'+m['flight_key'],
            case_id=m['case_id'],flight_key=m['flight_key'],window_id=m['window_id'],role=m['role'],
            context_basis='observed_coastal_segment',start=m['measured_start_utc'] if is_true(m['coastal_segment_measurable']) else None,
            end=m['measured_end_utc'] if is_true(m['coastal_segment_measurable']) else None))
        for p in programs:
            candidate=destination_time_candidate(p,dict(Dest=m['Dest'],wheels_on_utc_derived=arrival.get(m['flight_key'])))
            if candidate:
                program_candidates.append(dict(case_id=m['case_id'],flight_key=m['flight_key'],role=m['role'],
                    **p,derived_arrival_utc=arrival[m['flight_key']],departure_scope_reviewed=False,
                    active_program_or_delay_verified=False))
    for d in dates.to_dict('records'):
        contexts.append(dict(context_id='slot|'+d['case_id']+'|'+d['control_window_id'],case_id=d['case_id'],
            flight_key=None,window_id=d['control_window_id'],role='fixed_control_slot',context_basis='assigned_clock_only_not_observed_exposure',
            start=d['start_utc'],end=d['end_utc']))
    for c in contexts:
        selected=[]
        if pd.notna(c['start']) and pd.notna(c['end']):
            a,b=utc(c['start']),utc(c['end'])
            selected=[r for r in records if a-pd.Timedelta(hours=6)<=utc(r['issued_utc'])<=b+pd.Timedelta(hours=6)]
            previous=[r for r in selected if r['title']=='OPERATIONS PLAN' and utc(r['issued_utc'])<=a]
            latest=max(previous,key=lambda r:utc(r['issued_utc'])) if previous else None
        else:a=b=None;latest=None
        relevant=set()
        for r in selected:
            for fact in r['facts']:
                relevant.add(r['url'])
                issued=utc(r['issued_utc'])
                facts.append(dict(**{k:c[k] for k in ['context_id','case_id','flight_key','window_id','role','context_basis']},
                    **fact,issued_utc=issued,issue_relation='before' if issued<a else 'during' if issued<b else 'after',
                    latest_prepassage_operations_plan=latest is not None and r['url']==latest['url'],
                    title=r['title'],source_url=r['url'],source_path=r['text_path'],source_sha256=r['text_identity']['sha256'],
                    actual_route_applicability_reviewed=False,actual_disruption_verified=False))
        summaries.append(dict(**{k:c[k] for k in ['context_id','case_id','flight_key','window_id','role','context_basis']},
            start_utc=a,end_utc=b,captured_context_advisories=len(relevant) if a is not None else None,
            latest_prepassage_operations_plan_url=latest['url'] if latest else None,
            latest_prepassage_operations_plan_issued_utc=latest['issued_utc'] if latest else None,
            advisory_revision_history_complete=False,traffic_reviewed=False))
    program_columns=['case_id','flight_key','role','airport','program_kind','url','start_utc','end_utc',
                     'departure_scope_reviewed','active_program_or_delay_verified']
    fact_columns=['context_id','case_id','flight_key','window_id','role','context_basis','source_line','section',
        'literal_text','airport_mentions','regional_mentions','fact_kind','literal_time_qualifier','issued_utc',
        'issue_relation','latest_prepassage_operations_plan','title','source_url','source_path','source_sha256',
        'actual_route_applicability_reviewed','actual_disruption_verified']
    return pd.DataFrame(facts,columns=fact_columns),pd.DataFrame(summaries),pd.DataFrame(programs),(
        pd.DataFrame(program_candidates) if program_candidates else pd.DataFrame(columns=program_columns))


def run(args):
    """Assemble native-anchor and fixed-grid GFS wind contrasts, warning screens, and FAA regional traffic context."""
    cases_root,cached,review=args.cases.resolve(),args.cached_case.resolve(),args.review.resolve()
    inputs=[cases_root/name for name in ['case_inventory.csv','original_case_memberships.csv',
        'original_fixed_control_slots.csv','selected_observed_coastal_clips.parquet']]
    inputs += [cached/'sources/source_manifest.json',cached/'sources/gfs_samples.csv',
        cached/'final/weather_advisory_polygons.geojson',cached/'final/weather_advisory_gaps.json',
        args.faa_manifest.resolve(),args.declaration.resolve(),review/'2026-08/population.parquet',
        review/'fixed_peer_surface_comparisons.csv']
    manifests=[inputs[4],*(args.extra_gfs or [])]
    out=fresh_output(args.out,[*inputs,*manifests])
    cases=pd.read_csv(inputs[0]);members=pd.read_csv(inputs[1]);dates=pd.read_csv(inputs[2]);points=pd.read_parquet(inputs[3])
    anchors=observed_anchors(points,members);anchors.to_csv(out/'observed_model_anchor_requests.csv',index=False)
    cycles=set(anchors.before_cycle)|set(anchors.after_cycle)
    source_manifests=[json.loads(Path(p).read_text()) for p in manifests]
    ranges=range_inventory(source_manifests,cycles)
    if args.collect_missing:
        collected=collect_missing(cycles,ranges,out)
        ranges=range_inventory([*source_manifests,dict(records=collected)],cycles)
    samples=sample_native(anchors,ranges,out)
    native=wind_contrasts(members,dates,samples,native=True);native.to_csv(out/'native_anchor_fixed_date_wind_comparisons.csv',index=False)
    fixed_samples=fixed_grid_samples(pd.read_csv(inputs[5]),ranges,cycles)
    fixed_samples.to_csv(out/'fixed_grid_model_samples.csv',index=False)
    fixed=wind_contrasts(members,dates,fixed_samples,native=False)
    fixed.to_csv(out/'fixed_grid_date_wind_comparisons.csv',index=False)
    features=json.loads(inputs[6].read_text())['features'];gaps=json.loads(inputs[7].read_text())
    warning_rows,warning_hits=warning_context(members,points,features)
    warning_rows.to_csv(out/'coastal_weather_warning_context.csv',index=False)
    warning_hits.to_csv(out/'coastal_weather_warning_hit_records.csv',index=False)
    facts,context,programs,candidates=traffic_context(json.loads(inputs[8].read_text()),members,dates,pd.read_parquet(inputs[10]))
    facts.to_csv(out/'faa_regional_context_facts.csv',index=False);context.to_csv(out/'faa_context_by_member_and_slot.csv',index=False)
    earlier=facts[facts.latest_prepassage_operations_plan & facts.context_basis.eq('observed_coastal_segment')].copy()
    earlier.to_csv(out/'latest_prepassage_operations_plan_facts.csv',index=False)
    programs.to_csv(out/'published_regional_airport_programs.csv',index=False);candidates.to_csv(out/'candidate_destination_program_overlaps.csv',index=False)
    surface=pd.read_csv(inputs[11]).merge(cases[['event_id','flight_key']].rename(columns={'flight_key':'target_flight_key'}),
        on=['event_id','target_flight_key'],how='inner',validate='many_to_one')
    surface.to_csv(out/'original_fixed_peer_surface_context.csv',index=False)
    case_rows=[]
    for c in cases.to_dict('records'):
        wind=native[native.case_id.eq(c['case_id'])]
        known=wind.modeled_vector_difference_knots.dropna()
        fixed_coast=fixed[fixed.case_id.eq(c['case_id'])&fixed.anchor_or_site.isin(['LAX_coast','coastal_mid','coastal_entry'])].modeled_vector_difference_knots.dropna()
        native_median,native_max=complete_cell_summary(wind.modeled_vector_difference_knots,24)
        fixed_median,fixed_max=complete_cell_summary(fixed_coast,24)
        own_members=members[members.case_id.eq(c['case_id'])]
        own_dates=dates[dates.case_id.eq(c['case_id'])]
        context_status=('fixed_peer_date_missing' if own_dates.missing_fixed_peer.map(is_true).any() else
                        'coastal_segment_missing' if not own_members.coastal_segment_measurable.map(is_true).all() else
                        'model_fields_missing' if native_median is None or fixed_median is None else 'all_declared_cells_available')
        own=warning_rows[warning_rows.case_id.eq(c['case_id'])]
        case_facts=facts[facts.case_id.eq(c['case_id'])&facts.context_basis.eq('observed_coastal_segment')]
        case_rows.append(dict(case_id=c['case_id'],slug=c['slug'],flight_key=c['flight_key'],original_status=c['status'],
            fixed_control_dates=3,complete_native_wind_cells=len(known),expected_native_wind_cells=24,
            median_native_modeled_vector_difference_knots=native_median,max_native_modeled_vector_difference_knots=native_max,
            median_fixed_coastal_vector_difference_knots=fixed_median,max_fixed_coastal_vector_difference_knots=fixed_max,
            wind_context_status=context_status,
            member_warning_hit_rows=int(own.recovered_horizontal_validity_hits.fillna(0).gt(0).sum()),
            captured_regional_advisories=case_facts.source_url.nunique(),
            weather_reviewed=False,traffic_reviewed=False,actual_activation_verified=False,
            calibrated_position_accuracy_verified=False,causal_effect_estimated=False))
    result=pd.DataFrame(case_rows);result.to_csv(out/'case_weather_traffic_summary.csv',index=False)
    write_json(out/'unassessed_weather_source_records.json',gaps)
    write_json(out/'scope_declaration.json',json.loads(inputs[9].read_text()))
    write_json(out/'fixed_grid_sensitivity_design.json',dict(sites=SITES,pressure_levels_hpa=PRESSURES,
        plotted_coastal_sites=['LAX_coast','coastal_mid','coastal_entry'],
        basis='Reuse the original fixed regional-grid design as a location-constant sensitivity; no sites or pressure levels selected by new wind/distance outcomes',
        observed_anchor_locations_can_depend_on_route=True,independent_weather_comparability_established=False))
    summary=dict(status='completed_with_research_gaps',case_studies=len(cases),original_memberships=len(members),
        fixed_control_slots=len(dates),missing_fixed_peer_slots=int(dates.missing_fixed_peer.sum()),
        distinct_observed_source_scopes=anchors.association_id.nunique(),observed_anchor_requests=len(anchors),
        required_native_model_cycles=len(cycles),available_model_ranges=len(ranges),native_model_samples=len(samples),
        wind_comparison_cells=len(native),complete_wind_comparison_cells=int(native.all_fixed_members_and_cells_available.sum()),
        fixed_grid_wind_comparison_cells=len(fixed),complete_fixed_grid_wind_comparison_cells=int(fixed.all_fixed_members_and_cells_available.sum()),
        cases_with_complete_native_wind_context=int(result.complete_native_wind_cells.eq(24).sum()),
        processed_weather_polygon_records=len(features),unassessed_weather_records=len(gaps),
        memberships_with_recovered_warning_hits=int(warning_rows.recovered_horizontal_validity_hits.fillna(0).gt(0).sum()),
        distinct_FAA_context_sources=facts.source_url.nunique(),FAA_context_fact_memberships=len(facts),
        candidate_destination_program_overlaps=len(candidates),
        scientific_flags_promoted=False,control_dates_replaced=False,wind_used_to_correct_distance=False,
        actual_activation_release_obtained=False,causal_effect_estimated=False)
    write_json(out/'summary.json',summary)
    write_json(out/'provenance.json',dict(inputs=[identity(p) for p in [*inputs,*map(Path,manifests[1:])]],
        implementation=[identity(Path(__file__)),*[identity(Path(__file__).with_name(name)) for name in [
            'pacific_case_sources.py','pacific_comparison_context.py','memo_tracks.py','memo_common.py',
            'circling_analysis.py','published_window_analysis.py','pipeline.py','pipeline_commands.py']]],
        time_basis='Native observed coastal midpoint brackets; captured issue times and literal published program periods, not verified disruption/activation',
        model_is_not_direct_observation=True,all_fixed_dates_retained=True,raw_surveillance_files_read=False))
    report(out,result,summary)
    print(json.dumps(summary,indent=2));return summary


def report(out,cases,summary):
    """Plot native versus fixed-grid coastal wind differences and render the HTML weather and traffic report."""
    import matplotlib.pyplot as plt
    fig,ax=plt.subplots(figsize=(11,7))
    for i,r in enumerate(cases.itertuples()):
        if pd.notna(r.median_native_modeled_vector_difference_knots):
            ax.plot([r.median_native_modeled_vector_difference_knots,r.max_native_modeled_vector_difference_knots],[i-.12,i-.12],color='#7893a8',lw=3)
            ax.scatter(r.median_native_modeled_vector_difference_knots,i-.12,color='#1b648c',s=35,zorder=3)
            ax.plot([r.median_fixed_coastal_vector_difference_knots,r.max_fixed_coastal_vector_difference_knots],[i+.12,i+.12],color='#ba9d76',lw=3)
            ax.scatter(r.median_fixed_coastal_vector_difference_knots,i+.12,color='#aa732c',s=30,zorder=3)
        else:ax.text(.02,i,{'fixed_peer_date_missing':'Fixed peer date missing',
            'coastal_segment_missing':'Coastal segment missing','model_fields_missing':'Declared model cells missing'}.get(r.wind_context_status,r.wind_context_status),
            transform=ax.get_yaxis_transform(),va='center',fontsize=9,color='#666')
    labels=[r.flight_key.split('|')[1]+r.flight_key.split('|')[2]+' · '+r.flight_key.split('|')[0] for r in cases.itertuples()]
    ax.set_yticks(range(len(cases)),labels);ax.invert_yaxis();ax.set_xlim(left=0)
    ax.set_xlabel('Modeled target vs equal-date control wind-vector difference (knots)')
    ax.set_title('Coastal model context · median dot to maximum line')
    from matplotlib.lines import Line2D
    ax.legend(handles=[Line2D([0],[0],color='#1b648c',marker='o',label='Observed-anchor context'),
        Line2D([0],[0],color='#aa732c',marker='o',label='Fixed coastal-grid context')],loc='lower right',fontsize=9)
    ax.spines[['top','right']].set_visible(False)
    fig.text(.5,.015,'Three observed anchors × four pressure levels × two midpoint-bracketing analyses. Flight pressure level unknown.',ha='center',fontsize=9)
    fig.tight_layout(rect=(0,.045,1,1));fig.savefig(out/'native_wind_context.png',dpi=160);plt.close(fig)
    body='<h1>Weather and traffic context: original case studies</h1><p>All14 case studies,48 memberships and42 fixed control-date slots remain. This review tests possible context differences without changing routes, correcting distance or excluding controls. Actual restriction activation/release remains unknown.</p><img src="native_wind_context.png" alt="Native-anchor modeled wind differences; unavailable fixed comparisons remain explicitly missing">'
    body+='<h2>What the wind chart means</h2><p>GFS f000 model fields were sampled at each observed offshore crossing, coastal midpoint and airport-radius crossing. The four predefined pressure levels are all retained; none is asserted to be the aircraft altitude. The two analyses bracket each native coastal midpoint. Peers are averaged within each original date, then all three dates receive equal weight. Missing dates/segments/fields withhold the contrast.</p>'
    body+='<p>'+str(summary['cases_with_complete_native_wind_context'])+' cases have all24 requested comparison cells. Differences in model vectors are possible confounding context, not proof of why an aircraft took a route, observed flight-level winds, position accuracy, meteorological comparability or a launch effect.</p>'
    body+='<p>Observed-anchor sampling also changes location when flights take different paths; it is not an independent weather control. The orange fixed-grid sensitivity uses the original three coastal locations at the same pressure levels and native cycles. Full six-site coastal/oceanic fixed-grid results remain exported. Neither series corrects distance or certifies weather comparability.</p>'
    body+='<h2>Warnings and FAA traffic wording</h2><p>'+str(summary['memberships_with_recovered_warning_hits'])+' memberships intersect recovered processed warning polygons/validity; '+str(summary['unassessed_weather_records'])+' weather source/geometry records remain unassessed. This is a horizontal published-validity screen, not confirmation of a storm or complete warning/cancellation coverage.</p>'
    body+='<p>FAA context retains exact source lines, sections, issue times and whether a message was before/during/after the observed coast segment. All42 control slots also have a separately labeled assigned-clock context, including missing peers. Latest earlier operations plans are identified, but forecasts and later reports are not converted into actual disruptions. Full airport names are resolved before codes: “SAN FRANCISCO” is SFO, not SAN.</p>'
    earlier=pd.read_csv(out/'latest_prepassage_operations_plan_facts.csv')
    sample=earlier[earlier.section.isin(['TERMINAL CONSTRAINTS','EN ROUTE CONSTRAINTS']) &
        (earlier.fact_kind.eq('regional_weather_wording')|earlier.literal_text.str.contains('KZAK|ZAN',regex=True))]
    sample=sample[['issued_utc','section','literal_text','source_url']].drop_duplicates()
    body+='<h3>Captured earlier planning context</h3><p>These are source statements, not findings that the listed flights encountered the condition. ZAN/KZAK reservation wording does not establish Hawaii-route applicability; other-airport constraints are not LAX restrictions.</p>'
    for r in sample.itertuples():
        body+='<p>'+html.escape(str(r.issued_utc))+' · '+html.escape(r.literal_text)+' <a href="'+html.escape(r.source_url,quote=True)+'">FAA source</a></p>'
    body+='<p>'+str(summary['candidate_destination_program_overlaps'])+' candidate destination/program-period overlaps were found in the captured title-screened archive. This does not establish absence of traffic measures, complete revision history, departure-scope applicability or an actual EDCT/delay. Regional ZLA/ZOA weather, other-airport constraints and ZAN/KZAK reservations are not automatically assigned to these flights.</p>'
    for name,label in [('case_weather_traffic_summary.csv','Every original case and remaining limitations'),('observed_model_anchor_requests.csv','Fixed observed anchor requests'),('native_anchor_fixed_date_wind_comparisons.csv','All336 native wind comparison cells, including missing'),('fixed_grid_date_wind_comparisons.csv','All672 fixed coastal/oceanic grid comparisons'),('native_anchor_model_samples.csv','Native model cells and grid distances'),('model_payload_sources.json','Exact cached/new model payload identities'),('coastal_weather_warning_context.csv','All memberships and warning-screen missingness'),('unassessed_weather_source_records.json','Unassessed weather records'),('faa_regional_context_facts.csv','Literal FAA facts with native issue chronology'),('latest_prepassage_operations_plan_facts.csv','All earlier operations-plan facts for observed passages'),('faa_context_by_member_and_slot.csv','Observed-member versus assigned-slot context'),('published_regional_airport_programs.csv','Published proposals/programs/cancellations retained separately'),('candidate_destination_program_overlaps.csv','Destination/time candidates with scope unreviewed'),('original_fixed_peer_surface_context.csv','Original endpoint surface checks'),('scope_declaration.json','Prior design declaration'),('fixed_grid_sensitivity_design.json','Existing fixed-grid sensitivity and location caveat'),('provenance.json','Inputs and implementation')]:body+='<p><a href="'+name+'">'+html.escape(label)+'</a></p>'
    css='body{font:16px/1.5 system-ui;max-width:1150px;margin:35px auto;padding:0 20px;color:#263e50}img{width:100%}a{color:#176293}'
    (out/'index.html').write_text('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Pacific weather and traffic review</title><style>'+css+'</style>'+body)


def add_arguments(parser):
    """Register CLI arguments for the Pacific weather and traffic context review."""
    for name in ['cases','cached-case','faa-manifest','review','declaration','out']:parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--extra-gfs',type=Path,nargs='*',default=[])
    parser.add_argument('--collect-missing',action='store_true',help='Collect only missing declared public GFS cycle/range pairs')


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__);add_arguments(parser);run(parser.parse_args())
