"""Read literal IFF gate-bracketing accuracy fields; never interpret unknown codes."""
import argparse
from concurrent.futures import ThreadPoolExecutor,as_completed
import csv
from decimal import Decimal
import gzip
from pathlib import Path

import pandas as pd

from memo_common import fresh_output,identity,write_json


def literal_match(raw,request):
    """Check whether a raw type-3 IFF row matches the requested flight key, timestamp tolerance, and coordinates."""
    ns=int(Decimal(raw[1])*1_000_000_000)
    return (raw[2]==str(request['fltKey']) and abs(ns-pd.Timestamp(request['timestamp_utc']).value)<=2000 and
            abs(float(raw[9])-request['latitude'])<1e-10 and abs(float(raw[10])-request['longitude'])<1e-10)


def scan(item):
    """Scan a raw IFF gzip file for matching gate-bracketing rows and extract literal accuracy fields."""
    source,requests=item;path=Path(source);before=identity(path,content_hash=False)
    wanted={}
    for i,r in enumerate(requests):wanted.setdefault(str(r['fltKey']),[]).append((i,r))
    found={}
    with gzip.open(path,'rt',newline='') as stream:
        for line_no,line in enumerate(stream,1):
            # Fast filter only the documented numeric type/time/key prefix.
            # Quoted prefixes fall back to the CSV parser, not string guessing.
            if not line.startswith(('3,','"3",')):continue
            prefix=line.split(',',3)
            key=prefix[2] if len(prefix)>2 else ''
            raw=None
            if '"' in ','.join(prefix[:3]):
                raw=next(csv.reader([line]));key=raw[2]
            if key not in wanted:continue
            if raw is None:raw=next(csv.reader([line]))
            for i,request in wanted[key]:
                if i not in found and literal_match(raw,request):
                    found[i]=dict(**request,raw_line=line_no,raw_epoch=raw[1],coord1_accuracy_literal=raw[13] if len(raw)>13 else None,
                        coord2_accuracy_literal=raw[14] if len(raw)>14 else None,altitude_accuracy_literal=raw[15] if len(raw)>15 else None,
                        literal_track_status=raw[21] if len(raw)>21 else None,accuracy_units_or_missing_sentinel_verified=False,
                        position_accuracy_verified=False,source_point_replaced=False)
            if len(found)==len(requests):break
    if identity(path,content_hash=False)!=before:raise ValueError('Raw source changed during read')
    return [found[i] for i in sorted(found)],dict(source=before,lines_scanned=line_no,requests=len(requests),matches=len(found),
        status='all_literal_rows_matched' if len(found)==len(requests) else 'missing_literal_rows',large_raw_file_content_hashed=False)


def run(args):
    """Collect literal accuracy fields across requested raw IFF files and export CSV and summary JSON."""
    out=fresh_output(args.out,[args.requests]);frame=pd.read_csv(args.requests,dtype={'fltKey':str})
    jobs=[(path,group.to_dict('records')) for path,group in frame.groupby('raw_path')];rows=[];sources=[]
    with ThreadPoolExecutor(max_workers=2) as pool:
        for job in as_completed([pool.submit(scan,item) for item in jobs]):
            points,status=job.result();rows.extend(points);sources.append(status)
            print(Path(status['source']['path']).name,status['status'],status['matches'],flush=True)
            write_json(out/'source_checks.json',sources)
    pd.DataFrame(rows).to_csv(out/'literal_accuracy_fields.csv',index=False)
    write_json(out/'summary.json',dict(requested_rows=len(frame),matched_rows=len(rows),raw_files=len(jobs),
        sources_complete=all(r['status']=='all_literal_rows_matched' for r in sources),position_accuracy_verified=False,
        interpretation='Literal fields retained. Populated values are not converted into metres or statistical uncertainty without source-specific semantics/sentinel evidence.',
        implementation=identity(Path(__file__)),requests=identity(args.requests)))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--requests',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    run(p.parse_args())
