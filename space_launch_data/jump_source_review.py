"""Trace rejected coastal speed links to raw IFF and source/status metadata.

This is evidence diagnosis: no track is repaired, filtered or made model-eligible.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor,as_completed
import csv
import hashlib
import html
import json
from pathlib import Path
import re
import subprocess

import duckdb
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from circling_analysis import GEOD
from memo_common import fresh_output,identity,write_json
from sherlock import utc


FIELDS=['latitude','longitude','ground_speed_knots','category','source','track_status']


def raw_point(row):
    """Parse an IFF type-3 CSV row into timestamp, coordinates, ground speed, category, source, and track status."""
    if len(row)<22 or row[0]!='3':raise ValueError('Expected full IFF type-3 row')
    return dict(timestamp_utc=pd.Timestamp(utc(row[1])),latitude=float(row[9]),longitude=float(row[10]),
        ground_speed_knots=float(row[16]) if row[16] not in ['', '?', '-99'] else None,
        category=row[8],source=row[5],track_status=row[21])


def equivalent(a,b):
    """Compare literal point content; missingness never equals a different status."""
    if abs((pd.Timestamp(a['timestamp_utc'])-pd.Timestamp(b['timestamp_utc'])).total_seconds())>1e-6:return False
    for k in FIELDS:
        x,y=a.get(k),b.get(k)
        x=None if x is None or pd.isna(x) or x=='' else x
        y=None if y is None or pd.isna(y) or y=='' else y
        if k in ['latitude','longitude','ground_speed_knots']:
            if x is None or y is None:
                if x is not None or y is not None:return False
            elif not np.isclose(float(x),float(y),rtol=0,atol=1e-8):return False
        elif x!=y:return False
    return True


def extract_raw(path,keys,target):
    """Bounded records selected by exact record-type/key, with original line numbers."""
    keys=sorted({str(k) for k in keys})
    if not keys or not all(re.fullmatch(r'\d+',k) for k in keys):raise ValueError('Numeric raw fltKey values required')
    # Match only IFF record types 2 (header) and 3 (track point) for the requested numeric fltKeys.
    pattern='^[23],[^,]*,('+('|'.join(keys))+'),'
    with target.open('wb') as stream:
        process=subprocess.Popen(['gzip','-dc',str(path)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            result=subprocess.run(['rg','--text','--line-number',pattern],stdin=process.stdout,stdout=stream,stderr=subprocess.PIPE)
            process.stdout.close()
            _,error=process.communicate()
        except BaseException:
            process.kill();process.wait();raise
    # ripgrep exits 1 when no lines match; any other non-zero exit indicates a scan failure.
    if process.returncode or result.returncode not in [0,1]:raise ValueError('Raw extraction failed: '+error.decode(errors='replace')[:250])
    print('Raw scan completed: '+path.name,flush=True)
    return dict(path=str(path),snapshot=str(target),selected_keys=keys)


def rich_context(path,requests):
    """Query enriched track points from `path` for each requested `source_flight_id` within its `[a, b]` UTC window."""
    schema=pq.read_schema(path)
    if not {'flight_id','timestamp_utc',*FIELDS}<=set(schema.names):raise ValueError('Missing enriched source fields')
    db=duckdb.connect()
    try:
        # Force DuckDB session timezone to UTC before evaluating BETWEEN on Parquet timestamps.
        db.execute("SET TimeZone='UTC'");db.register('requests',requests[['source_flight_id','association_id','a','b']])
        return db.execute('''SELECT t.*,r.association_id FROM read_parquet(?) t JOIN requests r
            ON t.flight_id=r.source_flight_id WHERE t.timestamp_utc BETWEEN r.a AND r.b
            ORDER BY r.association_id,t.timestamp_utc''',[str(path)]).fetchdf()
    finally:db.close()


def point_at(frame,time,longitude,latitude):
    """Return the single enriched track row in `frame` matching `time`, `longitude`, and `latitude`."""
    q=frame[pd.to_datetime(frame.timestamp_utc,utc=True).eq(pd.Timestamp(time))&
        np.isclose(frame.longitude,longitude,rtol=0,atol=1e-8)&np.isclose(frame.latitude,latitude,rtol=0,atol=1e-8)]
    if len(q)!=1:raise ValueError('Expected one enriched point for the rejected-link endpoint')
    return q.iloc[0].to_dict()


def pair_metrics(before,after):
    """Compute elapsed seconds, geodesic implied speed in knots, and source/status transitions across a rejected point pair."""
    dt=(pd.Timestamp(after['timestamp_utc'])-pd.Timestamp(before['timestamp_utc'])).total_seconds()
    if dt<=0:raise ValueError('Rejected-link points must have increasing timestamps')
    # Convert WGS84 meters to nautical miles (1852 m) and implied ground speed in knots.
    meters=GEOD.inv(before['longitude'],before['latitude'],after['longitude'],after['latitude'])[2]
    return dict(dt_seconds=dt,implied_speed_knots=float(meters/1852*3600/dt),
        source_changed=before['source']!=after['source'],prior_status_one=before.get('track_status')=='1',
        before_source=before['source'],after_source=after['source'],before_status=before.get('track_status'),after_status=after.get('track_status'),
        before_reported_speed=before.get('ground_speed_knots'),after_reported_speed=after.get('ground_speed_knots'))


def run(args):
    """Trace rejected coastal speed links across raw IFF, imported, and cleaned tables and write audit outputs and plots."""
    root=Path(__file__).resolve().parents[1]
    missing=args.coastal/'missing_coastal_track_requests.csv';scope=args.pilot/'scope_review.csv'
    state_path=args.run/'pipeline_state.json';state=json.loads(state_path.read_text())
    clean_path=Path(state['stages']['clean']['artifact'])/'cleaning_report.json'
    clean=json.loads(clean_path.read_text());month=root/'space_launch_data/sherlock_months/2026-07/month_report.json'
    month_records=json.loads(month.read_text())['jobs']
    requests=pd.read_csv(missing).merge(pd.read_csv(scope)[['association_id','fltKey','track_path','header_path','source_file','callsign','mode_s']],on='association_id',suffixes=('','_national'),validate='one_to_one')
    if requests.association_id.duplicated().any():raise ValueError('Duplicate rejected source requests')
    requests['a']=pd.to_datetime(requests.prefix_end_utc,format='mixed',utc=True)-pd.Timedelta(minutes=4)
    requests['b']=pd.to_datetime(requests.rejected_next_utc,format='mixed',utc=True)+pd.Timedelta(minutes=4)
    raw_lookup={Path(p).name:Path(p) for j in month_records.values() for p in j.get('source_files',[]) if Path(p).name.startswith('IFF_')}
    processed_lookup={str(Path(r['output']).resolve()):Path(r['source']) for r in clean['files'].values() if r.get('kind')=='track_points'}
    requests['raw_path']=requests.source_file.map(lambda n:str(raw_lookup[n]))
    requests['processed_path']=requests.track_path.map(lambda n:str(processed_lookup[str(Path(n).resolve())]))
    inputs=[missing,scope,state_path,clean_path,month]
    raw_paths=sorted(set(Path(x) for x in requests.raw_path))
    enriched_paths=sorted(set(Path(x) for x in requests.track_path))
    processed_paths=sorted(set(Path(x) for x in requests.processed_path))
    out=fresh_output(args.out,[*inputs,*raw_paths,*enriched_paths,*processed_paths]);raw_dir=out/'raw_selected_rows';raw_dir.mkdir()
    requests.to_csv(out/'source_requests.csv',index=False)
    raw_jobs=[]
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs=[pool.submit(extract_raw,Path(path),[str(int(k)) for k in group.fltKey],raw_dir/Path(path).name.replace('.csv.gz','.lines.txt')) for path,group in requests.groupby('raw_path')]
        for job in as_completed(jobs):raw_jobs.append(job.result())
    cleaned=[];processed=[]
    for path,group in requests.groupby('track_path'):cleaned.append(rich_context(Path(path),group))
    for path,group in requests.groupby('processed_path'):processed.append(rich_context(Path(path),group))
    cleaned=pd.concat(cleaned,ignore_index=True);processed=pd.concat(processed,ignore_index=True)
    cleaned.to_parquet(out/'cleaned_context.parquet',index=False);processed.to_parquet(out/'imported_context.parquet',index=False)
    raw_points={};headers={}
    for job in raw_jobs:
        with Path(job['snapshot']).open() as stream:
            for text in stream:
                line,record=text.rstrip('\n').split(':',1);row=next(csv.reader([record]));key=(Path(job['path']).name,row[2])
                if row[0]=='2':headers.setdefault(key,[]).append(dict(callsign=row[7],mode_s=row[15] if len(row)>15 else '',raw_line=int(line)))
                else:raw_points.setdefault(key,[]).append(dict(**raw_point(row),raw_line=int(line)))
    results=[];evidence=[]
    for req in requests.itertuples():
        key=(req.source_file,str(int(req.fltKey)));group=cleaned[cleaned.association_id.eq(req.association_id)]
        imported=processed[processed.association_id.eq(req.association_id)]
        pairs=[];raw_verified=True;import_verified=True
        for side,time,lon,lat in [('before',req.prefix_end_utc,req.prefix_end_longitude,req.prefix_end_latitude),('after',req.rejected_next_utc,req.rejected_next_longitude,req.rejected_next_latitude)]:
            point=point_at(group,time,lon,lat);p=point_at(imported,time,lon,lat)
            matches=[r for r in raw_points.get(key,[]) if equivalent(r,point)]
            raw_verified &= bool(matches);import_verified &= equivalent(p,point)
            evidence.append(dict(association_id=req.association_id,side=side,raw_matching_rows=len(matches),raw_line_numbers=';'.join(str(r['raw_line']) for r in matches),
                raw_fields_match_cleaned=bool(matches),imported_fields_match_cleaned=equivalent(p,point),**{k:point[k] for k in ['timestamp_utc',*FIELDS]}))
            pairs.append(point)
        h=headers.get(key,[]);header_ok=bool(h) and all(x['callsign']==req.callsign and str(x['mode_s']).upper()==str(req.mode_s).upper() for x in h)
        results.append(dict(flight_key=req.flight_key,association_id=req.association_id,callsign=req.callsign,role=req.role,
            raw_points_match_cleaned=raw_verified,imported_points_match_cleaned=import_verified,raw_header_metadata_matches=header_ok,
            raw_header_records=len(h),**pair_metrics(*pairs),
            upstream_anomaly_confirmed=raw_verified and import_verified,track_status_semantics_verified=False,
            physical_identity_reviewed=False,repair_applied=False,scope_promoted=False))
    audit=pd.DataFrame(results);evidence=pd.DataFrame(evidence)
    audit.to_csv(out/'rejected_link_source_audit.csv',index=False);evidence.to_csv(out/'point_roundtrip_evidence.csv',index=False)
    summary=dict(status='source_jump_diagnosis',rejected_links=len(audit),raw_iff_files=len(raw_paths),
        raw_and_imported_point_pairs_matching_cleaned=int((audit.raw_points_match_cleaned&audit.imported_points_match_cleaned).sum()),
        raw_header_metadata_matches=int(audit.raw_header_metadata_matches.sum()),links_with_source_change=int(audit.source_changed.sum()),
        links_preceded_by_status_one=int(audit.prior_status_one.sum()),links_with_both=int((audit.source_changed&audit.prior_status_one).sum()),
        raw_minimum_implied_knots=float(audit.implied_speed_knots.min()),raw_maximum_implied_knots=float(audit.implied_speed_knots.max()),
        import_or_cleaning_numeric_discrepancy_found=bool((~audit.raw_points_match_cleaned|~audit.imported_points_match_cleaned).any()),
        track_status_semantics_verified=False,raw_tracks_modified=False,repair_applied=False,causal_effect_estimated=False)
    write_json(out/'summary.json',summary)
    write_json(out/'provenance.json',dict(inputs=[identity(p) for p in inputs],raw_sources=[identity(p,content_hash=False) for p in raw_paths],
        processed_sources=[identity(p,content_hash=False) for p in processed_paths],cleaned_sources=[identity(p,content_hash=False) for p in enriched_paths],
        raw_excerpt_identities=[identity(Path(j['snapshot'])) for j in raw_jobs],implementation=identity(Path(__file__)),
        helpers=[identity(Path(__file__).parent/n) for n in ['sherlock.py','memo_common.py','circling_analysis.py']],
        limits=['Only the requested link endpoints and local context were checked; not a whole-source audit.',
            'Literal source/status transitions are observations. Their semantics and causal role are not verified.',
            'Reported ground speed may be derived from these same positions; it is not independent corroboration.',
            'Consistent raw/processed/cleaned values localize the anomaly upstream, but do not identify a trustworthy replacement point or prove physical identity.']))
    requests_out=audit[['flight_key','association_id','before_source','after_source','before_status','after_status']].copy()
    requests_out['evidence_needed']='IFF 2.15 version-specific definition of track-status codes and source handoff rules; original surveillance messages around preserved UTC pairs; documented timestamp/position accuracy and identity association. No point removal or joining rejected links without a reviewed rule.'
    requests_out.to_csv(out/'provider_questions.csv',index=False)
    plot_context(out,cleaned,requests)
    body='<h1>Why the twelve coastal speed links fail</h1><p>Raw IFF to imported Parquet to cleaned Parquet: bounded observation-level audit. No filtering, gap bridging, source replacement or scientific approval was applied.</p>'
    body+='<pre>'+html.escape(json.dumps(summary,indent=2))+'</pre><img src="speed_context.png" alt="Implied speeds around twelve rejected links">'
    body+='<h2>Interpretation</h2><p>Matching original rows means the local importer and cleaner did not introduce the checked numerical jumps. Source changes and literal status codes identify questions for the provider; they do not by themselves authorize deleting a point. Reported speed is not independent evidence because its derivation is unknown. Physical identity, status semantics and any repair rule remain unreviewed.</p>'
    body+=audit.to_html(index=False,na_rep='unknown')
    body+='<p><a href="rejected_link_source_audit.csv">Link audit</a> | <a href="point_roundtrip_evidence.csv">Raw line numbers / field checks</a> | <a href="source_requests.csv">Source paths and UTC requests</a> | <a href="provider_questions.csv">Exact follow-up questions</a> | <a href="provenance.json">Source identities</a></p>'
    (out/'index.html').write_text('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Source jump audit</title><style>body{font:16px/1.6 system-ui;max-width:1300px;margin:32px auto;padding:0 22px;color:#244554}img{max-width:100%}pre{white-space:pre-wrap}table{display:block;overflow:auto;font-size:12px;border-collapse:collapse}td,th{padding:8px;border-bottom:1px solid #ccd;text-align:left}</style>'+body)
    print(json.dumps(summary,indent=2));return summary


def plot_context(out,points,requests):
    """Plot observed segment implied speeds around each rejected link against the 750-knot QC threshold."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from memo_tracks import segment_data
    fig,axes=plt.subplots(4,3,figsize=(14,11),layout='constrained')
    for ax,req in zip(axes.flat,requests.itertuples()):
        frame=points[points.association_id.eq(req.association_id)]
        f,invalid,_,conflicts,dt,_,speed,good=segment_data(frame)
        t=(f.timestamp_utc.iloc[1:]-pd.Timestamp(req.rejected_next_utc)).dt.total_seconds()
        ax.scatter(t,speed,c=np.where(good,'#427dab','#bd4658'),s=14)
        ax.axhline(750,color='#99445a',ls='--',lw=.8);ax.axvline(0,color='#778',lw=.8)
        ax.set_title(req.callsign+' | '+req.flight_key[:10],fontsize=10);ax.grid(alpha=.15)
        ax.set_xlim(-240,240);ax.set_ylim(0,max(1800,min(3000,float(np.nanmax(speed))+100)))
        ax.set_xlabel('Seconds relative to rejected link');ax.set_ylabel('Implied speed (kt)')
    fig.suptitle('Observed speed-link anomalies in preserved source context\nRed = QC rejected; 750kt threshold unchanged; no point removed',fontsize=15)
    fig.savefig(out/'speed_context.png',dpi=150);plt.close(fig)


def add_arguments(p):
    """Register CLI arguments for pipeline run directory, pilot directory, coastal feasibility directory, and output path."""
    p.add_argument('--run',type=Path,required=True);p.add_argument('--pilot',type=Path,required=True);p.add_argument('--coastal',type=Path,required=True);p.add_argument('--out',type=Path,required=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);add_arguments(p);run(p.parse_args())
