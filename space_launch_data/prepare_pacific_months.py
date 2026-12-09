"""Resume explicit extra-month acquisition, cleaning and national route filtering.

Public data preparation continues when authenticated tracks are unavailable.
No closure catalog, research approval or launch-impact estimate is synthesized.
"""
import argparse
import calendar
from datetime import date
import html
import json
import os
from pathlib import Path
import re
import shutil

from memo_common import identity, write_json
from download_month import cached_archive, candidate_signature, completed, remote_path


def load_preparation(path):
    """Load and validate the extra-month preparation JSON configuration and public-run coverage."""
    path = Path(path).resolve()
    c = json.loads(path.read_text())
    if set(c) - {'workspace_root', 'months', 'sherlock_root'}:
        raise ValueError('Unknown preparation configuration field; credentials belong in the environment')
    if not c.get('months'):
        raise ValueError('Supply at least one explicit month')
    root = (path.parent/c.get('workspace_root', '../..')).resolve()
    for month, item in c['months'].items():
        first = date.fromisoformat(month+'-01')
        if first.strftime('%Y-%m') != month:
            raise ValueError('Use YYYY-MM months')
        if set(item) != {'public_run', 'sample_days'}:
            raise ValueError('Each month needs only public_run and sample_days')
        days = item['sample_days']
        if not days or len(set(days)) != len(days) or any(type(d) is not int or not 1 <= d <= calendar.monthrange(first.year, first.month)[1] for d in days):
            raise ValueError('Sample dates must be distinct valid calendar days')
        item['public_run'] = str((root/item['public_run']).resolve())
        report = json.loads((Path(item['public_run'])/'coverage_report.json').read_text())
        if report['start_pacific'] != str(first) or report['end_pacific'] != str(first.replace(day=calendar.monthrange(first.year, first.month)[1])):
            raise ValueError('Public run does not match requested month')
        if set(report['airports']) != {'LAX', 'HNL', 'OGG', 'KOA', 'LIH', 'ITO'}:
            raise ValueError('Use comparable public airport coverage for both new months')
    c['workspace_root'] = str(root)
    c['sherlock_root'] = str((root/c['sherlock_root']).resolve())
    return c


def imported_files(month_report, expected_selection=None, enforce_selection=False):
    """List validated parquet outputs from month_report.json while checking selection signatures and sizes."""
    if not month_report.is_file():
        return []
    report = json.loads(month_report.read_text())
    found = []
    for item in report.get('jobs', {}).values():
        if item.get('status') in {'complete', 'complete_with_quarantine'}:
            previous_selection = item.get('import_selection_signature')
            if enforce_selection and previous_selection is not None and previous_selection != expected_selection:
                raise ValueError('Imported candidate population changed; reimport from the retained raw files before cleaning/filtering')
            for entry in item.get('outputs', []):
                path = Path(entry['path'])
                if path.suffix == '.parquet' and path.is_file():
                    if path.stat().st_size != entry['bytes']:
                        raise ValueError('Imported file differs from source manifest')
                    found.append(path)
    return found


def share_sample_downloads(source_root, month, days):
    """Reuse validated raw-download manifests, never reinterpret parsed source paths."""
    samples = source_root.with_name(source_root.name+'_samples')
    reused = []
    for day in days:
        stamp = month.replace('-', '')+f'{day:02d}'
        source = samples/month/'raw'/stamp/'IFF'
        target = source_root/month/'raw'/stamp/'IFF'
        remote = remote_path(month, day, 'IFF')
        if (target/'download_manifest.json').exists():
            continue  # Never overwrite an existing source/cache decision.
        archive = cached_archive(source, remote)
        if archive is None:
            continue
        target.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source/'download_manifest.json', target/'download_manifest.json')
        reused.append(dict(day=day, original_manifest=identity(source/'download_manifest.json'),
                           archive=identity(archive, content_hash=False)))
    return reused


def run(args):
    """Resume June/August Sherlock acquisition, cleaning, and Pacific route candidate filtering."""
    # Import lazily: pipeline owns common state/identity/resume conventions.
    from pipeline import Runner, run_lock
    c = load_preparation(args.config)
    c['settings'] = {'stage_timeout_seconds': 86400}
    c['acquisition_scope'] = args.scope
    c['download_sherlock'] = args.download_sherlock
    workers = getattr(args, 'import_workers', 4)
    if not 1 <= workers <= 4:
        raise ValueError('Use one to four local import workers')
    c['import_workers'] = workers
    runner = Runner(args.out, c, args.resume, args.retry_incomplete)
    root = Path(c['workspace_root'])
    source_root = Path(c['sherlock_root'])
    # Samples have independent month manifests; they cannot downgrade a full run.
    if args.scope == 'sample':
        source_root = source_root.with_name(source_root.name+'_samples')
    rows = []
    with run_lock(runner.root):
        for month, item in sorted(c['months'].items()):
            public = Path(item['public_run'])
            public_inputs = [public/'coverage_report.json', public/'source_manifest.json', *sorted(public.glob('*.parquet'))]
            report_path = source_root/month/'month_report.json'
            before = imported_files(report_path)
            days = item['sample_days'] if args.scope == 'sample' else list(range(1, calendar.monthrange(int(month[:4]), int(month[5:]))[1]+1))
            session_present = bool(os.environ.get('SHERLOCK_COOKIE') or os.environ.get('SHERLOCK_TOKEN'))
            expected_selection = candidate_signature(public/'flights.parquet', root/'space_launch_data/review_sources/carrier_codes.csv')
            def acquire(folder):
                """Execute or check monthly Sherlock IFF acquisition against the public population signature."""
                write_json(folder/'request.json', dict(month=month, fileset_days=days, products=['IFF'],
                           inventory_verified=False, credential_values_recorded=False))
                if args.download_sherlock and session_present:
                    if args.scope == 'full':
                        write_json(folder/'shared_sample_downloads.json', share_sample_downloads(source_root, month, days))
                    runner.command(folder, 'download_month.py', ['--month', month, '--days', *days,
                                   '--products', 'IFF', '--csv-days', '--non-interactive', '--workers', workers,
                                   '--arrow-threads', 2, '--candidate-population', public/'flights.parquet',
                                   '--candidate-carrier-codes', root/'space_launch_data/review_sources/carrier_codes.csv',
                                   '--out', source_root], accepted=(0, 2, 3))
                files = imported_files(report_path, expected_selection, enforce_selection=True)
                if report_path.is_file():
                    shutil.copyfile(report_path, folder/'source_month_report.json')
                source_state = json.loads(report_path.read_text()) if report_path.is_file() else {}
                # The downloader already checks the population selection signature.
                requested_complete = bool(files) and all(completed(source_state.get('jobs', {}).get(f'{d:02d}/IFF', {}), require_csv=False,
                    selection_signature=expected_selection) for d in days)
                status = 'complete' if requested_complete else 'partial' if files else 'blocked'
                reason = ('Imported source tables available; coverage/QC still need review' if files else
                          'No imported Sherlock source tables. An authenticated local environment session or supplied source files is required.')
                return dict(status=status, artifact=str(source_root), reason=reason)
            runner.stage('tracks_'+month, acquire, [report_path, *before],
                         settings=dict(scope=args.scope, days=days, session_present=session_present))
            track_inputs = [report_path, *imported_files(report_path)]
            def clean(folder):
                """Run monthly data cleaning for non-Sherlock and Sherlock sources across the study airports."""
                target = folder/'data'
                runner.command(folder, 'clean_data.py', ['--month', month, '--project', root/'space_launch_data',
                               '--non-sherlock-run', public, '--sherlock-months-root', source_root,
                               '--airports', 'LAX', 'HNL', 'OGG', 'KOA', 'LIH', 'ITO',
                               '--sources', 'non-sherlock', 'sherlock', '--out', target,
                               '--workers', 1, '--arrow-threads', 1, '--memory-gb', 2], accepted=(0, 3))
                report = json.loads((target/'cleaning_report.json').read_text())
                return dict(status='partial' if report['coverage_gaps'] else 'complete', artifact=str(target))
            cleaned = runner.stage('clean_'+month, clean, public_inputs+track_inputs)
            clean_root = Path(cleaned['artifact'])
            report = json.loads((clean_root/'cleaning_report.json').read_text())
            cleaned_inputs = [clean_root/'cleaning_report.json'] + [Path(r['output']) for r in report['files'].values() if r.get('status','').startswith('complete')]
            def select(folder):
                """Run monthly LAX-Hawaii Pacific candidate filtering on cleaned data and record coverage gaps."""
                target = folder/'data'
                runner.command(folder, 'filter_pacific_routes.py', ['--month', month, '--cleaned', clean_root, '--out', target])
                summary = json.loads((target/'summary.json').read_text())
                return dict(status='partial' if summary['status']=='completed_with_research_gaps' else 'complete', artifact=str(target))
            filtered = runner.stage('pacific_'+month, select, cleaned_inputs+[root/'space_launch_data/review_sources/carrier_codes.csv'])
            result = json.loads((Path(filtered['artifact'])/'summary.json').read_text())
            rows.append(dict(month=month, **{k:result[k] for k in ['bts_reporting_rows', 'filtered_track_rows', 'missing_source_fileset_days']},
                             cleaned=cleaned['artifact'], filtered=filtered['artifact']))
        runner.state['status'] = 'completed_with_research_gaps' if any(s['status'] in {'partial','blocked'} for s in runner.state['stages'].values()) else 'preparation_complete_inventory_unverified'
        runner.save()
        write_json(runner.root/'summary.json', dict(status=runner.state['status'], scope=args.scope, months=rows,
                   limitation='Preparation only; imported filesets are not certified flight coverage, actual closures or launch effects.'))
        body = '<!doctype html><meta charset="utf-8"><title>Two additional months</title><h1>June and August preparation</h1>'
        body += '<p>'+html.escape(runner.state['status'])+'</p><p>Missing track data remain unknown. July outputs are unchanged.</p>'
        for row in rows:
            link = os.path.relpath(Path(row['filtered'])/'index.html', runner.root)
            body += '<h2>'+row['month']+'</h2><p>Pacific reporting rows: '+str(row['bts_reporting_rows'])+'; track rows: '+str(row['filtered_track_rows'])+'; missing fileset days: '+str(len(row['missing_source_fileset_days']))+'</p>'
            body += '<p><a href="'+html.escape(link)+'">Candidate and missing-data audit</a></p>'
        (runner.root/'index.html').write_text(body)
        print(runner.state['status']+'; '+str(runner.root/'index.html'))


def add_arguments(p):
    """Register CLI arguments for extra-month Pacific preparation."""
    p.add_argument('--config', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--scope', choices=['sample', 'full'], default='sample')
    p.add_argument('--download-sherlock', action='store_true')
    p.add_argument('--import-workers', type=int, default=4)
    p.add_argument('--resume', action='store_true')
    p.add_argument('--retry-incomplete', action='store_true')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    add_arguments(p)
    run(p.parse_args())
