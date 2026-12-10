"""Resolve recorded route tokens against the correct archived NASR cycle.

Only explicit direct legs and fully checked airway subsequences are drawn.
SID/STAR metadata are retained without inventing runway/vector/procedure geometry.
"""
from collections import defaultdict
from datetime import date
import json
from pathlib import Path
import re
import zipfile

import numpy as np
import pandas as pd
from circling_analysis import GEOD


CYCLES=[('2026-06-11','2026-07-09'),('2026-07-09','2026-08-06')]


def cycle_for(when):
    """Return the dated NASR AIRAC cycle start date strictly enclosing `when`, rejecting boundary dates."""
    day=pd.Timestamp(when).tz_convert('UTC').date()
    for start,end in CYCLES:
        a,b=date.fromisoformat(start),date.fromisoformat(end)
        # Exact AIRAC cutover time is not established by the date-only archive.
        if day==a:raise ValueError('Cycle-boundary date needs verified effectivity time')
        if a<day<b:return start
    raise ValueError('No dated navigation cycle covering this instant')


def csv_member(root,cycle,group,member):
    """Read a NASR CSV member from `group.zip` and verify that all `EFF_DATE` rows match `cycle`."""
    with zipfile.ZipFile(Path(root)/'raw/nasr'/cycle/(group+'.zip')) as archive:
        frame=pd.read_csv(archive.open(member),dtype=str,keep_default_na=False)
    if frame.empty or 'EFF_DATE' not in frame or not frame.EFF_DATE.str.replace('/','-').eq(cycle).all():
        found=sorted(set(frame.EFF_DATE)) if 'EFF_DATE' in frame else ['missing EFF_DATE']
        raise ValueError(f'NASR member effective date mismatch: {member}; expected {cycle}; found {found}')
    return frame


def coordinate_token(token):
    """Parse a DDMM[NS]/DDDMM[EW] route token into validated `(longitude, latitude)` decimal degrees, or return None."""
    match=re.fullmatch(r'(\d{2})(\d{2})([NS])/(\d{3})(\d{2})([EW])',token)
    if not match:return None
    latdeg,latmin,ns,londeg,lonmin,ew=match.groups();latdeg,latmin,londeg,lonmin=map(int,[latdeg,latmin,londeg,lonmin])
    if latmin>=60 or lonmin>=60 or latdeg>90 or londeg>180 or (latdeg==90 and latmin) or (londeg==180 and lonmin):
        raise ValueError('Invalid explicit route coordinate')
    return ((londeg+lonmin/60)*(-1 if ew=='W' else 1),(latdeg+latmin/60)*(-1 if ns=='S' else 1))


class Navigation:
    """Dated FAA NASR navigation index for resolving route fixes, navaids, airports, and airways."""
    def __init__(self,root,cycle):
        """Load dated NASR fix, navaid, airport, airway, and procedure tables for `cycle`."""
        self.cycle=cycle;self.points=defaultdict(list);self.procedures=set();self.source_audit=[]
        def load(group,member,columns):
            """Load `member` from its standalone NASR archive or `ALL_CSV.zip`, logging effective-date audit status."""
            preferred=Path(root)/'raw/nasr'/cycle/(group+'.zip')
            try:
                frame=csv_member(root,cycle,group,member)
                if not set(columns)<=set(frame.columns):raise ValueError('Missing required member columns: '+member)
                self.source_audit.append(dict(cycle=cycle,group=group,member=member,archive=str(preferred),status='accepted_exact_effective_date',problem=''))
                return frame
            except (OSError,ValueError,KeyError,zipfile.BadZipFile) as exc:
                self.source_audit.append(dict(cycle=cycle,group=group,member=member,archive=str(preferred),status='rejected_unavailable_or_effective_date_mismatch',problem=str(exc)[:300]))
            combined=preferred.with_name('ALL_CSV.zip')
            if combined.exists():
                try:
                    with zipfile.ZipFile(combined) as archive:
                        matches=[n for n in archive.namelist() if n.split('/')[-1]==member]
                        if len(matches)!=1:raise ValueError('Missing/ambiguous combined CSV member')
                        frame=pd.read_csv(archive.open(matches[0]),dtype=str,keep_default_na=False)
                    dates=sorted(set(frame.EFF_DATE))
                    if frame.empty or not frame.EFF_DATE.str.replace('/','-').eq(cycle).all():raise ValueError('Combined member effective dates: '+str(dates))
                    if not set(columns)<=set(frame.columns):raise ValueError('Missing required combined member columns: '+member)
                    self.source_audit.append(dict(cycle=cycle,group=group,member=member,archive=str(combined),status='accepted_exact_effective_date',problem=''))
                    return frame
                except (OSError,ValueError,KeyError,zipfile.BadZipFile) as exc:
                    self.source_audit.append(dict(cycle=cycle,group=group,member=member,archive=str(combined),status='rejected_unavailable_or_effective_date_mismatch',problem=str(exc)[:300]))
            # Retain other independently dated members from the same cycle.
            # Missing airway/procedure definitions do not erase valid waypoint data.
            return pd.DataFrame(columns=columns)
        for group,member,ids in [('FIX','FIX_BASE.csv',['FIX_ID']),('NAV','NAV_BASE.csv',['NAV_ID']),('APT','APT_BASE.csv',['ARPT_ID','ICAO_ID'])]:
            frame=load(group,member,['EFF_DATE',*ids,'LAT_DECIMAL','LONG_DECIMAL'])
            for ordinal,r in enumerate(frame.to_dict('records'),1):
                lat=pd.to_numeric(r['LAT_DECIMAL'],errors='coerce');lon=pd.to_numeric(r['LONG_DECIMAL'],errors='coerce')
                if not np.isfinite([lat,lon]).all() or not -90<=lat<=90 or not -180<=lon<=180:continue
                for field in ids:
                    if r[field]:self.points[r[field]].append(dict(longitude=float(lon),latitude=float(lat),group=group,member=member,csv_record_ordinal=ordinal,
                        region=r.get('ICAO_REGION_CODE',''),country=r.get('COUNTRY_CODE','')))
        self.airways=load('AWY','AWY_BASE.csv',['AWY_ID','AWY_LOCATION','AIRWAY_STRING'])
        self.airway_segments=load('AWY','AWY_SEG_ALT.csv',['AWY_ID','AWY_LOCATION','FROM_POINT','TO_POINT','AWY_SEG_GAP_FLAG'])
        self.dp=load('DP','DP_RTE.csv',['DP_COMPUTER_CODE']);self.star=load('STAR','STAR_RTE.csv',['STAR_COMPUTER_CODE'])
        for frame,column in [(self.dp,'DP_COMPUTER_CODE'),(self.star,'STAR_COMPUTER_CODE')]:
            for code in frame[column]:self.procedures.update(p for p in code.split('.') if any(c.isdigit() for c in p))

    def point(self,token):
        """Resolve an explicit coordinate or unique dated NASR point, or classify unresolved/ambiguous/metadata-only tokens."""
        explicit=coordinate_token(token)
        if explicit is not None:return dict(token=token,status='explicit_recorded_coordinate',longitude=explicit[0],latitude=explicit[1],source_records=[])
        candidates=self.points.get(token,[])
        coordinates={(round(p['longitude'],8),round(p['latitude'],8)) for p in candidates}
        if len(coordinates)==1:
            lon,lat=next(iter(coordinates));return dict(token=token,status='resolved_dated_NASR',longitude=lon,latitude=lat,source_records=candidates)
        status='ambiguous_navigation_id' if len(coordinates)>1 else 'procedure_metadata_only' if token in self.procedures else 'airway_definition_only' if token in set(self.airways.AWY_ID) else 'unresolved_token'
        return dict(token=token,status=status,longitude=None,latitude=None,source_records=candidates)

    def airway(self,name,entry,exit):
        """Return the unique unbroken airway point sequence between `entry` and `exit`, or None if gapped or ambiguous."""
        candidates=self.airways[self.airways.AWY_ID.eq(name)];paths=[]
        for row in candidates.itertuples():
            sequence=row.AIRWAY_STRING.split()
            if sequence.count(entry)!=1 or sequence.count(exit)!=1:continue
            a,b=sequence.index(entry),sequence.index(exit)
            path=sequence[a:b+1] if a<=b else list(reversed(sequence[b:a+1]))
            if len(path)<2:continue
            checks=self.airway_segments[self.airway_segments.AWY_ID.eq(name)&self.airway_segments.AWY_LOCATION.eq(row.AWY_LOCATION)]
            good=True
            for x,y in zip(path,path[1:]):
                link=checks[(checks.FROM_POINT.eq(x)&checks.TO_POINT.eq(y))|(checks.FROM_POINT.eq(y)&checks.TO_POINT.eq(x))]
                # Missing or explicitly broken segment is not silently bridged.
                if link.empty or not link.AWY_SEG_GAP_FLAG.eq('N').all():good=False;break
            if good:paths.append(path)
        unique={tuple(p) for p in paths}
        return list(next(iter(unique))) if len(unique)==1 else None


def geodesic_link(a,b,maximum_step_km=20):
    """Sample WGS84 geodesic points between `a` and `b` spaced by at most `maximum_step_km`."""
    meters=GEOD.inv(*a,*b)[2]
    count=max(0,int(np.ceil(meters/(maximum_step_km*1000)))-1)
    return [a,*GEOD.npts(*a,*b,count),b] if count else [a,b]


def resolve_route(route,nav):
    """Parse a dot-separated route string into resolved tokens, explicit direct/airway geodesic legs, and gap records."""
    if route is None or pd.isna(route):return [],[],[dict(status='route_unavailable',token='')]
    parts=re.split(r'(\.+)',route);tokens=parts[::2];separators=parts[1::2]
    points=[dict(index=i,**nav.point(t)) for i,t in enumerate(tokens)]
    links=[];unresolved=[]
    known=lambda p:p['longitude'] is not None
    for i,p in enumerate(points):
        if not known(p) and p['status']!='airway_definition_only':unresolved.append(dict(token=p['token'],index=i,status=p['status']))
    for i in range(len(tokens)-1):
        a,b=points[i],points[i+1]
        if separators[i]=='..' and known(a) and known(b):
            links.append(dict(start_token=a['token'],end_token=b['token'],basis='explicit_direct_leg',
                coordinates=geodesic_link((a['longitude'],a['latitude']),(b['longitude'],b['latitude']))))
        elif separators[i]=='..':unresolved.append(dict(token=a['token']+'..'+b['token'],index=i,status='direct_leg_endpoint_unresolved'))
    for i in range(1,len(tokens)-1):
        if not re.fullmatch(r'[A-Z]{1,2}\d+',tokens[i]) or tokens[i] in nav.procedures:continue
        if separators[i-1]!='.' or separators[i]!='.':continue
        path=nav.airway(tokens[i],tokens[i-1],tokens[i+1])
        if path is None:
            unresolved.append(dict(token=tokens[i],index=i,status='airway_path_unresolved_or_gapped'));continue
        resolved=[nav.point(t) for t in path]
        if not all(known(p) for p in resolved):
            unresolved.append(dict(token=tokens[i],index=i,status='airway_point_unresolved'));continue
        for a,b in zip(resolved,resolved[1:]):
            links.append(dict(start_token=a['token'],end_token=b['token'],airway=tokens[i],basis='dated_airway_subsequence',
                coordinates=geodesic_link((a['longitude'],a['latitude']),(b['longitude'],b['latitude']))))
    return points,links,unresolved


def build_navigation(plans,sources,out):
    """Resolve recorded route snapshots against dated NASR cycles and write token, gap, case, audit, and GeoJSON outputs."""
    snapshots=pd.read_csv(plans/'route_snapshots.csv');navs={};nav_errors={};point_rows=[];gap_rows=[];features=[];cases=[]
    for r in snapshots.to_dict('records'):
        cycle=cycle_for(r['cutoff_utc'])
        if cycle not in navs:
            try:navs[cycle]=Navigation(sources,cycle)
            except (OSError,ValueError,zipfile.BadZipFile) as exc:
                navs[cycle]=None;nav_errors[cycle]=f'{type(exc).__name__}: {str(exc)[:200]}'
        case_id='route_'+__import__('hashlib').sha256((r['flight_key']+'|'+r['snapshot_basis']).encode()).hexdigest()[:16]
        if navs[cycle] is None:
            points,links,gaps=[],[],[dict(status='navigation_cycle_source_unavailable_or_invalid',token='',source_problem=nav_errors[cycle])]
        else:points,links,gaps=resolve_route(r['last_usable_route_key'],navs[cycle])
        meta=dict(case_id=case_id,flight_key=r['flight_key'],role=r['role'],window_id=r['window_id'],snapshot_basis=r['snapshot_basis'],navigation_cycle=cycle,
            newer_unavailable_route_message=r['newer_unavailable_route_message'],current_clearance_verified=False,intended_passage_reviewed=False)
        for p in points:point_rows.append({**meta,**p,'source_records':json.dumps(p['source_records'])})
        for gap in gaps:gap_rows.append(dict(**meta,**gap))
        for link in links:features.append(dict(type='Feature',properties=dict(**meta,**{k:v for k,v in link.items() if k!='coordinates'}),geometry=dict(type='LineString',coordinates=link['coordinates'])))
        cases.append(dict(**meta,recorded_route_text=r['last_usable_route_key'] if pd.notna(r['last_usable_route_key']) else None,
            tokens=len(points),resolved_coordinate_tokens=sum(p['longitude'] is not None for p in points),partial_planned_legs=len(links),
            omitted_procedure_or_unresolved_items=len(gaps),complete_procedure_geometry=False,route_timing_verified=False))
    pd.DataFrame(point_rows,columns=['case_id','flight_key','role','window_id','snapshot_basis','navigation_cycle','newer_unavailable_route_message',
        'current_clearance_verified','intended_passage_reviewed','index','token','status','longitude','latitude','source_records']).to_csv(out/'resolved_route_tokens.csv',index=False)
    pd.DataFrame(gap_rows).to_csv(out/'route_geometry_gaps.csv',index=False)
    pd.DataFrame(cases).to_csv(out/'route_geometry_cases.csv',index=False)
    pd.DataFrame([r for nav in navs.values() if nav is not None for r in nav.source_audit]).to_csv(out/'navigation_source_date_audit.csv',index=False)
    (out/'recorded_plan_partial_legs.geojson').write_text(json.dumps(dict(type='FeatureCollection',features=features),indent=2))
    return cases,features,point_rows
