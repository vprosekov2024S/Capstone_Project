"""Different-provider position comparisons; never a repair of Sherlock tracks."""
from decimal import Decimal
import gzip
import io
import json
from pathlib import Path

import numpy as np
import pandas as pd
from circling_analysis import GEOD


SCHEMA_URL='https://github.com/wiedehopf/readsb/blob/dev/README-json.md#trace-jsons'
MAX_EXPANDED=64_000_000


def trace_json(path):
    """Read and decompress a gzip, zstd, or plain JSON readsb trace file within the size cap."""
    data=Path(path).read_bytes()
    # Gzip magic header (1f 8b) or Zstd magic header (28 b5 2f fd), bounded to MAX_EXPANDED.
    if data.startswith(b'\x1f\x8b'):
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:data=stream.read(MAX_EXPANDED+1)
    elif data.startswith(bytes.fromhex('28b52ffd')):
        try:
            from compression.zstd import ZstdFile
            with ZstdFile(io.BytesIO(data)) as stream:data=stream.read(MAX_EXPANDED+1)
        except ImportError as exc:raise ValueError('Zstd trace requires a supported decoder; source remains unassessed') from exc
    if len(data)>MAX_EXPANDED:raise ValueError('Expanded trace exceeds cap')
    return json.loads(data)


def decode_trace(payload,expected_hex):
    """Decode a readsb trace payload for the requested ICAO hex into metadata and point rows."""
    if payload.get('icao','').lower()!=expected_hex.lower():raise ValueError('Trace aircraft hex differs from requested case')
    if not isinstance(payload.get('trace'),list):raise ValueError('Missing trace array')
    # Convert base epoch seconds via Decimal to avoid float rounding at nanosecond resolution.
    base=int(Decimal(str(payload['timestamp']))*1_000_000_000)
    last_call=None;call_time=None;rows=[]
    for ordinal,r in enumerate(payload['trace']):
        if len(r)<9:raise ValueError('Truncated readsb trace row')
        when=pd.Timestamp(base+int(Decimal(str(r[0]))*1_000_000_000),unit='ns',tz='UTC')
        flags=r[6] if isinstance(r[6],int) and r[6]>=0 else None
        # Bit 1 (flags & 2) marks a new flight leg; reset carried callsign context across legs.
        if flags is not None and flags&2:last_call=None;call_time=None
        detail=r[8] if isinstance(r[8],dict) else None
        if detail is not None:
            last_call=str(detail.get('flight','')).strip() or None;call_time=when if last_call else None
        age=(when-call_time).total_seconds() if call_time is not None else None
        source=r[9] if len(r)>9 and r[9] else detail.get('type') if detail else None
        number=lambda x:float(x) if x is not None and isinstance(x,(int,float)) and np.isfinite(x) else np.nan
        rows.append(dict(raw_trace_ordinal=ordinal,aircraft_hex=expected_hex.lower(),timestamp_utc=when,
            latitude=number(r[1]),longitude=number(r[2]),raw_altitude_json=json.dumps(r[3]),altitude_ft=number(r[3]),
            on_ground=(r[3]=='ground') if r[3] is not None else None,reported_ground_speed_knots=number(r[4]),reported_track_degrees=number(r[5]),
            raw_flags=flags,position_stale=bool(flags&1) if flags is not None else None,new_leg_marker=bool(flags&2) if flags is not None else None,
            position_source=source,source_basis='trace column 10' if len(r)>9 and r[9] else 'same-row detail' if detail and source else 'unknown',
            callsign_context=last_call,callsign_context_age_seconds=age,explicit_callsign=detail.get('flight','').strip() if detail else None,
            nic=detail.get('nic') if detail else None,nac_p=detail.get('nac_p') if detail else None,sil=detail.get('sil') if detail else None,
            detail_json=json.dumps(detail) if detail is not None else None,physical_identity_reviewed=False))
    columns=['raw_trace_ordinal','aircraft_hex','timestamp_utc','latitude','longitude','raw_altitude_json','altitude_ft','on_ground',
        'reported_ground_speed_knots','reported_track_degrees','raw_flags','position_stale','new_leg_marker','position_source','source_basis',
        'callsign_context','callsign_context_age_seconds','explicit_callsign','nic','nac_p','sil','detail_json','physical_identity_reviewed']
    return {k:v for k,v in payload.items() if k!='trace'},pd.DataFrame(rows,columns=columns)


def link_quality(frame,expected_callsign):
    """Keep source rows; stale/unknown/bad points break links, never disappear."""
    f=frame.copy().reset_index(drop=True)
    if f.empty:return f,np.array([],dtype=bool),dict(status='no_case_period_points',links=0,rejected_links=0)
    times=pd.to_datetime(f.timestamp_utc,utc=True)
    if times.isna().any() or times.duplicated().any() or not times.is_monotonic_increasing:
        return f,np.zeros(max(0,len(f)-1),dtype=bool),dict(status='timestamp_order_or_identity_conflict',links=max(0,len(f)-1),rejected_links=max(0,len(f)-1))
    recent=f.callsign_context_age_seconds.notna()&f.callsign_context_age_seconds.le(120)
    contradictory=recent&f.callsign_context.notna()&f.callsign_context.ne(expected_callsign)
    valid=(f.longitude.between(-180,180)&f.latitude.between(-90,90)&f.position_source.eq('adsb_icao')&
        f.position_stale.eq(False)&f.altitude_ft.notna()&f.on_ground.eq(False)&~contradictory)
    # Enforce the project 120s gap and 750kt implied-speed QC screen without dropping or repairing points.
    dt=np.diff(times.dt.as_unit('ns').astype('int64').to_numpy())/1e9
    meters=GEOD.inv(f.longitude.iloc[:-1].to_numpy(),f.latitude.iloc[:-1].to_numpy(),f.longitude.iloc[1:].to_numpy(),f.latitude.iloc[1:].to_numpy())[2]
    speed=np.divide(meters/1852*3600,dt,out=np.full(len(dt),np.inf),where=dt>0)
    good=valid.iloc[:-1].to_numpy()&valid.iloc[1:].to_numpy()&(dt>0)&(dt<=120)&(speed<=750)&~f.new_leg_marker.iloc[1:].eq(True).to_numpy()
    f['point_comparison_eligible']=valid
    return f,good,dict(status='case_links_checked',links=len(good),rejected_links=int((~good).sum()),
        gap_links=int((dt>120).sum()),speed_links=int((speed>750).sum()),ineligible_points=int((~valid).sum()))


def compare_positions(sherlock,adsb,expected_callsign):
    """Compare Sherlock positions against exact or QC-eligible bracketed ADS-B positions for comparison only."""
    f,good,quality=link_quality(adsb,expected_callsign);rows=[]
    times=pd.to_datetime(f.timestamp_utc,utc=True).dt.as_unit('ns').astype('int64').to_numpy() if len(f) else np.array([],dtype='int64')
    for source in sherlock.to_dict('records'):
        when=pd.Timestamp(source['timestamp_utc']);base=dict(**source,other_provider_comparison_status='no_other_provider_bracket',
            bracket_start_utc=None,bracket_end_utc=None,bracket_gap_seconds=None,other_longitude=None,other_latitude=None,
            position_difference_km=None,interpolation_for_comparison_only=True,repair_applied=False,errors_independent_verified=False,physical_identity_reviewed=False)
        if quality['status']=='timestamp_order_or_identity_conflict':base['other_provider_comparison_status']=quality['status'];rows.append(base);continue
        index=int(np.searchsorted(times,when.value))
        exact=index<len(times) and times[index]==when.value
        if exact:
            if not f.iloc[index].get('point_comparison_eligible',False):base['other_provider_comparison_status']='other_provider_point_ineligible';rows.append(base);continue
            a=b=f.iloc[index];fraction=0.
        elif index==0 or index>=len(times):rows.append(base);continue
        else:
            a,b=f.iloc[index-1],f.iloc[index]
            # Do not interpolate across rejected ADS-B links (gaps >120s, >750kt, stale, or new-leg markers).
            if not good[index-1]:base['other_provider_comparison_status']='other_provider_bracket_rejected';rows.append(base);continue
            fraction=(when-pd.Timestamp(a.timestamp_utc)).total_seconds()/(pd.Timestamp(b.timestamp_utc)-pd.Timestamp(a.timestamp_utc)).total_seconds()
        if exact:lon,lat=float(a.longitude),float(a.latitude)
        else:
            # Interpolate along the WGS84 geodesic between bracketing ADS-B points for diagnostic residual only.
            az,_,meters=GEOD.inv(a.longitude,a.latitude,b.longitude,b.latitude);lon,lat,_=GEOD.fwd(a.longitude,a.latitude,az,meters*fraction)
        delta=GEOD.inv(source['longitude'],source['latitude'],lon,lat)[2]/1000
        base.update(other_provider_comparison_status='other_provider_position_comparison',bracket_start_utc=a.timestamp_utc,bracket_end_utc=b.timestamp_utc,
            bracket_gap_seconds=(pd.Timestamp(b.timestamp_utc)-pd.Timestamp(a.timestamp_utc)).total_seconds(),other_longitude=lon,other_latitude=lat,
            position_difference_km=delta,other_callsign_start=a.callsign_context,other_callsign_end=b.callsign_context,
            other_callsign_age_start_seconds=a.callsign_context_age_seconds,other_callsign_age_end_seconds=b.callsign_context_age_seconds,
            other_position_type_start=a.position_source,other_position_type_end=b.position_source)
        rows.append(base)
    return pd.DataFrame(rows),quality


def chosen_trace(root,hexid):
    """Return the unique trace snapshot path for an aircraft hex from source_manifest.json, or None."""
    manifest=json.loads((Path(root)/'source_manifest.json').read_text())
    candidates=[r for r in manifest.get('direct_traces',[])+manifest.get('extracted_traces',[]) if r['hex']==hexid.lower()]
    if len(candidates)!=1:return None
    return Path(candidates[0]['snapshot']['path'])
