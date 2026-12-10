"""Fetch bounded public ADS-B source evidence for the two recorded case aircraft.

Raw source snapshots stay separate from Sherlock and never repair model inputs.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import gzip
import io
import hashlib
import json
from pathlib import Path
import tarfile
from urllib.error import HTTPError
from urllib.request import Request,urlopen

from memo_common import fresh_output,identity,write_json


HEXES=['a5d2d4','a6b0bd']
RELEASE='v2026.07.14-planes-readsb-prod-0'
REPO='adsblol/globe_history_2026'


def fetch(url,path,max_bytes,expected_size=None,expected_sha=None):
    """No signed redirect URLs or credentials are logged; retain public URL only."""
    path.parent.mkdir(parents=True,exist_ok=True)
    request=Request(url,headers={'User-Agent':'Capstone-Aviation-Research/1.0'})
    with urlopen(request,timeout=120) as response:
        length=response.headers.get('Content-Length')
        if length and int(length)>max_bytes:raise ValueError('Source exceeds explicit download cap')
        size=0;digest=hashlib.sha256();partial=path.with_suffix(path.suffix+'.part')
        # Stream to a .part file while enforcing max_bytes and computing SHA-256 atomically.
        with partial.open('wb') as stream:
            while data:=response.read(min(4*1024*1024,max_bytes-size+1)):
                size+=len(data)
                if size>max_bytes:raise ValueError('Source exceeded download cap')
                stream.write(data);digest.update(data)
        partial.replace(path)
    if expected_size is not None and size!=expected_size:raise ValueError('Release asset size mismatch; snapshot retained')
    if expected_sha and digest.hexdigest()!=expected_sha:raise ValueError('Release asset SHA-256 mismatch; snapshot retained')
    return dict(url=url,path=str(path.resolve()),bytes=size,sha256=digest.hexdigest(),retrieved_at_utc=datetime.now(timezone.utc).isoformat())


class Joined:
    """Read split tar parts as one seekable local stream, without extraction paths."""
    def __init__(self,paths):
        """Open split archive part files and record their byte sizes at stream offset zero."""
        self.streams=[Path(p).open('rb') for p in paths];self.sizes=[Path(p).stat().st_size for p in paths];self.position=0
    def tell(self):
        """Return the current byte offset in the joined stream."""
        return self.position
    def seek(self,offset,whence=0):
        """Move the virtual read cursor relative to the start, current offset, or stream end."""
        if whence not in (0,1,2):raise ValueError('Invalid seek origin')
        position=offset if whence==0 else self.position+offset if whence==1 else sum(self.sizes)+offset
        if position<0:raise ValueError('Negative archive offset')
        self.position=position;return position
    def read(self,size=-1):
        """Read up to size bytes sequentially across the underlying archive part streams."""
        remaining=sum(self.sizes)-self.position if size<0 else size;pieces=[];offset=self.position
        for stream,length in zip(self.streams,self.sizes):
            if offset>=length:offset-=length;continue
            stream.seek(offset);data=stream.read(min(remaining,length-offset));pieces.append(data);remaining-=len(data);self.position+=len(data);offset=0
            if not remaining:break
        return b''.join(pieces)
    def close(self):
        """Close all underlying archive part file streams."""
        for stream in self.streams:stream.close()


def run(args):
    """Download public ADS-B docs, direct traces, and optional release assets into a manifest-tracked output directory."""
    out=fresh_output(args.out);raw=out/'raw';raw.mkdir();records=[];direct=[];direct_traces=[]
    release_tag=getattr(args,'release',RELEASE)
    if release_tag not in [RELEASE,'v2026.07.14-planes-readsb-staging-0']:raise ValueError('Only the two predeclared July 14 release snapshots are supported')
    docs=[('historical.html','https://www.adsb.lol/docs/open-data/historical'),
          ('readme.md',f'https://raw.githubusercontent.com/{REPO}/main/README.md'),
          ('LICENSE-ODbL.txt',f'https://raw.githubusercontent.com/{REPO}/main/LICENSE-ODbL.txt')]
    for name,url in docs:
        try:records.append(dict(status='retrieved',**fetch(url,raw/name,2_000_000)))
        except Exception as e:records.append(dict(url=url,status='unavailable',error=f'{type(e).__name__}: {str(e)[:180]}'))
    for hexid in HEXES:
        url=f'https://globe.adsb.lol/globe_history/2026/07/14/traces/{hexid[-2:]}/trace_full_{hexid}.json'
        try:
            r=fetch(url,raw/(hexid+'_direct.json'),8_000_000)
            data=Path(r['path']).read_bytes()
            if data.startswith(b'\x1f\x8b'):
                with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:data=stream.read(64_000_001)
            if len(data)>64_000_000:raise ValueError('Expanded trace exceeds validation cap')
            trace=json.loads(data)
            if trace.get('icao','').lower()!=hexid or not isinstance(trace.get('trace'),list):raise ValueError('Response is not the requested aircraft trace')
            records.append(dict(status='retrieved',**r));direct.append(hexid)
            direct_traces.append(dict(hex=hexid,snapshot=identity(Path(r['path'])),url=url,license='ODbL-1.0'))
        except Exception as e:records.append(dict(url=url,status='unavailable',error=f'{type(e).__name__}: {str(e)[:180]}'))
    extracted=[]
    if args.archive and set(direct)!=set(HEXES):
        url=f'https://api.github.com/repos/{REPO}/releases/tags/{release_tag}'
        try:
            record=fetch(url,raw/'release.json',2_000_000);records.append(dict(status='retrieved',**record))
            release=json.loads((raw/'release.json').read_text());assets=sorted([a for a in release['assets'] if '.tar' in a['name']],key=lambda a:a['name'])
            if not assets or sum(a['size'] for a in assets)>4_200_000_000:raise ValueError('Release exceeds the 4.2GB case-study cap or lacks tar parts')
            def download(a):
                """Validate and download a single tar release asset with expected size and SHA-256 checks."""
                if Path(a['name']).name!=a['name']:raise ValueError('Invalid release asset basename')
                sha=a.get('digest','');sha=sha.removeprefix('sha256:') if sha.startswith('sha256:') else None
                print('Downloading public asset: '+a['name'],flush=True)
                return fetch(a['browser_download_url'],raw/a['name'],a['size'],a['size'],sha)
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs=list(pool.map(download,assets))
            records.extend(dict(status='retrieved_release_asset',**r) for r in jobs)
            joined=Joined([r['path'] for r in jobs])
            try:
                with tarfile.open(fileobj=joined,mode='r:') as archive:
                    for member in archive:
                        name=Path(member.name).name
                        matching=[h for h in HEXES if name.lower() in [f'trace_full_{h}.json',f'trace_full_{h}.json.gz',f'trace_full_{h}.json.zst']]
                        if not matching or not member.isfile():continue
                        if member.size>10_000_000:raise ValueError('Aircraft trace exceeds member cap')
                        hexid=matching[0];data=archive.extractfile(member).read(member.size+1)
                        target=raw/(hexid+'_'+name)
                        # Preserve the first extracted snapshot if a duplicate member appears for the same hex.
                        if target.exists():
                            extracted.append(dict(hex=hexid,tar_member=member.name,selection_status='duplicate_member_unassessed'))
                            raise ValueError('Duplicate aircraft trace member; preserve first snapshot and withhold ambiguous selection')
                        target.write_bytes(data)
                        extracted.append(dict(hex=hexid,tar_member=member.name,tar_member_offset=member.offset_data,member_bytes=member.size,
                            snapshot=identity(target),license='ODbL-1.0',release_url=release['html_url']))
            finally:joined.close()
        except Exception as e:records.append(dict(url=url,status='archive_unavailable',error=f'{type(e).__name__}: {str(e)[:250]}'))
    write_json(out/'source_manifest.json',dict(records=records,extracted_traces=extracted,direct_trace_hexes=direct,direct_traces=direct_traces,
        implementation=identity(Path(__file__)),license='ODbL-1.0; see captured provider license and attribution',
        requested_aircraft_hexes=HEXES,release_tag=release_tag,day_utc='2026-07-14',independence_of_errors_verified=False,
        notes=['Different-provider corroboration candidate only. Common aircraft broadcasts/sensor errors may remain.',
            'No Sherlock points, physical identity flags or model inputs are replaced or approved.']))
    print(json.dumps(dict(direct_hexes=direct,extracted_trace_hexes=[r['hex'] for r in extracted]),indent=2),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,required=True);p.add_argument('--archive',action='store_true');p.add_argument('--release',default=RELEASE);run(p.parse_args())
