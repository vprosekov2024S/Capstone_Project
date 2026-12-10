#!/usr/bin/env python3
"""Sherlock file importer and experimental adapter for NASA's documented API."""
import argparse
from table_output import TableWriter
import csv
import gzip
import getpass
import hashlib
import json
import math
import os
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.parse import urlencode, urlsplit, parse_qs
from urllib.error import HTTPError, URLError

# Documented in /api/docs/API/filesearch.md and API/file-download.md.
# Returned 404 without authentication on 2026-10-06: current guest support unverified.
BASE = 'https://sherlock.opendata.arc.nasa.gov/bkfile'
DOWNLOAD_BASE = 'https://sherlock.opendata.arc.nasa.gov/filedownload-0.0.1-SNAPSHOT/api'
PATTERN = re.compile(r'^(iff|rd|ev)_(.+)_(\d{8})_(\d{6})_(\d+)(?:_LADDfiltered)?(?:\.csv)(?:\.gz)?$', re.I)
AIRPORTS = {'LAX', 'KLAX', 'SFO', 'KSFO', 'SEA', 'KSEA', 'SAN', 'KSAN'}
HEADER_COLS = ['flight_id','fileset','fltKey','callsign','aircraft_type','origin','destination','estimated_origin','estimated_destination','category','mode_s','source_file']
TRACK_COLS = ['flight_id','fileset','fltKey','timestamp_utc','latitude','longitude','altitude_ft','raw_altitude','ground_speed_knots','category','source','track_status','source_file']
PLAN_COLS = ['flight_id','fileset','fltKey','timestamp_utc','callsign','aircraft_type','origin','destination','route','category','source_file']


class SherlockError(RuntimeError):
    """Raised on Sherlock API authentication, configuration, or HTTP response errors."""
    pass


class NoRedirect(HTTPRedirectHandler):
    """HTTP redirect handler that suppresses redirects to prevent credential leakage."""
    def redirect_request(self, *args, **kwargs):
        """Disable HTTP redirects so tokens and cookies are never forwarded to another host."""
        # Do not forward tokens to a login page or to a different host.
        return None


def request(path, params=None):
    """Send an authenticated GET request to the Sherlock API using SHERLOCK_TOKEN or SHERLOCK_COOKIE."""
    token = os.environ.get('SHERLOCK_TOKEN', '').strip()
    cookie = os.environ.get('SHERLOCK_COOKIE', '').strip()
    if not token and not cookie:
        raise SherlockError('Authenticated access is required. For a portal download, use --prompt-cookie to enter your current request Cookie header privately in this terminal. Never send it in chat. An api.nasa.gov key is not a Sherlock credential.')
    if any(c in token + cookie for c in ('\r', '\n')):
        raise SherlockError('Credentials must be a single header value without line breaks')
    base = DOWNLOAD_BASE if path == '/download/file' else BASE
    url = base + path + ('?' + urlencode(params) if params else '')
    headers = {'Accept':'*/*'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    if cookie:
        headers['Cookie'] = cookie
    req = Request(url, headers=headers)
    try:
        return build_opener(NoRedirect()).open(req, timeout=180)
    except HTTPError as e:
        if e.code == 404:
            raise SherlockError('Sherlock returned 404. Verify the requested path/current route; the legacy search route remains unverified.') from None
        if e.code in (301,302,303,307,308,401,403):
            raise SherlockError(f'HTTP {e.code}: current token/access or login flow is not accepted. No credentials were forwarded.') from None
        if e.code == 429:
            raise SherlockError('Rate limited. Retry later; no automatic repeated requests were sent.') from None
        raise SherlockError(f'Sherlock HTTP {e.code}') from None
    except (URLError, TimeoutError) as e:
        raise SherlockError(f'Sherlock connection failed ({type(e).__name__})') from None


def search(args):
    """Query the experimental Sherlock file-search endpoint and optionally extract absolute file paths."""
    if args.end < args.start:
        raise SherlockError('End date must not precede start date')
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    endpoint = f'/search/file/{args.start:%Y%m%d}/{args.end:%Y%m%d}'
    with request(endpoint, {'dataProducts': ','.join(args.products)}) as response:
        data = json.load(response)
    (out/'search_response.json').write_text(json.dumps(data, indent=2), encoding='utf-8')
    # The old guide does not define the response schema or pagination.
    # Only use an explicit field selected after inspecting a real response.
    if not args.path_field:
        print('Saved search_response.json. Inspect its path field and pagination before downloading. No completeness claim is made.')
        return
    found = set()
    def visit(obj):
        """Recursively collect absolute path strings from the configured field in search JSON."""
        if isinstance(obj, dict):
            value = obj.get(args.path_field)
            if isinstance(value, str) and value.startswith('/') and '\n' not in value and '\r' not in value:
                found.add(value)
            for v in obj.values():
                visit(v)
        elif isinstance(obj, list):
            for v in obj:
                visit(v)
    visit(data)
    if not found:
        raise SherlockError('No absolute source paths in the specified field. Inspect search_response.json; no paths were guessed.')
    (out/'paths.txt').write_text('\n'.join(sorted(found)) + '\n', encoding='utf-8')
    print(f'Saved {len(found)} paths from this response. Check whether the response is paginated before claiming complete coverage.')


def download(args):
    """Download listed Sherlock remote paths via /download/file and write download_manifest.json."""
    if getattr(args, 'prompt_cookie', False):
        os.environ['SHERLOCK_COOKIE'] = getpass.getpass('Paste your Sherlock request Cookie header VALUE (hidden; local only): ').strip()
    paths = getattr(args, 'remote_paths', None)
    if paths is None:
        paths = list(dict.fromkeys(p.strip() for p in args.paths.read_text(encoding='utf-8').splitlines() if p.strip()))
    if any(not p.startswith('/') or '\x00' in p for p in paths):
        raise SherlockError('paths.txt must contain absolute remote paths returned by Sherlock file search')
    if args.max_files < 1:
        raise SherlockError('--max-files must be positive')
    args.out.mkdir(parents=True, exist_ok=True)
    manifest = []
    for remote in paths[:args.max_files]:
        tag = hashlib.sha256(remote.encode()).hexdigest()[:16]
        target = args.out / (tag + '.download')
        part = target.with_suffix('.part')
        try:
            with request('/download/file', {'path': remote}) as response:
                content_type = response.headers.get('Content-Type', '')
                name = response.headers.get_filename()
                if 'html' in content_type.lower() or 'json' in content_type.lower():
                    raise SherlockError('Download returned HTML/JSON rather than a data file; inspect API access')
                with part.open('wb') as f:
                    for block in iter(lambda: response.read(1024*1024), b''):
                        f.write(block)
            if not part.stat().st_size:
                raise SherlockError('Download was empty')
            with part.open('rb') as f:
                prefix = f.read(256)
            if prefix.lstrip().lower().startswith((b'<!doctype', b'<html', b'{')):
                raise SherlockError('Download returned an error/login payload')
            # Use a validated basename, never any provider-supplied local path.
            if name and Path(name).name == name and re.fullmatch(r'[A-Za-z0-9_.+\-]+',name):
                folder = args.out / tag
                folder.mkdir(exist_ok=True)
                target = folder / name
            else:
                ext = '.zip' if prefix.startswith(b'PK\x03\x04') else '.gz' if prefix.startswith(b'\x1f\x8b') else '.download'
                target = args.out / (tag + ext)
            part.replace(target)
            manifest.append({'remote_path':remote,'local_file':str(target),'bytes':target.stat().st_size,'status':'downloaded'})
        except Exception:
            part.unlink(missing_ok=True)
            manifest.append({'remote_path':remote,'status':'failed'})
            (args.out/'download_manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
            raise
    report = {'requested_paths':len(paths),'processed_paths':len(manifest),'remaining_paths':paths[args.max_files:], 'files':manifest}
    (args.out/'download_manifest.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(f'Downloaded {len(manifest)} of {len(paths)} listed paths. Extract archives before using parse.')


def direct_remote_path(url):
    """Validate a signed-in Sherlock download URL and extract its remote path parameter."""
    parsed = urlsplit(url)
    if (parsed.scheme != 'https' or parsed.netloc != 'sherlock.opendata.arc.nasa.gov'
            or parsed.path != '/filedownload-0.0.1-SNAPSHOT/api/download/file'
            or parsed.fragment):
        raise SherlockError('Use the exact HTTPS portal file-download URL on sherlock.opendata.arc.nasa.gov')
    params = parse_qs(parsed.query, keep_blank_values=True)
    if set(params) != {'path'} or len(params['path']) != 1 or not params['path'][0].startswith('/'):
        raise SherlockError('Expected one path query parameter, without embedded credentials')
    return params['path'][0]  # Preserve the trailing comma seen in the portal request.


def download_url(args):
    """Download a single Sherlock file specified by an exact portal download URL."""
    args.remote_paths = [direct_remote_path(args.url)]
    args.max_files = 1
    download(args)


def open_text(path):
    """Open a plain or .gz Sherlock CSV text file with UTF-8 BOM handling."""
    return gzip.open(path,'rt',encoding='utf-8-sig',newline='') if path.name.lower().endswith('.gz') else path.open(encoding='utf-8-sig',newline='')


def fileset(path):
    """Parse an original Sherlock filename into lowercase product kind and normalized fileset ID."""
    match = PATTERN.match(path.name)
    if not match:
        raise SherlockError(f'Unsupported filename: {path.name}; preserve the original IFF/RD/EV facility_date_start_duration filename')
    kind, facility, day, start, duration = match.groups()
    return kind.lower(), '_'.join([facility.upper(),day,start,duration])


def num(value, missing=()):
    """Convert value to a finite float or return None if unparseable or in missing sentinels."""
    try:
        n = float(value)
        return n if math.isfinite(n) and n not in missing else None
    except (ValueError,TypeError):
        return None


def utc(value):
    """Convert a non-negative Unix epoch timestamp to an ISO-8601 UTC string or empty string."""
    n = num(value)
    if n is None or n < 0:
        return ''
    try:
        return datetime.fromtimestamp(n,timezone.utc).isoformat()
    except (ValueError,OverflowError,OSError):
        return ''


def integer_key(value):
    """Normalize an integer-like identifier to stripped text without trailing decimal zeros."""
    # Keep IDs as text; no floating point round-trip for large identifiers.
    return re.sub(r'\.0+$','',str(value).strip())


def row_field(row, i):
    """Return stripped CSV field i from row, or empty string if the index is out of range."""
    return row[i].strip() if i < len(row) else ''


def row_key(row, namespace):
    """Build a namespaced flight_id from a Sherlock row's fltKey field."""
    key = integer_key(row_field(row,2))
    if not key:
        raise SherlockError('IFF record missing fltKey')
    return namespace+'|'+key


def read_iff_headers(path, namespace, airports, all_flights):
    """Scan IFF type-2 header records from path and retain all flights or matching airport headers."""
    headers = {}
    print(f'{path.name}: scanning flight headers',flush=True)
    with open_text(path) as f:
        for line,row in enumerate(csv.reader(f),1):
            if line % 1000000 == 0:
                print(f'{path.name}: header scan {line:,} records, {len(headers):,} selected flights',flush=True)
            if not row or row_field(row,0) != '2':
                continue
            if len(row) < 15:
                raise SherlockError(f'Short IFF header in {path.name}')
            identity = row_key(row,namespace)
            rec = {'flight_id':identity,'fileset':namespace,'fltKey':integer_key(row[2]),'callsign':row[7],
                   'aircraft_type':row[9],'origin':row[10],'destination':row[11],
                   'estimated_origin':row[13],'estimated_destination':row[14],
                   'category':row[8], 'mode_s':row_field(row,15),'source_file':path.name}
            if identity in headers and headers[identity] != rec:
                raise SherlockError(f'Conflicting IFF headers for {identity}; inspect before merging')
            if all_flights or any(row_field(row,i).upper() in airports for i in (10,11,13,14)):
                headers[identity] = rec
    return headers


def parse_iff(path, namespace, args, target):
    """Parse IFF headers, track points, and flight plans into output tables with optional candidate prefilter."""
    headers = read_iff_headers(path,namespace,args.airport_codes,args.all_flights)
    selected_ids = set(headers)
    population = getattr(args, 'candidate_population', None)
    selection_evidence = None
    if population:
        if not args.all_flights:
            raise SherlockError('Candidate prefilter requires all national headers; do not combine with an airport header filter')
        import pandas as pd
        from filter_pacific_routes import route_mask, select_headers
        from memo_common import identity as source_identity
        codes = getattr(args, 'candidate_carrier_codes', None) or Path(__file__).parent/'review_sources/carrier_codes.csv'
        bts = pd.read_parquet(population)
        bts = bts[route_mask(bts.Origin, bts.Dest)]
        if bts.empty:
            raise SherlockError('No candidate population; missing population is not zero traffic')
        chosen = select_headers(pd.DataFrame(headers.values(), columns=HEADER_COLS), bts, pd.read_csv(codes))
        selected_ids = set(chosen.flight_id)
        selection_evidence = dict(population=source_identity(population), carrier_codes=source_identity(codes),
                                  selector=source_identity(Path(__file__).parent/'filter_pacific_routes.py'),
                                  national_headers_retained=True, spatial_screen_applied=False,
                                  physical_identity_reviewed=False, trajectory_gap_repair_applied=False)
    print(f'{path.name}: retaining {len(headers):,} headers; writing candidate tracks/plans for {len(selected_ids):,} source scopes',flush=True)
    report = {'source_file':path.name,'fileset':namespace,'selected_flights':len(selected_ids),
              'retained_header_records':len(headers),'point_selection':selection_evidence,
              'track_points':0,'flight_plans':0,'excluded_categories':0,'invalid_track_rows':0,
              'other_record_types':{},'unselected_records':0}
    with open_text(path) as f, TableWriter(target,'flight_headers',HEADER_COLS,args) as hw, TableWriter(target,'track_points',TRACK_COLS,args,spatial=True) as tw, TableWriter(target,'flight_plans',PLAN_COLS,args) as pw:
        hw.writerows(headers.values())
        for line,row in enumerate(csv.reader(f),1):
            if line % 1000000 == 0:
                print(f'{path.name}: processed {line:,} records, wrote {report["track_points"]:,} track points',flush=True)
            if not row:
                continue
            rtype = row_field(row,0)
            if rtype == '2':
                continue
            if rtype not in ('3','4'):
                report['other_record_types'][rtype] = report['other_record_types'].get(rtype,0)+1
                continue
            identity = row_key(row,namespace)
            if identity not in selected_ids:
                report['unselected_records']+=1
                continue
            if row_field(row,8) not in args.categories:
                report['excluded_categories']+=1
                continue
            when = utc(row_field(row,1))
            if rtype == '3':
                if len(row)<19:
                    raise SherlockError(f'Short IFF track record in {path.name}')
                lat,lon,alt = num(row[9]),num(row[10]),num(row[11],(-999,-9999,-99999,-9999999))
                if lat is None or lon is None or not (-90<=lat<=90 and -180<=lon<=180) or not when:
                    report['invalid_track_rows']+=1
                    continue
                # Default IFF geographic coordinates and altitude units, as documented.
                converted_alt = None if alt is None else alt*(100 if args.altitude_unit=='hundreds-ft' else 1)
                tw.writerow(dict(zip(TRACK_COLS,[identity,namespace,integer_key(row[2]),when,lat,lon,converted_alt,row[11],num(row[16],(-99,)),row[8],row[5],row_field(row,21),path.name])))
                report['track_points']+=1
            else:
                if len(row)<18:
                    raise SherlockError(f'Short IFF flight-plan record in {path.name}')
                pw.writerow(dict(zip(PLAN_COLS,[identity,namespace,integer_key(row[2]),when,row[7],row[9],row[10],row[11],row[17],row[8],path.name])))
                report['flight_plans']+=1
    return report


def parse_table(path, kind, namespace, target, args=None):
    """Parse an RD or EV CSV file into output tables while quarantining malformed or keyless records."""
    if args is None:
        args=argparse.Namespace(format="csv",batch_rows=100000)
    count=0
    quarantined=0
    quarantine=target/(kind+'_quarantine.jsonl')
    partial=quarantine.with_suffix('.jsonl.part')
    try:
        with open_text(path) as f:
            reader=csv.reader(f)
            fields=next(reader,None)
            if not fields:
                raise SherlockError('Missing CSV header')
            fields=[c.strip() for c in fields]
            if len(set(fields))!=len(fields) or any(not c for c in fields):
                raise SherlockError('Duplicate or empty CSV header fields; inspect the file version')
            if 'Msn' not in fields:
                raise SherlockError(f'{path.name} lacks documented Msn field; inspect the file version')
            additions=['sherlock_flight_id','sherlock_fileset','sherlock_source_file']
            if set(fields)&set(additions):
                raise SherlockError('Source header conflicts with importer metadata')
            if kind=='rd':
                if not {'tStartSecs','tStopSecs'}.issubset(fields):
                    raise SherlockError('RD file lacks absolute track timestamps')
                additions+=['track_start_utc','track_stop_utc']
            with partial.open('w',encoding='utf-8') as q, TableWriter(target,kind+"_records",fields+additions,args) as writer:
                for values in reader:
                    if not values:
                        continue  # Match DictReader's handling of blank records.
                    reason=None
                    row=None
                    if len(values)!=len(fields):
                        reason='field_count_mismatch'
                    else:
                        row=dict(zip(fields,values))
                        if not row.get('Msn','').strip():
                            reason='missing_flight_key'
                    if reason:
                        q.write(json.dumps({'source_file':path.name,'source_line_end':reader.line_num,
                            'reason':reason,'expected_columns':len(fields),'actual_columns':len(values),
                            'header':fields,'fields':values},ensure_ascii=False)+'\n')
                        quarantined+=1
                        if quarantined<=3:
                            print(f'{path.name}: quarantined record ending at line {reader.line_num} ({reason}; {len(values)} fields, expected {len(fields)})',flush=True)
                        continue
                    row.update(sherlock_flight_id=namespace+'|'+integer_key(row['Msn']),sherlock_fileset=namespace,sherlock_source_file=path.name)
                    if kind=='rd':
                        row.update(track_start_utc=utc(row['tStartSecs']),track_stop_utc=utc(row['tStopSecs']))
                    writer.writerow(row);count+=1
        if quarantined:
            partial.replace(quarantine)
            print(f'{path.name}: retained {count:,} rows; {quarantined:,} quarantined for review: {quarantine}',flush=True)
        else:
            partial.unlink(missing_ok=True)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    return {'source_file':path.name,'fileset':namespace,'rows':count,
            'input_records':count+quarantined,'quarantined_rows':quarantined,
            'quarantine_file':str(quarantine) if quarantined else None,
            'filter':'All structurally valid rows retained; malformed rows preserved separately for review; no airport filtering'}


def parse(args):
    """Import validated Sherlock IFF, RD, and EV files into a timestamped output run directory."""
    paths=[]
    for root in args.inputs:
        paths.extend(sorted(p for p in root.rglob('*') if p.is_file() and PATTERN.match(p.name)) if root.is_dir() else [root])
    if not paths:
        raise SherlockError('No original-named IFF/RD/EV CSV or CSV.GZ files found. Extract downloaded ZIPs first.')
    if args.month:
        if not re.fullmatch(r'\d{4}-\d{2}',args.month):raise SherlockError('Use --month YYYY-MM')
        date.fromisoformat(args.month+'-01')
        paths=[p for p in paths if PATTERN.match(p.name).group(3).startswith(args.month.replace('-',''))]
        if not paths:raise SherlockError('No files for the requested month')
    if args.format!='csv':
        try:
            import pyarrow as pa
        except ImportError:
            raise SherlockError('Install requirements.txt first for Parquet support') from None
        pa.set_cpu_count(args.threads or (os.cpu_count() or 1))
    indexed=[(p,*fileset(p)) for p in paths]
    keys=[(kind,namespace) for p,kind,namespace in indexed]
    if len(set(keys))!=len(keys):
        raise SherlockError('Duplicate product/fileset inputs; choose one copy/version before parsing')
    args.airport_codes={a.upper() for a in args.airports}
    # Only explicit default US airport aliases; do not invent aliases for other codes.
    for a in list(args.airport_codes):
        if a in {'LAX','SFO','SEA','SAN'}:
            args.airport_codes.add('K'+a)
    run=args.out/('run_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ'))
    run.mkdir(parents=True)
    report={'status':'complete','output_format':args.format,'batch_rows':args.batch_rows,'selected_month':args.month,'api_access_tested':False,'coordinate_assumption':'IFF default latitude/longitude; verify file coordinate definitions',
            'altitude_unit':args.altitude_unit,'retained_record_categories':args.categories,
            'note':'No track distance, causal impact, or complete-flight coverage is inferred. RD/EV valid rows are retained and malformed rows quarantined; IFF is filtered by header airports unless --all-flights.', 'files':[]}
    report['also_csv']=getattr(args,'also_csv',False)
    report['quarantined_rows']=0
    try:
        for path,kind,namespace in indexed:
            target=run/namespace/kind;target.mkdir(parents=True)
            item=parse_iff(path,namespace,args,target) if kind=='iff' else parse_table(path,kind,namespace,target,args)
            report['files'].append(item)
            report['quarantined_rows']+=item.get('quarantined_rows',0)
            if report['quarantined_rows']:
                report['status']='complete_with_quarantine'
    except Exception:
        report['status']='failed_partial_output_do_not_analyze'
        raise
    finally:
        (run/'import_report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        print(f'Importer output: {run}')
    return run


def main():
    """Parse CLI subcommands for Sherlock search, download, download-url, and parse."""
    p=argparse.ArgumentParser(description=__doc__)
    subs=p.add_subparsers(dest='command',required=True)
    s=subs.add_parser('search',help='Experimental documented API: current guest endpoint/access unverified')
    s.add_argument('--start',required=True,type=date.fromisoformat);s.add_argument('--end',required=True,type=date.fromisoformat)
    s.add_argument('--products',nargs='+',default=['RD USA','IFF USA','EV USA']);s.add_argument('--out',type=Path,default=Path('sherlock_search'))
    s.add_argument('--path-field',help='Exact path field name from an inspected search response')
    s.set_defaults(func=search)
    d=subs.add_parser('download',help='Download exact paths returned by Sherlock search; no guessed remote paths')
    d.add_argument('--prompt-cookie',action='store_true',help='Enter a current session cookie locally, hidden and not saved')
    d.add_argument('--paths',required=True,type=Path);d.add_argument('--max-files',type=int,default=3);d.add_argument('--out',type=Path,default=Path('sherlock_downloads'));d.set_defaults(func=download)
    u=subs.add_parser('download-url',help='Download one exact URL copied from the signed-in portal')
    u.add_argument('--url',required=True);u.add_argument('--prompt-cookie',action='store_true')
    u.add_argument('--out',type=Path,default=Path('sherlock_downloads'));u.set_defaults(func=download_url)
    r=subs.add_parser('parse',help='Import downloaded IFF, RD and EV CSV/CSV.GZ files without a token')
    r.add_argument('inputs',nargs='+',type=Path);r.add_argument('--out',type=Path,default=Path('sherlock_processed'))
    r.add_argument('--airports',nargs='+',default=['LAX','SFO','SEA','SAN']);r.add_argument('--all-flights',action='store_true')
    r.add_argument('--categories',nargs='+',choices=['1','2','3','4','5','6'],default=['1','4'],help='Default retains ACTUAL and OBSERVED, excludes simulated/predicted/baseline')
    r.add_argument('--month',help='Process source files from one YYYY-MM month')
    r.add_argument('--format',choices=['geoparquet','parquet','csv'],default='geoparquet')
    r.add_argument('--also-csv',action='store_true',help='Write CSV copies alongside Parquet in the same pass')
    r.add_argument('--batch-rows',type=int,default=100000,help='Rows buffered per output table; increase with available RAM')
    r.add_argument('--threads',type=int,default=0,help='Arrow thread capacity; 0 uses logical CPU count')
    r.add_argument('--altitude-unit',choices=['hundreds-ft','ft'],default='hundreds-ft');r.set_defaults(func=parse)
    args=p.parse_args()
    try:
        if args.command=='parse' and (args.batch_rows<1 or args.threads<0):raise SherlockError('Batch rows must be positive and threads nonnegative')
        args.func(args)
        return 0
    except (SherlockError,OSError,ValueError,csv.Error) as e:
        print(f'Error: {e}',file=sys.stderr)
        return 2

if __name__=='__main__':
    raise SystemExit(main())
