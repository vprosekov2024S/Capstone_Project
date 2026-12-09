"""Audit reporting-population retention and literal published airport programs.

Destination/time overlap is only a candidate applicability check: proposed
programs, revisions/cancellations and departure-scope restrictions remain distinct.
No date, flight, or comparison is excluded or scientifically approved.
"""
import argparse
import calendar
import html
import json
from pathlib import Path
import re

import pandas as pd

from memo_common import identity, write_json, fresh_output


def dated_clock(token, near):
    """Resolve a DD/HHMMZ advisory clock token to the nearest valid UTC timestamp within 20 days."""
    day, clock = token.split('/')
    hour, minute = divmod(int(clock.rstrip('Z')),100)
    if not 0 <= hour < 24 or not 0 <= minute < 60:
        raise ValueError('Invalid advisory clock')
    near = pd.Timestamp(near).tz_convert('UTC')
    candidates = []
    first = near.normalize().replace(day=1)
    for shift in [-1,0,1]:
        month = first+pd.DateOffset(months=shift)
        if 1 <= int(day) <= calendar.monthrange(month.year,month.month)[1]:
            candidates.append(month.replace(day=int(day),hour=hour,minute=minute))
    if not candidates:
        raise ValueError('Invalid advisory date')
    chosen = min(candidates,key=lambda t:abs(t-near))
    if abs(chosen-near) > pd.Timedelta(days=20):
        raise ValueError('Advisory month unresolved')
    return chosen


def airport_program(record, text, *, airports=None):
    """Parse literal airport GDP or ground-stop metadata and validity periods for study airports."""
    airport = re.search(r'^CTL ELEMENT:\s*(\w+)\s*$',text,re.M)
    allowed = {'LAX','HNL','OGG','KOA','LIH','ITO'} if airports is None else set(airports)
    if not airport or airport[1] not in allowed:
        return None
    period = re.search(r'^(ANTICIPATED CUMULATIVE PROGRAM PERIOD|CUMULATIVE PROGRAM PERIOD|GDP CNX PERIOD|GROUND STOP PERIOD|GS PERIOD):\s*(\d{2}/\d{4}Z)\s*-\s*(\d{2}/\d{4}Z)',text,re.M)
    title = record['title'].upper()
    kind = 'cancellation' if 'CNX' in title or 'GDP CNX PERIOD' in text else 'proposed' if 'PROPOSED' in title or 'ANTICIPATED CUMULATIVE' in text else 'published_program'
    row = dict(airport=airport[1],program_kind=kind,url=record['url'],issued_utc=record['issued_utc'],
        source_path=record['path'],source_sha256=record['sha256'],start_utc=pd.NaT,end_utc=pd.NaT,
        interval_status='literal_program_interval_missing',actual_applicability_reviewed=False)
    if period and record['issued_utc']:
        start = dated_clock(period[2],record['issued_utc']);end = dated_clock(period[3],start)
        if end <= start:
            raise ValueError('Nonpositive literal program interval; do not invent a rollover')
        row.update(start_utc=start,end_utc=end,interval_status='literal_published_interval',literal_interval=period[0])
    for label,field in [('FLT INCL','flight_inclusion'),('DEP SCOPE','departure_scope'),('IMPACTING CONDITION','condition')]:
        match = re.search(r'^'+label+r':\s*(.*)$',text,re.M)
        row[field] = match[1] if match else None
    return row


def destination_time_candidate(program, row):
    """GDP arrival relevance only, with [start,end); not a clearance/EDCT claim."""
    arrival = pd.to_datetime(row['wheels_on_utc_derived'],utc=True,errors='coerce')
    return bool(program['interval_status']=='literal_published_interval' and row['Dest']==program['airport'] and
                pd.notna(arrival) and program['start_utc'] <= arrival < program['end_utc'])


def augment(review, sources, out, anchor_column='scheduled_departure_utc'):
    """Audit window population retention and screen destination arrivals against published airport programs."""
    review, sources = Path(review).resolve(), Path(sources).resolve()
    out = fresh_output(out,[review,sources])
    manifest_path = sources/'source_manifest.json'; manifest=json.loads(manifest_path.read_text())
    programs=[]
    for record in manifest['records']:
        if record['status']!='retrieved':
            continue
        path=Path(record['text_path'])
        if identity(path)['sha256']!=record['text_identity']['sha256']:
            raise ValueError('Advisory text changed')
        row=airport_program(record,path.read_text())
        if row:programs.append(row)
    pd.DataFrame(programs).to_csv(out/'published_airport_programs.csv',index=False)
    members=pd.read_parquet(review/'planning_window_memberships.parquet')
    members=members[members.variant.eq('exit_121W')]
    population=pd.concat([pd.read_parquet(review/month/'population.parquet') for month in ['2026-06','2026-08']],ignore_index=True)
    if population.flight_key.duplicated().any():
        raise ValueError('Duplicate physical reporting keys need review')
    population['population_anchor_utc']=pd.to_datetime(population[anchor_column],utc=True,errors='coerce')
    joined=members.merge(population[['flight_key','wheels_on_utc_derived']],on='flight_key',validate='many_to_one')
    hits=[]
    for program in programs:
        for row in joined.to_dict('records'):
            if destination_time_candidate(program,row):
                hits.append(dict(event_id=row['event_id'],window_id=row['window_id'],flight_key=row['flight_key'],
                    role=row['role'],Dest=row['Dest'],derived_arrival_utc=row['wheels_on_utc_derived'],
                    program_kind=program['program_kind'],program_url=program['url'],program_start_utc=program['start_utc'],
                    program_end_utc=program['end_utc'],departure_scope=program['departure_scope'],
                    departure_scope_reviewed=False,actual_applicability_reviewed=False))
    pd.DataFrame(hits,columns=['event_id','window_id','flight_key','role','Dest','derived_arrival_utc','program_kind',
        'program_url','program_start_utc','program_end_utc','departure_scope','departure_scope_reviewed','actual_applicability_reviewed']).to_csv(out/'candidate_airport_program_overlaps.csv',index=False)
    periods=members[['event_id','window_id','role','window_start_utc','window_end_utc']].drop_duplicates()
    counts=[]
    for w in periods.to_dict('records'):
        a,b=pd.Timestamp(w['window_start_utc']),pd.Timestamp(w['window_end_utc'])
        data=population[population.population_anchor_utc.ge(a)&population.population_anchor_utc.lt(b)]
        m=members[members.window_id.eq(w['window_id'])]
        for (origin,dest,hour), group in data.groupby(['Origin','Dest','pacific_hour']):
            selected=m[m.Origin.eq(origin)&m.Dest.eq(dest)&m.pacific_hour.eq(hour)]
            completed=int(group.completed_nondiverted.sum())
            retained=int((selected.status.eq('observed_coastal_segment')&selected.measurement_candidate_usable).sum())
            counts.append(dict(**w,Origin=origin,Dest=dest,pacific_hour=hour,reporting_rows=len(group),completed_reporting_rows=completed,
                cancelled_or_diverted_rows=len(group)-completed,header_candidate_rows=int(group.header_candidate.sum()),
                measured_primary_candidates=retained,retention_fraction=retained/completed if completed else None,
                source_population_complete=False,population_reviewed=False))
    counts=pd.DataFrame(counts);counts.to_csv(out/'window_population_retention.csv',index=False)
    differences=[]
    for r in counts[counts.role.eq('target')].to_dict('records'):
        controls=counts[counts.event_id.eq(r['event_id'])&counts.role.eq('control')&counts.Origin.eq(r['Origin'])&counts.Dest.eq(r['Dest'])&counts.pacific_hour.eq(r['pacific_hour'])]
        # Every fixed window remains visible. A missing stratum is not zero.
        fixed=set(periods.loc[periods.event_id.eq(r['event_id'])&periods.role.eq('control'),'window_id'])
        for c in controls.to_dict('records'):
            delta=abs(r['retention_fraction']-c['retention_fraction']) if pd.notna(r['retention_fraction']) and pd.notna(c['retention_fraction']) else None
            differences.append(dict(event_id=r['event_id'],Origin=r['Origin'],Dest=r['Dest'],pacific_hour=r['pacific_hour'],
                control_window_id=c['window_id'],all_fixed_window_strata_present=set(controls.window_id)==fixed,
                missing_control_window_ids=';'.join(sorted(fixed-set(controls.window_id))),
                target_reporting_completed=r['completed_reporting_rows'],control_reporting_completed=c['completed_reporting_rows'],
                target_retention_fraction=r['retention_fraction'],control_retention_fraction=c['retention_fraction'],
                absolute_retention_difference=delta,above_exploratory_20pp_flag=(delta>.2) if delta is not None else None,
                reviewed_exclusion=False))
    differences=pd.DataFrame(differences);differences.to_csv(out/'retention_comparison_flags.csv',index=False)
    summary=dict(population_anchor_column=anchor_column,published_endpoint_program_records=len(programs),candidate_destination_time_overlaps=len(hits),
        window_route_hour_population_rows=len(counts),target_control_retention_checks=len(differences),
        retention_flags_above_20pp=int(differences.above_exploratory_20pp_flag.fillna(False).sum()) if len(differences) else 0,
        programs_actually_applicable_verified=False,revision_history_complete=False,enroute_weather_reviewed=False,
        exclusions_applied=False,causal_effect_estimated=False)
    write_json(out/'summary.json',summary)
    write_json(out/'provenance.json',dict(inputs=[identity(manifest_path),identity(review/'planning_window_memberships.parquet'),
        *[identity(review/month/'population.parquet') for month in ['2026-06','2026-08']]],implementation=identity(Path(__file__))))
    (out/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>Comparison context</title><h1>Population and traffic context</h1><p>Flags are diagnostic; no flights/dates are excluded. Published programs, proposals and cancellations remain separate. A destination/time hit does not establish departure-scope applicability or an assigned delay.</p><pre>'+html.escape(json.dumps(summary,indent=2))+'</pre><a href="window_population_retention.csv">Population retention</a> · <a href="retention_comparison_flags.csv">Comparison flags</a> · <a href="published_airport_programs.csv">Published airport programs</a> · <a href="candidate_airport_program_overlaps.csv">Candidate time overlaps</a>')
    print(json.dumps(summary,indent=2));return summary


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--review',type=Path,required=True)
    p.add_argument('--sources',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--anchor-column',default='scheduled_departure_utc')
    a=p.parse_args();augment(a.review,a.sources,a.out,a.anchor_column)
