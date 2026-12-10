#!/usr/bin/env python3
"""Measure reviewed flight/control pairs; report restriction-consistent candidates."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile

import duckdb
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from pyproj import Geod
from scipy.spatial import cKDTree

import filter_sherlock_windows as wf

GEOD = Geod(ellps='WGS84')
REVIEWS = ['scope_reviewed', 'weather_reviewed', 'other_disruptions_reviewed',
           'schedule_aircraft_reviewed', 'control_identity_reviewed']
MATCH_COLUMNS = ['window_id', 'flight_id', 'control_flight_id', 'measurement_scope', *REVIEWS, 'source']


def true(value):
    """Return True if a CSV string attestation represents boolean true."""
    return str(value).strip().lower() == 'true'


def fingerprint(path):
    """Return resolved path, byte size, and SHA-256 hash for an input artifact."""
    with path.open('rb') as f:
        digest = hashlib.file_digest(f, 'sha256').hexdigest()
    return dict(path=str(path.resolve()), bytes=path.stat().st_size, sha256=digest)


def metrics(frame, max_gap_s=120, max_speed_knots=750):
    """Return valid consecutive-segment distance; never bridge a rejected segment."""
    g = frame.copy()
    g['longitude'] = pd.to_numeric(g.longitude, errors='coerce')
    g['latitude'] = pd.to_numeric(g.latitude, errors='coerce')
    g['timestamp_utc'] = pd.to_datetime(g.timestamp_utc, utc=True, errors='coerce')
    valid = (g.timestamp_utc.notna() & g.longitude.between(-180,180) &
             g.latitude.between(-90,90))
    invalid = int((~valid).sum())
    g = g[valid].sort_values('timestamp_utc')
    identical = int(g.duplicated(['timestamp_utc','longitude','latitude']).sum())
    g = g.drop_duplicates(['timestamp_utc','longitude','latitude'])
    conflicting = int(g.timestamp_utc.duplicated(keep=False).sum())
    # A conflict is retained in QC; no whole-track estimate can qualify.
    g = g.drop_duplicates('timestamp_utc', keep='first')
    t = g.timestamp_utc.astype('int64').to_numpy(dtype=float)/1e9
    lon, lat = g.longitude.to_numpy(), g.latitude.to_numpy()
    dt = np.diff(t)
    if len(g) > 1:
        # Compute WGS84 geodesic distances between consecutive points and enforce QC limits (120s, 750kt).
        _,_,meters = GEOD.inv(lon[:-1],lat[:-1],lon[1:],lat[1:])
        km = meters/1000
        speed = np.divide(km/1.852*3600, dt, out=np.full(len(dt),np.inf),where=dt>0)
        segment_ok = (dt>0) & (dt<=max_gap_s) & (speed<=max_speed_knots)
    else:
        km, segment_ok = np.array([]), np.array([],dtype=bool)
    ok = len(g)>=3 and not invalid and not conflicting and bool(segment_ok.all())
    m = dict(points=len(g),invalid_rows=invalid,identical_duplicates_removed=identical,
             conflicting_time_rows=conflicting,rejected_segments=int((~segment_ok).sum()),
             max_gap_s=float(dt.max()) if len(dt) else None,
             valid_observed_distance_km=float(km[segment_ok].sum()),
             measured_distance_km=float(km.sum()) if ok else None,
             observed_span_min=float((t[-1]-t[0])/60) if len(t)>1 else None,
             usable_contiguous_track=ok)
    return m, np.column_stack([t,lon,lat]), segment_ok


def xyz(lon, lat):
    """Project geographic lon/lat degrees onto 3D unit-sphere Cartesian coordinates for cKDTree."""
    lo, la = np.radians(lon), np.radians(lat)
    return np.column_stack([np.cos(la)*np.cos(lo),np.cos(la)*np.sin(lo),np.sin(la)])


def reference_index(track, spacing_km=1):
    """Densify along WGS84 geodesics; nearest-vertex error <= spacing/2."""
    points = []
    for a,b in zip(track[:-1],track[1:]):
        _,_,meters = GEOD.inv(a[1],a[2],b[1],b[2])
        n = max(0,int(np.ceil(meters/(spacing_km*1000)))-1)
        points.append((a[1],a[2]))
        if n:
            points.extend(GEOD.npts(a[1],a[2],b[1],b[2],n))
    points.append((track[-1,1],track[-1,2]))
    xy = np.asarray(points)
    return cKDTree(xyz(xy[:,0],xy[:,1])), xy


def displacement(track, index):
    """Return WGS84 geodesic surface distance (km) from each track point to its nearest reference vertex."""
    tree, xy = index
    # Query the 3D chord-distance cKDTree, then recompute exact WGS84 geodesic distance in km.
    _, pos = tree.query(xyz(track[:,1],track[:,2]))
    _,_,meters = GEOD.inv(track[:,1],track[:,2],xy[pos,0],xy[pos,1])
    return meters/1000


def onset(track, distance, threshold_km, max_gap_s=120, sustained_s=120, min_points=3):
    """Bracket first sustained departure; a displaced initial point is censored."""
    start = None
    for i, far in enumerate(distance>threshold_km):
        if not far:
            start = None
            continue
        if start is None or (i and track[i,0]-track[i-1,0]>max_gap_s):
            start = i
        if i-start+1>=min_points and track[i,0]-track[start,0]>=sustained_s:
            lower = track[start-1,0] if start else None
            return dict(first_displaced_epoch=float(track[start,0]),
                        onset_lower_epoch=float(lower) if lower is not None else None,
                        onset_upper_epoch=float(track[start,0]),left_censored=start==0,
                        confirmation_epoch=float(track[i,0]))
    return None


def stamp(seconds):
    """Format Unix epoch seconds as an ISO-8601 UTC timestamp, or None if missing."""
    return pd.to_datetime(seconds,unit='s',utc=True).isoformat() if seconds is not None else None


def timing(on, window):
    """Classify the displacement onset interval relative to the half-open restriction [start, end)."""
    if not on:
        return 'no_sustained_displacement'
    start, end = window.start.timestamp(),window.end.timestamp()
    lo, hi = on['onset_lower_epoch'],on['onset_upper_epoch']
    if on['left_censored']:
        return 'already_displaced_when_track_begins'
    if hi < start:
        return 'before_restriction'
    if lo >= end:
        return 'after_restriction'
    if lo >= start and hi < end:
        return 'during_restriction'
    return 'onset_interval_straddles_boundary'


def independent_expected(expected, fid, window, on=None):
    """Expected CORE passage in [start,end); unknown altitude stays uncertain."""
    if expected is None:
        return None
    g = expected[expected.flight_id==fid]
    found = []
    for r in g.to_dict('records'):
        at = wf.utc(r['timestamp_utc'],'expected timestamp')
        asof = wf.utc(r['as_of_utc'],'expected as_of')
        cutoff = window.start.timestamp()
        # A preclosure plan issued after an early route change is insufficient.
        if on:
            if on['left_censored']:
                cutoff = min(cutoff,on['onset_upper_epoch'])
            else:
                cutoff = min(cutoff,on['onset_lower_epoch'])
        if asof.timestamp()>=cutoff or not window.start<=at<window.end:
            continue
        lon,lat = float(r['longitude']),float(r['latitude'])
        if not np.isfinite([lon,lat]).all() or abs(lon)>180 or abs(lat)>90:
            raise ValueError('Invalid expected coordinates')
        core,_ = window.spatial(np.array([lon]),np.array([lat]))
        if not core[0]:
            continue
        altitude = pd.to_numeric(r.get('altitude_ft'),errors='coerce')
        known,match = window.vertical(np.array([float(altitude) if altitude is not None else np.nan]),
                                     np.array([r.get('altitude_reference','unknown')]))
        if known[0] and not match[0]:
            continue
        found.append(dict(expected_passage_utc=at.isoformat(),expected_source=r['source'],
                          expected_as_of_utc=asof.isoformat(),vertical_known=bool(known[0]),
                          evidence_kind=r['evidence_kind']))
    return min(found,key=lambda r:r['expected_passage_utc']) if found else None


def validate_matches(path, lookup):
    """Load and validate matched target/control pairs, review flags, and measurement scopes."""
    f = pd.read_csv(path,dtype=str,keep_default_na=False)
    if not set(MATCH_COLUMNS)<=set(f):
        raise ValueError('Missing match columns: '+str(sorted(set(MATCH_COLUMNS)-set(f))))
    if f.empty:
        raise ValueError('The match template is empty; add independently reviewed pairs')
    if f.duplicated(['window_id','flight_id','control_flight_id']).any():
        raise ValueError('Duplicate flight/control pair')
    for r in f.to_dict('records'):
        if r['window_id'] not in lookup or lookup[r['window_id']].kind!='restriction':
            raise ValueError('Match must name a supplied restriction window')
        if not r['flight_id'] or not r['control_flight_id'] or r['flight_id']==r['control_flight_id']:
            raise ValueError('Use distinct nonempty scoped flight and control IDs')
        if not all(true(r[c]) for c in REVIEWS) or not r['source'].strip():
            raise ValueError('Each pair needs all review attestations and a source/review note')
        if r['measurement_scope'] not in {'full_flight','common_segment'}:
            raise ValueError('measurement_scope must be full_flight or common_segment')
    if (f.groupby(['window_id','flight_id']).measurement_scope.nunique()>1).any():
        raise ValueError('Do not mix measurement scopes for one target/window')
    return f


def cache_tracks(paths, ids, folder, args):
    """Disk sort and one-flight processing, rather than loading the month in RAM."""
    columns = ['flight_id','timestamp_utc','longitude','latitude']
    for path in paths:
        schema = pq.read_schema(path)
        if not set(columns)<=set(schema.names):
            raise ValueError(str(path)+': not a canonical cleaned track table')
        t = schema.field('timestamp_utc').type
        if not pa.types.is_timestamp(t) or t.tz!='UTC':
            raise ValueError('Use cleaned UTC Parquet timestamps, not naive local dates')
    db = duckdb.connect(str(folder/'tracks.duckdb'))
    db.execute("SET memory_limit='1GB'")
    db.execute("SET temp_directory=?",[str(folder/'sort_temp')])
    db.register('needed_ids',pd.DataFrame({'flight_id':sorted(ids)}))
    # Category provenance is required: predicted/simulated records can otherwise
    # look like observed tracks and contaminate both the route and its baseline.
    for path in paths:
        if 'category' not in pq.read_schema(path).names:
            raise ValueError('Track category provenance is required; use canonical cleaned IFF exports')
    bad = db.execute('''SELECT count(*) FROM read_parquet(?,union_by_name=true) t
        JOIN needed_ids n USING(flight_id)
        WHERE TRY_CAST(t.category AS INTEGER) NOT IN (1,4) OR TRY_CAST(t.category AS INTEGER) IS NULL''',
        [[str(p.resolve()) for p in paths]]).fetchone()[0]
    if bad:
        db.close()
        raise ValueError('Selected tracks contain unsupported categories; use actual/observed IFF 1/4 only')
    query = '''SELECT t.flight_id,t.timestamp_utc,t.longitude,t.latitude
               FROM read_parquet(?,union_by_name=true) t JOIN needed_ids n USING(flight_id)
               ORDER BY t.flight_id,t.timestamp_utc'''
    cursor = db.execute(query,[[str(p.resolve()) for p in paths]])
    result = {}
    current, values = None,[]
    def save(fid, rows):
        """Compute QC metrics for one sorted flight and cache its trajectory array to NPZ."""
        frame = pd.DataFrame(rows,columns=columns)
        m, track, seg = metrics(frame,args.max_gap_seconds,args.max_speed_knots)
        name = hashlib.sha256(fid.encode()).hexdigest()+'.npz'
        np.savez_compressed(folder/name,track=track)
        result[fid] = dict(metrics=m,path=folder/name)
    # Stream sorted DuckDB rows in chunks so only one flight's points sit in Python lists at a time.
    while batch := cursor.fetchmany(100000):
        for row in batch:
            if current is not None and row[0]!=current:
                save(current,values)
                values = []
            current = row[0]
            values.append(row)
    if current is not None:
        save(current,values)
    db.close()
    return result


def load_track(cache,fid):
    """Load a cached flight trajectory array [epoch_s, lon, lat] from its temporary NPZ."""
    with np.load(cache[fid]['path']) as z:
        return z['track'].copy()


def run(args):
    """Evaluate matched flight/control pairs and write track QC, audit, and measurement outputs."""
    out = args.out.resolve()
    inputs = [*args.tracks,args.windows,args.links,args.matches]
    if args.expected_passages:
        inputs.append(args.expected_passages)
    if len(set(p.resolve() for p in args.tracks))!=len(args.tracks):
        raise ValueError('Duplicate track input paths')
    if any(out==p.resolve() or out in p.resolve().parents for p in inputs):
        raise ValueError('Output must be separate from input files')
    if out.exists() and any(out.iterdir()):
        raise ValueError('Use a new empty output directory for each configuration')
    windows,doc = wf.load_windows(args.windows,0)
    lookup = {w.window_id:w for w in windows}
    pairs = validate_matches(args.matches,lookup)
    links = pd.read_parquet(args.links)
    if links.duplicated(['window_id','flight_id']).any():
        raise ValueError('Duplicate flight/window links')
    for row in pairs[['window_id','flight_id']].drop_duplicates().itertuples(index=False):
        if not ((links.window_id==row.window_id)&(links.flight_id==row.flight_id)).any():
            raise ValueError('Target lacks a window link: '+str(row))
    expected = None
    if args.expected_passages:
        expected = pd.read_csv(args.expected_passages,dtype=str,keep_default_na=False)
        required = {'flight_id','timestamp_utc','longitude','latitude','as_of_utc','source','evidence_kind'}
        if not required<=set(expected):
            raise ValueError('Expected passages need '+str(sorted(required)))
        for r in expected.to_dict('records'):
            if r['evidence_kind'] not in {'pre_restriction_plan','reference_prediction'} or not r['source'].strip():
                raise ValueError('Invalid expected-passage evidence kind/source')
            wf.utc(r['timestamp_utc'],'expected timestamp')
            wf.utc(r['as_of_utc'],'expected as_of')
    out.mkdir(parents=True,exist_ok=True)
    rows, control_audit = [],[]
    ids = set(pairs.flight_id)|set(pairs.control_flight_id)
    with tempfile.TemporaryDirectory(prefix='impact-cache-',dir=out) as tmp:
        cache = cache_tracks(args.tracks,ids,Path(tmp),args)
        for (wid,fid), group in pairs.groupby(['window_id','flight_id'],sort=True):
            w = lookup[wid]
            link = links[(links.window_id==wid)&(links.flight_id==fid)].iloc[0]
            row = dict(window_id=wid,flight_id=fid,origin=link.get('origin'),destination=link.get('destination'),
                       time_basis=w.properties['time_basis'],window_start_utc=w.start.isoformat(),
                       window_end_utc=w.end.isoformat(),measurement_scope=group.measurement_scope.iloc[0],
                       restriction_source=w.properties['source'],requested_controls=len(group),usable_controls=0,
                       status='insufficient_track_or_controls',attribution='candidate_association_only')
            if fid not in cache:
                row['status']='target_track_missing'
                rows.append(row)
                continue
            target = load_track(cache,fid)
            tm = cache[fid]['metrics']
            row.update({'target_'+k:v for k,v in tm.items()})
            controls = []
            for cid in group.control_flight_id:
                reason = 'usable'
                if cid not in cache:
                    reason = 'missing_track'
                elif not cache[cid]['metrics']['usable_contiguous_track']:
                    reason = 'track_quality'
                elif not tm['usable_contiguous_track']:
                    reason = 'target_track_quality'
                else:
                    c = load_track(cache,cid)
                    _,_,end_dist = GEOD.inv(target[[0,-1],1],target[[0,-1],2],c[[0,-1],1],c[[0,-1],2])
                    if (end_dist>args.endpoint_tolerance_km*1000).any():
                        reason = 'endpoints_not_comparable'
                    elif any(c[-1,0]>=r.start.timestamp()-args.control_guard_minutes*60 and
                             c[0,0]<r.end.timestamp()+args.control_guard_minutes*60
                             for r in windows if r.kind=='restriction'):
                        reason = 'control_overlaps_supplied_restriction_or_guard'
                    else:
                        controls.append(cid)
                control_audit.append(dict(window_id=wid,flight_id=fid,control_flight_id=cid,status=reason,
                                          review_source=group[group.control_flight_id==cid].source.iloc[0]))
            row['usable_controls']=len(controls)
            if not tm['usable_contiguous_track'] or len(controls)<args.min_controls:
                rows.append(row)
                continue
            distances = np.array([cache[c]['metrics']['measured_distance_km'] for c in controls])
            spans = np.array([cache[c]['metrics']['observed_span_min'] for c in controls])
            representative = min(controls,key=lambda c:(abs(cache[c]['metrics']['measured_distance_km']-np.median(distances)),c))
            ref = reference_index(load_track(cache,representative))
            variation = np.concatenate([displacement(load_track(cache,c),ref) for c in controls])
            threshold = max(args.deviation_km,float(np.quantile(variation,.95))+args.corridor_margin_km)
            displacement_km = displacement(target,ref)
            on = onset(target,displacement_km,threshold,args.max_gap_seconds,args.sustained_seconds)
            ex = independent_expected(expected,fid,w,on)
            row.update(reference_flight_id=representative,reference_distance_median_km=float(np.median(distances)),
                reference_distance_p10_km=float(np.quantile(distances,.1)),reference_distance_p90_km=float(np.quantile(distances,.9)),
                additional_distance_km=tm['measured_distance_km']-float(np.median(distances)),
                reference_span_median_min=float(np.median(spans)),
                additional_observed_span_min=tm['observed_span_min']-float(np.median(spans)),
                displacement_threshold_km=threshold,displacement_p95_km=float(np.quantile(displacement_km,.95)),
                displacement_max_km=float(displacement_km.max()),onset_timing=timing(on,w),
                status='measured_no_independent_active_passage')
            if on:
                row.update(onset_lower_utc=stamp(on['onset_lower_epoch']),onset_upper_utc=stamp(on['onset_upper_epoch']),
                    onset_left_censored=on['left_censored'],onset_confirmation_utc=stamp(on['confirmation_epoch']),
                    onset_upper_minus_restriction_start_min=(on['onset_upper_epoch']-w.start.timestamp())/60)
            if ex:
                row.update(ex)
                row['status']='expected_active_passage_no_sustained_displacement'
                if on:
                    row['onset_upper_to_expected_passage_min']=(pd.Timestamp(ex['expected_passage_utc']).timestamp()-on['onset_upper_epoch'])/60
                    if row['onset_timing'] in {'before_restriction','during_restriction'}:
                        if on['onset_upper_epoch']<=pd.Timestamp(ex['expected_passage_utc']).timestamp():
                            row['status']=('restriction_consistent_route_change_candidate' if
                                w.properties['time_basis']=='actual_activation' and ex['vertical_known'] else
                                'route_change_candidate_activation_or_altitude_uncertain')
                        else:
                            row['status']='displacement_not_verified_before_expected_passage'
                    else:
                        row['status']='expected_passage_with_onset_timing_unresolved_or_after'
            # The original selector's broad proximity/fallback flags remain evidence, not outcomes.
            for name in wf.FLAGS:
                row['selector_'+name]=link.get(name)
            rows.append(row)
        pd.DataFrame([dict(flight_id=fid,**value['metrics']) for fid,value in cache.items()]).to_csv(out/'track_quality.csv',index=False)
    pd.DataFrame(rows).to_csv(out/'flight_window_measurements.csv',index=False)
    pd.DataFrame(control_audit).to_csv(out/'control_audit.csv',index=False)
    report = dict(version='0.1',status='candidate_measurements_not_causal_effects',configuration=vars(args).copy(),
        inputs=[fingerprint(p) for p in inputs],target_window_pairs=len(rows),
        requested_ids=len(ids),missing_track_ids=sorted(ids-set(cache)),
        status_counts=pd.Series([r['status'] for r in rows]).value_counts().to_dict(),
        notes=['Distance is WGS84 consecutive-point ground distance, not distance through air or BTS airport-pair distance.',
               'Actual/observed IFF categories 1/4 are required. Canonical source schemas and scoped IDs must be preserved.',
               'No distances are bridged across gaps/jumps. Missing trajectories never count as zero distance.',
               'Observed span is surveillance duration, not wheels-off/on time without separate validation.',
               'Scope, weather, flight identity and control comparability rely on explicit supplied review attestations.',
               'Expected passage uses supplied points, not an invented plan; sparse expected points can miss crossings.',
               'Onset brackets are observation intervals, not exact ATC maneuver timestamps; initial displacement is censored.',
               'Spatial comparison is nearest reference path, not time-aligned position difference. Timing-only/holding/vertical effects need separate review.',
               'Reference corridor threshold uses pooled control-point p95 plus margin; it is exploratory and not a calibrated statistical test.',
               'No confirmed affected-flight total, physical-journey deduplication, pooled-window sum, fuel cost or confidence interval is produced.',
               'Route changes and signed extra distance/time are associations; other causes may remain.'])
    report['configuration']={k:([str(p) for p in v] if isinstance(v,list) else str(v) if isinstance(v,Path) else v) for k,v in report['configuration'].items()}
    (out/'impact_report.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


def main(argv=None):
    """Parse CLI arguments, write empty match templates if requested, or execute pair measurement."""
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--write-templates',type=Path)
    p.add_argument('--tracks',nargs='+',type=Path)
    p.add_argument('--windows',type=Path)
    p.add_argument('--links',type=Path)
    p.add_argument('--matches',type=Path)
    p.add_argument('--expected-passages',type=Path)
    p.add_argument('--out',type=Path,default=Path('impact_results'))
    p.add_argument('--max-gap-seconds',type=float,default=120)
    p.add_argument('--max-speed-knots',type=float,default=750)
    p.add_argument('--endpoint-tolerance-km',type=float,default=10)
    p.add_argument('--deviation-km',type=float,default=10)
    p.add_argument('--corridor-margin-km',type=float,default=2)
    p.add_argument('--sustained-seconds',type=float,default=120)
    p.add_argument('--control-guard-minutes',type=float,default=120)
    p.add_argument('--min-controls',type=int,default=3)
    a = p.parse_args(argv)
    if a.write_templates:
        a.write_templates.mkdir(parents=True,exist_ok=True)
        path = a.write_templates/'matched_controls.csv'
        if path.exists():
            p.error('Will not overwrite an existing template')
        path.write_text(','.join(MATCH_COLUMNS)+'\n')
        print(path)
        return 0
    if any(getattr(a,k) is None for k in ['tracks','windows','links','matches']):
        p.error('--tracks, --windows, --links and --matches are required')
    for name in ['max_gap_seconds','max_speed_knots','endpoint_tolerance_km','deviation_km','sustained_seconds']:
        if not np.isfinite(getattr(a,name)) or getattr(a,name)<=0:
            p.error(name+' must be finite and positive')
    for name in ['control_guard_minutes','corridor_margin_km']:
        if not np.isfinite(getattr(a,name)) or getattr(a,name)<0:
            p.error(name+' must be finite and nonnegative')
    if a.min_controls<3:
        p.error('Use at least three distinct reviewed controls')
    try:
        report = run(a)
        print(json.dumps({'output':str(a.out.resolve()),'status_counts':report['status_counts']},indent=2))
        return 0
    except (ValueError,OSError,KeyError,duckdb.Error) as exc:
        print('Impact analysis error:',exc)
        return 2


if __name__=='__main__':
    raise SystemExit(main())
