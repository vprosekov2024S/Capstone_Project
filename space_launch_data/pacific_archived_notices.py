"""Parse captured third-party notice transcriptions, not actual activation records.

CARF polygons use the existing strict parser. Limited ICAO NOTAMN support covers
    explicit DDMM polygons and limited daily/date-range D) schedules only.
Unsupported schedules/curves/cancellations remain unassessed; no shape is repaired.
"""
import argparse
from html.parser import HTMLParser
import json
from pathlib import Path
import re

import pandas as pd
from shapely.geometry import Polygon,mapping

from coastal_evidence_checks import observed_links_in_window
from memo_common import fresh_output,identity,write_json
from restriction_catalog import parse_carf,compact_time,coordinate


class LiteralPre(HTMLParser):
    """Extract literal text blocks inside HTML `<pre>` elements without altering formatting."""
    def __init__(self):
        """Initialize HTML preformatted-block capture state and collected text list."""
        super().__init__();self.current=None;self.values=[]
    def handle_starttag(self,tag,attrs):
        """Start buffering text when entering an HTML pre element."""
        if tag=='pre':self.current=[]
    def handle_data(self,text):
        """Append character data while inside an active pre element."""
        if self.current is not None:self.current.append(text)
    def handle_endtag(self,tag):
        """Finalize and store buffered text when closing an HTML pre element."""
        if tag=='pre' and self.current is not None:self.values.append(''.join(self.current));self.current=None


def parse_notice(text):
    """Parse a CARF or supported ICAO NOTAMN transcription into mission geometry and separate published time blocks."""
    normalized=' '.join(text.split())
    mission=re.search(r'\bSTARLINK\s+G?(\d+-\d+)\b',normalized,re.I)
    if not mission:raise ValueError('No explicit supported mission name')
    if normalized.startswith('!CARF '):
        parsed=parse_carf(normalized)
        ring=parsed['geometry']['coordinates'][0]
        if any(abs(b[0]-a[0])>180 for a,b in zip(ring,ring[1:])):raise ValueError('Dateline-crossing geometry requires separate reviewed handling')
        return dict(parsed,mission=mission[1],source_format='CARF transcription')
    header=re.match(r'([A-Z]\d+/\d+)\s+NOTAMN\b',normalized)
    a=re.search(r'\bA\)\s*([A-Z]{4})\b',normalized)
    b=re.search(r'\bB\)\s*(\d{10})\b',normalized);c=re.search(r'\bC\)\s*(\d{10})\b',normalized)
    body=re.search(r'\bE\)\s*(.*?)\s+F\)',normalized)
    if not all([header,a,b,c,body]) or not re.search(r'\bF\)\s*SFC\s+G\)\s*UNL\b',normalized):raise ValueError('Unsupported ICAO identity/validity/vertical form')
    outer_a,outer_b=pd.Timestamp(compact_time(b[1])),pd.Timestamp(compact_time(c[1]))
    if outer_b<=outer_a:raise ValueError('Nonpositive outer validity')
    schedule=re.search(r'\bD\)\s*(.*?)\s+E\)',normalized)
    blocks=[]
    if schedule:
        entries=schedule[1].split(',')
        dates=pd.date_range(outer_a.normalize(),outer_b.normalize(),freq='D')
        if len(dates)>31:raise ValueError('Schedule longer than supported explicit-date span')
        for entry in entries:
            m=re.fullmatch(r'\s*(?:(\d{2})(?:-(\d{2}))?\s+)?(\d{4})-(\d{4})\s*',entry)
            if not m:raise ValueError('Unsupported schedule; never use the continuous outer range as fallback')
            first,last,start_clock,end_clock=m.groups()
            if first is None:
                # In ICAO item D), DLY is optional for a daily clock schedule.
                # Preserve separate daily blocks; never use the B/C week as one.
                candidates=list(dates)
            elif last is None:
                candidates=[d for d in dates if d.day==int(first)]
                if len(candidates)!=1:raise ValueError('Ambiguous schedule month/date')
            else:
                if int(last)<int(first):raise ValueError('Unresolved cross-month date range')
                candidates=[d for d in dates if int(first)<=d.day<=int(last)]
                if len(candidates)!=int(last)-int(first)+1:raise ValueError('Explicit date range falls outside validity')
            def clock(s):
                """Convert a four-digit HHMM clock token into a validated UTC timedelta."""
                h,m=divmod(int(s),100)
                if h>=24 or m>=60:raise ValueError('Invalid daily clock')
                return pd.Timedelta(hours=h,minutes=m)
            for day in candidates:
                start,end=day+clock(start_clock),day+clock(end_clock)
                if end==start:raise ValueError('Equal daily clocks are ambiguous; no inferred H24')
                if end<start:end+=pd.Timedelta(days=1)
                if start>=outer_b:continue
                if start<outer_a or end>outer_b:raise ValueError('Daily block falls outside literal outer validity')
                blocks.append(dict(start_utc=start.isoformat(),end_utc=end.isoformat()))
    else:blocks=[dict(start_utc=outer_a.isoformat(),end_utc=outer_b.isoformat())]
    # Only the supported explicit point-list prose is accepted; no radii, arcs,
    # exclusions or other numeric text can become implicit straight boundaries.
    if re.search(r'\b(?:RADIUS|CIRCLE|ARC|EXC|RADIAL)\b',body[1],re.I) or len(re.findall(r'\bAREA\s+[A-Z]\b',body[1]))>1:raise ValueError('Unsupported geometry prose')
    if not re.search(r'POINTS|BOUNDED',body[1],re.I):raise ValueError('No explicit coordinate polygon')
    tokens=re.findall(r'\b(\d{4})([NS])\s+(\d{5})([EW])\b',body[1])
    if len(tokens)<3:raise ValueError('Missing DDMM vertices')
    points=[coordinate(lat+'00'+ns+lon+'00'+ew) for lat,ns,lon,ew in tokens]
    if points[0]!=points[-1]:points.append(points[0])
    polygon=Polygon(points)
    if polygon.is_empty or not polygon.is_valid or polygon.area<=0:raise ValueError('Invalid polygon; no repair')
    ordered=sorted(blocks,key=lambda r:r['start_utc'])
    if any(pd.Timestamp(x['end_utc'])>pd.Timestamp(y['start_utc']) for x,y in zip(ordered,ordered[1:])):raise ValueError('Overlapping daily intervals need review')
    return dict(notice_id=a[1]+' '+header[1],facility=a[1],area='UNLABELLED',mission=mission[1],
        geometry=mapping(polygon),published_time_blocks=ordered,outer_validity_start_utc=outer_a.isoformat(),
        outer_validity_end_utc=outer_b.isoformat(),vertical_text='SFC-UNL',source_format='ICAO NOTAMN transcription',raw_text=text)


def recover(args):
    """Extract archived third-party Starlink notice transcriptions from captured HTML pages into GeoJSON/CSV outputs."""
    root=args.sources.resolve();out=fresh_output(args.out,[root]);records=json.loads((root/'source_manifest.json').read_text())
    notices={};rejected=[]
    for record in records:
        path=Path(record['path'])
        url=record.get('url') or record['request']['url']
        if identity(path)['sha256']!=record['sha256']:raise ValueError('Archived source snapshot changed')
        parser=LiteralPre();parser.feed(path.read_text(errors='replace'))
        for text in parser.values:
            if not re.search(r'STARLINK',text,re.I):continue
            try:parsed=parse_notice(text)
            except ValueError as exc:rejected.append(dict(url=url,source_path=str(path),reason=str(exc),raw_text=text));continue
            signature=json.dumps({k:parsed[k] for k in ['notice_id','geometry','published_time_blocks','vertical_text']},sort_keys=True)
            notices.setdefault(signature,dict(parsed,sources=[]))['sources'].append(dict(url=url,snapshot=identity(path)))
    features=[]
    for i,notice in enumerate(notices.values(),1):
        signatures_for_id=sum(n['notice_id']==notice['notice_id'] for n in notices.values())
        for j,block in enumerate(notice['published_time_blocks'],1):
            properties=dict(notice_id=notice['notice_id'],mission=notice['mission'],facility=notice['facility'],area=notice['area'],
                window_id=f'archived_{i:03d}_{j:02d}',**block,vertical_text=notice['vertical_text'],time_basis='published_archived_notice_validity',
                source_class='third_party_transcription_of_source_notice',source_urls=';'.join(s['url'] for s in notice['sources']),
                geometry_parsed_from_archived_text=True,primary_source_authenticated=False,complete_revision_history=False,
                actual_activation_verified=False,actual_release_verified=False,complete_mission_footprint=False)
            properties['notice_version_conflict_unresolved']=signatures_for_id>1
            features.append(dict(type='Feature',geometry=notice['geometry'],properties=properties))
    write_json(out/'archived_notice_records.json',list(notices.values()));write_json(out/'rejected_notices.json',rejected)
    write_json(out/'published_component_blocks.geojson',dict(type='FeatureCollection',features=features))
    rows=[]
    for n in notices.values():rows.append(dict(mission=n['mission'],notice_id=n['notice_id'],area=n['area'],facility=n['facility'],component_time_blocks=len(n['published_time_blocks']),
        first_start_utc=min(b['start_utc'] for b in n['published_time_blocks']),last_end_utc=max(b['end_utc'] for b in n['published_time_blocks']),
        source_urls=';'.join(s['url'] for s in n['sources']),actual_activation_verified=False,complete_mission_footprint=False))
    pd.DataFrame(rows).to_csv(out/'coverage.csv',index=False)
    summary=dict(captured_source_pages=len(records),parsed_notice_records=len(notices),published_component_time_blocks=len(features),
        missions=sorted(set(n['mission'] for n in notices.values())),unsupported_transcriptions=len(rejected),
        actual_activation_release_obtained=False,primary_source_authenticated=False,complete_footprint_or_history=False)
    write_json(out/'summary.json',summary)
    write_json(out/'provenance.json',dict(input=identity(root/'source_manifest.json'),implementation=identity(Path(__file__)),helpers=[identity(Path(__file__).parent/'restriction_catalog.py')],
        no_FAA_NOTAM_archive_access_attempted=True,notice_validity_not_activation=True,
        daily_schedule_reference='https://www.faa.gov/air_traffic/flight_info/aeronav/notams/media/2021-09-07_ICAO_NOTAM_101_Presentation_for_Airport_Operators.pdf',
        daily_schedule_rule='ICAO item D: DLY optional for daily clock schedules. Only simple daily or explicit date/date-range forms are supported.'))
    print(json.dumps(summary,indent=2));return summary


def add_arguments(parser):
    """Register CLI arguments for archived notice transcription recovery."""
    parser.add_argument('--sources',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    add_arguments(p)
    recover(p.parse_args())
