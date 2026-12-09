"""Compare adjacent-month launch calendars and predeclare a track-coverage sample.

Provider completed status and catalog NET dates are not verified liftoff,
restriction activation, or release. This never prepares approved model inputs.
"""
import argparse
import calendar
from datetime import timedelta, timezone
import html
import json
from pathlib import Path

import pandas as pd

from memo_common import PACIFIC, fresh_output, identity, write_json


def launch_calendar(frame):
    """Deduplicate catalog launch records and derive Pacific/UTC calendar fields."""
    fields = ['launch_id', 'name', 'status_id', 'net_utc']
    f = frame[fields].drop_duplicates().copy()
    if f.launch_id.isna().any() or f.launch_id.duplicated().any():
        raise ValueError('Missing or conflicting launch identities require review')
    f['completed_catalog_status'] = pd.to_numeric(f.status_id, errors='coerce').isin([3, 4, 7])
    f['catalog_net_utc'] = pd.to_datetime(f.net_utc, utc=True, errors='coerce')
    if f.loc[f.completed_catalog_status, 'catalog_net_utc'].isna().any():
        raise ValueError('A completed launch lacks a valid catalog date; counts are unresolved')
    f['catalog_net_pacific'] = f.catalog_net_utc.dt.tz_convert(PACIFIC)
    f['pacific_date'] = f.catalog_net_pacific.dt.strftime('%Y-%m-%d')
    f['pacific_month'] = f.catalog_net_pacific.dt.strftime('%Y-%m')
    f['utc_month'] = f.catalog_net_utc.dt.strftime('%Y-%m')
    f['actual_launch_time_verified'] = False
    return f.sort_values(['catalog_net_utc', 'launch_id'])


def month_counts(frame, months, source_complete):
    """Summarize completed catalog launch counts and distinct Pacific days per month."""
    rows = []
    for month in months:
        f = frame[frame.pacific_month.eq(month) & frame.completed_catalog_status]
        rows.append(dict(month=month, completed_catalog_launches=len(f) if source_complete else None,
                         distinct_pacific_launch_days=f.pacific_date.nunique() if source_complete else None,
                         calendar_query_complete=bool(source_complete),
                         basis='Completed provider status; catalog NET assigned to America/Los_Angeles'))
    return pd.DataFrame(rows)


def coverage_design(frame, month):
    """Calendar-only priority; all same-weekday peers remain visible for review."""
    first = pd.Timestamp(month + '-01')
    dates = pd.date_range(first, periods=calendar.monthrange(first.year, first.month)[1])
    complete = frame[frame.completed_catalog_status]
    launch_days = set(complete.pacific_date)
    events = complete[complete.pacific_month.eq(month)]
    events_rows, peers_rows = [], []
    for event in events.itertuples():
        day = pd.Timestamp(event.pacific_date)
        peers = [d for d in dates if d.dayofweek == day.dayofweek and d != day]
        quiet = [d for d in peers if d.strftime('%Y-%m-%d') not in launch_days]
        # Nearest dates first; equal-distance ties prefer the later date.
        # This calendar-only rule precedes any flight-distance inspection.
        selected = sorted(quiet, key=lambda d: (abs((d-day).days), -d.value))[:3]
        local = event.catalog_net_pacific
        events_rows.append(dict(launch_id=event.launch_id, name=event.name, pacific_date=event.pacific_date,
                               catalog_net_pacific=str(local), calendar_quiet_peer_dates=len(quiet),
                               daytime_catalog_net=6 <= local.hour < 18,
                               three_calendar_quiet_peers=len(quiet) >= 3,
                               intended_passage_reviewed=False, restriction_timing_verified=False))
        for peer in peers:
            stamp = peer.strftime('%Y-%m-%d')
            peers_rows.append(dict(launch_id=event.launch_id, candidate_date=stamp,
                                   another_completed_launch_on_calendar=stamp in launch_days,
                                   requested_track_sample=peer in selected,
                                   comparison_reviewed=False,
                                   note='Calendar context only; other launches do not automatically exclude a date'))
    events_out = pd.DataFrame(events_rows)
    if events_out.empty:
        raise ValueError('No completed catalog events in proposed month')
    events_out = events_out.sort_values(['three_calendar_quiet_peers', 'daytime_catalog_net',
                                         'calendar_quiet_peer_dates', 'pacific_date', 'launch_id'],
                                        ascending=[False, False, False, True, True])
    return events_out, pd.DataFrame(peers_rows)


def run(args):
    """Build adjacent-month launch calendars, predeclare track samples, and report readiness."""
    launch_run = args.launch_run.resolve()
    coverage_path = launch_run/'coverage_report.json'
    coverage = json.loads(coverage_path.read_text())
    complete = coverage['sources'].get('launches', {}).get('status') == 'complete'
    # Do not call an unqueried month a zero-launch month.
    first = pd.Timestamp(args.month+'-01')
    last = first + pd.offsets.MonthEnd(0)
    if str(first.date()) < coverage['start_pacific'] or str(last.date()) > coverage['end_pacific']:
        raise ValueError('Proposed month lies outside captured launch query')
    out = fresh_output(args.out, [launch_run])
    f = launch_calendar(pd.read_parquet(launch_run/'launches.parquet'))
    months = pd.period_range(coverage['start_pacific'][:7], coverage['end_pacific'][:7], freq='M').astype(str)
    counts = month_counts(f, months, complete)
    counts.to_csv(out/'month_comparison.csv', index=False)
    f.to_csv(out/'launch_calendar.csv', index=False)
    if not complete:
        raise ValueError('Captured launch query incomplete; no sample selected')
    events, peers = coverage_design(f, args.month)
    events.to_csv(out/'candidate_events.csv', index=False)
    peers.to_csv(out/'all_same_weekday_peers.csv', index=False)
    pilot = events.iloc[0]
    chosen_peers = peers[peers.launch_id.eq(pilot.launch_id) & peers.requested_track_sample]
    dates = sorted([pilot.pacific_date] + chosen_peers.candidate_date.tolist())
    samples = []
    local_time = pd.Timestamp(pilot.catalog_net_pacific)
    for day in dates:
        anchor = pd.Timestamp(day+' '+local_time.strftime('%H:%M:%S'), tz=PACIFIC).as_unit('ns')
        samples.append(dict(pacific_date=day, kind='target' if day == pilot.pacific_date else 'candidate_control',
                            coverage_start_utc=(anchor.to_pydatetime()-timedelta(hours=3)).astimezone(timezone.utc).isoformat(),
                            coverage_end_utc=(anchor.to_pydatetime()+timedelta(hours=3)).astimezone(timezone.utc).isoformat(),
                            basis='NET +/- 3 hours for data-availability sampling only; not a restriction/cohort window',
                            track_observations_available=None, comparison_reviewed=False))
    pd.DataFrame(samples).to_csv(out/'track_sample_requests.csv', index=False)
    inputs = [coverage_path, launch_run/'launches.parquet', launch_run/'source_manifest.json']
    acquired = {}
    if args.collection_run:
        collection = args.collection_run.resolve()
        inputs.extend([collection/'coverage_report.json', collection/'source_manifest.json'])
        collection_report = json.loads((collection/'coverage_report.json').read_text())
        if (collection_report['start_pacific'] != str(first.date()) or
                collection_report['end_pacific'] != str(last.date())):
            raise ValueError('Public flight/weather collection must cover exactly the proposed month')
        acquired = collection_report['sources']
        for name in ('bts_month_coverage.csv', 'weather_month_coverage.csv', 'weather_daily.parquet'):
            if (collection/name).is_file():
                inputs.append(collection/name)
        if (collection/'flights.parquet').is_file():
            path = collection/'flights.parquet'
            flights = pd.read_parquet(path)
            route = flights[flights.Origin.eq('LAX') & flights.Dest.eq('HNL')].copy()
            route.to_csv(out/(args.month+'_lax_hnl_reporting_records.csv'), index=False)
            completed = pd.to_numeric(route.Cancelled, errors='coerce').eq(0) & pd.to_numeric(route.Diverted, errors='coerce').eq(0)
            keys = ['FlightDate', 'Reporting_Airline', 'Flight_Number_Reporting_Airline', 'Origin', 'Dest', 'CRSDepTime']
            acquired['lax_hnl_inventory'] = dict(reporting_rows=len(route), completed_nondiverted_rows=int(completed.sum()),
                                                duplicated_schedule_keys=int(route.duplicated(keys, keep=False).sum()),
                                                physical_flight_identity_verified=False)
            inputs.append(path)
    if args.track_report:
        inputs.append(args.track_report)
        track_state = json.loads(args.track_report.read_text())
        acquired['track_sample'] = dict(status=track_state['status'],
                                        requested_jobs=track_state['requested_jobs'],
                                        jobs=track_state['jobs'],
                                        source_inventory_verified=False)
    summary = dict(month=args.month, counts=counts.to_dict('records'), candidate_pilot=pilot.to_dict(),
                   track_sample_pacific_dates=dates, acquisition=acquired,
                   status='public_data_preparation_with_research_gaps',
                   limitations=['Provider completion and catalog NET are not independent actual-time verification.',
                                'No new track continuity or distance can be assessed without source observations.',
                                'Calendar-quiet peers are not unrestricted-airspace or approved controls.',
                                'No new restriction geometry, activation/release, effect or forecast is established.'])
    write_json(out/'summary.json', summary)
    write_json(out/'provenance.json', dict(inputs=[identity(p) for p in inputs], implementation=identity(Path(__file__)),
                                         primary_track_qc=dict(max_gap_seconds=120, max_speed_knots=750),
                                         scientific_flags_promoted=False))
    body = '<!doctype html><meta charset="utf-8"><title>Timeframe expansion readiness</title>'
    body += '<h1>'+html.escape(args.month)+' expansion: calendar and public-data readiness</h1>'+counts.to_html(index=False)
    body += '<p>Count distinct California launch days from completed provider records. Catalog NET is not verified liftoff or restriction activity.</p>'
    body += '<h2>First coverage sample</h2><p>'+html.escape(str(pilot['name']))+': '+', '.join(dates)+'</p>'
    body += '<p>Chosen using calendar support and daytime timing before inspecting flight-distance outcomes. All candidate peers remain in the ledger.</p>'
    body += '<h2>Collection</h2><pre>'+html.escape(json.dumps(acquired, indent=2))+'</pre>'
    body += '<h2>Remaining evidence</h2><ul>'+''.join('<li>'+html.escape(s)+'</li>' for s in summary['limitations'])+'</ul>'
    for name in ['launch_calendar.csv', 'candidate_events.csv', 'all_same_weekday_peers.csv', 'track_sample_requests.csv', 'summary.json', 'provenance.json']:
        body += f'<p><a href="{name}">{name}</a></p>'
    (out/'index.html').write_text(body)
    print(json.dumps(summary, indent=2, default=str))


def add_arguments(p):
    """Register CLI arguments for the timeframe expansion readiness command."""
    p.add_argument('--launch-run', type=Path, required=True)
    p.add_argument('--collection-run', type=Path)
    p.add_argument('--track-report', type=Path)
    p.add_argument('--month', default='2026-06')
    p.add_argument('--out', type=Path, required=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    add_arguments(p)
    run(p.parse_args())
