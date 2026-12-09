"""Bounded public GFS and archived coastal weather-advisory collection.

GFS analyses are model estimates, not direct observations. IEM advisory parsing
is an incomplete archive, including known CWA cancellation-processing limits.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request,urlopen
import json

import numpy as np
import pandas as pd

from coastal_gfs import indexed_ranges,range_bytes
from collect import HTTP
from memo_common import fresh_output,identity,write_json


SITES=[('LAX_coast',33.94,-118.41),('coastal_mid',34.,-120.),('coastal_entry',34.,-121.),
       ('Pacific_east',30.,-130.),('Pacific_mid',25.,-140.),('Hawaii_approach',22.,-155.)]
PRESSURES=[250,300,500,700]


def decode(path,cycle,parameters,level,*,sites=None):
    """Decode nearest-grid GFS GRIB2 model fields at declared sites for a single analysis cycle and level."""
    import eccodes as ec
    rows=[];found=[]
    with path.open('rb') as stream:
        while (gid:=ec.codes_grib_new_from_file(stream)) is not None:
            try:
                parameter={'u':'UGRD','v':'VGRD','cape':'CAPE','refc':'REFC'}.get(ec.codes_get(gid,'shortName'))
                if parameter not in parameters:raise ValueError('Unexpected model parameter')
                found.append(parameter)
                if str(ec.codes_get(gid,'dataDate'))!=cycle.strftime('%Y%m%d') or int(ec.codes_get(gid,'dataTime'))!=cycle.hour*100 or ec.codes_get(gid,'forecastTime')!=0:
                    raise ValueError('Wrong model analysis cycle/lead')
                kind=ec.codes_get(gid,'typeOfLevel');height=ec.codes_get(gid,'level')
                if level.endswith(' mb'):
                    if kind!='isobaricInhPa' or height!=int(level.split()[0]):raise ValueError('Wrong pressure level')
                elif (level=='surface' and kind!='surface') or (level=='entire atmosphere' and kind!='atmosphere'):
                    raise ValueError('Wrong model level type')
                if ec.codes_get(gid,'stepType')!='instant':raise ValueError('Unexpected model averaging period')
                for site,lat,lon in (SITES if sites is None else sites):
                    point=ec.codes_grib_find_nearest(gid,lat,lon,npoints=1)[0];value=point['value']
                    if not np.isfinite(value) or value==ec.codes_get(gid,'missingValue'):value=None
                    rows.append(dict(analysis_utc=cycle,site=site,requested_latitude=lat,requested_longitude=lon,
                        grid_latitude=point['lat'],grid_longitude=(point['lon']+180)%360-180,grid_distance_km=point['distance'],
                        parameter=parameter,pressure_or_level=height,level_type=kind,units=ec.codes_get(gid,'units'),value=value,
                        model_not_observation=True,weather_reviewed=False))
            finally:ec.codes_release(gid)
    if sorted(found)!=sorted(parameters):raise ValueError('Missing or duplicated model fields')
    return rows


def collect(args):
    """Fetch declared GFS byte-range slices and bounded IEM SIGMET/CWA advisories for requested case cycles."""
    case=args.case.resolve();out=fresh_output(args.out,[case]);requests=pd.read_csv(case/'gfs_cycle_requests.csv')
    cycles=sorted(pd.to_datetime(requests.analysis_utc,utc=True).unique())
    records=[];jobs=[]
    for value in cycles:
        cycle=pd.Timestamp(value);day=cycle.strftime('%Y%m%d');hour=cycle.strftime('%H')
        url=f'https://noaa-gfs-bdp-pds.s3.amazonaws.com/gfs.{day}/{hour}/atmos/gfs.t{hour}z.pgrb2.0p25.f000'
        http=HTTP(out/'raw',timeout_seconds=40,attempts=2)
        try:
            p=http.fetch(f'gfs/{day}_{hour}/index.idx',url+'.idx');records.extend(http.records)
            for chunk in indexed_ranges(p.read_text()):jobs.append((cycle,url,chunk))
        except Exception as exc:records.append(dict(status='unavailable',url=url+'.idx',analysis_utc=cycle,error=f'{type(exc).__name__}: {str(exc)[:180]}'))
    samples=[]
    def fetch(job):
        """Download and decode one GFS GRIB2 byte-range slice into model sample rows."""
        cycle,url,chunk=job;path=out/'raw/gfs'/cycle.strftime('%Y%m%d_%H')/(chunk['label']+'.grib2');path.parent.mkdir(parents=True,exist_ok=True)
        try:
            request=Request(url,headers={'Range':f"bytes={chunk['start']}-{chunk['end']}",'User-Agent':'Capstone-Research/1.0'})
            with urlopen(request,timeout=50) as response:
                data=range_bytes(response,chunk['start'],chunk['end']);etag=response.headers.get('ETag')
            path.write_bytes(data);rows=decode(path,cycle,chunk['parameters'],chunk['level'])
            return dict(status='retrieved',analysis_utc=cycle,url=url,byte_range=chunk,etag=etag,identity=identity(path),
                retrieved_utc=datetime.now(timezone.utc).isoformat()),rows
        except Exception as exc:return dict(status='unavailable',analysis_utc=cycle,url=url,byte_range=chunk,error=f'{type(exc).__name__}: {str(exc)[:180]}'),[]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for job in as_completed([pool.submit(fetch,j) for j in jobs]):
            record,rows=job.result();records.append(record);samples.extend(rows)
            print(str(record['analysis_utc']),record['byte_range']['label'],record['status'],flush=True)
    pd.DataFrame(samples,columns=['analysis_utc','site','requested_latitude','requested_longitude','grid_latitude','grid_longitude','grid_distance_km','parameter','pressure_or_level','level_type','units','value','model_not_observation','weather_reviewed']).to_csv(out/'gfs_samples.csv',index=False)
    # Issue-time queries start a full UTC day earlier. This is a bounded lookback,
    # not proof of complete advisories or absence of uncaptured active warnings.
    weather=[]
    days=sorted(set(pd.to_datetime(requests.analysis_utc,utc=True).dt.strftime('%Y-%m-%d')))
    def advisory(job):
        """Fetch one daily IEM SIGMET or CWA KML advisory file using a one-day lookback window."""
        day,kind=job;http=HTTP(out/'raw',timeout_seconds=40,attempts=2)
        start=pd.Timestamp(day,tz='UTC')-pd.Timedelta(days=1);end=pd.Timestamp(day,tz='UTC')+pd.Timedelta(days=1)
        url='https://mesonet.agron.iastate.edu/cgi-bin/request/gis/'+kind+'.py'
        try:
            p=http.fetch(f'advisories/{kind}_{day}.kml',url,dict(sts=start.strftime('%Y-%m-%dT%H:%MZ'),ets=end.strftime('%Y-%m-%dT%H:%MZ'),format='kml'))
            return dict(product=kind,day=day,status='retrieved',query_basis='Issuance range, one-day lookback; not complete validity/cancellation history',**http.records[-1],identity=identity(p))
        except Exception as exc:return dict(product=kind,day=day,status='unavailable',url=url,error=f'{type(exc).__name__}: {str(exc)[:180]}')
    with ThreadPoolExecutor(max_workers=3) as pool:
        for job in as_completed([pool.submit(advisory,(day,kind)) for day in days for kind in ['sigmets','cwas']]):
            row=job.result();weather.append(row);print(row['day'],row['product'],row['status'],flush=True)
    write_json(out/'weather_advisory_manifest.json',weather)
    write_json(out/'source_manifest.json',dict(records=records,weather_advisories=weather,sites=SITES,pressure_levels_hpa=PRESSURES,
        implementation=identity(Path(__file__)),helpers=[identity(Path(__file__).parent/n) for n in ['coastal_gfs.py','collect.py']],
        requests=identity(case/'gfs_cycle_requests.csv'),no_notam_archive_access_attempted=True,
        limits=['GFS f000 is model analysis, not direct wind/convection observations or approval.',
            'Fixed regional cells are not winds along missing oceanic tracks.',
            'IEM SIGMET archive documents convective type C; international/oceanic completeness is unresolved.',
            'IEM CWA archive documents beta parsing and unprocessed cancellations.']))
    write_json(out/'summary.json',dict(requested_cycles=len(cycles),gfs_samples=len(samples),gfs_range_requests=len(jobs),
        gfs_ranges_retrieved=sum(r.get('status')=='retrieved' for r in records),advisory_requests=len(weather),
        advisory_retrieved=sum(r['status']=='retrieved' for r in weather),weather_reviewed=False))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--case',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    collect(p.parse_args())
