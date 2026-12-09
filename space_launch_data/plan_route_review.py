"""Recorded Field-10 route text and timing for the fixed coastal study population.

These messages are not a no-launch counterfactual, current clearance or trajectory.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import html
import json
import os
from pathlib import Path
import re
import subprocess

import duckdb
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from clean_data import clean_batch
from memo_common import fresh_output, identity, is_true, write_json
from sherlock import utc


def route_key(text):
    """Only whitespace/case and a destination-specific trailing ETA are normalized."""
    if text is None or pd.isna(text) or str(text).strip() in ['', '?', '-99']:
        return None
    text=' '.join(str(text).upper().split())
    return re.sub(r'(?<![A-Z0-9])((?:PHNL|HNL))/\d{4}(?:\d{2})?$',r'\1',text)


def parse_plan(row):
    """Parse a raw IFF type-4 flight-plan CSV record into normalized fields and a UTC timestamp."""
    if len(row)<18 or row[0]!='4':raise ValueError('Expected IFF type-4 plan record')
    when=utc(row[1])
    if not when:raise ValueError('Invalid plan message UTC time')
    field=lambda i:row[i] if i<len(row) else ''
    return dict(fltKey=row[2],timestamp_utc=pd.Timestamp(when),source=field(5),message_type=field(6),
        callsign=field(7),category=field(8),aircraft_type=field(9),origin=field(10),destination=field(11),
        route=field(17),estimated_time_field=field(18),coordination_time=field(23),
        coordination_time_type=field(24),mode_s=field(35))


def snapshot(messages,cutoff):
    """Strictly preceding messages only; tied conflicting routes remain unresolved."""
    result=dict(cutoff_utc=cutoff,strict_before_cutoff=True,messages_before=0,
        latest_message_utc=None,latest_message_route_available=False,latest_message_route_conflict=False,
        last_usable_route=None,last_usable_route_key=None,last_usable_route_utc=None,
        route_message_age_minutes=None,newer_unavailable_route_message=False,
        last_usable_time_conflict=False,current_clearance_verified=False)
    if pd.isna(cutoff):return result
    before=messages[messages.timestamp_utc.lt(pd.Timestamp(cutoff))].copy()
    result['messages_before']=len(before)
    if before.empty:return result
    before['route_key']=before.route.map(route_key)
    latest_time=before.timestamp_utc.max();latest=before[before.timestamp_utc.eq(latest_time)]
    result['latest_message_utc']=latest_time
    result['latest_message_route_available']=bool(latest.route_key.notna().all())
    result['latest_message_route_conflict']=latest.route_key.nunique(dropna=False)>1
    usable=before[before.route_key.notna()]
    if usable.empty:return result
    when=usable.timestamp_utc.max();last=usable[usable.timestamp_utc.eq(when)]
    result['last_usable_route_utc']=when
    result['route_message_age_minutes']=(pd.Timestamp(cutoff)-when).total_seconds()/60
    result['newer_unavailable_route_message']=bool(before[before.timestamp_utc.ge(when)].route_key.isna().any())
    result['last_usable_time_conflict']=last.route_key.nunique()>1
    if not result['last_usable_time_conflict']:
        result['last_usable_route_key']=last.iloc[0].route_key
        # Every literal row remains in the evidence table, including ETA-only differences.
        result['last_usable_route']=last.iloc[0].route
    return result


def raw_excerpt(path,keys,target):
    """Extract raw IFF type-4 plan lines for numeric flight keys from a gzip file via ripgrep."""
    keys=sorted(set(str(k) for k in keys))
    if not keys or not all(re.fullmatch(r'\d+',k) for k in keys):raise ValueError('Numeric flight keys required')
    with target.open('wb') as stream:
        process=subprocess.Popen(['gzip','-dc',str(path)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            match=subprocess.run(['rg','--text','--line-number','^4,[^,]*,('+('|'.join(keys))+'),'],stdin=process.stdout,stdout=stream,stderr=subprocess.PIPE)
            process.stdout.close();_,error=process.communicate()
        except BaseException:
            process.kill();process.wait();raise
    if process.returncode or match.returncode not in [0,1]:raise ValueError('Raw plan extraction failed: '+error.decode(errors='replace')[:200])
    print('Raw plan scan: '+path.name,flush=True)
    return dict(source=path,excerpt=target,selected_keys=keys)


PLAN_FIELDS=['timestamp_utc','callsign','aircraft_type','origin','destination','route','category']


def record_counter(frame):
    """Count normalized plan-field tuples across a dataframe for raw-to-cleaned roundtrip checks."""
    def normalize(value):
        """Convert missing values to empty string and non-missing values to text."""
        return '' if value is None or pd.isna(value) else str(value)
    return Counter(tuple(normalize(pd.Timestamp(r[k]).tz_convert('UTC')) if k=='timestamp_utc' else normalize(r[k]) for k in PLAN_FIELDS) for r in frame.to_dict('records'))


def expected_cleaned_counter(imported):
    """Apply the existing cleaner; '?' -> null is documented, not a route change."""
    table,_,_=clean_batch(pa.Table.from_pandas(imported,preserve_index=False),'flight_plans',{})
    return record_counter(table.to_pandas())


def callsign_messages(messages,callsign):
    """Return a copy of plan messages matching the specified callsign."""
    return messages[messages.callsign.eq(callsign)].copy()


def window_timing(off,on,start,end,clock_consistent):
    """Derived-clock diagnostic only. Zero overlap never means zero launch impact."""
    values=[pd.to_datetime(t,utc=True,errors='coerce') for t in [off,on,start,end]]
    off,on,start,end=values
    if pd.isna(start) or pd.isna(end) or end<=start:raise ValueError('Invalid fixed interval')
    result=dict(derived_wheels_off_utc=off,derived_wheels_on_utc=on,
        start_utc=start,end_utc=end,derived_airborne_overlap_minutes=None,
        derived_departure_after_window_start_minutes=None,timing_status='unresolved_endpoint_clocks',
        bts_raw_clocks_consistent=is_true(clock_consistent),actual_exposure_reviewed=False)
    if pd.isna(off) or pd.isna(on) or on<=off or not is_true(clock_consistent):return result
    overlap=max(0.,(min(on,end)-max(off,start)).total_seconds()/60)
    result.update(derived_airborne_overlap_minutes=overlap,
        derived_departure_after_window_start_minutes=(off-start).total_seconds()/60,
        timing_status='derived_airborne_overlap' if overlap>0 else
            'derived_departure_at_or_after_window_end' if off>=end else 'derived_arrival_at_or_before_window_start')
    return result


def extract_cleaned(path,ids):
    """Query cleaned parquet flight-plan records matching the requested flight IDs via DuckDB."""
    if not {'flight_id',*PLAN_FIELDS}<=set(pq.read_schema(path).names):raise ValueError('Missing plan fields')
    db=duckdb.connect()
    try:
        db.execute("SET TimeZone='UTC'");db.register('wanted',pd.DataFrame({'flight_id':sorted(ids)}))
        return db.execute('SELECT p.* FROM read_parquet(?) p JOIN wanted w USING(flight_id)',[str(path)]).fetchdf()
    finally:db.close()


def run(args):
    """Audit raw, imported, and cleaned Field-10 flight-plan messages, snapshots, and timing."""
    root=Path(__file__).resolve().parents[1]
    pop_path=args.coastal/'national_window_population.csv';window_path=args.coastal/'fixed_windows.csv'
    scope_path=args.pilot/'scope_review.csv';state_path=args.run/'pipeline_state.json'
    clean_path=Path(json.loads(state_path.read_text())['stages']['clean']['artifact'])/'cleaning_report.json'
    clean_records=json.loads(clean_path.read_text())['files'].values()
    month=root/'space_launch_data/sherlock_months/2026-07/month_report.json'
    raw_lookup={Path(p).name:Path(p) for j in json.loads(month.read_text())['jobs'].values() for p in j.get('source_files',[]) if Path(p).name.startswith('IFF_')}
    population=pd.read_csv(pop_path);windows=pd.read_csv(window_path);scopes=pd.read_csv(scope_path)
    if population.flight_key.duplicated().any():raise ValueError('Duplicate journey population')
    if len(windows)!=4 or windows.window_id.duplicated().any():raise ValueError('Original four-window design required')
    selected=population.merge(scopes[['association_id','flight_id','fltKey','header_path','source_file','wheels_off_utc_derived','wheels_on_utc_derived']],on='association_id',how='left',validate='one_to_one')
    if selected.flight_id.isna().any() or selected.flight_id.duplicated().any():raise ValueError('Selected source missing or associated with multiple journeys')
    selected['plan_path']=selected.header_path.map(lambda p:str(Path(p).with_name('flight_plans.parquet')))
    selected['raw_path']=selected.source_file.map(lambda n:str(raw_lookup[n]))
    imported={str(Path(r['output']).resolve()):Path(r['source']) for r in clean_records if r.get('kind')=='flight_plans'}
    selected['imported_plan_path']=selected.plan_path.map(lambda p:str(imported[str(Path(p).resolve())]))
    inputs=[pop_path,window_path,scope_path,state_path,clean_path,month,args.format_reference]
    raw_paths=sorted({Path(p) for p in selected.raw_path});plan_paths=sorted({Path(p) for p in selected.plan_path})
    imported_paths=sorted({Path(p) for p in selected.imported_plan_path})
    out=fresh_output(args.out,[*inputs,*raw_paths,*plan_paths,*imported_paths]);raw_dir=out/'raw_plan_excerpts';raw_dir.mkdir()
    selected.to_csv(out/'selected_source_manifest.csv',index=False)
    jobs=[]
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures=[pool.submit(raw_excerpt,Path(p),[str(int(x)) for x in g.fltKey],raw_dir/Path(p).name.replace('.csv.gz','.lines.txt')) for p,g in selected.groupby('raw_path')]
        for future in as_completed(futures):jobs.append(future.result())
    raw_records=[]
    for job in jobs:
        for line in job['excerpt'].read_text().splitlines():
            number,text=line.split(':',1);p=parse_plan(next(csv.reader([text])))
            raw_records.append(dict(source_file=job['source'].name,raw_line=int(number),**p))
    raw=pd.DataFrame(raw_records)
    raw['timestamp_utc']=pd.to_datetime(raw.timestamp_utc,utc=True)
    raw.to_parquet(out/'raw_plan_records.parquet',index=False)
    messages=[];snapshots=[];roundtrips=[];timing=[]
    cleaned={p:extract_cleaned(p,set(selected[selected.plan_path.eq(str(p))].flight_id)) for p in plan_paths}
    imported_plans={p:extract_cleaned(p,set(selected[selected.imported_plan_path.eq(str(p))].flight_id)) for p in imported_paths}
    for r in selected.to_dict('records'):
        block=raw[raw.source_file.eq(r['source_file'])&raw.fltKey.eq(str(int(r['fltKey'])))].copy()
        # The existing importer includes actual/estimated actual category records (1/4).
        accepted=block[block.category.isin(['1','4'])]
        cleaned_block=cleaned[Path(r['plan_path'])];cleaned_block=cleaned_block[cleaned_block.flight_id.eq(r['flight_id'])]
        imported_block=imported_plans[Path(r['imported_plan_path'])];imported_block=imported_block[imported_block.flight_id.eq(r['flight_id'])]
        raw_counter=record_counter(accepted)
        roundtrips.append(dict(flight_key=r['flight_key'],association_id=r['association_id'],raw_plan_rows=len(block),
            importer_category_rows=len(accepted),cleaned_plan_rows=len(cleaned_block),imported_plan_rows=len(imported_block),
            raw_matches_imported=raw_counter==record_counter(imported_block),documented_cleaning_matches_cleaned=expected_cleaned_counter(imported_block)==record_counter(cleaned_block),
            excluded_category_rows=len(block)-len(accepted),callsign_matches_selected=bool(len(accepted) and accepted.callsign.eq(r['callsign']).all()),
            nonmatching_callsign_rows=int((~accepted.callsign.eq(r['callsign'])).sum()),
            nonmatching_callsign_with_route_rows=int((~accepted.callsign.eq(r['callsign'])&accepted.route.map(route_key).notna()).sum()),
            physical_identity_reviewed=False))
        block['flight_key']=r['flight_key'];block['association_id']=r['association_id'];block['role']=r['role'];block['window_id']=r['window_id']
        block['route_key']=block.route.map(route_key)
        block['included_by_existing_category_rule']=block.category.isin(['1','4'])
        block['callsign_matches_selected']=block.callsign.eq(r['callsign'])
        messages.append(block)
        window=windows[windows.window_id.eq(r['window_id'])]
        if len(window)!=1:raise ValueError('Missing fixed window')
        w=window.iloc[0]
        timing.append(dict(flight_key=r['flight_key'],role=r['role'],window_id=r['window_id'],
            scheduled_departure_utc=r['scheduled_departure_utc'],retained_original_schedule_cohort=True,
            **window_timing(r['wheels_off_utc_derived'],r['wheels_on_utc_derived'],w.start_utc,w.end_utc,r['raw_clock_consistent'])))
        for name,cutoff in [('before_published_clock_start',pd.Timestamp(window.iloc[0].start_utc)),
                            ('before_bts_derived_wheels_off',pd.to_datetime(r['wheels_off_utc_derived'],utc=True,errors='coerce'))]:
            snapshots.append(dict(flight_key=r['flight_key'],role=r['role'],window_id=r['window_id'],aircraft_type=r['aircraft_type'],pacific_hour=r['pacific_hour'],
                snapshot_basis=name,callsign_basis='Exact selected header callsign only; all other literal IDs retained in message audit',
                scope_reviewed=False,intended_passage_reviewed=False,**snapshot(callsign_messages(accepted,r['callsign']),cutoff)))
    messages=pd.concat(messages,ignore_index=True);snapshots=pd.DataFrame(snapshots);roundtrips=pd.DataFrame(roundtrips)
    messages.to_csv(out/'all_route_messages.csv',index=False);snapshots.to_csv(out/'route_snapshots.csv',index=False)
    roundtrips.to_csv(out/'raw_plan_roundtrip.csv',index=False)
    timing=pd.DataFrame(timing);timing.to_csv(out/'flight_window_timing.csv',index=False)
    if not (roundtrips.raw_matches_imported&roundtrips.documented_cleaning_matches_cleaned).all():raise ValueError('Plan import/cleaning roundtrip mismatch; inspect preserved audit')
    peers=fixed_peer_text(snapshots,windows[windows.kind.eq('control')].window_id.tolist())
    peers.to_csv(out/'fixed_peer_route_text.csv',index=False)
    availability=snapshots.groupby('snapshot_basis').agg(journeys=('flight_key','size'),usable_route_keys=('last_usable_route_key','count'),
        latest_message_with_route=('latest_message_route_available','sum'),newer_unknown_route_message=('newer_unavailable_route_message','sum'),
        tied_conflicting_routes=('last_usable_time_conflict','sum')).reset_index()
    availability.to_csv(out/'snapshot_availability.csv',index=False)
    summary=dict(status='completed_with_research_gaps',retained_journeys=len(selected),raw_iff_files=len(raw_paths),
        raw_plan_messages=len(messages),accepted_category_plan_messages=int(messages.included_by_existing_category_rule.sum()),
        source_roundtrip_journeys=int((roundtrips.raw_matches_imported&roundtrips.documented_cleaning_matches_cleaned).sum()),
        nonmatching_literal_callsign_messages=int(roundtrips.nonmatching_callsign_rows.sum()),
        nonmatching_literal_callsign_messages_with_route=int(roundtrips.nonmatching_callsign_with_route_rows.sum()),
        derived_clock_timing_counts=timing.groupby(['role','timing_status']).size().rename('journeys').reset_index().to_dict('records'),
        snapshot_availability=availability.to_dict('records'),fixed_peer_text_rows=len(peers),
        route_text_comparison_is_distance=False,scientific_flags_promoted=False,tracks_repaired=False,causal_effect_estimated=False)
    write_json(out/'summary.json',summary)
    write_json(out/'provenance.json',dict(inputs=[identity(p) for p in inputs],implementation=identity(Path(__file__)),
        helpers=[identity(Path(__file__).parent/n) for n in ['memo_common.py','sherlock.py','clean_data.py']],
        raw_sources=[identity(p,False) for p in raw_paths],cleaned_plan_sources=[identity(p,False) for p in plan_paths],
        imported_plan_sources=[identity(p,False) for p in imported_paths],raw_excerpts=[identity(j['excerpt']) for j in jobs],
        format_url='https://sherlock.opendata.arc.nasa.gov/api/docs/products/IFF.md',
        limits=['Message receipt time is not clearance validity, activation or actual passage.',
            'Recorded plan may already incorporate launch planning; it is not a no-launch route.',
            'Blank later messages and tied conflicts are retained; no current clearance is inferred.',
            'Route text is not geocoded and no distance is calculated from it.',
            'Selected source association is retained, not independently certified physical identity.']))
    plot_timeline(out,messages,selected,windows)
    body='<h1>Recorded flight-plan routes across the four study dates</h1><p>All 16 original LAX–Honolulu journeys are retained. These are recorded Field-10 messages and source metadata, not normal routes without a launch, current clearances or observed trajectories.</p>'
    body+='<pre>'+html.escape(json.dumps(summary,indent=2))+'</pre><img src="route_message_timeline.png" alt="Recorded plan-message availability and receipt times">'
    body+='<h2>Route text available before each cutoff</h2><p>Messages exactly at the cutoff are excluded. Snapshots require the exact selected header callsign; other literal IDs are retained in the full audit and do not certify physical identity. Latest available nonempty route text is displayed with its age and a flag for newer unavailable messages; it is not carried forward as a verified current clearance. Only a trailing HNL/PHNL ETA and whitespace/case are normalized for text comparison.</p>'
    display=['flight_key','snapshot_basis','messages_before','latest_message_route_available','last_usable_route','route_message_age_minutes','newer_unavailable_route_message','last_usable_time_conflict']
    body+=snapshots[display].to_html(index=False,na_rep='unknown')
    body+='<h2>Interpretation</h2><p>A route-text difference can reflect filing, source representation, a departure procedure or a later update. It does not establish a forced reroute or additional distance. Named fixes/airways need independently dated navigation data and intended-passage review before geometric use. Primary coastal QC and all fixed control dates are unchanged.</p>'
    body+='<h2>Scheduled cohort versus derived flight timing</h2><p>The original cohort uses scheduled departures within the study interval. These BTS-derived endpoint clocks provide a separate [start,end) timing diagnostic. Journeys departing after the interval remain in the cohort and fixed peer sets. Zero clock overlap is not proof of zero impact: launch planning may affect earlier decisions or delays, and actual activation is unknown.</p>'
    body+=timing[['flight_key','derived_wheels_off_utc','derived_wheels_on_utc','derived_airborne_overlap_minutes','timing_status']].to_html(index=False,na_rep='unknown')
    for name,label in [('all_route_messages.csv','All messages with raw source lines'),('route_snapshots.csv','Both fixed-cutoff snapshots'),('flight_window_timing.csv','Schedule cohort and derived-clock overlap'),('fixed_peer_route_text.csv','All same-aircraft/hour peer text comparisons'),('raw_plan_roundtrip.csv','Raw/imported/cleaned multiset checks'),('provenance.json','Source provenance')]:body+=f'<p><a href="{name}">{label}</a></p>'
    for path,label in [(args.coastal/'index.html','Original coastal segment audit'),(args.evidence/'index.html','Weather and source-jump follow-up')]:body+=f'<p><a href="{html.escape(os.path.relpath(path.resolve(),out))}">{label}</a></p>'
    body+='<p>Field definitions: <a href="https://sherlock.opendata.arc.nasa.gov/api/docs/products/IFF.md">NASA IFF format</a>.</p>'
    (out/'index.html').write_text('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Recorded coastal flight plans</title><style>body{font:16px/1.6 system-ui;max-width:1400px;margin:32px auto;padding:0 22px;color:#244554}img{max-width:100%}pre{white-space:pre-wrap;font-size:13px;background:#eef4f6;padding:18px}table{display:block;overflow:auto;font-size:12px;border-collapse:collapse}td,th{padding:8px;border-bottom:1px solid #ccd;text-align:left}</style>'+body)
    print(json.dumps(summary,indent=2));return summary


def fixed_peer_text(snapshots,control_ids):
    """Compare target route-key snapshots against same-aircraft/hour peers across the three fixed controls."""
    if len(control_ids)!=3 or len(set(control_ids))!=3:raise ValueError('Original three distinct control dates required')
    rows=[]
    for basis,block in snapshots.groupby('snapshot_basis'):
        controls=block[block.role.eq('control')]
        if block.flight_key.duplicated().any():raise ValueError('Duplicate journey snapshot')
        for t in block[block.role.eq('target')].to_dict('records'):
            peers=controls[controls.aircraft_type.eq(t['aircraft_type'])&controls.pacific_hour.eq(t['pacific_hour'])]
            missing=set(control_ids)-set(peers.window_id)
            for c in peers.to_dict('records'):
                known=pd.notna(t['last_usable_route_key']) and pd.notna(c['last_usable_route_key'])
                rows.append(dict(target_flight_key=t['flight_key'],control_flight_key=c['flight_key'],control_window_id=c['window_id'],snapshot_basis=basis,
                    target_route_key=t['last_usable_route_key'],control_route_key=c['last_usable_route_key'],
                    both_recorded_route_texts_available=known,route_text_equal=(t['last_usable_route_key']==c['last_usable_route_key']) if known else None,
                    missing_fixed_control_windows=';'.join(sorted(missing)),all_fixed_control_dates_present=not missing,
                    target_has_newer_unavailable_message=t['newer_unavailable_route_message'],control_has_newer_unavailable_message=c['newer_unavailable_route_message'],
                    intended_passage_reviewed=False,causal_effect_estimated=False))
    return pd.DataFrame(rows)


def plot_timeline(out,messages,selected,windows):
    """Plot recorded route-message receipt times, derived wheels-off markers, and published intervals."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,ax=plt.subplots(figsize=(13,8),layout='constrained')
    labels=[]
    for y,r in enumerate(selected.itertuples()):
        w=windows[windows.window_id.eq(r.window_id)].iloc[0];start=pd.Timestamp(w.start_utc)
        end=(pd.Timestamp(w.end_utc)-start).total_seconds()/60
        f=messages[messages.flight_key.eq(r.flight_key)];x=(f.timestamp_utc-start).dt.total_seconds()/60
        available=f.route_key.notna()&f.included_by_existing_category_rule&f.callsign_matches_selected
        ax.scatter(x[~available],[y]*int((~available).sum()),marker='x',c='#c2c9cf',s=18)
        ax.scatter(x[available],[y]*int(available.sum()),c='#2c8e9c',s=22)
        ax.plot([0,end],[y+.25,y+.25],lw=3,c='#b96371')
        off=pd.to_datetime(r.wheels_off_utc_derived,utc=True,errors='coerce')
        if pd.notna(off):ax.scatter([(off-start).total_seconds()/60],[y],marker='|',s=160,c='#b17821',linewidths=2)
        labels.append(r.flight_key)
    ax.set_yticks(range(len(labels)),labels,fontsize=9);ax.invert_yaxis();ax.axvline(0,color='#aaa',lw=.8)
    ax.set_xlabel('Minutes relative to published target start / aligned control start (UTC instants)')
    ax.set_title('Recorded route-message timeline | all 16 original journeys\nTeal: route text; grey: unavailable/excluded; amber: BTS-derived wheels-off; rose: published-clock interval',fontsize=12,pad=15)
    ax.grid(axis='x',alpha=.15);fig.savefig(out/'route_message_timeline.png',dpi=150);plt.close(fig)


def add_arguments(p):
    """Register CLI arguments for the recorded flight-plan route review."""
    for name in ['run','pilot','coastal','evidence','format-reference','out']:p.add_argument('--'+name,type=Path,required=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);add_arguments(p);run(p.parse_args())
