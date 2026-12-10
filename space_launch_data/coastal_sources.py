"""Bounded public-source acquisition for the four-date coastal follow-up.

NASR cycle archives and public ATCSCC advisories are separate from NOTAM archives.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil

from collect import HTTP
from memo_common import fresh_output, identity, write_json


def acquire(args):
    """Download public NASR cycle archives, ATCSCC form, and GFS index manifests."""
    out=fresh_output(args.out);records=[];failures=[]
    if getattr(args,'reuse',None):shutil.copytree(args.reuse/'raw',out/'raw')
    jobs=[]
    for cycle,tag in [('2026-06-11','11_Jun_2026'),('2026-07-09','09_Jul_2026')]:
        jobs.append((f'nasr/{cycle}/archive_page.html',f'https://www.faa.gov/air_traffic/flight_info/aeronav/Aero_Data/NASR_Subscription/{cycle}/','text'))
        # Download individual NASR 28-day cycle CSV archives alongside the combined June bundle.
        for group in ['FIX','NAV','AWY','DP','STAR','APT']:
            jobs.append((f'nasr/{cycle}/{group}.zip',f'https://nfdc.faa.gov/webContent/28DaySub/extra/{tag}_{group}_CSV.zip','zip'))
    jobs.append(('atcscc/form.html','https://www.fly.faa.gov/adv/advAdvisoryForm','text'))
    jobs.append(('nasr/2026-06-11/ALL_CSV.zip','https://nfdc.faa.gov/webContent/28DaySub/extra/11_Jun_2026_CSV.zip','zip'))
    for day in ['20260707','20260714','20260721','20260728']:
        jobs.append((f'gfs/{day}_00_f000.idx',f'https://noaa-gfs-bdp-pds.s3.amazonaws.com/gfs.{day}/00/atmos/gfs.t00z.pgrb2.0p25.f000.idx','text'))
    def fetch(job):
        """Fetch one source URL into the output raw directory and return its manifest record."""
        name,url,kind=job;http=HTTP(out/'raw',timeout_seconds=45,attempts=2)
        try:
            path=http.fetch(name,url,kind=kind)
            return dict(name=name,status='retrieved',**http.records[-1],identity=identity(path))
        except Exception as e:return dict(name=name,url=url,status='unavailable',error=f'{type(e).__name__}: {str(e)[:250]}')
    # Cap concurrent downloads at 3 workers to avoid throttling public FAA/NOAA endpoints.
    with ThreadPoolExecutor(max_workers=3) as pool:
        for future in as_completed([pool.submit(fetch,j) for j in jobs]):
            record=future.result();records.append(record);print(record['name']+': '+record['status'],flush=True)
    write_json(out/'source_manifest.json',dict(retrieved_at_utc=datetime.now(timezone.utc).isoformat(),records=records,
        implementation=identity(Path(__file__)),no_notam_archive_access_attempted=True))
    return records


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,required=True);p.add_argument('--reuse',type=Path);acquire(p.parse_args())
