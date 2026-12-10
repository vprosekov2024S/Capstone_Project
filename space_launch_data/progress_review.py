"""Build a memo progress dashboard and conservative airport-scope presentation audit."""
import argparse
import html
import json
from pathlib import Path

import numpy as np
import pandas as pd

from circling_analysis import circle_candidates
from memo_common import fresh_output,identity,is_true,write_json

DEFAULT_VARIANT="departure_75km_arrival_150km"


def presentation_comparisons(frame):
    """Preserve every observation; withhold incompatible/missing segment comparisons."""
    out=frame[frame.variant.eq(DEFAULT_VARIANT)].copy()
    if out.empty or out.target_id.duplicated().any():
        raise ValueError("Require one default-scope record per target")
    measured=out.fixed_membership_complete.map(is_true)
    compatible=out.within_existing_10km_endpoint_tolerance.map(is_true)
    finite=np.isfinite(pd.to_numeric(out.corridor_difference_km,errors="coerce"))
    if (measured&~finite).any() or (compatible&~measured).any():
        raise ValueError("Inconsistent measurement/endpoint evidence")
    out["presentation_status"]=np.select([~measured,~compatible],["segment_unavailable","endpoint_review_required"],default="exploratory_screen_pass")
    # Withhold displayed differences whenever controls are incomplete or endpoints fail the 10 km screen.
    out["display_segment_difference_km"]=out.corridor_difference_km.where(measured&compatible)
    out["launch_effect_verified"]=False
    return out


def episode_position(start,end,segment_start,segment_end):
    """Classify a circling interval as outside, inside, or overlapping the measured segment."""
    start,end,a,b=[pd.to_datetime(x,utc=True) for x in [start,end,segment_start,segment_end]]
    if any(pd.isna(x) for x in [start,end,a,b]):return "segment_unavailable"
    # Half-open/boundary comparison: touching endpoints count as outside the segment interior.
    if end<=a or start>=b:return "outside_segment"
    if start>=a and end<=b:return "inside_segment"
    return "partly_overlaps_segment"


def requirements():
    """Return structured status entries summarizing alignment with TM1-TM3 requirements."""
    return [
        dict(component="TM1: study question",status="Aligned; outcome unverified",done="West Coast/Vandenberg study; affected traffic and added distance remain the primary outcomes.",remaining="A defensible affected-flight count and launch-attributed distance have not been established."),
        dict(component="TM2: collection/preparation",status="Implemented; coverage partial",done="Public collection, cleaning, surveillance QC, BTS association and source provenance work together.",remaining="Actual closure timing, amendments, missing surveillance dates and broader historical coverage."),
        dict(component="TM2: exploratory analysis",status="Implemented; descriptive",done="Route maps, missingness/QC, candidate controls, component boundaries and circling/scope diagnostics.",remaining="National route-population and independent common-segment review, particularly Hawaii corridors."),
        dict(component="TM3: launch-period analysis",status="Software implemented; research unfinished",done="Route/time/aircraft matching, equal-date controls, distance differences, placebo and uncertainty code.",remaining="No group has three controls passing all current integrated evidence screens; no verified event effect."),
        dict(component="TM3: scenario simulation",status="Software implemented; real projection not run",done="Low/expected/high scenario engine, joint event draws and conditional validation support.",remaining="Eligible historical events plus documented Vandenberg launch counts and independent traffic assumptions."),
        dict(component="TM2/TM3: reporting",status="Progress reports available",done="Reproducible HTML reports, maps, source ledgers, code on private GitHub and Codex PR review setup.",remaining="Final research conclusions and sponsor deliverables; this report is a progress review."),
        dict(component="TM3: study duration",status="Below intended scope",done="July 2026 pilot covering eight Pacific launch days.",remaining="TM3 targets approximately six months, conditional on usable data. This pilot does not meet that target."),
        dict(component="TM3: time/fuel/cost",status="Conditional; not established",done="Optional calculation interfaces preserve assumptions and missingness.",remaining="Reviewed time measurements and phase/fleet-specific rates/prices before making secondary impact claims."),
    ]


def run(args):
    """Build the progress review audit CSVs, map figure, JSON summary, and HTML dashboard."""
    root=Path(__file__).resolve().parents[1]
    source=args.circling.resolve()
    paths=[source/n for n in ["summary.json","all_target_sensitivity.csv","circle_review_context.csv","corridor_scope_evidence.csv","corridor_observed_points.parquet","original_observed_points.parquet"]]
    integrated=root/"impact_modeling/pipeline_july_2026_complete_2026-11-05/summary.json"
    mechanism=root/"impact_modeling/launch_effects_review_2026-11-10/summary.json"
    memos=[Path('/home/victorprosekov/Downloads')/n for n in ['tech_memo_1_overleaf_project.zip','Tech_Memo_2_Overleaf_Project.zip','Tech_Memo_3_Overleaf_Project.pdf','Tech_Memo_3_Alan_Revision.zip']]
    out=fresh_output(args.out,[*paths,integrated,mechanism,*memos])
    results=presentation_comparisons(pd.read_csv(paths[1]))
    results.to_csv(out/"flight_comparison_review.csv",index=False)
    scopes=pd.read_csv(paths[3]);scopes=scopes[scopes.variant.eq(DEFAULT_VARIANT)].set_index('flight_id')
    clips=pd.read_parquet(paths[4]);clips=clips[clips.variant.eq(DEFAULT_VARIANT)]
    episodes=pd.read_csv(paths[2])
    episodes['position_relative_to_segment']=[episode_position(r.start_utc,r.end_utc,scopes.loc[r.flight_id,'start_utc'],scopes.loc[r.flight_id,'end_utc']) for r in episodes.itertuples()]
    counts={fid:len(circle_candidates(f)) for fid,f in clips.groupby('flight_id')}
    episodes['segment_detected_candidates']=[counts.get(fid,np.nan) for fid in episodes.flight_id]
    episodes['cause_verified']=False
    episodes.to_csv(out/"airport_circling_audit.csv",index=False)
    plot_example(out,results,clips,episodes,pd.read_parquet(paths[5]),root)
    s=json.loads(paths[0].read_text());pipeline=json.loads(integrated.read_text());m=json.loads(mechanism.read_text())
    data=dict(report_date=args.date,requirements=requirements(),circling=s,integrated=pipeline,mechanism=m,
        presentation_status_counts=results.presentation_status.value_counts().to_dict(),
        episode_position_counts=episodes.position_relative_to_segment.value_counts().to_dict(),
        measured_default_scopes=len(counts),remaining_default_segment_circle_candidates=sum(counts.values()),
        original_source_tracks_modified=False,scientific_flags_promoted=False,
        interpretation="A screen-passing segment is exploratory, not a verified launch effect. No circle cause is established.")
    write_json(out/"progress.json",data)
    write_json(out/"provenance.json",dict(inputs=[identity(p) for p in [*paths,integrated,mechanism,*memos]],implementation=identity(Path(__file__)),
        memo_basis="TM1 and revised TM2 main.tex; original TM3 PDF selected-strategy sections; Alan-revision main.tex checked for consistent selected methods. Course specifications and ethics memos were not audited.",
        measurement_basis="Reuses November 11 gate sensitivity without retuning gates, deleting observations or changing source distances."))
    write_html(out,data,results,episodes)
    print(json.dumps(dict(report=str(out/'index.html'),statuses=data['presentation_status_counts'],episodes=data['episode_position_counts'],remaining_segment_circle_candidates=data['remaining_default_segment_circle_candidates']),indent=2))
    return data


def plot_example(out,results,clips,episodes,original,root):
    """Plot the SKW6330 airport-area circling and fixed-segment comparison map."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    from plot_footprint_flights import accepted_links,land_layer
    row=results[results.flight_key.eq('2026-07-21|OO|6330|LAX|SFO|0922')].iloc[0]
    old=pd.read_csv(root/'impact_modeling/launch_effects_review_2026-11-10/flight_memberships.csv')
    peers=old[old.case_id.eq(row.case_id)&old.role.eq('control')&old.aircraft_type.eq(row.aircraft_type)&old.pacific_hour.eq(row.pacific_hour)]
    ids=[row.flight_id,*peers.flight_id.tolist()]
    fig,ax=plt.subplots(figsize=(8.6,6.5),layout='constrained')
    land_layer(ax,json.loads((root/'output/figures/west_coast_routes/source/ne_50m_land.geojson').read_text()),(-123.1,-118,33.5,38))
    for fid in ids:
        f=original[original.flight_id.eq(fid)]
        ax.add_collection(LineCollection(accepted_links(f),colors='#8c989f',linewidths=.9,alpha=.6))
        q=clips[clips.flight_id.eq(fid)]
        color='#118578' if fid==row.flight_id else '#386baf'
        ax.add_collection(LineCollection(accepted_links(q),colors=color,linewidths=2,alpha=.9))
        for e in episodes[episodes.flight_id.eq(fid)].itertuples():
            ftime=pd.to_datetime(f.timestamp_utc,utc=True)
            part=f[(ftime>=pd.to_datetime(e.start_utc,utc=True))&(ftime<=pd.to_datetime(e.end_utc,utc=True))]
            ax.add_collection(LineCollection(accepted_links(part),colors='#d47e21',linewidths=2.4))
    ax.set_title('Airport-area routing separated from the measured segment\nSKW6330: July 21 target and July 7 / 14 / 28 comparisons',loc='left',fontsize=12)
    from matplotlib.lines import Line2D
    ax.legend(handles=[Line2D([0],[0],color=c,lw=2,label=l) for c,l in [('#8c989f','Original observed path'),('#118578','Target segment'),('#386baf','Comparison segments'),('#d47e21','Detected circling interval; cause unknown')]],fontsize=8,loc='lower left')
    fig.savefig(out/'airport_scope_map.png',dpi=170);plt.close(fig)


def write_html(out,data,rows,episodes):
    """Write the searchable HTML progress review dashboard and comparison table."""
    esc=html.escape
    parts=["<h1>Space Launch Impacts: progress review</h1>",f"<p>As of {esc(data['report_date'])} | TM1, revised TM2 and TM3 | July 2026 pilot</p>",
        "<div class='notice'><b>The implementation follows the selected memo methods. The research is unfinished.</b> Published-window comparisons are available; no verified launch effect, causal affected-flight count or forecast has been established.</div>",
        "<h2>Memo alignment</h2><p>TM1 defines the problem. TM2 supplies five components. TM3 selects launch-period analysis and scenario simulation; alternative methods discussed there are not all implementation requirements. Circling/scope review supports comparison validity. Roughly six months of usable data were intended; current analysis is a July-only pilot.</p>",
        pd.DataFrame(data['requirements']).to_html(index=False,border=0),
        "<h2>Airport-circling correction in this report</h2><p>Use the same rule on every target and control: first exit from 75 km around departure to first entry into 150 km around arrival. Preserve all turns inside the segment. These exploratory radii are measurement boundaries, not restriction zones.</p>",
        "<p><b>Presentation fixed:</b> retain all 39 targets, but withhold a displayed segment difference unless every original control is available and the existing 10 km endpoint screen passes. This leaves 15 exploratory screen passes, 23 endpoint-review cases and 1 unavailable comparison. A pass does not constitute scientific approval.</p>",
        "<img src='airport_scope_map.png' alt='Original trajectories and common-rule observed segments'>",
        f"<p>Five detected intervals lie entirely outside the default segment; two partly overlap it. Re-running the same detector on all {data['measured_default_scopes']} measurable default segments finds {data['remaining_default_segment_circle_candidates']} qualifying closed-turn candidates. This does not establish that all vectoring is gone or that any turn was unrelated to a launch.</p>",
        "<div class='notice'>SKW6330's original difference was -118.6 km. Its geometric-segment sensitivity was -11.9 km, but crossing endpoints fail the comparability screen. This report withholds that number from the displayed comparison result. Neither is a verified launch-caused saving; excluded travel includes more than circling.</div>",
        "<h2>Seven detected intervals</h2>",episodes[['callsign','role','start_utc','duration_min','position_relative_to_segment','segment_detected_candidates']].to_html(index=False,border=0,float_format=lambda x:f'{x:.2f}'),
        "<h2>Current evidence and software</h2><ul><li>124,484 public flight records; 7,417 weather observations; 6,350 candidate scopes across 104 routes; 1,424 draft flight/window rows. These are different populations and are not added together.</li><li>Eight launch days; 42 published component/time blocks. Actual activation, release and complete amendments remain unverified.</li><li>Integrated comparison audit: 49 groups / 172 pairs; no group has three controls passing all available evidence screens.</li><li>28 descriptive route/window comparisons across 20 routes. Original 39 target and 128 comparison journeys retained; the geographic export is not a complete affected-flight population.</li><li>Historical, placebo, uncertainty and scenario software exists. Real verified effect and forecast inputs remain ineligible.</li><li>Private GitHub repository and Codex team-PR reviews are set up. Generated outputs and datasets remain local.</li></ul>",
        "<h2>Next work and acceptance criteria</h2><ol><li>Review the seven circling intervals against traffic, runway, weather and available ATC evidence. Keep causes unknown until supported.</li><li>Resolve segment-crossing compatibility without choosing gates to obtain a preferred sign.</li><li>Start a common-segment feasibility case for LAX-HNL around July 13, selected by baseline interaction and three candidate dates. Require continuous accepted links and consistent gates; never fill oceanic gaps. Audit the national route population.</li><li>Review external factors and actual closure evidence; retain at least three distinct supported control windows across event strata.</li><li>Run supported historical estimates, placebos and uncertainty, then documented launch/traffic scenarios. Broaden beyond July if coverage permits.</li></ol>",
        "<h2>All 39 target flights</h2><p>The raw sensitivity remains downloadable for transparency; blank displayed differences mean unavailable or incompatible, not zero.</p><label>Filter flights <input id='q' placeholder='Route, callsign or status'></label>",
        rows[['date','callsign','origin','destination','presentation_status','display_segment_difference_km']].to_html(index=False,border=0,table_id='flights',na_rep='withheld',float_format=lambda x:f'{x:+.2f}'),
        "<h2>Downloads and reproducibility</h2><p><a href='flight_comparison_review.csv'>All comparisons and presentation decisions</a> | <a href='airport_circling_audit.csv'>Episode audit</a> | <a href='progress.json'>Progress data</a> | <a href='provenance.json'>Memo and analysis source identities</a></p>",
        "<p>Research artifacts: ../circling_review_2026-11-11/index.html; ../launch_effects_review_2026-11-10/index.html; ../pipeline_july_2026_complete_2026-11-05/index.html. See source paths and hashes in provenance.json. This report does not authenticate FAA records or reevaluate course/ethics deliverables.</p>"]
    css="body{font:16px/1.6 system-ui;max-width:1250px;margin:36px auto;padding:0 24px;color:#203b4a}h1,h2{color:#164f67}.notice{background:#fff1dc;border-left:5px solid #cf8a32;padding:16px}table{border-collapse:collapse;display:block;overflow-x:auto;font-size:13px}th,td{padding:10px;border-bottom:1px solid #ccd7dc;text-align:left;min-width:100px}img{max-width:850px;width:100%}input{padding:8px}a{color:#145a84}"
    js="document.getElementById('q').addEventListener('input',e=>{for(const r of document.querySelectorAll('#flights tbody tr'))r.hidden=!r.textContent.toLowerCase().includes(e.target.value.toLowerCase())})"
    (out/'index.html').write_text("<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'><title>Project progress review</title><style>"+css+"</style>"+''.join(parts)+"<script>"+js+"</script>")


def add_arguments(p):
    """Register CLI arguments for the progress review command."""
    root=Path(__file__).resolve().parents[1]
    p.add_argument('--circling',type=Path,default=root/'impact_modeling/circling_review_2026-11-11')
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--date',default='2026-11-16')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);add_arguments(p);run(p.parse_args())
