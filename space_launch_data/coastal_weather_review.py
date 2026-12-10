"""Endpoint surface-weather follow-up for the fixed national coastal population.

No route correction, control exclusion or scientific approval is performed.
"""
import argparse
import html
import json
import os
from pathlib import Path
import shutil

import pandas as pd

from memo_common import fresh_output, identity, write_json
from review_comparisons import weather_sample, surface_comparison


ENDPOINT_HALF_WINDOW_MINUTES = 30


def endpoint_samples(population, scopes, weather):
    """Sample surface weather at LAX and HNL within 30 minutes of derived endpoint times."""
    if population.flight_key.duplicated().any() or population.association_id.duplicated().any():
        raise ValueError('Duplicate population journey or selected association')
    joined=population.merge(scopes[['association_id','wheels_off_utc_derived','wheels_on_utc_derived']],
        on='association_id',how='left',validate='one_to_one')
    rows=[]
    for r in joined.to_dict('records'):
        for station,clock in [('LAX','wheels_off_utc_derived'),('HNL','wheels_on_utc_derived')]:
            t=pd.to_datetime(r[clock],utc=True,errors='coerce')
            # Bracket +/-30 minutes around BTS-derived endpoint times without dropping missing-time rows.
            a=t-pd.Timedelta(minutes=ENDPOINT_HALF_WINDOW_MINUTES)
            b=t+pd.Timedelta(minutes=ENDPOINT_HALF_WINDOW_MINUTES)
            sample=weather_sample(weather,station,a,b)
            rows.append(dict(flight_key=r['flight_key'],window_id=r['window_id'],role=r['role'],
                endpoint_clock_basis=clock,derived_endpoint_utc=t,sample_start_utc=a,sample_end_utc=b,
                endpoint_time_available=bool(pd.notna(t)),**sample))
    return pd.DataFrame(rows)


def fixed_surface_pairs(population, samples, control_ids):
    """Keep every pre-existing aircraft/hour peer, including incomplete weather."""
    controls=population[population.role.eq('control')]
    dates=set(control_ids)
    # Require all three predeclared control windows and preserve incomplete peer comparisons.
    if len(dates)!=3 or len(control_ids)!=3:raise ValueError('Three distinct predeclared control windows required')
    if not set(controls.window_id)<=dates:raise ValueError('Unexpected control window in population')
    if samples.duplicated(['flight_key','station']).any():raise ValueError('Duplicate endpoint samples')
    lookup=samples.set_index(['flight_key','station']).to_dict('index')
    rows=[]
    for r in population[population.role.eq('target')].to_dict('records'):
        peers=controls[controls.aircraft_type.eq(r['aircraft_type'])&controls.pacific_hour.eq(r['pacific_hour'])]
        for p in peers.to_dict('records'):
            for station in ['LAX','HNL']:
                rows.append(dict(target_flight_key=r['flight_key'],control_flight_key=p['flight_key'],
                    control_window_id=p['window_id'],station=station,
                    all_fixed_control_dates_present=set(peers.window_id)==dates,
                    missing_fixed_control_windows=';'.join(sorted(dates-set(peers.window_id))),
                    weather_reviewed=False,enroute_weather_available=False,scope_reviewed=False,
                    **surface_comparison(lookup[(r['flight_key'],station)],lookup[(p['flight_key'],station)])))
    return pd.DataFrame(rows)


def run(args):
    """Evaluate endpoint surface-weather coverage for the fixed coastal population and write outputs."""
    root=Path(__file__).resolve().parents[1]
    files=[args.coastal/'national_window_population.csv',args.coastal/'summary.json',
        args.pilot/'scope_review.csv',args.coastal/'fixed_windows.csv',
        args.weather/'weather_observations.parquet',args.weather/'weather_daily.parquet',
        args.weather/'coverage_report.json',args.weather/'source_manifest.json',
        args.jumps/'summary.json',args.jumps/'point_roundtrip_evidence.csv',args.jumps/'provenance.json',args.format_reference]
    population=pd.read_csv(files[0]);scopes=pd.read_csv(files[2]);windows=pd.read_csv(files[3])
    weather=pd.read_parquet(files[4]);weather['observed_utc']=pd.to_datetime(weather.observed_utc,utc=True)
    if weather.duplicated(['station','observed_utc']).any():raise ValueError('Duplicate station observations')
    if not {'LAX','HNL'}<=set(weather.station):raise ValueError('Requested endpoint station absent')
    target_ids=set(population.loc[population.role.eq('target'),'window_id'])
    if len(target_ids)!=1 or len(windows)!=4 or windows.window_id.duplicated().any():
        raise ValueError('One target and its original four-window design required')
    if not target_ids<=set(windows.window_id) or not set(population.window_id)<=set(windows.window_id):
        raise ValueError('Population does not match predeclared windows')
    control_ids=[w for w in windows.window_id if w not in target_ids]
    samples=endpoint_samples(population,scopes,weather);pairs=fixed_surface_pairs(population,samples,control_ids)
    periods=[]
    for w in windows.itertuples():
        for station in ['LAX','HNL']:
            periods.append(dict(window_id=w.window_id,start_utc=w.start_utc,end_utc=w.end_utc,
                time_basis='published target interval or clock-aligned candidate control interval',
                **weather_sample(weather,station,pd.Timestamp(w.start_utc),pd.Timestamp(w.end_utc))))
    period_samples=pd.DataFrame(periods)
    evidence=[]
    for s in samples.to_dict('records'):
        selected=weather[weather.station.eq(s['station'])&weather.observed_utc.between(s['first_observation_utc'],s['last_observation_utc'])]
        for observation in selected.to_dict('records'):
            evidence.append(dict(flight_key=s['flight_key'],role=s['role'],window_id=s['window_id'],**observation))
    evidence=pd.DataFrame(evidence)
    out=fresh_output(args.out,files)
    samples.to_csv(out/'flight_endpoint_surface_samples.csv',index=False)
    pairs.to_csv(out/'fixed_peer_surface_comparisons.csv',index=False)
    period_samples.to_csv(out/'published_window_surface_samples.csv',index=False)
    daily=pd.read_parquet(files[5]);daily.to_csv(out/'station_daily_coverage.csv',index=False)
    jumps=json.loads(files[8].read_text());coastal=json.loads(files[1].read_text())
    complete=lambda f:f[['bracketed_without_large_gap','wind_complete','visibility_complete','clouds_complete']].all(axis=1)
    paired=pairs.groupby(['target_flight_key','control_flight_key']).agg(
        both_endpoint_evidence_complete=('surface_evidence_complete','all'),
        both_endpoint_pattern_candidate=('surface_pattern_candidate','all')).reset_index()
    paired.to_csv(out/'flight_pair_surface_summary.csv',index=False)
    evidence.to_csv(out/'endpoint_observation_evidence.csv',index=False)
    incomplete=samples.loc[~complete(samples),['flight_key','station','bracketed_without_large_gap','wind_complete','visibility_complete','clouds_complete']]
    incomplete.to_csv(out/'incomplete_endpoint_samples.csv',index=False)
    summary=dict(status='completed_with_research_gaps',weather_observations=len(weather),
        station_counts={s:int(n) for s,n in weather.groupby('station').size().items()},
        station_days=len(daily),station_days_without_observations=int(daily.weather_observation_count.eq(0).sum()),
        retained_population_journeys=len(population),endpoint_samples=len(samples),complete_endpoint_samples=int(complete(samples).sum()),
        published_window_station_samples=len(period_samples),complete_published_window_station_samples=int(complete(period_samples).sum()),
        fixed_target_control_pairs=len(paired),pairs_complete_at_both_endpoints=int(paired.both_endpoint_evidence_complete.sum()),
        pairs_passing_exploratory_surface_pattern=int(paired.both_endpoint_pattern_candidate.sum()),
        source_jump_findings=jumps,original_primary_segment_statuses=coastal['primary_segment_statuses'],
        endpoint_half_window_minutes=ENDPOINT_HALF_WINDOW_MINUTES,enroute_weather_available=False,
        scientific_flags_promoted=False,causal_effect_estimated=False)
    write_json(out/'summary.json',summary)
    references=out/'references';references.mkdir();shutil.copyfile(args.format_reference,references/'NASA_IFF_format.md')
    write_json(references/'source.json',dict(url='https://sherlock.opendata.arc.nasa.gov/api/docs/products/IFF.md',
        retrieved_utc_date='2026-11-17',snapshot=identity(references/'NASA_IFF_format.md'),
        interpretation='Defines source, position, speed and trackPtStatus columns; example C is coast. No numeric 0/1 status definition was found. Numeric status semantics remain unverified.'))
    manifest=json.loads((args.weather/'source_manifest.json').read_text())
    raw=[Path(r['path']) for r in manifest]
    if any(identity(Path(r['path']))['sha256']!=r['sha256'] for r in manifest):raise ValueError('Weather raw snapshot identity changed')
    write_json(out/'provenance.json',dict(inputs=[identity(p) for p in files],weather_raw=[identity(p) for p in raw],
        implementation=identity(Path(__file__)),helpers=[identity(Path(__file__).parent/n) for n in ['memo_common.py','review_comparisons.py','collect.py']],
        assumptions=['Fixed original 4 target / 12 control journeys; same-aircraft/Pacific-hour peers retained.',
            'Endpoint windows are +/-30 minutes around BTS-derived wheels-off/on; not direct surveillance airborne time.',
            '90 minute maximum observation bracketing/gap; existing exploratory wind/visibility/ceiling screen unchanged.',
            'Surface weather does not establish en-route comparability, advisory applicability or independent identity.']))
    plot_coverage(out,samples)
    jump_link=os.path.relpath((args.jumps/'index.html').resolve(),out)
    coastal_link=os.path.relpath((args.coastal/'index.html').resolve(),out)
    body='<h1>Coastal study: source jumps and endpoint weather</h1>'
    body+='<p>July 13 LAX–Honolulu target; July 6, 20 and 27 fixed controls. Published-window study, not verified activation effects.</p>'
    body+=f'<p><b>{len(weather):,} weather observations collected; {int(complete(samples).sum())}/{len(samples)} endpoint samples complete.</b> '
    body+='The collector now requests provider station PHNL for Honolulu and retains both provider and airport identifiers. Earlier cached responses remain intact.</p>'
    body+='<p>All twelve rejected links match their original IFF endpoints and imported/cleaned values. Eleven change source; eleven follow literal status 1; ten have both. These observations do not identify a valid replacement point. No track was repaired.</p>'
    body+='<img src="endpoint_coverage.png" alt="Weather completeness by journey and endpoint">'
    body+='<h2>What this supports</h2><p>Surface samples bracket +/-30 minutes around each BTS-derived departure/arrival endpoint, separately from samples during the published clock interval. The fixed comparison population and track failures are unchanged. A surface pattern pass is a diagnostic screen, not weather approval; en-route winds/convection, advisory applicability, identity and actual activation remain unresolved.</p>'
    body+='<h2>Remaining endpoint fields</h2><p>The incomplete samples below retain their raw METAR evidence. Variable-direction winds (VRB) are observed weather, but do not supply the numeric direction required by the current vector screen. An incomplete vector screen does not mean severe weather, missing station coverage or a failed launch study.</p>'+incomplete.to_html(index=False)
    body+='<pre>'+html.escape(json.dumps(summary,indent=2))+'</pre><h2>Fixed flight-pair endpoint screens</h2>'+paired.to_html(index=False)
    body+=f'<p><a href="{html.escape(jump_link)}">Original-source jump audit and exact UTC/line references</a> · <a href="{html.escape(coastal_link)}">Common-segment feasibility and route map</a></p>'
    for name,label in [('flight_endpoint_surface_samples.csv','All endpoint samples'),('endpoint_observation_evidence.csv','Underlying endpoint METAR records'),('fixed_peer_surface_comparisons.csv','All fixed-peer surface comparisons'),('published_window_surface_samples.csv','Published-clock samples'),('references/NASA_IFF_format.md','Captured NASA format reference'),('provenance.json','Provenance')]:
        body+=f'<p><a href="{name}">{label}</a></p>'
    body+='<p>Provider references: <a href="https://mesonet.agron.iastate.edu/sites/networks.php?network=HI_ASOS&station=PHNL">IEM Honolulu station</a>; <a href="https://sherlock.opendata.arc.nasa.gov/api/docs/products/IFF.md">NASA IFF format</a>. The format reference does not resolve numeric track-status semantics.</p>'
    (out/'index.html').write_text('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Coastal evidence follow-up</title><style>body{font:16px/1.6 system-ui;max-width:1100px;margin:32px auto;padding:0 22px;color:#244554}img{max-width:100%}pre{white-space:pre-wrap;font-size:13px;background:#eef4f6;padding:18px}table{display:block;overflow:auto;font-size:12px;border-collapse:collapse}td,th{padding:8px;border-bottom:1px solid #ccd;text-align:left}</style>'+body)
    print(json.dumps(summary,indent=2));return summary


def plot_coverage(out,samples):
    """Render a grid heatmap of endpoint weather completeness across the 16 study journeys."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    keys=list(dict.fromkeys(samples.flight_key))
    fields=['bracketed_without_large_gap','wind_complete','visibility_complete','clouds_complete']
    values=[];labels=[]
    for key in keys:
        for station in ['LAX','HNL']:
            row=samples[samples.flight_key.eq(key)&samples.station.eq(station)].iloc[0]
            values.append([int(row[f]) for f in fields]);labels.append(key+' | '+station)
    fig,ax=plt.subplots(figsize=(11,11),layout='constrained')
    from matplotlib.colors import ListedColormap
    ax.imshow(np.array(values),cmap=ListedColormap(['#e5b16e','#498d99']),vmin=0,vmax=1,aspect='auto')
    ax.set_yticks(range(len(labels)),labels,fontsize=8);ax.set_xticks(range(4),['Time brackets','Wind fields','Visibility','Cloud fields'])
    ax.set_title('Observed endpoint surface evidence | 16 original journeys\nTeal = complete field / time screen; amber = incomplete. No scientific approval.',pad=18)
    fig.savefig(out/'endpoint_coverage.png',dpi=150);plt.close(fig)


def add_arguments(p):
    """Register CLI arguments for the coastal endpoint surface-weather review command."""
    for name in ['coastal','pilot','weather','jumps','format-reference','out']:p.add_argument('--'+name,type=Path,required=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);add_arguments(p);run(p.parse_args())
