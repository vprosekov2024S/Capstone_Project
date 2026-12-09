"""Capture public FAA ATCSCC planning/context sources for explicit study months.

This never accesses the historical NOTAM archive or infers activation/release.
Complete day indexes are saved; the bounded title screen is not complete
advisory applicability, revision, or en-route-weather review.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import html
import json
from pathlib import Path
import re
from urllib.parse import urljoin, urlparse

import pandas as pd

from coastal_advisory_sources import Links
from coastal_evidence_checks import captured_text
from collect import HTTP
from memo_common import fresh_output, identity, write_json


TITLE_SCREEN = r'OPERATIONS PLAN|LAX|HNL|HONOLULU|OGG|KOA|LIH|ITO|KAHULUI|KONA|ZLA|ZOA|ZAK|PACIFIC|HAWAII|SPACE|STARLINK|ALTRV|NROL|USSF'


def review_days(months):
    """Return sorted YYYY-MM-DD UTC dates covering each month plus the next day for Pacific evening tails."""
    days = set()
    for month in months:
        start = pd.Timestamp(month+'-01')
        # Include the following UTC day for the last Pacific evening. Availability
        # of an index does not establish flight/boundary-tail completeness.
        days.update(pd.date_range(start, start+pd.offsets.MonthBegin(1)).strftime('%Y-%m-%d'))
    return sorted(days)


def selected_title(title, element):
    """Return True if an advisory title or control element matches the Pacific/space keyword screen."""
    return bool(re.search(TITLE_SCREEN, title+' '+element, re.I))


def collect(args):
    """Fetch ATCSCC day indexes and title-selected advisories, extract keyword context lines, and save manifests."""
    out = fresh_output(args.out)
    index_records, index_status = [], []
    def index(day):
        """Fetch and parse the ATCSCC advisory index HTML page for one UTC date."""
        http = HTTP(out/'raw', timeout_seconds=35, attempts=1)
        params = dict(whichAdvisories='ATCSCC', advisoryCategory='All', date=day,
                      airflow='true', ctop='true', gStop='true', gDelay='true', route='true', other='true')
        try:
            path = http.fetch(day+'/index.html', 'https://www.fly.faa.gov/adv/adv_list', params)
            parser = Links(); parser.feed(path.read_text(errors='replace'))
            rows = []
            for row in parser.links:
                url = urljoin('https://www.fly.faa.gov', row['url'])
                if urlparse(url).hostname != 'www.fly.faa.gov':
                    continue
                # Only linked public ATCSCC records, never arbitrary supplied URLs.
                if not re.search(r'/adv/adv_', url):
                    continue
                try:
                    issue = datetime.strptime(row['sent_time'], '%m/%d/%y %H:%M').replace(tzinfo=timezone.utc)
                except ValueError:
                    issue = None
                rows.append(dict(day=day, title=row['text'], control_element=row['control_element'],
                    advisory_number=row['advisory_number'], issued_utc=issue.isoformat() if issue else None,
                    url=url, title_screen_selected=selected_title(row['text'], row['control_element'])))
            status = 'retrieved_index' if rows else 'index_without_parsed_records_unknown'
            return rows, dict(day=day, status=status, **http.records[-1], identity=identity(path))
        except Exception as exc:
            return [], dict(day=day, status='unavailable', error=f'{type(exc).__name__}: {str(exc)[:220]}')
    with ThreadPoolExecutor(max_workers=3) as pool:
        for job in as_completed([pool.submit(index, day) for day in review_days(args.months)]):
            rows, status = job.result(); index_records.extend(rows); index_status.append(status)
            print(status['day'], status['status'], len(rows), flush=True)
    index_records.sort(key=lambda row: (row['day'], row['advisory_number'], row['url']))
    write_json(out/'index_records.json', index_records)
    write_json(out/'index_manifest.json', index_status)
    selected = {r['url']:r for r in index_records if r['title_screen_selected']}
    records = []
    def capture(item):
        """Download one selected ATCSCC advisory HTML page and save its extracted plain text."""
        number, row = item
        http = HTTP(out/'raw', timeout_seconds=35, attempts=1)
        try:
            path = http.fetch(f'captures/{number:04d}.html', row['url'])
            text = captured_text(path)
            text_path = out/'text'/f'{number:04d}.txt'; text_path.parent.mkdir(exist_ok=True)
            text_path.write_text(text)
            return dict(**row, status='retrieved', **http.records[-1], identity=identity(path),
                        text_path=str(text_path.resolve()), text_identity=identity(text_path))
        except Exception as exc:
            return dict(**row, status='unavailable', error=f'{type(exc).__name__}: {str(exc)[:220]}')
    with ThreadPoolExecutor(max_workers=3) as pool:
        for job in as_completed([pool.submit(capture, x) for x in enumerate(selected.values(), 1)]):
            records.append(job.result())
    records.sort(key=lambda row: (row['day'], row['advisory_number'], row['url']))
    facts = []
    for record in records:
        if record['status'] != 'retrieved':
            continue
        text = Path(record['text_path']).read_text()
        for line in text.splitlines():
            if re.search(r'STARLINK|SPACEX|SPACE X|NROL|USSF|LAUNCH|ALTRV|ROCKET|VANDENBERG|GROUND DELAY|GROUND STOP', line, re.I):
                facts.append(dict(day=record['day'], issued_utc=record['issued_utc'], url=record['url'],
                    excerpt=line, source_path=record['path'], source_sha256=record['sha256'],
                    time_basis='issued planning/status text; applicability unresolved', actual_activation_verified=False))
    pd.DataFrame(facts, columns=['day','issued_utc','url','excerpt','source_path','source_sha256','time_basis','actual_activation_verified']).to_csv(out/'context_facts.csv', index=False)
    write_json(out/'source_manifest.json', dict(records=records, index_manifest=index_status,
        implementation=identity(Path(__file__)), helpers=[identity(Path(__file__).parent/n) for n in
            ['coastal_advisory_sources.py','coastal_evidence_checks.py','collect.py']],
        selection=TITLE_SCREEN, no_notam_archive_access_attempted=True,
        applicability_reviewed=False, revision_history_complete=False))
    summary = dict(requested_utc_days=len(index_status), indexed_days=sum(r['status']=='retrieved_index' for r in index_status),
        index_entries=len(index_records), selected_captures=len(records), retrieved_captures=sum(r['status']=='retrieved' for r in records),
        context_facts=len(facts), actual_activation_release_obtained=False, restriction_geometry_verified=False,
        applicability_reviewed=False, search_complete=False)
    write_json(out/'summary.json', summary)
    (out/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>FAA planning context</title><h1>June/August FAA planning context</h1><p>Planning/status captures, not actual activation or reopening evidence. The title screen is incomplete.</p><pre>'+html.escape(json.dumps(summary, indent=2))+'</pre><a href="context_facts.csv">Context facts</a> · <a href="source_manifest.json">Source manifest</a>')
    print(json.dumps(summary), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--months', nargs='+', default=['2026-06','2026-08'])
    p.add_argument('--out', type=Path, required=True)
    collect(p.parse_args())
