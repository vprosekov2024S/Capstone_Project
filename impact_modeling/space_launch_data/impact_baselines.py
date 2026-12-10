#!/usr/bin/env python3
"""Describe available BTS baselines; never classify calendar dates as exposure."""
import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd


def profile(path):
    """Return file name, byte size, and SHA-256 content digest for provenance."""
    with path.open('rb') as f:
        digest = hashlib.file_digest(f, 'sha256').hexdigest()
    return {"name": path.name, "bytes": path.stat().st_size, "sha256": digest}


def run(root, out):
    """Compute BTS route baselines, calendar match support, and HTML/JSON summary outputs."""
    out.mkdir(parents=True, exist_ok=True)
    f = pd.read_parquet(root / 'flights.parquet')
    launches = pd.read_parquet(root / 'launches.parquet')
    if f.flight_key.duplicated().any():
        raise ValueError('Duplicate BTS flight keys require review')
    cols = ['AirTime', 'ActualElapsedTime', 'CRSElapsedTime', 'ArrDelay',
            'DepDelay', 'TaxiOut', 'TaxiIn', 'Cancelled', 'Diverted']
    for c in cols:
        f[c] = pd.to_numeric(f[c], errors='coerce')
    f['date'] = pd.to_datetime(f.scheduled_departure_pacific_date)
    f['weekday'] = f.date.dt.dayofweek
    # Group scheduled Pacific departures into 2-hour blocks (0..11) for reference-support matching.
    f['hour_block'] = (pd.to_numeric(f.scheduled_departure_pacific_hour) // 2).astype('Int64')
    f['block_over_schedule_min'] = f.ActualElapsedTime - f.CRSElapsedTime
    completed = f[(f.Cancelled == 0) & (f.Diverted == 0)].copy()
    summaries = []
    for (origin, dest), g in completed.groupby(['Origin', 'Dest']):
        a = g.AirTime.dropna()
        summaries.append(dict(origin=origin, destination=dest, completed_records=len(g),
            observed_days=g.date.nunique(), carriers=g.Reporting_Airline.nunique(),
            median_airtime_min=a.median(), p10_airtime_min=a.quantile(.1),
            p90_airtime_min=a.quantile(.9), airtime_iqr_min=a.quantile(.75)-a.quantile(.25),
            median_gate_elapsed_min=g.ActualElapsedTime.median(),
            median_taxi_out_min=g.TaxiOut.median(), median_taxi_in_min=g.TaxiIn.median(),
            mean_arrival_delay_min=g.ArrDelay.mean(), median_arrival_delay_min=g.ArrDelay.median(),
            p95_arrival_delay_min=g.ArrDelay.quantile(.95),
            median_block_over_schedule_min=g.block_over_schedule_min.median()))
    routes = pd.DataFrame(summaries).sort_values('completed_records', ascending=False)
    routes.to_csv(out / 'route_baselines.csv', index=False)
    # Support only: equal weekday/carrier/directed pair/two-hour block, not
    # a declaration that calendar-screened dates are valid untreated controls.
    net_dates = set(pd.to_datetime(launches.net_pacific_date).dropna())
    # Apply a +/- 1 calendar-day guard around launch NET dates and exclude July 31 due to missing Aug boundary.
    excluded = {d + pd.Timedelta(days=k) for d in net_dates for k in (-1, 0, 1)}
    f['calendar_reference_candidate'] = ~f.date.isin(excluded) & (f.date != pd.Timestamp('2026-07-31'))
    completed = completed.merge(f[['flight_key', 'calendar_reference_candidate']], on='flight_key', validate='one_to_one')
    keys = ['Origin', 'Dest', 'Reporting_Airline', 'weekday', 'hour_block']
    ref = completed[completed.calendar_reference_candidate]
    supports = ref.groupby(keys, dropna=False).agg(reference_records=('flight_key','size'),
        reference_days=('date','nunique')).reset_index()
    trial = f[f.date.isin(net_dates)].merge(supports, on=keys, how='left', validate='many_to_one')
    trial[['reference_records','reference_days']] = trial[['reference_records','reference_days']].fillna(0).astype(int)
    trial[['flight_key', *keys, 'date', 'reference_records', 'reference_days']].to_csv(
        out / 'calendar_only_match_support.csv', index=False)
    match_support = trial.groupby(['Origin','Dest'], dropna=False).agg(
        net_date_scheduled_records=('flight_key','size'),
        median_reference_days=('reference_days','median'),
        at_least_3_reference_days=('reference_days',lambda s: int((s>=3).sum()))).reset_index()
    match_support.to_csv(out / 'route_match_support.csv', index=False)
    daily = f.groupby('date').agg(scheduled_records=('flight_key','size'),
        cancellations=('Cancelled','sum'), diversions=('Diverted','sum')).reset_index()
    daily.to_csv(out / 'daily_coverage.csv', index=False)
    summary = dict(status='baseline_only_no_restriction_effect_estimated',
        bts_records=len(f), completed_nondiverted=len(completed), directed_pairs=len(routes),
        net_calendar_dates=sorted(d.strftime('%Y-%m-%d') for d in net_dates),
        calendar_reference_candidate_dates=sorted(d.strftime('%Y-%m-%d') for d in f.loc[f.calendar_reference_candidate,'date'].unique()),
        net_date_scheduled_records=len(trial),
        net_date_records_with_3_reference_days=int((trial.reference_days>=3).sum()),
        reference_day_support_counts={str(k):int(v) for k,v in trial.reference_days.value_counts().sort_index().items()},
        median_airtime_min=float(completed.AirTime.median()),
        median_block_over_schedule_min=float(completed.block_over_schedule_min.median()),
        p90_block_over_schedule_min=float(completed.block_over_schedule_min.quantile(.9)),
        inputs=[profile(root / n) for n in ['flights.parquet','launches.parquet','coverage_report.json']],
        restrictions_verified=0, sherlock_track_files_available=0,
        known_gaps=['Historical restriction polygons and actual activation/release evidence absent',
                    'Sherlock track points are not present in the supplied archive',
                    'August BTS boundary unavailable in the saved collection; July 31 may be incomplete',
                    'Calendar reference candidates lack independent weather/closure/spillover review',
                    'BTS airport-pair distance is not the distance flown'])
    (out / 'baseline_summary.json').write_text(json.dumps(summary, indent=2)+'\n')
    selected = routes[['origin','destination','completed_records','median_airtime_min',
                       'p10_airtime_min','p90_airtime_min','median_taxi_out_min']].head(12).round(1)
    inter = routes[routes.origin.isin(['LAX','SFO','SEA','SAN']) & routes.destination.isin(['LAX','SFO','SEA','SAN'])]
    inter.to_csv(out / 'four_airport_route_baselines.csv', index=False)
    body = f'''<h1>Impact modeling: first baseline pass</h1>
    <p class="status">BTS baseline results • July 2026 • No launch effect estimated yet</p>
    <p>The supplied data contain <b>{len(f):,}</b> BTS records, including
    <b>{len(completed):,}</b> completed, nondiverted flights, across <b>{len(routes):,}</b>
    directed airport pairs. Flights touching multiple study airports are counted once.</p>
    <h2>What is ready</h2><p>Directed-route travel-time distributions, taxi times, schedule overruns,
    daily coverage, and the number of possible comparison days for each calendar-date flight.
    These provide a starting point for matching, not launch attribution.</p>
    <h2>Most frequent routes in the available records</h2>{selected.to_html(index=False, border=0)}
    <p>Minutes; routes ordered by completed records. P10–P90 captures ordinary variation plus
    disruptions in this mixed-month sample. It is not a confidence interval or an unaffected-route envelope.</p>
    <h2>Comparison support</h2><p>Using the same directed airport pair, reporting carrier,
    Pacific weekday and two-hour departure block, <b>{summary['net_date_records_with_3_reference_days']:,}
    of {len(trial):,}</b> scheduled records on launch NET calendar dates have at least three distinct
    possible reference dates after a ±1 calendar-day guard. July 31 is excluded as a reference because
    the saved August boundary data are missing. These are calendar screens only: a flight on a launch
    date is not necessarily exposed, and a reference date is not verified restriction-free.
    <b>The one-month sample supplies too few same-weekday reference dates under this screen;</b>
    more months of data would improve independent comparison support.</p>
    <h2>Measurements implemented for the track stage</h2><ul>
    <li>Observed ground-track distance and duration, with gaps and implausible jumps flagged.</li>
    <li>Signed additional distance/time relative to reviewed controls with comparable coverage.</li>
    <li>Sustained displacement from a reference route, onset interval, and timing relative to closure.</li>
    <li>Expected passage through the active footprint, including early avoidance and altitude uncertainty.</li>
    <li>Separate actual activation and published-NOTAM evidence.</li></ul>
    <h2>What prevents affected-flight results</h2><p>The supplied restriction and flight-track
    templates are empty. The package has no historical polygon/activation evidence and no Sherlock
    trajectories. Therefore affected flights, changed routes, additional flown distance and launch-related
    time cannot yet be calculated from these files. Zero verified windows means missing evidence,
    not zero restrictions or zero affected flights.</p>
    <h2>Next data to use</h2><p>Run the existing window filter on original cleaned tracks after
    sourcing the historical windows. Use its <code>flight_window_links.parquet</code>,
    <code>windows_used.geojson</code> and explicit full-track exports, then review flight/control pairs
    for <code>impact_model.py</code>. Keep flights rerouted before closure if their independently expected
    passage would have conflicted with an active restriction.</p>
    <h2>Interpretation</h2><p>BTS distance is a fixed airport-pair measure, so it cannot measure detours.
    Surveillance duration is not automatically airborne time. Surface weather alone cannot rule out
    en-route weather. Delay and added distance require separate outcomes; a longer route need not
    produce a later arrival.</p>'''
    css = 'body{font:16px/1.55 system-ui,sans-serif;max-width:1060px;margin:45px auto;padding:0 24px;color:#1a2937}h1{font-size:30px}h2{margin-top:32px;font-size:21px}.status{color:#386677}table{border-collapse:collapse;width:100%;font-size:13px}th,td{padding:9px;text-align:right;border-bottom:1px solid #dce4e9}th{background:#edf4f6}code{background:#edf4f6;padding:2px 4px}li{margin:6px 0}'
    (out / 'Impact_Modeling_First_Pass.html').write_text('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Impact Modeling First Pass</title><style>'+css+'</style>'+body+'</html>')
    return summary


def main():
    """Parse CLI arguments and print the baseline summary JSON."""
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data', type=Path, required=True)
    p.add_argument('--out', type=Path, default=Path('impact_baselines'))
    a = p.parse_args()
    print(json.dumps(run(a.data, a.out), indent=2))


if __name__ == '__main__':
    main()
