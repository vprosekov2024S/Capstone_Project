"""Narrow published-polygon timing requests without inferring actual activation.

Intervals are source-link brackets, not estimated exact entry/exit times. The
fixed memberships and published component blocks are inputs, never approvals.
"""
import csv
import gzip
import html
import json
from pathlib import Path
import re

import pandas as pd

from memo_common import fresh_output, identity, utc, write_json
from memo_tracks import segment_data
from published_window_analysis import footprint_intersections


def passage_brackets(frame, feature):
    """Screen accepted links independently; preserve gaps and [start,end)."""
    f, invalid, _, conflicts, _, _, _, good = segment_data(frame)
    if invalid or conflicts:
        return [], 'invalid_or_conflicting_source_unassessed'
    if len(f) < 2:
        return [], 'insufficient_source_unassessed'
    p = feature['properties']
    start, end = utc(p['start_utc']), utc(p['end_utc'])
    if end <= start:
        raise ValueError('Nonpositive published interval')
    links = []
    for i, accepted in enumerate(good):
        if not accepted:
            continue
        a, b = f.timestamp_utc.iloc[i], f.timestamp_utc.iloc[i + 1]
        if b <= start or a >= end:
            continue
        if abs(f.longitude.iloc[i + 1] - f.longitude.iloc[i]) > 180:
            return [], 'dateline_link_unassessed'
        if footprint_intersections(f.iloc[i:i + 2], [feature]):
            links.append(dict(source_link_index=i, source_start_utc=a,
                              source_end_utc=b, request_start_utc=max(a, start),
                              request_end_utc=min(b, end)))
    return links, ('accepted_links_screened_with_rejected_links_unassessed'
                   if not good.all() else 'accepted_links_screened')


def consecutive_brackets(links):
    """Join adjacent hit links only, never across a missing/rejected interval."""
    groups = []
    for link in links:
        if (groups and link['source_link_index'] == groups[-1][-1]['source_link_index'] + 1
                and link['request_start_utc'] == groups[-1][-1]['request_end_utc']):
            groups[-1].append(link)
        else:
            groups.append([link])
    return [dict(request_start_utc=g[0]['request_start_utc'],
                 request_end_utc=g[-1]['request_end_utc'],
                 first_source_link_index=g[0]['source_link_index'],
                 last_source_link_index=g[-1]['source_link_index'],
                 accepted_hit_links=len(g)) for g in groups]


def screen_memberships(members, points, features):
    """Screen fixed memberships against published component polygons and collect crossing link brackets."""
    required = ['case_id', 'flight_key', 'association_id', 'variant', 'role']
    if members[required].isna().any().any() or members.duplicated(['case_id', 'flight_key']).any():
        raise ValueError('Missing or duplicate fixed membership')
    if members.groupby('association_id').flight_key.nunique().gt(1).any():
        raise ValueError('One source association maps to different journeys')
    summaries, details, episodes = [], [], []
    for m in members.to_dict('records'):
        frame = points[points.association_id.eq(m['association_id']) & points.variant.eq(m['variant'])]
        base = {k: m[k] for k in required}
        count = 0
        statuses = set()
        if frame.empty:
            statuses.add('source_missing_unassessed')
        else:
            for feature in features:
                p = feature['properties']
                component = dict(component_window_id=p['window_id'], notice_id=p['notice_id'],
                                 mission=p['mission'], area=p['area'],
                                 published_start_utc=p['start_utc'], published_end_utc=p['end_utc'],
                                 source_urls=p['source_urls'])
                links, status = passage_brackets(frame, feature)
                statuses.add(status)
                count += len(links)
                for link in links:
                    details.append(dict(**base, **component, **link,
                                        actual_activation_verified=False, exact_crossing_times=False))
                for episode in consecutive_brackets(links):
                    episodes.append(dict(**base, **component, **episode,
                        time_basis='Accepted source-link brackets / published validity; not exact crossing times',
                        actual_activation_verified=False, request_sent=False))
        unassessed = statuses.intersection({'source_missing_unassessed', 'insufficient_source_unassessed',
                                           'invalid_or_conflicting_source_unassessed', 'dateline_link_unassessed'})
        summaries.append(dict(**base, accepted_component_link_hits=None if unassessed else count,
            source_status=';'.join(sorted(statuses)), recovered_component_blocks=len(features),
            complete_component_coverage=False, actual_activation_verified=False,
            comparison_approved=False, interpretation='No hit is not proof of no restriction or effect'))
    return pd.DataFrame(summaries), pd.DataFrame(details), pd.DataFrame(episodes)


def audit_headers(checks):
    """Read the first five header lines of raw IFF gzip files without altering or replacing source files."""
    rows = []
    for check in checks:
        expected = check['source']
        path = Path(expected['path'])
        before = identity(path, content_hash=False)
        if any(before[k] != expected[k] for k in ['bytes', 'modified_ns']):
            raise ValueError('Raw metadata differs from prior literal-row audit')
        with gzip.open(path, 'rt') as stream:
            header = [next(stream).rstrip('\n') for _ in range(5)]
        after = identity(path, content_hash=False)
        if before != after:
            raise ValueError('Raw source metadata changed during header read')
        parsed = list(csv.reader(header))
        if parsed[0][:2] != ['1', 'IFF'] or parsed[1][0] != '5':
            raise ValueError('Unsupported raw header; do not guess producer/version')
        rows.append(dict(source=before, literal_header_lines=header,
                         iff_version=parsed[0][2], producer=parsed[1][1:],
                         accuracy_semantics_verified=False))
    return rows


def mission_status_facts(manifest, missions):
    """Keep literal mission-specific lines; success/status does not date release."""
    facts, checks = [], []
    for record in manifest['records']:
        if record.get('status') != 'retrieved' or not record.get('text_path'):
            continue
        path = Path(record['text_path'])
        if not path.is_file():
            raise ValueError('Missing captured advisory text')
        snapshot = identity(path)
        expected = record.get('text_identity', {})
        if expected.get('sha256') and expected['sha256'] != snapshot['sha256']:
            raise ValueError('Captured advisory text changed')
        checks.append(snapshot)
        for n, line in enumerate(path.read_text().splitlines(), 1):
            for mission in missions:
                if not re.search(r'\b' + re.escape(mission) + r'\b', line, re.I):
                    continue
                # Exact mission names and their line context are retained even
                # when a generic keyword such as RELEASE refers to other traffic.
                status = bool(re.search(r'SUCCESS|COMPLET|RELEASE|REOPEN|CANCEL', line, re.I))
                if not status:
                    continue
                facts.append(dict(mission=mission, literal_text=line.strip(), text_line=n,
                    issued_utc=record['issued_utc'], source_url=record['url'], text_path=str(path),
                    fact_kind='mission_status_wording_not_component_activation',
                    actual_activation_verified=False, actual_release_verified=False))
    return pd.DataFrame(facts), checks


def calendar_lead_review(leads, members, points):
    """Check conditional time overlap between unconfirmed launch-window leads and observed coastal segments."""
    rows = []
    for lead in leads['leads']:
        if lead['record_kind'] != 'announced_launch_window_search_index_lead':
            continue
        # Conversion is conditional on this explicitly unconfirmed announcement,
        # never an amendment to the original mission/window inventory.
        if lead['timezone'] != 'America/Los_Angeles':
            raise ValueError('Unreviewed source timezone')
        a = pd.Timestamp(lead['local_start']).tz_localize(lead['timezone']).tz_convert('UTC')
        b = pd.Timestamp(lead['local_end']).tz_localize(lead['timezone']).tz_convert('UTC')
        if b <= a:
            raise ValueError('Nonpositive announced-window lead')
        for m in members.to_dict('records'):
            f = points[points.association_id.eq(m['association_id']) & points.variant.eq(m['variant'])]
            if f.empty:
                overlap = None
                start = end = None
            else:
                start, end = f.timestamp_utc.min(), f.timestamp_utc.max()
                overlap = bool(start < b and end > a)
            rows.append(dict(case_id=m['case_id'], flight_key=m['flight_key'],role=m['role'],
                mission=lead['mission'], conditional_announced_start_utc=a, conditional_announced_end_utc=b,
                observed_coast_start_utc=start, observed_coast_end_utc=end,
                conditional_clock_overlap=overlap, source_url=lead['source_url'],
                source_class=lead['source_class'], original_announcement_captured=False,
                FAA_plan_or_component_timing_verified=False, comparison_approved=False))
    return pd.DataFrame(rows)


def run(args):
    """Generate narrowed polygon-crossing brackets, unsent FAA/NASA requests, IFF header audits, and HTML output."""
    root, boundaries, faa = args.case.resolve(), args.boundaries.resolve(), args.faa_manifest.resolve()
    inputs = [root/'fixed_case_memberships.csv', root/'fixed_observed_clips.parquet',
              root/'raw_accuracy/source_checks.json', root/'raw_accuracy/literal_accuracy_fields.csv',
              boundaries/'published_component_blocks.geojson', faa]
    if args.leads is not None:
        inputs.append(args.leads.resolve())
    out = fresh_output(args.out, inputs)
    members = pd.read_csv(inputs[0], keep_default_na=False)
    points = pd.read_parquet(inputs[1])
    features = json.loads(inputs[4].read_text())['features']
    summaries, details, episodes = screen_memberships(members, points, features)
    summaries.to_csv(out/'all_fixed_memberships.csv', index=False)
    details.to_csv(out/'published_polygon_link_brackets.csv', index=False)
    episodes.to_csv(out/'membership_passage_requests.csv', index=False)
    # Reused case/control memberships are not extra physical flights. Do not
    # coalesce separate components, notices or disjoint passages.
    keys = ['flight_key', 'association_id', 'component_window_id', 'request_start_utc', 'request_end_utc']
    if episodes.empty:
        distinct = episodes.copy()
    else:
        distinct = episodes.drop_duplicates(keys).copy()
        distinct['fixed_case_memberships'] = [int((episodes[keys].eq(row[keys]).all(axis=1)).sum())
                                               for _, row in distinct.iterrows()]
    distinct.to_csv(out/'distinct_passage_requests.csv', index=False)
    write_json(out/'restriction_evidence_request.json',dict(request_sent=False,
        passages=distinct.to_dict('records'),
        request='Provide authenticated original notice text and vertices/altitudes, component IDs, amendment/cancellation and attempt history, and every actual activation/release interval covering each listed accepted-link bracket. Keep independent components and disjoint intervals separate; include reactivation after an early release. A scheduled launch, liftoff, successful completion, cancellation publication time or published validity end is not a substitute for the actual component status history.',
        missing_component_requests=['Starlink 15-20 near-coastal airspace components',
                                    'Starlink 15-22 all airspace components'],
        control_day_request='USSF-366 original planning/component notices and actual status for the AS804 control passage on 2026-08-15 11:27:20–11:41:35 UTC, as well as its subsequent announced launch window. The search-index lead does not establish unrestricted earlier airspace.',
        actual_activation_release_verified=False,complete_history_verified=False))
    headers = audit_headers(json.loads(inputs[2].read_text()))
    write_json(out/'iff_source_headers.json', headers)
    write_json(out/'position_accuracy_request.json', dict(request_sent=False,
        source_headers=str(out/'iff_source_headers.json'), exact_source_rows=str(inputs[3]),
        request='For these exact IFF versions and producer builds, define coord1Accur/coord2Accur units, 0.5/5.0 defaults or sentinels, blank altAccur and numeric/blank trackPtStatus. Provide calibrated horizontal uncertainty and source-handoff/coast semantics; generic coordinate units alone do not establish calibrated position uncertainty.',
        accuracy_semantics_verified=False))
    facts, checked = mission_status_facts(json.loads(faa.read_text()),
                                         ['17-49', '17-50', '15-20', '15-22', 'USSF-366'])
    facts.to_csv(out/'captured_mission_status_facts.csv', index=False)
    if args.leads is not None:
        leads = json.loads(args.leads.read_text())
        write_json(out/'source_lead_review.json', leads)
        calendar_lead_review(leads,members,points).to_csv(out/'conditional_calendar_lead_review.csv',index=False)
    summary = dict(status='completed_with_research_gaps', fixed_cases=members.case_id.nunique(),
        fixed_memberships=len(members), distinct_candidate_journeys=members.flight_key.nunique(),
        hit_memberships=int(summaries.accepted_component_link_hits.gt(0).sum()),
        distinct_candidate_journeys_with_hits=distinct.flight_key.nunique() if len(distinct) else 0,
        distinct_component_passage_brackets=len(distinct), iff_header_sources=len(headers),
        iff_versions=sorted(set(r['iff_version'] for r in headers)), captured_mission_status_facts=len(facts),
        original_controls_changed=False, actual_activation_release_obtained=False,
        source_accuracy_calibrated=False, exact_crossing_times_estimated=False,
        complete_component_coverage=False, causal_effect_estimated=False)
    write_json(out/'summary.json', summary)
    write_json(out/'provenance.json', dict(inputs=[identity(p) for p in inputs],
        advisory_text_inputs=checked, implementation=[identity(Path(__file__)),
            identity(Path(__file__).with_name('memo_tracks.py')),
            identity(Path(__file__).with_name('published_window_analysis.py'))],
        raw_identity_basis='Path/size/mtime only; first five lines read, not a full content hash',
        no_network_access=True, request_sent=False))
    if len(distinct):
        plot_timing(out, distinct, points)
    render(out, summary, distinct, facts, root)
    print(json.dumps(summary, indent=2))
    return summary


def plot_timing(out, distinct, points):
    """Plot published component validity bars alongside observed coastal segments and intersecting brackets."""
    import matplotlib.pyplot as plt
    import matplotlib.dates as dates
    fig, axes = plt.subplots(len(distinct), 2, figsize=(12, 2.5*len(distinct)), squeeze=False)
    for pair, (_, r) in zip(axes, distinct.iterrows()):
        a,b=utc(r.published_start_utc),utc(r.published_end_utc)
        u,v=utc(r.request_start_utc),utc(r.request_end_utc)
        track=points[points.association_id.eq(r.association_id)&points.variant.eq(r.variant)]
        c,d=track.timestamp_utc.min(),track.timestamp_utc.max()
        for j,ax in enumerate(pair):
            ax.plot([a,b],[1,1],lw=8,color='#b8c0c8',label='Published notice validity')
            ax.plot([c,d],[.6,.6],lw=6,color='#2673a5',label='Observed coastal segment')
            ax.plot([u,v],[.2,.2],lw=7,color='#e58a27',label='Links crossing published polygon')
            ax.set_ylim(0,1.25);ax.set_yticks([])
            ax.set_xlim((a-pd.Timedelta(minutes=8),b+pd.Timedelta(minutes=8)) if j==0
                        else (c-pd.Timedelta(minutes=1),d+pd.Timedelta(minutes=1)))
            ax.xaxis.set_major_formatter(dates.DateFormatter('%H:%M'))
            ax.set_xlabel('UTC on '+a.strftime('%B %d, %Y'))
            ax.set_title(('DL427 · '+str(r.notice_id)) if j==0 else 'Coastal segment detail')
            ax.spines[['top','right','left']].set_visible(False)
    handles, labels=axes[0,0].get_legend_handles_labels()
    fig.legend(handles,labels,loc='lower center',ncol=3,fontsize=9)
    fig.suptitle('Published windows and observed passage brackets',fontsize=15)
    fig.text(.5,.91,'Actual activation/release is unknown · link brackets are not exact crossing times',ha='center',fontsize=10)
    fig.tight_layout(rect=(0,.09,1,.89))
    fig.savefig(out/'passage_timing.png',dpi=160)
    plt.close(fig)


def render(out, summary, distinct, facts, root):
    """Write the HTML summary page for timing requests, IFF header audits, and saved status wording."""
    table = distinct[['flight_key', 'notice_id', 'request_start_utc', 'request_end_utc',
                      'accepted_hit_links', 'fixed_case_memberships']].to_html(index=False) if len(distinct) else '<p>No recovered hit brackets. Coverage remains partial.</p>'
    body = '<!doctype html><meta charset="utf-8"><title>Pacific evidence follow-up</title><style>body{font:17px system-ui;max-width:1100px;margin:40px auto;padding:0 20px}table{border-collapse:collapse;font-size:14px}td,th{border:1px solid #ccc;padding:8px}a{color:#146}</style>'
    body += '<h1>What timing evidence do we need?</h1><p>All five cases, their original three controls and all 20 memberships / 16 distinct candidate journeys remain. The 223-record parent population is unchanged. These selected cases are diagnostics.</p>'
    body += '<h2>Two journeys cross recovered published polygons</h2><p>The table narrows the unsent FAA requests to accepted source-link brackets. These are conservative time brackets, not exact entry/exit times or confirmed active restrictions. Each journey appears in two comparisons; it is counted once here. Boundaries are third-party notice transcriptions and coverage is partial.</p>' + table
    if (out/'passage_timing.png').exists():
        body += '<img src="passage_timing.png" style="width:100%" alt="Published validity, measured coastal segments and polygon-crossing source-link brackets. Actual activation and release are unknown.">'
    body += '<p>Ask for original notices, component IDs, amendments and all activation/release intervals covering each bracket. A continuous release before a bracket could explain the passage, but no such record has been obtained. Published validity and a successful launch report cannot establish release.</p>'
    body += '<h2>Position accuracy remains unresolved</h2><p>Read only the first five lines of all ' + str(summary['iff_header_sources']) + ' previously audited raw files. IFF versions: ' + html.escape(', '.join(summary['iff_versions'])) + '. Producer builds and literal headers are saved. This identifies the exact format for the NASA clarification; it does not turn the 0.5 / 5.0 accuracy values into metres or uncertainty bounds.</p>'
    body += '<h2>Saved FAA status wording</h2><p>' + str(len(facts)) + ' mission-specific status lines were recovered from the existing title-screened advisory captures. The captures are not a complete advisory history. Success/completion wording does not supply component activation/release times.</p>'
    if (out/'source_lead_review.json').exists():
        body += '<h2>Missing notices and control-day timing</h2><p>No new 15-20 coastal or 15-22 component notices were recovered from the reviewed public map pages. Their absence in those pages is not evidence that airspace was open.</p><p>An official-site search excerpt places the announced USSF-366 launch window at August 15, 14:52–18:52 Pacific, conditionally August 15 21:52–August 16 01:52 UTC. AS804’s August 14 service-date control reaches the measured coast segment on August 15 about 11:27–11:42 UTC, before that lead window. The original announcement returned 403 and was not captured. This is a calendar lead only: the FAA plan, component notices and activation still need records; the control remains unapproved.</p><p><a href="source_lead_review.json">Search leads, access outcomes and remaining gaps</a> · <a href="conditional_calendar_lead_review.csv">Conditional clock check for all fixed memberships</a></p>'
    for name, label in [('all_fixed_memberships.csv','All original memberships'),('distinct_passage_requests.csv','Distinct passage requests (unsent)'),('restriction_evidence_request.json','FAA evidence request packet (unsent)'),('published_polygon_link_brackets.csv','Every accepted hit link'),('iff_source_headers.json','Literal format/producer headers'),('position_accuracy_request.json','NASA clarification (unsent)'),('captured_mission_status_facts.csv','Literal FAA status facts'),('summary.json','Summary'),('provenance.json','Sources and implementation')]:
        body += '<p><a href="' + name + '">' + label + '</a></p>'
    body += '<p><a href="' + str(root/'final/index.html') + '">Previous full five-case report</a>. No controls, tracks, distances or scientific approval flags changed.</p>'
    (out/'index.html').write_text(body)


def add_arguments(parser):
    """Register CLI arguments for the five-case evidence follow-up workflow."""
    parser.add_argument('--case', type=Path, required=True)
    parser.add_argument('--boundaries', type=Path, required=True)
    parser.add_argument('--faa-manifest', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--leads', type=Path, help='Explicit reviewed search-lead file; never operational timing evidence')


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    add_arguments(parser)
    run(parser.parse_args())
