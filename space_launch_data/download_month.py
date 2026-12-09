"""Download Sherlock USA RD/IFF/EV: Parquet every day, CSV on day 1 by default.

Daily directory paths are derived from the user's working RD portal URL.
Responses verify availability; this is not a verified server inventory.
"""
import argparse
import calendar
import getpass
import json
import os
import multiprocessing
import signal
import subprocess
from pathlib import Path, PurePosixPath
import shutil
import sys
import time
import zipfile
from datetime import date
import sherlock


class FileCoverageError(sherlock.SherlockError):
    """A downloaded response has no matching files; inventory remains unverified."""


def remote_path(month, day, product):
    """Build the Sherlock portal remote directory path for a given month, day, and product."""
    first = date.fromisoformat(month + '-01')
    stamp = first.replace(day=day).strftime('%Y%m%d')
    return f'/home/data/atac/SVDataPublic/{product}/USA/{first:%Y}/{first:%Y%m}/{stamp},'


def extract_data(archive, destination, product, stamp):
    """Copy only matching original-named data; never extract arbitrary ZIP paths."""
    destination.mkdir(parents=True, exist_ok=True)
    found = []
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            names = set()
            for entry in z.infolist():
                if entry.is_dir():
                    continue
                posix = PurePosixPath(entry.filename)
                if posix.is_absolute() or '..' in posix.parts or '\\' in entry.filename:
                    raise sherlock.SherlockError('Unsafe archive member path')
                match = sherlock.PATTERN.fullmatch(posix.name)
                if not match or match.group(1).upper() != product or match.group(3) != stamp:
                    continue
                if posix.name in names:
                    raise sherlock.SherlockError('Duplicate data filenames in archive')
                names.add(posix.name)
                target = destination / posix.name
                partial = target.with_suffix(target.suffix + '.part')
                try:
                    with z.open(entry) as source, partial.open('wb') as output:
                        shutil.copyfileobj(source, output, 1024 * 1024)
                    partial.replace(target)
                finally:
                    partial.unlink(missing_ok=True)
                found.append(target)
    else:
        match = sherlock.PATTERN.fullmatch(archive.name)
        if match and match.group(1).upper() == product and match.group(3) == stamp:
            found = [archive]
    if not found:
        raise FileCoverageError(f'No original-named {product} files for {stamp} in response. Inspect the portal path/ZIP; availability is unverified.')
    return found


def save_state(path, state):
    """Atomically write monthly acquisition state JSON via a temporary .part file."""
    partial = path.with_suffix('.json.part')
    partial.write_text(json.dumps(state, indent=2), encoding='utf-8')
    partial.replace(path)


def completed(item, require_csv=None, selection_signature=None):
    """Return True if a day/product job has a verified import report and intact output files."""
    if item.get('status') not in ('complete','complete_with_quarantine'):
        return False
    previous_selection = item.get('import_selection_signature')
    # An all-national import is a reusable superset. A narrowed import must not
    # satisfy a different population or a request for all national positions.
    if previous_selection is not None and previous_selection != selection_signature:
        return False
    report = Path(item.get('import_report', ''))
    if not report.is_file():
        return False
    try:
        if json.loads(report.read_text())['status'] not in ('complete','complete_with_quarantine'):
            return False
        outputs = item['outputs']
        if require_csv is False:
            outputs = [o for o in outputs if Path(o['path']).suffix != '.csv']
        elif require_csv is True:
            parquet = [o for o in outputs if Path(o['path']).suffix == '.parquet']
            names = {o['path'] for o in outputs}
            if not parquet or any(str(Path(o['path']).with_suffix('.csv')) not in names for o in parquet):
                return False
        return any(Path(o['path']).suffix=='.parquet' for o in outputs) and all(Path(o['path']).is_file() and Path(o['path']).stat().st_size == o['bytes'] for o in outputs)
    except (KeyError, ValueError, OSError):
        return False


def worker_setup(arrow_threads):
    """Initialize a pool worker by ignoring SIGINT, scrubbing credentials, and capping Arrow threads."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Parent handles Ctrl+C and stops the pool.
    # Workers need only local files, never NASA session credentials.
    os.environ.pop('SHERLOCK_COOKIE', None)
    os.environ.pop('SHERLOCK_TOKEN', None)
    import pyarrow as pa
    pa.set_cpu_count(arrow_threads)
    pa.set_io_thread_count(arrow_threads)


def convert_job(archive, destination, product, stamp, parse_args):
    """Extract matching daily Sherlock files from archive, handle empty/gap archives, and run sherlock.parse."""
    print(f'{stamp} {product}: extracting / processing in PID {os.getpid()}', flush=True)
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            entries=z.namelist()
        if not entries:
            print(f'{stamp} {product}: EMPTY ZIP; recording a coverage gap and continuing',flush=True)
            return dict(status='gap_empty_archive',error='The requested directory returned an empty ZIP; portal availability is unverified.',archive_file=str(archive),archive_bytes=archive.stat().st_size,outputs=[],quarantined_rows=0)
    try:
        sources = extract_data(archive, destination, product, stamp)
    except FileCoverageError as exc:
        print(f'{stamp} {product}: no matching files; recording a coverage gap and continuing',flush=True)
        return dict(status='gap_unrecognized_files',error=str(exc),archive_file=str(archive),archive_bytes=archive.stat().st_size,outputs=[],quarantined_rows=0)
    parse_args.inputs = sources
    parsed = sherlock.parse(parse_args)
    report=json.loads((parsed/'import_report.json').read_text())
    return dict(status=report['status'], quarantined_rows=report.get('quarantined_rows',0), import_report=str(parsed/'import_report.json'),
                import_selection_signature=getattr(parse_args,'selection_signature',None),
                source_files=[str(p) for p in sources],
                outputs=[{'path':str(p), 'bytes':p.stat().st_size}
                         for p in sorted(parsed.rglob('*')) if p.suffix in ('.csv','.parquet','.jsonl')])


def cached_archive(folder, remote):
    """Return the cached local archive path if download_manifest.json matches remote and byte size."""
    manifest_path = folder / 'download_manifest.json'
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text())
        if isinstance(manifest, dict):
            for entry in manifest.get('files', []):
                candidate = Path(entry.get('local_file', ''))
                if (entry.get('remote_path') == remote and candidate.is_file()
                        and candidate.stat().st_size == entry.get('bytes')):
                    return candidate
    return None


def candidate_signature(population, carrier_codes):
    """Compute a SHA-256 signature over the optional candidate population, carrier map, and filter script."""
    if not population:
        return None
    import hashlib
    paths = [Path(population), Path(carrier_codes), Path(__file__).parent/'filter_pacific_routes.py']
    return hashlib.sha256(b''.join(hashlib.sha256(p.read_bytes()).digest() for p in paths)).hexdigest()


def run(args):
    """Coordinate monthly Sherlock downloads, preflight session check, and parallel local Parquet conversion."""
    first = date.fromisoformat(args.month + '-01')
    import pyarrow  # Fail before downloading if dependencies are missing.
    workers = getattr(args, 'workers', 1)
    arrow_threads = getattr(args, 'arrow_threads', 2)
    if workers < 1 or arrow_threads < 1:
        raise ValueError('Workers and Arrow threads must be positive')
    root = args.out.resolve() / args.month
    root.mkdir(parents=True, exist_ok=True)
    state_path = root / 'month_report.json'
    state = json.loads(state_path.read_text()) if state_path.exists() else {'month':args.month, 'scope':'USA RD/IFF/EV; released files only', 'path_inventory_verified':False, 'jobs':{}}
    if state['month'] != args.month:
        raise sherlock.SherlockError('Report month does not match request')
    days = args.days or list(range(1, calendar.monthrange(first.year, first.month)[1] + 1))
    jobs = [(day, product) for day in days for product in args.products]
    csv_days = set(getattr(args, 'csv_days', [1]))
    candidate_population = getattr(args, 'candidate_population', None)
    candidate_codes = getattr(args, 'candidate_carrier_codes', None) or Path(__file__).parent/'review_sources/carrier_codes.csv'
    selection_signature = candidate_signature(candidate_population, candidate_codes)
    retry_keys={key for key,item in state['jobs'].items() if item.get('status','').startswith('gap_')} if getattr(args,'retry_gaps',False) else set()
    state.update(csv_days=sorted(csv_days), workers=workers, arrow_threads_per_worker=arrow_threads,
                 requested_jobs=[f'{day:02d}/{product}' for day, product in jobs], status='running')
    save_state(state_path, state)
    # Resolve the first required network request before any workers can print.
    # Cached unfinished IFF files must not start if the supplied session is rejected.
    for day, product in jobs:
        key=f'{day:02d}/{product}'
        if completed(state['jobs'].get(key,{}),require_csv=day in csv_days,selection_signature=selection_signature):
            continue
        stamp=first.replace(day=day).strftime('%Y%m%d')
        folder=root/'raw'/stamp/product
        remote=remote_path(args.month,day,product)
        if key not in retry_keys and cached_archive(folder,remote) is not None:
            continue
        state['jobs'][key]={'remote_path':remote,'status':'checking_session'}
        save_state(state_path,state)
        try:
            cookie=None
            if getattr(args,'cookie_clipboard',False):
                print('Reading Cookie VALUE from your Wayland clipboard locally; it will not be displayed or saved.',flush=True)
                try:
                    cookie=subprocess.run(['wl-paste','--no-newline'],capture_output=True,text=True,check=True,timeout=5).stdout.strip()
                except (OSError,subprocess.SubprocessError):
                    raise sherlock.SherlockError('Cannot read Wayland clipboard. Install wl-clipboard, copy the Cookie VALUE, and retry; or omit --cookie-clipboard for the hidden prompt.') from None
            elif not os.environ.get('SHERLOCK_COOKIE') and not os.environ.get('SHERLOCK_TOKEN'):
                if getattr(args,'non_interactive',False):
                    raise sherlock.SherlockError('Non-interactive acquisition requires SHERLOCK_COOKIE or SHERLOCK_TOKEN in the environment')
                print('Session input comes first. No processing workers have started.',flush=True)
                cookie=getpass.getpass('Paste the FULL Cookie request-header VALUE from a successful Sherlock download (hidden), then press Enter: ').strip()
            if cookie is not None:
                if not cookie or cookie.lower().startswith('cookie:') or '\r' in cookie or '\n' in cookie or '\u2026' in cookie:
                    raise sherlock.SherlockError('Use the complete single-line Cookie VALUE only, without Cookie:, line breaks, or a truncation ellipsis.')
                os.environ['SHERLOCK_COOKIE']=cookie
            print(f'{stamp} {product}: testing session by downloading the next uncached file before worker startup',flush=True)
            sherlock.download(argparse.Namespace(remote_paths=[remote],max_files=1,out=folder,prompt_cookie=False))
            if cached_archive(folder,remote) is None:
                raise sherlock.SherlockError('Missing validated download manifest')
            state['jobs'][key]['status']='downloaded'
            retry_keys.discard(key)
            save_state(state_path,state)
        except BaseException as exc:
            state['jobs'][key].update(status='failed' if isinstance(exc,Exception) else 'interrupted',error=str(exc))
            state['status']='interrupted'
            save_state(state_path,state)
            raise
        break
    # Spawn avoids sharing Arrow's native thread state across a Linux fork.
    pool = multiprocessing.get_context('spawn').Pool(workers, initializer=worker_setup,
                                                    initargs=(arrow_threads,)) if workers > 1 else None
    pending = {}
    def drain(block=False):
        """Collect finished worker results into state, optionally blocking until at least one job completes."""
        while pending:
            ready = [key for key, result in pending.items() if result.ready()]
            if ready:
                for key in ready:
                    result = pending.pop(key)
                    try:
                        state['jobs'][key].update(result.get())
                    except Exception as exc:
                        state['jobs'][key].update(status='failed', error=str(exc))
                        save_state(state_path, state)
                        raise
                    save_state(state_path, state)
                    print(f'{key}: {state["jobs"][key]["status"]} ({len(pending)} jobs still processing)', flush=True)
                return
            if not block:
                return
            time.sleep(0.25)
    try:
        for index, (day, product) in enumerate(jobs, 1):
            drain()
            while len(pending) >= workers:
                drain(block=True)
            stamp = first.replace(day=day).strftime('%Y%m%d')
            key = f'{day:02d}/{product}'
            previous = state['jobs'].get(key, {})
            also_csv = day in csv_days
            if completed(previous, require_csv=also_csv, selection_signature=selection_signature):
                print(f'[{index}/{len(jobs)}] {stamp} {product}: already complete', flush=True)
                continue
            print(f'[{index}/{len(jobs)}] {stamp} {product}: preparing (Parquet'+(' + CSV)' if also_csv else ' only)'), flush=True)
            folder = root / 'raw' / stamp / product
            item = {'remote_path':remote_path(args.month, day, product), 'status':'preparing'}
            state['jobs'][key] = item
            save_state(state_path, state)
            try:
                archive = None if key in retry_keys else cached_archive(folder, item['remote_path'])
                if archive is None:
                    if not os.environ.get('SHERLOCK_COOKIE') and not os.environ.get('SHERLOCK_TOKEN'):
                        if getattr(args,'non_interactive',False):
                            raise sherlock.SherlockError('Non-interactive acquisition requires an updated environment session')
                        os.environ['SHERLOCK_COOKIE'] = getpass.getpass('Paste current Sherlock Cookie header VALUE (hidden; local only): ').strip()
                    # Downloads remain sequential; parsing continues in separate processes.
                    sherlock.download(argparse.Namespace(remote_paths=[item['remote_path']], max_files=1, out=folder, prompt_cookie=False))
                    archive = cached_archive(folder, item['remote_path'])
                    if archive is None:
                        raise sherlock.SherlockError('Missing validated download manifest')
                    retry_keys.discard(key)
                else:
                    print(f'{stamp} {product}: using cached download', flush=True)
                parse_args = argparse.Namespace(inputs=[], out=root/'processed'/stamp/product,
                    airports=[], all_flights=True, categories=['1','4'], month=args.month,
                    format='geoparquet', also_csv=also_csv, batch_rows=args.batch_rows,
                    threads=arrow_threads, altitude_unit='hundreds-ft', candidate_population=candidate_population,
                    candidate_carrier_codes=candidate_codes, selection_signature=selection_signature)
                item['status'] = 'processing'
                save_state(state_path, state)
                job_args = (archive, folder/'extracted', product, stamp, parse_args)
                if pool:
                    pending[key] = pool.apply_async(convert_job, job_args)
                else:
                    item.update(convert_job(*job_args))
                    save_state(state_path, state)
            except Exception as exc:
                item.update(status='failed', error=str(exc))
                raise
            if index < len(jobs):
                time.sleep(1)
        while pending:
            drain(block=True)
        if pool:
            pool.close()
            pool.join()
    except BaseException as original_error:
        # A download/session or file failure stops new jobs, but let conversions
        # already in progress finish and commit results before exiting.
        if pool and isinstance(original_error,Exception):
            print('Stopping new jobs; saving results from active conversions. Ctrl+C stops them immediately.',flush=True)
            try:
                while pending:
                    try:
                        drain(block=True)
                    except Exception:
                        continue  # drain already recorded that failed worker.
                pool.close()
                pool.join()
                pool=None
            except BaseException:
                pool.terminate()
                pool.join()
                pool=None
        if pool:
            pool.terminate()
            pool.join()
        for item in state['jobs'].values():
            if item.get('status') in ('preparing','processing'):
                item['status'] = 'interrupted'
        state['status'] = 'interrupted'
        save_state(state_path, state)
        raise
    state['quarantined_rows']=sum(item.get('quarantined_rows',0) for item in state['jobs'].values() if item.get('status') in ('complete','complete_with_quarantine'))
    state['coverage_gaps']=[{'job':key,'status':state['jobs'][key].get('status'),'reason':state['jobs'][key].get('error','No completed output')} for key in state['requested_jobs'] if state['jobs'][key].get('status') not in ('complete','complete_with_quarantine')]
    state['status'] = ('incomplete_due_to_coverage_gaps' if state['coverage_gaps'] else 'requested_jobs_complete_with_quarantine_inventory_unverified' if state['quarantined_rows'] else 'requested_jobs_complete_inventory_unverified')
    save_state(state_path, state)
    print(f'Finished attempting {len(jobs)} jobs; {len(state["coverage_gaps"])} coverage gaps; {state["quarantined_rows"]:,} rows quarantined for review. Report: {state_path}')
    return not state['coverage_gaps']


def main():
    """Parse CLI arguments, validate day/thread options, and run monthly Sherlock acquisition."""
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--month', required=True, help='YYYY-MM, e.g. 2026-07')
    p.add_argument('--cookie-clipboard',action='store_true',help='Read the Cookie VALUE locally with wl-paste before workers start; avoids terminal paste limits')
    p.add_argument('--non-interactive',action='store_true',help='Use environment credentials only; never prompt for a cookie')
    p.add_argument('--retry-gaps',action='store_true',help='Download gap-marked responses again; otherwise reuse cached archives and report gaps')
    p.add_argument('--products', nargs='+', choices=['RD','IFF','EV'], default=['RD','IFF','EV'])
    p.add_argument('--days', nargs='+', type=int, help='Optional test subset; default all days')
    p.add_argument('--csv-days', nargs='*', type=int, default=[1], help='Calendar days that also get CSV; default 1. Supply no values for Parquet only.')
    p.add_argument('--out', type=Path, default=Path('sherlock_months'))
    p.add_argument('--batch-rows', type=int, default=100000)
    p.add_argument('--workers', type=int, default=4, help='Parallel local file conversions; start with 4 on 32 GB RAM')
    p.add_argument('--arrow-threads', type=int, default=2, help='Arrow thread capacity per worker; avoids each worker requesting every CPU')
    p.add_argument('--candidate-population',type=Path,help='Optional BTS population for conservative LAX/Hawaii point prefilter; all national headers/raw files remain')
    p.add_argument('--candidate-carrier-codes',type=Path,help='Carrier mapping for the optional candidate prefilter')
    args = p.parse_args()
    try:
        first = date.fromisoformat(args.month + '-01')
        if args.workers < 1 or args.arrow_threads < 1 or args.batch_rows < 1 or any(d < 1 or d > calendar.monthrange(first.year,first.month)[1] for d in (args.days or []) + args.csv_days):
            raise ValueError('Invalid day or batch size')
        args.products = list(dict.fromkeys(args.products))
        if args.days:args.days = sorted(set(args.days))
        success=run(args)
        return 0 if success else 3
    except KeyboardInterrupt:
        print('Stopped. Rerun the same command to resume.', file=sys.stderr)
        return 130
    except (sherlock.SherlockError,OSError,ValueError,ImportError,zipfile.BadZipFile) as exc:
        print(f'Error: {exc}\nProgress saved. Correct the issue and rerun the same command; completed outputs are skipped.',file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
