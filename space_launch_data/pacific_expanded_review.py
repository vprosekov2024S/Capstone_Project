"""Four-part June/August follow-up: identity, segments, sources and comparisons.

Published FAA mission-plan windows are a distinct descriptive clock, never
component closure times, liftoff, activation or release. No gap filling or
scientific approval occurs here. July's existing analyses remain intact.
"""
import argparse
import hashlib
import html
import json
from pathlib import Path
import re

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from build_cohort_candidates import airport_lookup, raw_clock_checks, scope_evidence, stamps
from circling_analysis import GEOD, _point, checked_track, circle_candidates, first_radius_crossing
from coastal_feasibility import coastal_segment, fixed_comparison, EXITS
from expansion_readiness import launch_calendar
from memo_common import PACIFIC, fresh_output, identity, is_true, write_json
from memo_tracks import segment_data, track_metrics
from pilot_route_review import annotate_identity, header_pairs
from review_comparisons import weather_sample, surface_comparison


def identifier(*values):
    """Return a 24-character deterministic SHA-256 hex identifier from pipe-joined values."""
    return hashlib.sha256('|'.join(map(str, values)).encode()).hexdigest()[:24]


def stable_gate_point(frame, point):
    """Snap a solver's numerical endpoint to that same observed endpoint only.

    A fraction within 1e-9 of 0/1 can otherwise introduce a nanosecond link
    between identical positions. No rejected source observation/link is changed.
    """
    nearest = round(point['position'])
    if abs(point['position']-nearest) <= 1e-9:
        row = frame.iloc[nearest]
        return dict(longitude=float(row.longitude),latitude=float(row.latitude),
                    timestamp_utc=row.timestamp_utc,category=1,position=float(nearest))
    return point


def arrival_segment(frame, airport, meridian=-121., radius_km=75):
    """Last contiguous arrival suffix, eastward meridian to inward airport gate.

    A rejected oceanic link before both gates is outside the measurement; a
    rejected link between the gates cannot be crossed or replaced.
    """
    if not np.isfinite([*airport, meridian, radius_km]).all() or not -180 < meridian < airport[0] or radius_km <= 0:
        raise ValueError('Invalid arrival gate design')
    f, invalid, _, conflicts, dt, km, speed, good = segment_data(frame)
    if invalid or conflicts:
        return dict(status='invalid_or_conflicting_source_points'), None
    if len(f) < 3:
        return dict(status='insufficient_points'), None
    good = good & (np.abs(np.diff(f.longitude)) <= 180)
    bad = np.flatnonzero(~good)
    suffix = f.iloc[int(bad[-1])+1:] if len(bad) else f
    suffix = suffix.reset_index(drop=True)
    metadata = dict(source_rejected_links=int((~good).sum()), suffix_points=len(suffix), source_points=len(f))
    if GEOD.inv(f.longitude.iloc[-1], f.latitude.iloc[-1], *airport)[2]/1000 >= radius_km:
        return dict(**metadata, status='arrival_suffix_missing'), None
    start = None
    for i in range(len(suffix)-1):
        if not suffix.longitude.iloc[i] < meridian <= suffix.longitude.iloc[i+1]:
            continue
        low, high = 0., 1.
        for _ in range(40):
            mid = (low+high)/2
            if _point(suffix, i, mid)['longitude'] < meridian:
                low = mid
            else:
                high = mid
        start = stable_gate_point(suffix, _point(suffix, i, (low+high)/2))
        break
    if start is None:
        return dict(**metadata, status='entry_gate_not_observed_in_suffix'), None
    rest = pd.concat([pd.DataFrame([start]), suffix[suffix.timestamp_utc.gt(start['timestamp_utc'])]], ignore_index=True)
    end = first_radius_crossing(rest, airport, radius_km, False)
    if end is None:
        return dict(**metadata, status='arrival_gate_not_observed'), None
    end = stable_gate_point(rest, end)
    inside = rest[rest.timestamp_utc.gt(start['timestamp_utc']) & rest.timestamp_utc.lt(end['timestamp_utc'])]
    clip = pd.concat([pd.DataFrame([start]), inside, pd.DataFrame([end])], ignore_index=True)
    if len(clip) < 3:
        return dict(**metadata, status='insufficient_segment_points'), None
    _, _, distances = checked_track(clip)
    return dict(**metadata, status='observed_coastal_segment', distance_km=float(distances.sum()),
        start_longitude=start['longitude'], start_latitude=start['latitude'], end_longitude=end['longitude'], end_latitude=end['latitude'],
        start_utc=start['timestamp_utc'], end_utc=end['timestamp_utc'], circle_candidates=len(circle_candidates(clip)),
        scope_reviewed=False, actual_activation_verified=False), clip


def mission_token(name):
    """Build a case-insensitive regex matching the declared Starlink, NROL, or USSF mission identifier."""
    starlink = re.search(r'Starlink Group (\d+-\d+)', name, re.I)
    other = re.search(r'\b(NROL|USSF)[ -](\d+)\b', name, re.I)
    if starlink:
        return r'\bSTARLINK\s+(?:G(?:ROUP)?\s*)?'+re.escape(starlink[1])+r'\b'
    if other:
        return r'\b'+other[1]+r'[- ]?'+other[2]+r'\b'
    raise ValueError('Unrecognized mission; do not guess association: '+name)


def plan_intervals(text, event, issued, url, source_path):
    """Literal named Vandenberg blocks; retain primary/backup and all revisions."""
    rows = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if not re.search(mission_token(event['name']), line, re.I) or 'VANDENBERG' not in line.upper():
            continue
        # Stop at the first blank/new mission line. No validity inferred from
        # publication, scheduled NET, or a different mission elsewhere in text.
        block = []
        for following in lines[i+1:i+7]:
            if not following.strip() or re.search(r'SPACEX|VANDENBERG|CAPE CANAVERAL', following, re.I):
                break
            block.append(following)
        for match in re.finditer(r'\b(PRIMARY|BACKUP):?\s*(\d{2}/\d{2}/\d{2})\s+(\d{4})Z\s*-\s*(\d{4})Z', '\n'.join(block), re.I):
            role, day, a, b = match.groups()
            try:
                date = pd.Timestamp(pd.to_datetime(day, format='%m/%d/%y')).tz_localize('UTC')
                def clock(value):
                    """Parse a four-digit HHMM plan clock string into a validated UTC timedelta."""
                    hour, minute = divmod(int(value), 100)
                    if minute >= 60 or hour > 24 or (hour == 24 and minute):
                        raise ValueError('Invalid plan clock')
                    return pd.Timedelta(hours=hour, minutes=minute)
                start, end = date+clock(a), date+clock(b)
                if end <= start:
                    end += pd.Timedelta(days=1)
            except ValueError:
                continue
            rows.append(dict(event_id=event['launch_id'], name=event['name'], attempt_label=role.lower(),
                start_utc=start, end_utc=end, issued_utc=issued, url=url, source_path=source_path,
                literal_mission_line=line, literal_interval=match.group(0),
                time_basis='atcscc_published_launch_plan', actual_activation_verified=False,
                component_geometry_available=False, source_id=identifier(url, event['launch_id'], start, end, role)))
    return rows


def select_plan_windows(history, events):
    """Select the latest pre-start published planning interval matching each event's catalog Pacific date."""
    chosen = []
    for event in events.to_dict('records'):
        x = history[history.event_id.eq(event['launch_id'])].copy()
        if not x.empty:
            x = x[x.start_utc.dt.tz_convert(PACIFIC).dt.strftime('%Y-%m-%d').eq(event['pacific_date']) &
                  x.issued_utc.notna() & x.issued_utc.le(x.start_utc)]
        if x.empty:
            chosen.append(dict(event_id=event['launch_id'], name=event['name'], pacific_date=event['pacific_date'],
                status='published_plan_interval_missing', time_basis='unknown', actual_activation_verified=False))
            continue
        # Latest pre-start publication, with deterministic ties. No distance
        # outcome and no later completion report participates in the choice.
        row = x.sort_values(['issued_utc','url','source_id']).iloc[-1].to_dict()
        chosen.append(dict(**row, pacific_date=event['pacific_date'], status='published_plan_interval_available'))
    return pd.DataFrame(chosen)


def fixed_dates(day, count=3):
    """Choose the count nearest same-month same-weekday calendar control dates before inspecting outcomes."""
    day = pd.Timestamp(day)
    dates = pd.date_range(day.replace(day=1), day+pd.offsets.MonthEnd(0))
    peers = [d for d in dates if d.dayofweek == day.dayofweek and d != day]
    # Calendar-only, selected before matching/quality/distance. Other launches
    # remain as context rather than silently excluding an entire day.
    selected = sorted(peers, key=lambda d:(abs((d-day).days), -d.value))[:count]
    return [d.strftime('%Y-%m-%d') for d in selected], [d.strftime('%Y-%m-%d') for d in peers]


def shift_window(start, end, day):
    """Shift a UTC planning interval onto a control Pacific date while keeping local start and duration."""
    local = pd.Timestamp(start).tz_convert(PACIFIC)
    target = pd.Timestamp(day+' '+local.strftime('%H:%M:%S'), tz=PACIFIC).tz_convert('UTC')
    return target, target+(pd.Timestamp(end)-pd.Timestamp(start))


def safe_fixed_comparison(target, controls, control_ids):
    """Unknown peer aircraft must not silently remove potentially matching flights."""
    same_hour = controls[controls.pacific_hour.eq(target['pacific_hour'])]
    if same_hour.aircraft_type.isna().any():
        return dict(flight_key=target['flight_key'], status='unresolved_peer_aircraft_population',
                    causal_effect_estimated=False, scope_reviewed=False)
    if not target.get('measurement_candidate_usable', False):
        return dict(flight_key=target['flight_key'], status='target_identity_clock_or_route_unresolved',
                    causal_effect_estimated=False, scope_reviewed=False)
    peers = same_hour.copy()
    peers.loc[~peers.measurement_candidate_usable.fillna(False), 'status'] = 'peer_identity_clock_or_route_unresolved'
    return fixed_comparison(target, peers, control_ids)


def month_matching(month, filtered, clean, codes, out):
    """Match monthly BTS LAX-Hawaii records with Sherlock headers, check raw clocks, and extract coastal segments."""
    population = pd.read_parquet(filtered/'bts_route_population.parquet')
    population['bts_key_unique'] = ~population.flight_key.duplicated(keep=False)
    for field in ['wheels_off_utc_derived','wheels_on_utc_derived','scheduled_departure_utc']:
        population[field] = stamps(population[field])
    population['pacific_date'] = population.scheduled_departure_utc.dt.tz_convert(PACIFIC).dt.strftime('%Y-%m-%d')
    population['pacific_hour'] = population.scheduled_departure_utc.dt.tz_convert(PACIFIC).dt.hour
    population['month'] = month
    report = json.loads((clean/'cleaning_report.json').read_text())
    airport_path = next(Path(r['output']) for r in report['files'].values() if r['kind']=='airports')
    weather_path = next(Path(r['output']) for r in report['files'].values() if r['kind']=='weather_observations')
    airports = airport_lookup(pd.read_parquet(airport_path)); airport = (airports['LAX']['lon'], airports['LAX']['lat'])
    provenance = json.loads((filtered/'provenance.json').read_text())
    heads = [r for r in provenance['outputs'] if r['kind']=='flight_headers']
    all_pairs, all_metrics, all_segments, clips, header_gaps = [], [], [], [], []
    source_inputs = [identity(airport_path), identity(weather_path)]
    for number, entry in enumerate(heads, 1):
        path = Path(entry['output']); track = path.parent/'track_points.parquet'
        for source in [path, track]:
            source_inputs.append(identity(source))
        headers = pd.read_parquet(path)
        ambiguous = headers.flight_id.duplicated(keep=False)
        if ambiguous.any():
            header_gaps.extend(headers.loc[ambiguous].assign(reason='duplicate_source_header_id').to_dict('records'))
        headers = headers[~ambiguous].copy()
        headers['original_flight_id'] = headers.flight_id
        headers['flight_id'] = [identifier(str(path), fid) for fid in headers.flight_id]
        for side in ['origin','destination']:
            headers = headers.rename(columns={side+'_iata':'header_'+side+'_iata'})
        points = pd.read_parquet(track, columns=['flight_id','timestamp_utc','longitude','latitude','category'])
        points.timestamp_utc = stamps(points.timestamp_utc)
        frames = {key:frame for key,frame in points.groupby('flight_id', sort=False)}
        if points.empty:
            header_gaps.append(dict(source=str(track),reason='no_candidate_position_rows'))
            continue
        # Header matching is independent of endpoint disagreement/proximity.
        pairs = header_pairs(headers, population[population.bts_key_unique], codes,
                             points.timestamp_utc.min(), points.timestamp_utc.max())
        pairs['association_id'] = [identifier(a,b) for a,b in zip(pairs.flight_id,pairs.flight_key)]
        pairs['track_path'] = str(track)
        for side, field in [('origin','Origin'),('destination','Dest')]:
            pairs['candidate_'+side] = pairs[field]
            listed, estimated = pairs['header_'+side+'_iata'], pairs['estimated_'+side+'_iata']
            pairs[side+'_metadata_disagreement'] = ((listed.notna() & listed.ne(pairs[field])) |
                                                   (estimated.notna() & estimated.ne(pairs[field])))
        if pairs.duplicated('association_id').any():
            raise ValueError('Duplicate association identity; do not select arbitrarily')
        checks = []
        for row in pairs.to_dict('records'):
            check = raw_clock_checks(row, airports); checks.append(check); row.update(check)
            source = frames.get(row['original_flight_id'], points.iloc[:0])
            f = source[source.timestamp_utc.ge(row['wheels_off_utc_derived']) &
                       source.timestamp_utc.le(row['wheels_on_utc_derived'])].copy()
            metric = scope_evidence(f, track_metrics(f), row, airports)
            all_metrics.append(dict(association_id=row['association_id'], **metric))
            for meridian in EXITS:
                variant = f'exit_{abs(meridian):g}W'
                if not check['bts_time_consistent']:
                    result, clip = dict(status='raw_clock_check_failed'), None
                elif row['origin_metadata_disagreement'] or row['destination_metadata_disagreement']:
                    result, clip = dict(status='source_endpoint_metadata_disagreement'), None
                elif row['Origin']=='LAX':
                    result, clip = coastal_segment(f, airport, meridian)
                else:
                    result, clip = arrival_segment(f, airport, meridian)
                all_segments.append(dict(association_id=row['association_id'], variant=variant,
                                         direction='outbound' if row['Origin']=='LAX' else 'inbound', **result))
                if clip is not None:
                    clips.append(clip.assign(association_id=row['association_id'], variant=variant))
        if len(pairs):
            pairs = pd.concat([pairs, pd.DataFrame(checks, index=pairs.index)], axis=1)
            all_pairs.append(pairs)
        print(month, f'matched source {number}/{len(heads)}; {len(pairs)} associations', flush=True)
    if not all_pairs:
        raise ValueError('No candidate associations; inspect available source population')
    pairs = pd.concat(all_pairs, ignore_index=True)
    if pairs.association_id.duplicated().any():
        raise ValueError('Association appears in multiple sources')
    scopes = annotate_identity(pairs, pd.DataFrame(all_metrics))
    # Preserve the earlier boundary-coverage scope rule. Do not replace a
    # selected source merely because an alternative yields a preferred distance.
    selection = scopes[['association_id','flight_key','flight_id','original_flight_id','aircraft_type',
        'selected_scope','identity_unambiguous','bts_time_consistent','origin_metadata_disagreement',
        'destination_metadata_disagreement','candidate_eligible','points']]
    segments = pd.DataFrame(all_segments).merge(selection, on='association_id', validate='many_to_one')
    segments['measurement_candidate_usable'] = (segments.identity_unambiguous & segments.bts_time_consistent &
        ~segments.origin_metadata_disagreement & ~segments.destination_metadata_disagreement & segments.points.ge(3))
    for flag in ['physical_identity_reviewed','scope_reviewed','cohort_reviewed','timing_aligned','actual_activation_verified']:
        segments[flag] = False
    chosen = scopes[scopes.selected_scope].copy()
    if chosen.flight_key.duplicated().any():
        raise ValueError('Multiple selected scopes for one journey')
    population['header_candidate'] = population.flight_key.isin(pairs.flight_key)
    population['identity_supported'] = population.flight_key.isin(scopes.loc[scopes.identity_unambiguous & scopes.points.ge(3), 'flight_key'])
    population['physical_identity_reviewed'] = False
    population['cohort_reviewed'] = False
    population['population_status'] = np.where(population.completed_nondiverted, 'completed_journey_needs_review', 'cancelled_or_diverted_retained')
    population.loc[~population.header_candidate & population.completed_nondiverted, 'population_status'] = 'no_header_candidate'
    population.loc[~population.bts_key_unique, 'population_status'] = 'duplicate_bts_key_unresolved'
    population = population.merge(chosen[['flight_key','association_id','aircraft_type']], on='flight_key', how='left', validate='many_to_one')
    out.mkdir(parents=True)
    population.to_parquet(out/'population.parquet', index=False)
    population.to_csv(out/'population_audit.csv', index=False)
    scopes.to_parquet(out/'scope_review.parquet', index=False)
    segments.to_parquet(out/'all_source_segments.parquet', index=False)
    segments.to_csv(out/'all_source_segments.csv', index=False)
    pd.DataFrame(header_gaps).to_json(out/'header_ambiguities.json', orient='records', indent=2)
    if clips:
        pd.concat(clips, ignore_index=True).to_parquet(out/'observed_segment_points.parquet', index=False)
    # Every reporting row remains, including identities/segments that cannot be measured.
    measurements = []
    for variant in [f'exit_{abs(x):g}W' for x in EXITS]:
        selected = segments[segments.selected_scope & segments.variant.eq(variant)]
        detail = selected.drop(columns=['flight_key','aircraft_type','variant','physical_identity_reviewed','cohort_reviewed'])
        frame = population.merge(detail, on='association_id', how='left', validate='many_to_one')
        frame['variant'] = variant
        frame['status'] = frame.status.fillna('no_selected_source_segment')
        frame['measurement_candidate_usable'] = frame.measurement_candidate_usable.fillna(False).astype(bool)
        measurements.append(frame)
    measurements = pd.concat(measurements, ignore_index=True)
    measurements.to_parquet(out/'journey_segments.parquet', index=False)
    weather = pd.read_parquet(weather_path); weather.observed_utc = stamps(weather.observed_utc)
    return population, measurements, weather, source_inputs, out/'scope_review.parquet'


def source_review(events, source_root, notice_root, out):
    """Parse FAA ATCSCC planning intervals, select target windows, and copy recovered boundary inputs."""
    manifest_path = source_root/'source_manifest.json'; source_manifest = json.loads(manifest_path.read_text())
    history = []
    for record in source_manifest['records']:
        if record['status'] != 'retrieved':
            continue
        path = Path(record['text_path'])
        if identity(path)['sha256'] != record['text_identity']['sha256']:
            raise ValueError('FAA text snapshot changed')
        text = path.read_text()
        for event in events.to_dict('records'):
            history.extend(plan_intervals(text, event, record['issued_utc'], record['url'], record['path']))
    history = pd.DataFrame(history, columns=['event_id','name','attempt_label','start_utc','end_utc','issued_utc','url',
        'source_path','literal_mission_line','literal_interval','time_basis','actual_activation_verified','component_geometry_available','source_id'])
    for field in ['start_utc','end_utc','issued_utc']:
        history[field] = stamps(history[field])
    history.to_csv(out/'faa_plan_interval_history.csv', index=False)
    windows = select_plan_windows(history, events)
    windows.to_csv(out/'selected_plan_windows.csv', index=False)
    coverage = pd.read_csv(notice_root/'coverage.csv')
    coverage.to_csv(out/'restriction_boundary_coverage.csv', index=False)
    # Preserve any actually recovered per-component blocks, including alternate
    # dates. Do not promote planning clocks or undated embedded-map leads.
    blocks = json.loads((notice_root/'published_blocks.geojson').read_text())
    write_json(out/'restriction_component_blocks.geojson', blocks)
    requests = []
    for event in events.to_dict('records'):
        known = coverage[coverage.launch_id.eq(event['launch_id'])]
        requests.append(dict(event_id=event['launch_id'], name=event['name'], pacific_date=event['pacific_date'],
            published_component_blocks=int(known.component_time_blocks.sum()),
            published_plan_available=bool(windows.loc[windows.event_id.eq(event['launch_id']),'status'].eq('published_plan_interval_available').any()),
            request='Original airspace notices: vertices, altitude limits, each UTC [start,end) block, amendments/attempts; actual activation/release separately.',
            request_sent=False, actual_activation_verified=False))
    pd.DataFrame(requests).to_csv(out/'restriction_evidence_requests.csv', index=False)
    return windows, source_manifest, [identity(manifest_path),identity(notice_root/'coverage.csv'),identity(notice_root/'published_blocks.geojson')]


def review_comparisons(events, windows, population, segments, weather, source_manifest, out,
                       anchor_column='scheduled_departure_utc', anchor_basis='BTS scheduled departure'):
    """Run fixed three-date descriptive segment comparisons and endpoint surface diagnostics across windows."""
    segments = segments.copy()
    segments['cohort_anchor_utc'] = stamps(segments[anchor_column])
    segments['departure_pacific_hour'] = segments.pacific_hour
    segments['pacific_hour'] = segments.cohort_anchor_utc.dt.tz_convert(PACIFIC).dt.hour
    segments['anchor_basis'] = anchor_basis
    designs, memberships, results, support, samples, pairs, contexts = [], [], [], [], [], [], []
    launch_days = set(events.pacific_date)
    sample_cache = {}
    def sample(row, side):
        """Return cached endpoint surface weather observations around derived wheels-off or wheels-on time."""
        station = row['Origin'] if side=='origin' else row['Dest']
        clock = row['wheels_off_utc_derived'] if side=='origin' else row['wheels_on_utc_derived']
        key = (row['flight_key'],side)
        if key not in sample_cache:
            value = weather_sample(weather, station, clock-pd.Timedelta(minutes=30), clock+pd.Timedelta(minutes=30)) if pd.notna(clock) else weather_sample(weather, station, pd.NaT, pd.NaT)
            sample_cache[key] = value
            samples.append(dict(flight_key=row['flight_key'], side=side, derived_endpoint_utc=clock, **value))
        return sample_cache[key]
    for event in events.to_dict('records'):
        chosen, all_dates = fixed_dates(event['pacific_date'])
        w = windows[windows.event_id.eq(event['launch_id'])].iloc[0].to_dict()
        for day in all_dates:
            designs.append(dict(event_id=event['launch_id'], target_pacific_date=event['pacific_date'], candidate_date=day,
                fixed_before_distance=day in chosen, other_completed_catalog_launch=day in launch_days,
                comparison_reviewed=False, selection_rule='Three nearest same-month Pacific weekdays, later date wins ties; no outcome or source-availability selector'))
        if w['status'] != 'published_plan_interval_available' or len(chosen) < 3:
            results.append(dict(event_id=event['launch_id'], status='published_plan_interval_or_three_calendar_peers_missing', causal_effect_estimated=False))
            continue
        period_rows = [('target', event['pacific_date'], w['start_utc'], w['end_utc'], 'target_'+event['launch_id'])]
        for day in chosen:
            a,b = shift_window(w['start_utc'],w['end_utc'],day)
            period_rows.append(('control',day,a,b,'control_'+event['launch_id']+'_'+day))
        control_ids = [r[4] for r in period_rows if r[0]=='control']
        selected = []
        for role, day, start, end, wid in period_rows:
            rows = segments[segments.completed_nondiverted & segments.cohort_anchor_utc.ge(start) & segments.cohort_anchor_utc.lt(end)].copy()
            rows['role'], rows['window_id'], rows['event_id'] = role, wid, event['launch_id']
            rows['window_start_utc'], rows['window_end_utc'] = start, end
            rows['time_basis'] = 'atcscc_published_launch_plan' if role=='target' else 'equal_duration_clock_matched_candidate_control'
            selected.append(rows)
            memberships.append(rows[['flight_key','association_id','variant','Origin','Dest','aircraft_type','pacific_hour','role','window_id','event_id','window_start_utc','window_end_utc','time_basis','status','measurement_candidate_usable','cohort_anchor_utc','anchor_basis','departure_pacific_hour']])
            records = [r for r in source_manifest['records'] if r['status']=='retrieved' and start.strftime('%Y-%m-%d') <= r['day'] <= end.strftime('%Y-%m-%d')]
            contexts.append(dict(event_id=event['launch_id'], window_id=wid, role=role, start_utc=start, end_utc=end,
                captured_advisory_urls=';'.join(r['url'] for r in records), captured_advisories=len(records),
                other_completed_catalog_launch=day in launch_days if role=='control' else False,
                actual_applicability_reviewed=False, revision_history_complete=False, enroute_weather_available=False))
        members = pd.concat(selected, ignore_index=True)
        primary = members[members.variant.eq('exit_121W')]
        for (origin,dest,hour), group in primary.groupby(['Origin','Dest','pacific_hour']):
            counts = {role:int(group.loc[group.role.eq(role),'flight_key'].nunique()) for role in ['target','control']}
            support.append(dict(event_id=event['launch_id'], Origin=origin, Dest=dest, pacific_hour=hour, **counts,
                control_dates_with_reporting_rows=group.loc[group.role.eq('control'),'window_id'].nunique(),
                unknown_aircraft_rows=int(group.aircraft_type.isna().sum()),
                usable_primary_journeys=int((group.status.eq('observed_coastal_segment') & group.measurement_candidate_usable).sum()),
                cohort_reviewed=False, time_basis='published FAA mission-plan clock, not component activation'))
        for variant, group in members.groupby('variant'):
            controls = group[group.role.eq('control')]
            for target in group[group.role.eq('target')].to_dict('records'):
                peers = controls[controls.Origin.eq(target['Origin']) & controls.Dest.eq(target['Dest'])]
                result = safe_fixed_comparison(target, peers, control_ids)
                results.append(dict(event_id=event['launch_id'], variant=variant, Origin=target['Origin'], Dest=target['Dest'],
                    time_basis='atcscc_published_launch_plan', anchor_basis=anchor_basis, **result, physical_identity_reviewed=False,
                    weather_reviewed=False, traffic_reviewed=False, intended_passage_reviewed=False,
                    actual_activation_verified=False, target_plan_source=w['url']))
                # Surface diagnostics retain every known aircraft/hour peer;
                # unknown peer aircraft separately blocks numerical comparison.
                known = peers[peers.aircraft_type.eq(target['aircraft_type']) & peers.pacific_hour.eq(target['pacific_hour'])]
                if variant=='exit_121W':
                    for peer in known.to_dict('records'):
                        for side in ['origin','destination']:
                            pairs.append(dict(event_id=event['launch_id'], target_flight_key=target['flight_key'],
                                control_flight_key=peer['flight_key'], control_window_id=peer['window_id'], side=side,
                                **surface_comparison(sample(target,side),sample(peer,side)), weather_reviewed=False,
                                enroute_weather_available=False))
        print(event['pacific_date'], event['name'], 'fixed planning-window review complete', flush=True)
    pd.DataFrame(designs).to_csv(out/'all_calendar_control_candidates.csv', index=False)
    pd.concat(memberships, ignore_index=True).to_parquet(out/'planning_window_memberships.parquet', index=False) if memberships else pd.DataFrame().to_parquet(out/'planning_window_memberships.parquet')
    comparisons = pd.DataFrame(results); comparisons.to_csv(out/'fixed_control_comparisons.csv', index=False)
    pd.DataFrame(support).to_csv(out/'comparison_population_support.csv', index=False)
    pd.DataFrame(samples).to_csv(out/'endpoint_surface_samples.csv', index=False)
    pd.DataFrame(pairs).to_csv(out/'fixed_peer_surface_comparisons.csv', index=False)
    pd.DataFrame(contexts).to_csv(out/'planning_window_advisory_context.csv', index=False)
    return comparisons, pd.DataFrame(support), pd.DataFrame(pairs)


def make_report(out, summary, populations, segments, comparisons, land):
    """Plot June/August candidate coverage and measurement gates and write the HTML progress report."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from plot_footprint_flights import land_layer
    fig, axes = plt.subplots(1,2,figsize=(11,4.2))
    primary = segments[segments.variant.eq('exit_121W')]
    names = ['June','August']
    for i,month in enumerate(['2026-06','2026-08']):
        p = populations[populations.month.eq(month)]
        s = primary[primary.month.eq(month)]
        values = [len(p),int(p.completed_nondiverted.sum()),int(p.identity_supported.sum()),int((s.status.eq('observed_coastal_segment') & s.measurement_candidate_usable).sum())]
        axes[0].bar(np.arange(4)+i*.38, values, .38, label=names[i])
    axes[0].set_xticks(np.arange(4)+.19,['Reporting\nrows','Completed\nreporting rows','Candidate\nidentity support','Measured coastal\nsegments'])
    axes[0].set_ylabel('Journey records'); axes[0].legend(); axes[0].set_title('What the new data can support')
    land_layer(axes[1], json.loads(land.read_text()), (-124,-117,31,36))
    for lon,label,style in [(-121,'Primary: 121°W','-'),(-120,'Sensitivity: 120°W','--'),(-122,'Sensitivity: 122°W',':')]:
        axes[1].axvline(lon, color='#32658a', linestyle=style, label=label)
    airport = (-118.4085,33.9416)
    az = np.linspace(0,360,361); ring = [GEOD.fwd(*airport,float(a),75000)[:2] for a in az]
    axes[1].plot([r[0] for r in ring],[r[1] for r in ring],color='#c55c26',label='75 km LAX gate')
    axes[1].scatter([airport[0],-120.6],[airport[1],34.74],s=20,color='black')
    axes[1].text(airport[0]+.05,airport[1],'LAX',fontsize=8);axes[1].text(-120.55,34.74,'Vandenberg',fontsize=8)
    axes[1].set_title('Coastal measurement gates');axes[1].legend(fontsize=7,loc='lower left')
    axes[1].set_xlabel('Longitude');axes[1].set_ylabel('Latitude')
    fig.suptitle('June and August preparation — candidates, not verified launch effects')
    fig.tight_layout();fig.savefig(out/'coverage_and_gates.png',dpi=160);plt.close(fig)
    statuses = comparisons.status.value_counts().rename_axis('status').reset_index(name='records') if len(comparisons) else pd.DataFrame()
    body = '<!doctype html><html><head><meta charset="utf-8"><title>Expanded Pacific review</title><style>body{font:16px Arial;max-width:1100px;margin:35px auto;line-height:1.5}table{border-collapse:collapse}th,td{padding:7px;border:1px solid #ccc}img{width:100%}</style></head><body><h1>June and August: four-part progress</h1>'
    body += '<p>Flight matching, coastal measurements, FAA planning records, and fixed-date comparisons. These are research candidates. No causal launch effect, forced-reroute count, or forecast is established.</p><img src="coverage_and_gates.png" alt="Reporting population coverage and coastal measurement gates">'
    body += '<p>The gates define comparable observed coastal sections; they are not restriction boundaries. Both directions use the 75 km LAX gate and 121°W primary meridian, with 120°W/122°W sensitivity. Gaps, jumps and circling are preserved; no oceanic path is filled.</p>'
    body += '<h2>Data and evidence</h2><pre>'+html.escape(json.dumps(summary,indent=2))+'</pre>'
    body += '<h2>Comparison checks</h2>'+statuses.to_html(index=False)
    body += '<p>Timing comes from a named FAA ATCSCC primary/backup planning interval, choosing the latest publication issued no later than its start and matching the catalog Pacific launch date. This is distinct from component NOTAM validity, actual activation/release and liftoff. All revisions are retained. Three fixed same-weekday candidate controls are chosen by calendar proximity before distance inspection. Missing peers and unknown aircraft are retained and can block comparisons. Date means receive equal weight.</p>'
    body += '<p>Surface weather is diagnostic. En-route weather, advisory applicability, physical identity, passage anchors and component activation remain unreviewed. Other launch days are flagged, not silently discarded. Separate component/time blocks and backup attempts must not be counted as additional completed launches.</p><ul>'
    for filename,label in [('faa_plan_interval_history.csv','All FAA plan revisions'),('selected_plan_windows.csv','Selected planning clocks'),('restriction_boundary_coverage.csv','Boundary evidence'),('restriction_evidence_requests.csv','Unsent evidence requests'),('all_calendar_control_candidates.csv','All control-date candidates'),('comparison_population_support.csv','Population support'),('fixed_control_comparisons.csv','All signed comparisons and failures'),('fixed_peer_surface_comparisons.csv','Surface weather diagnostics'),('planning_window_advisory_context.csv','Advisory context'),('summary.json','Summary'),('provenance.json','Sources and code')]:
        body += '<li><a href="'+filename+'">'+label+'</a></li>'
    for month in ['2026-06','2026-08']:
        body += '<li><a href="'+month+'/population_audit.csv">'+month+' full reporting population</a> · <a href="'+month+'/all_source_segments.csv">all source alternatives</a></li>'
    body += '</ul></body></html>'; (out/'index.html').write_text(body)


def run(args):
    """Orchestrate June/August flight matching, FAA plan selection, fixed-date comparisons, and reporting."""
    config_path = args.config.resolve(); config = json.loads(config_path.read_text()); root = config_path.parents[2]
    prep = root/config['preparation_run']; state_path = prep/'pipeline_state.json'; state = json.loads(state_path.read_text())
    launch_path = root/config['launch_collection']/'launches.parquet'
    calendar = launch_calendar(pd.read_parquet(launch_path))
    events = calendar[calendar.completed_catalog_status & calendar.pacific_month.isin(config['months'])].copy()
    out = fresh_output(args.out, [prep,args.sources,args.notices,launch_path])
    events.to_csv(out/'launch_calendar.csv', index=False)
    windows, source_manifest, source_inputs = source_review(events,args.sources.resolve(),args.notices.resolve(),out)
    all_pop, all_segments, all_weather = [], [], []
    sources = [identity(config_path),identity(state_path),identity(prep/'summary.json'),identity(launch_path),*source_inputs]
    codes = pd.read_csv(root/'space_launch_data/review_sources/carrier_codes.csv'); sources.append(identity(root/'space_launch_data/review_sources/carrier_codes.csv'))
    for month in config['months']:
        filtered = Path(state['stages']['pacific_'+month]['artifact']); clean = Path(state['stages']['clean_'+month]['artifact'])
        for path in [filtered/'provenance.json',filtered/'summary.json',filtered/'bts_route_population.parquet',clean/'cleaning_report.json']:
            sources.append(identity(path))
        population, measurements, weather, identities, scopes = month_matching(month,filtered,clean,codes,out/month)
        all_pop.append(population); all_segments.append(measurements); all_weather.append(weather); sources.extend(identities)
    population = pd.concat(all_pop,ignore_index=True); segments = pd.concat(all_segments,ignore_index=True)
    if population.flight_key.duplicated().any():
        # Boundary reporting rows can appear in both collections. They must not
        # be double-counted or silently resolved. Restrict to each selected
        # scheduled Pacific month, preserving all original per-month audit rows.
        population = population[population.scheduled_departure_utc.dt.tz_convert(PACIFIC).dt.strftime('%Y-%m').eq(population.month)].copy()
        segments = segments[segments.scheduled_departure_utc.dt.tz_convert(PACIFIC).dt.strftime('%Y-%m').eq(segments.month)].copy()
    if population.flight_key.duplicated().any():
        raise ValueError('Conflicting duplicate reporting keys remain in analysis population')
    weather = pd.concat(all_weather,ignore_index=True).drop_duplicates()
    if weather.duplicated(['station','observed_utc']).any():
        raise ValueError('Conflicting weather observations need review')
    comparisons, support, surfaces = review_comparisons(events,windows,population,segments,weather,source_manifest,out)
    primary = segments[segments.variant.eq('exit_121W')]
    summary = dict(status='completed_with_research_gaps', months=config['months'], reporting_rows=len(population),
        completed_reporting_rows=int(population.completed_nondiverted.sum()),
        candidate_identity_supported_journeys=int(population.identity_supported.sum()),
        measurable_primary_candidates=int((primary.status.eq('observed_coastal_segment') & primary.measurement_candidate_usable).sum()),
        primary_status_counts=primary.status.value_counts().to_dict(),
        primary_circle_candidates=int(primary.get('circle_candidates',pd.Series(dtype=float)).fillna(0).sum()),
        events=len(events), events_with_selected_published_plan=int(windows.status.eq('published_plan_interval_available').sum()),
        planning_interval_history_rows=len(pd.read_csv(out/'faa_plan_interval_history.csv')),
        recovered_new_component_blocks=len(json.loads((out/'restriction_component_blocks.geojson').read_text())['features']),
        fixed_comparison_records=len(comparisons),
        supported_descriptive_segment_comparisons=int(comparisons.status.eq('exploratory_segment_comparison').sum()),
        surface_pair_endpoint_checks=len(surfaces),
        missing_source_days={'2026-06':['2026-06-01'],'2026-08':[]},
        physical_identity_reviewed=False, intended_passage_reviewed=False, actual_activation_verified=False,
        enroute_weather_reviewed=False, traffic_reviewed=False, causal_effect_estimated=False, forecast_estimated=False)
    write_json(out/'summary.json',summary)
    helpers = ['pacific_expanded_review.py','pilot_route_review.py','coastal_feasibility.py','memo_tracks.py',
        'circling_analysis.py','build_cohort_candidates.py','review_comparisons.py','expansion_readiness.py','memo_common.py']
    write_json(out/'provenance.json',dict(inputs=sources, implementation=[identity(Path(__file__).parent/n) for n in helpers],
        interpretation='Candidate identity and descriptive published FAA planning-window analysis; no activation, physical identity or causal approval',
        july_existing_report=str(root/'impact_modeling/coastal_study_2026-11-17/index.html')))
    make_report(out,summary,population,segments,comparisons,root/'output/figures/west_coast_routes/source/ne_50m_land.geojson')
    print(json.dumps(summary,indent=2),flush=True)
    return summary


def add_arguments(p):
    """Register CLI arguments for the expanded June/August Pacific review."""
    p.add_argument('--config',type=Path,default=Path(__file__).parent/'pipeline_configs/pacific_expanded_review.json')
    p.add_argument('--sources',type=Path,required=True)
    p.add_argument('--notices',type=Path,default=Path('impact_modeling/expanded_notice_sources_2026-11-30'))
    p.add_argument('--out',type=Path,required=True)


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__);add_arguments(p);run(p.parse_args())
