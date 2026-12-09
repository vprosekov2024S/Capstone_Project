"""Export conservative national LAX/Hawaii candidates without a geographic screen.

This retains whole source scopes, source disagreements and later track blocks.
It does not stitch physical journeys, approve identities, or repair QC failures.
"""
import argparse
import calendar
import html
import json
from pathlib import Path
import re

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from memo_common import fresh_output, identity, write_json
from filter_sherlock import scan


HAWAII = {'HNL', 'OGG', 'KOA', 'LIH', 'ITO'}
FALLBACK = {'LAX': 'LAX', 'KLAX': 'LAX', 'HNL': 'HNL', 'PHNL': 'HNL',
            'OGG': 'OGG', 'PHOG': 'OGG', 'KOA': 'KOA', 'PHKO': 'KOA',
            'LIH': 'LIH', 'PHLI': 'LIH', 'ITO': 'ITO', 'PHTO': 'ITO'}


def route_mask(origin, destination):
    """Return a boolean mask for flights in either direction between LAX and the five Hawaii airports."""
    return ((origin.eq('LAX') & destination.isin(HAWAII)) |
            (destination.eq('LAX') & origin.isin(HAWAII))).fillna(False)


def select_headers(headers, population, carriers, mapping=None):
    """Month-wide callsign hints intentionally overinclude; no time/distance match."""
    if carriers.iata.duplicated().any() or carriers.icao.duplicated().any():
        raise ValueError('Carrier mapping must be one to one')
    f = headers.copy()
    mapping = {**FALLBACK, **(mapping or {})}
    def endpoint(name):
        """Normalize airport codes from raw and IATA header columns using the fallback map."""
        raw = f.get(name, pd.Series(index=f.index, dtype='string')).astype('string').str.strip().str.upper().map(mapping)
        normalized = f.get(name+'_iata', pd.Series(index=f.index, dtype='string'))
        return normalized.where(normalized.isin(mapping.values())).fillna(raw)
    listed = route_mask(endpoint('origin'), endpoint('destination'))
    estimated = route_mask(endpoint('estimated_origin'), endpoint('estimated_destination'))
    carrier = population.Reporting_Airline.map(carriers.set_index('iata').icao)
    number = pd.to_numeric(population.Flight_Number_Reporting_Airline, errors='coerce')
    valid = carrier.notna() & number.notna() & number.mod(1).eq(0) & number.ge(0)
    callsigns = set(zip(carrier[valid], number[valid].astype(int)))
    matches = []
    for call in f.get('callsign', pd.Series(index=f.index, dtype='string')):
        match = re.fullmatch(r'([A-Z]{3})(\d+)', str(call).strip().upper())
        matches.append(bool(match and (match[1], int(match[2])) in callsigns))
    f['monthly_bts_callsign_candidate'] = matches
    f['listed_pacific_route_candidate'] = listed
    f['estimated_pacific_route_candidate'] = estimated
    f['source_id_conflict_or_duplicate'] = f.flight_id.duplicated(keep=False)
    f['physical_identity_reviewed'] = False
    f['cohort_reviewed'] = False
    # Preserve conflicting metadata rather than selecting the convenient version.
    keep = (listed | estimated | f.monthly_bts_callsign_candidate) & f.flight_id.notna() & f.flight_id.ne('')
    return f[keep].copy()


def source_identity(path):
    """Compute file identity metadata, including SHA-256 content hashes for files up to 16 MiB."""
    path = Path(path)
    return identity(path, content_hash=path.stat().st_size <= 16*1024**2)


def export_scopes(source, target, ids, batch_rows=100000):
    """All source rows for candidate IDs; preserve source schema/GeoParquet metadata."""
    source, target = Path(source), Path(target)
    before = source_identity(source)
    schema = pq.read_schema(source)
    if 'flight_id' not in schema.names:
        raise ValueError('Missing source-scope ID')
    target.parent.mkdir(parents=True, exist_ok=True)
    import pyarrow.dataset as ds
    expression = ds.field('flight_id').isin(sorted(ids))
    rows = 0
    with pq.ParquetWriter(target, schema, compression='zstd') as writer:
        if ids:
            for batch in scan(source, batch_rows, expression).to_batches():
                writer.write_batch(batch)
                rows += batch.num_rows
    if source_identity(source) != before:
        raise ValueError('Source changed during candidate export')
    assert pq.ParquetFile(target).metadata.num_rows == rows
    return rows, before


def run(args):
    """Export monthly LAX-Hawaii BTS population and matching Sherlock candidate scope tables with gap audits."""
    root = args.cleaned.resolve()
    report_path = root/'cleaning_report.json'
    report = json.loads(report_path.read_text())
    if report['month'] != args.month:
        raise ValueError('Cleaning report month differs from requested month')
    records = [r for r in report['files'].values() if r.get('status', '').startswith('complete')]
    def one(kind):
        """Return the unique completed cleaned table path for the requested dataset kind."""
        found = [Path(r['output']) for r in records if r['kind'] == kind]
        if len(found) != 1:
            raise ValueError('Expected exactly one cleaned '+kind+' table')
        return found[0]
    bts_path = one('flights')
    bts = pd.read_parquet(bts_path)
    bts = bts[route_mask(bts.Origin, bts.Dest)].copy()
    if bts.empty:
        raise ValueError('No LAX/Hawaii reporting population; do not infer zero traffic')
    out = fresh_output(args.out, [root])
    bts.to_parquet(out/'bts_route_population.parquet', index=False)
    carriers = pd.read_csv(args.carrier_codes)
    inputs = [identity(report_path), source_identity(bts_path), identity(args.carrier_codes)]
    heads = [r for r in records if r['kind'] == 'flight_headers']
    mapping = FALLBACK.copy()
    airports = [Path(r['output']) for r in records if r['kind'] == 'airports']
    if len(airports) == 1:
        inputs.append(source_identity(airports[0]))
        for r in pd.read_parquet(airports[0], columns=['iata', 'icao']).itertuples():
            if pd.notna(r.iata):
                mapping[str(r.iata)] = str(r.iata)
                if pd.notna(r.icao): mapping[str(r.icao)] = str(r.iata)
    exports, gaps, dates = [], [], set()
    for i, record in enumerate(heads):
        source = Path(record['output'])
        if source.stat().st_size != record['bytes']:
            raise ValueError('Header no longer matches cleaning report')
        before = source_identity(source)
        headers = pd.read_parquet(source)
        chosen = select_headers(headers, bts, carriers, mapping)
        if source_identity(source) != before:
            raise ValueError('Header changed during selection')
        inputs.append(before)
        match = re.search(r'sherlock/(\d{8})/', record['id'])
        if match:
            day = match[1]
            if not day.startswith(args.month.replace('-', '')):
                raise ValueError('Source fileset date falls outside requested month')
            dates.add(day)
        else:
            raise ValueError('Missing fileset date in cleaning manifest')
        folder = out/'sources'/f'{i:03d}_{day}'
        folder.mkdir(parents=True)
        chosen.to_parquet(folder/'header_candidates.parquet', index=False)
        ids = set(chosen.flight_id)
        # Match sibling tables by exact source directory, not a broad file glob.
        for kind in ('flight_headers', 'track_points', 'flight_plans'):
            siblings = [r for r in records if r['kind'] == kind and Path(r['output']).parent == source.parent]
            if len(siblings) != 1:
                gaps.append(dict(fileset=day, kind=kind, reason='missing_or_ambiguous_cleaned_sibling'))
                continue
            entry = siblings[0]
            path = Path(entry['output'])
            if path.stat().st_size != entry['bytes']:
                raise ValueError('Source no longer matches cleaning report')
            target = folder/(kind+'.parquet')
            rows, sid = export_scopes(path, target, ids, args.batch_rows)
            inputs.append(sid)
            exports.append(dict(kind=kind, source_scope_ids=len(ids), rows=rows, source_identity=sid,
                                output=str(target), output_identity=source_identity(target)))
    first = pd.Timestamp(args.month+'-01')
    expected = {first.replace(day=d).strftime('%Y%m%d') for d in range(1, calendar.monthrange(first.year, first.month)[1]+1)}
    missing = sorted(expected-dates)
    # No observed point is a measured distance or a certified physical flight.
    summary = dict(month=args.month, status='completed_with_research_gaps' if missing or gaps else 'candidate_export_complete_inventory_unverified',
                   bts_reporting_rows=len(bts), reporting_carriers_without_mapping=sorted(set(bts.Reporting_Airline)-set(carriers.iata)),
                   available_source_fileset_days=sorted(dates), missing_source_fileset_days=missing,
                   filtered_track_rows=sum(r['rows'] for r in exports if r['kind']=='track_points') if heads else None,
                   source_issues=gaps, source_cleaning_gaps=report.get('coverage_gaps', []),
                   spatial_screen_applied=False, trajectory_gap_repair_applied=False, physical_identity_reviewed=False,
                   scope='Both directions between LAX and HNL/OGG/KOA/LIH/ITO; conservative month-wide callsign/endpoint candidates',
                   primary_track_qc=dict(max_gap_seconds=120, max_speed_knots=750, applied_at_measurement_not_export=True))
    write_json(out/'summary.json', summary)
    write_json(out/'provenance.json', dict(inputs=inputs, outputs=exports, implementation=identity(Path(__file__)),
                                          identity_limit='Large source identities are path/size/mtime only, not content guarantees'))
    body = '<!doctype html><meta charset="utf-8"><title>Pacific candidate filtering</title>'
    body += '<h1>Pacific route preparation: '+html.escape(args.month)+'</h1>'
    body += '<p>All source observations are retained for candidate scopes. No geographic clipping, rejected-link bridging, physical-flight stitching or scientific approval.</p>'
    body += '<pre>'+html.escape(json.dumps(summary, indent=2))+'</pre>'
    body += '<p>Missing tracks are unknown, not zero traffic or zero impact.</p>'
    (out/'index.html').write_text(body)
    print(json.dumps(summary, indent=2))
    return summary


def add_arguments(p):
    """Register CLI arguments for Pacific route candidate filtering."""
    p.add_argument('--month', required=True)
    p.add_argument('--cleaned', type=Path, required=True)
    p.add_argument('--carrier-codes', type=Path, default=Path(__file__).parent/'review_sources/carrier_codes.csv')
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--batch-rows', type=int, default=100000)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    add_arguments(p)
    run(p.parse_args())
