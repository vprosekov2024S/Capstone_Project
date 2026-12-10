"""Archived GFS analysis context at fixed coastal/oceanic sample locations.

Model analysis is not observed wind, actual convection or weather approval.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import datetime,timezone
import hashlib
from pathlib import Path
import re
from urllib.request import Request,urlopen

import numpy as np
import pandas as pd
from collect import HTTP
from memo_common import fresh_output,identity,write_json


SITES=[('LAX_coast',33.94,-118.41),('coastal_south',32.5,-120.),('coastal_exit',32.5,-121.),
       ('Pacific_east',30.,-130.),('Pacific_mid',25.,-140.),('Hawaii_approach',22.,-155.)]
PRESSURES=[250,300,500,700]
DAYS=['20260707','20260714','20260721','20260728']
HOURS=['00','06','12']


def indexed_ranges(text):
    """Parse a GRIB2 index file and return contiguous byte ranges for requested f000 fields."""
    rows=[]
    for line in text.splitlines():
        parts=line.split(':')
        if len(parts)<6 or not parts[0].isdigit() or not parts[1].isdigit():raise ValueError('Invalid GRIB index record')
        rows.append(dict(offset=int(parts[1]),parameter=parts[3],level=parts[4],basis=parts[5]))
    if any(b['offset']<=a['offset'] for a,b in zip(rows,rows[1:])):raise ValueError('Nonincreasing GRIB offsets')
    wanted=[('wind_'+str(p),['UGRD','VGRD'],str(p)+' mb') for p in PRESSURES]+[('cape',['CAPE'],'surface'),('reflectivity',['REFC'],'entire atmosphere')]
    ranges=[]
    for label,parameters,level in wanted:
        indexes=[i for i,r in enumerate(rows) if r['parameter'] in parameters and r['level']==level and r['basis']=='anl']
        if len(indexes)!=len(parameters) or {rows[i]['parameter'] for i in indexes}!=set(parameters):raise ValueError('Missing/duplicate requested analysis fields: '+label)
        if indexes!=list(range(min(indexes),max(indexes)+1)) or max(indexes)+1>=len(rows):raise ValueError('Requested GRIB fields not bounded/contiguous')
        # Byte range spans from the first requested message offset up to one byte before the next index entry.
        ranges.append(dict(label=label,start=rows[min(indexes)]['offset'],end=rows[max(indexes)+1]['offset']-1,parameters=parameters,level=level))
    return ranges


def range_bytes(response,start,end):
    """Validate HTTP 206 byte-range headers and return bounded GRIB2 bytes."""
    expected=f'bytes {start}-{end}/'
    if response.status!=206 or not response.headers.get('Content-Range','').startswith(expected):
        raise ValueError('Server did not honor exact byte range; full-file download refused')
    data=response.read(end-start+2)
    # Require exact byte length plus GRIB2 header ('GRIB') and end-of-message ('7777') markers.
    if len(data)!=end-start+1 or not data.startswith(b'GRIB') or not data.endswith(b'7777'):raise ValueError('Incomplete/invalid bounded GRIB response')
    return data


def decode(path,day,hour,expected_parameters,expected_level):
    """Decode requested GRIB2 messages and sample nearest grid cells at fixed sites."""
    import eccodes as ec
    rows=[];parameters=[]
    with path.open('rb') as stream:
        while (gid:=ec.codes_grib_new_from_file(stream)) is not None:
            try:
                short=ec.codes_get(gid,'shortName');mapping={'u':'UGRD','v':'VGRD','cape':'CAPE','refc':'REFC'}
                parameter=mapping.get(short,short);parameters.append(parameter)
                if parameter not in expected_parameters:raise ValueError('Unexpected decoded parameter: '+parameter)
                if str(ec.codes_get(gid,'dataDate'))!=day or int(ec.codes_get(gid,'dataTime'))!=int(hour)*100 or int(ec.codes_get(gid,'forecastTime'))!=0:
                    raise ValueError('GRIB reference time/lead mismatch')
                level=ec.codes_get(gid,'level');level_type=ec.codes_get(gid,'typeOfLevel');unit=ec.codes_get(gid,'units')
                if expected_level.endswith(' mb'):
                    if level_type!='isobaricInhPa' or int(level)!=int(expected_level.split()[0]):raise ValueError('Pressure level mismatch')
                elif (expected_level=='surface' and level_type!='surface') or (expected_level=='entire atmosphere' and level_type!='atmosphere'):
                    raise ValueError('Requested level type mismatch')
                if ec.codes_get(gid,'stepType')!='instant':raise ValueError('Unexpected time-aggregated field')
                for name,lat,lon in SITES:
                    nearest=ec.codes_grib_find_nearest(gid,lat,lon,npoints=1)[0];value=nearest['value']
                    missing=ec.codes_get(gid,'missingValue')
                    if not np.isfinite(value) or value==missing:value=None
                    rows.append(dict(day_utc=day,cycle_hour_utc=hour,analysis_utc=pd.Timestamp(day+'T'+hour+':00:00Z'),
                        site=name,requested_latitude=lat,requested_longitude=lon,grid_latitude=nearest['lat'],
                        grid_longitude=(nearest['lon']+180)%360-180,grid_distance_km=nearest['distance'],
                        parameter=parameter,pressure_or_level=level,level_type=level_type,units=unit,value=value,
                        data_basis='GFS f000 model analysis; nearest grid cell; not direct observations',weather_reviewed=False))
            finally:ec.codes_release(gid)
    if set(parameters)!=set(expected_parameters) or len(parameters)!=len(expected_parameters):raise ValueError('Missing/duplicate decoded fields')
    return rows


def run(args):
    """Fetch bounded GFS analysis byte ranges for study dates and export fixed-site samples."""
    out=fresh_output(args.out);records=[];jobs=[]
    for day in DAYS:
        for hour in HOURS:
            http=HTTP(out/'raw',timeout_seconds=40,attempts=2)
            url=f'https://noaa-gfs-bdp-pds.s3.amazonaws.com/gfs.{day}/{hour}/atmos/gfs.t{hour}z.pgrb2.0p25.f000'
            try:
                path=http.fetch(f'{day}_{hour}/index.idx',url+'.idx');records.extend(http.records)
                jobs.extend((day,hour,url,r) for r in indexed_ranges(path.read_text()))
            except Exception as e:records.append(dict(day=day,hour=hour,url=url+'.idx',status='unavailable',error=str(e)[:200]))
    samples=[]
    def fetch(job):
        """Download and decode one GRIB2 byte range for a study date, hour, and level group."""
        day,hour,url,r=job;path=out/'raw'/f'{day}_{hour}'/(r['label']+'.grib2')
        try:
            request=Request(url,headers={'Range':f"bytes={r['start']}-{r['end']}",'User-Agent':'Capstone-Research/1.0'})
            with urlopen(request,timeout=60) as response:data=range_bytes(response,r['start'],r['end']);etag=response.headers.get('ETag')
            path.write_bytes(data)
            rows=decode(path,day,hour,r['parameters'],r['level'])
            return dict(url=url,range=r,status='retrieved',path=str(path),etag=etag,identity=identity(path),retrieved_utc=datetime.now(timezone.utc).isoformat()),rows
        except Exception as e:return dict(url=url,range=r,status='unavailable',error=f'{type(e).__name__}: {str(e)[:200]}'),[]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for future in as_completed([pool.submit(fetch,j) for j in jobs]):
            record,rows=future.result();records.append(record);samples+=rows;print(record['range']['label']+': '+record['status'],flush=True)
    frame=pd.DataFrame(samples,columns=['day_utc','cycle_hour_utc','analysis_utc','site','requested_latitude','requested_longitude',
        'grid_latitude','grid_longitude','grid_distance_km','parameter','pressure_or_level','level_type','units','value','data_basis','weather_reviewed'])
    frame.to_csv(out/'gfs_fixed_site_samples.csv',index=False)
    write_json(out/'source_manifest.json',dict(records=records,implementation=identity(Path(__file__)),helper=identity(Path(__file__).parent/'collect.py'),
        fixed_sites=SITES,pressures_hpa=PRESSURES,hours_utc=HOURS,weather_reviewed=False,
        sources=['https://registry.opendata.aws/noaa-gfs-bdp-pds/','https://www.ncei.noaa.gov/products/weather-climate-models/global-forecast'],
        limits=['f000 analysis is model-based, not a direct wind observation or prior forecast.',
            'CAPE and simulated reflectivity do not confirm actual thunderstorms or complete weather comparability.',
            'Fixed sites do not fill missing flight tracks or supply a route-specific fuel/time correction.']))
    print(f'{len(frame)} model-cell samples; {sum(r.get("status")=="unavailable" for r in records)} source failures',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,required=True);run(p.parse_args())
