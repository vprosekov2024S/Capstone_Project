# Three-month Pacific route study

## Latest five-case evidence review

See `FIVE_CASE_VALIDATION.md` and
`../impact_modeling/pacific_five_case_validation_2026-11-30/final/index.html`.
All five primary cases and original controls remain. Two DL427 control memberships
overlap other missions' published plans; four Area-A hit memberships represent
two candidate journeys reused across cases, not four affected flights. Partial
archived recovery now has 28 transcriptions / 52 component-time blocks for three
missions, superseding the earlier zero-boundary snapshot below. Authentication,
complete footprints/amendments, actual activation/release and calibrated position
accuracy remain unverified. Wind-model and limited weather-archive context add no
scientific approval. All five remain unvalidated; the suite passes 333 tests.

## Latest four-part follow-up

See `EXPANDED_PACIFIC_REVIEW.md` and
`../impact_modeling/pacific_lax_clock_review_2026-11-30/index.html`.
Flight matching, coastal measurement, public FAA planning-source review and
fixed-control comparisons have run. There are 4,210 candidate identity-supported
reporting journeys and 3,111 measurable primary coastal candidates. The LAX-
endpoint planning-clock sensitivity retains 223 primary target/window records:
five pass distance/endpoint screens and one passes the exploratory surface-pattern
screen. These are not verified launch effects. All earlier population rows,
source alternatives and the original departure-clock analysis remain. Fourteen
missions have named published planning intervals; USSF-366 planning, component
boundaries/times and actual activation/release remain unresolved. The suite now
passes 310 tests.

## Authenticated preparation completed

The completed full run is
`../impact_modeling/two_month_authenticated_full_2026-11-30/index.html`.
It finished with exit code 0 and `completed_with_research_gaps`. Acquisition,
cleaning and conservative Pacific candidate export finished for both new months:

| Month | Available / requested IFF source days | Candidate points | Candidate source-scope headers | Received plan messages |
| --- | ---: | ---: | ---: | ---: |
| June | 29 / 30 | 3,648,594 | 4,122 | 72,602 |
| August | 31 / 31 | 3,739,630 | 3,878 | 75,809 |

June 1 returned an empty ZIP; availability remains unknown. All 60 available
imports passed schema/size/population-signature and sampled literal-row checks
(960 sampled points). Cleaning removed 110 June and 116 August exact duplicate
plan-message rows, quarantined none, and removed no track points. Source jumps
and later blocks are preserved. These are source-scope candidates, not unique
physical flights or verified current clearances. This completes data preparation,
not physical-flight or launch-effect approval. `VALIDATION.json`, `import_checks/`
and `test_results.log` preserve the checks in the completed run.

Whole-source continuity diagnostics retain the 120-second/750-knot rules:
June has 1,400 contiguous and 2,722 rejected source scopes; August has 1,250
contiguous and 2,628 rejected scopes. No invalid point rows were found. These
counts do not certify whole-airborne coverage or physical identities. See
`../impact_modeling/june_full_qc_2026-11-30/measurement_summary.json` and
`../impact_modeling/august_full_qc_2026-11-30/measurement_summary.json`. Rejected
links remain rejected; the exported points were not repaired or removed by this
diagnostic, and valid-segment sums are not flight-distance corrections.

The user-provided NASA session was passed transiently into the job's environment;
it was not saved in project files, logs or Git, and the bootstrap unset it when
the job exited. Downloads were sequential, with four local
import workers. All national raw files and headers remain. An optional conservative
Pacific prefilter avoids writing unrelated position/plan rows; the resulting point
tables are not unfiltered national-position datasets. The test compares this path
with a full import followed by the same selector, including jumps and later blocks.
Population/selector signatures prevent reuse for changed or national requests.
That preparation-stage suite passed 285 tests. A complete code/config snapshot accompanies
the full run. Earlier sample attempts were interrupted for this tested efficiency
change; their raw sources/partial attempts are retained. Full acquisition reuses
their raw download manifests rather than moving or relabelling parsed evidence.

All eight sample days were downloaded, cleaned and filtered first: 987,709 points
in 1,067 candidate source scopes, with 256 literal source-point checks passing.
This sample did not change the population, establish comparable controls, or
approve a launch effect. It justified proceeding with the requested collection.

Public mission pages for 15 June/August launches are captured in
`../impact_modeling/expanded_notice_sources_2026-11-30/`. No matching CARF text/time
blocks were recovered. Three undated embedded map shapes on one August page remain
unverified leads; one is a marine warning, not airspace. They are not used as model
windows. Original notice geometry, independent time blocks and actual activation/
release remain in the unsent evidence-request ledger, alongside the June 1 gap.

## Two additional months: June and August

The user explicitly requested both additional months on November 30. The working
period remains June–August 2026, three months total. The earlier public-only
preparation report is `../impact_modeling/two_month_pipeline_2026-11-30/index.html`;
the authenticated continuation at the top supersedes its acquisition status.
The earlier readiness report below remains a launch-calendar/source snapshot.

| New month | Collected public reporting rows | Cleaned LAX/Hawaii candidate reporting rows | Airport observations |
| --- | ---: | ---: | ---: |
| June | 46,304 | 2,286 | 4,315 |
| August | 45,820 | 2,042 | 4,454 |

Public reporting rows involve at least one of LAX/HNL/OGG/KOA/LIH/ITO and are not
counts of affected flights. Candidates include both directions for LAX with all
five Hawaii airports, cancelled/diverted rows, and missingness. The present BTS
files contain eight of those ten directed routes; lack of an ITO reporting row
is not a statement about all actual service or launch effects.

The new public runs use the provider-verified PHNL/PHOG/PHKO/PHLI/PHTO IEM IDs.
All 180 June and 186 August station-days have observations. Earlier responses
that only covered LAX/PHNL remain saved and are superseded for this six-airport
collection. Request-specific raw-cache identities preserve the old responses.
Cleaning completed for all available public tables, with no rows quarantined or
exact duplicates removed in these two runs. En-route weather review remains open.

At that earlier public-only snapshot, both new Sherlock months were missing.
The intent to restore a NASA session was not evidence that credentials were
available. That run correctly marked acquisition blocked and track rows unknown,
while completing public cleaning and preparing the candidate populations.
Read the authenticated continuation above for the current source-day coverage;
do not treat this historical snapshot as its status.
There is no June/August restriction or verified impact estimate yet.

### Resume acquisition, cleaning and route export

The code reads environment credentials only; a browser login alone does not set
those variables. If the session is exported in another terminal, run the commands
from that same terminal. Never paste credentials in chat or put them in config.

For a fresh acquisition, first check small national IFF samples in an independent
sample source root (the current run has already completed this check):

```bash
MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py prepare-pacific-months \
  --config space_launch_data/pipeline_configs/june_august_prepare.json \
  --scope sample --download-sherlock \
  --out impact_modeling/two_month_track_sample_next
```

June requests June 8/15/22/29. August requests August 1/8/15/22: four consecutive
Saturdays including the daytime August 8 mission. August 15 and 22 also have
completed launches at other clocks and remain context-review candidates, not
approved controls. The sample checks source coverage and does not establish a
launch-time cohort. Check track continuity, source jumps and missingness before
committing the larger download; never choose the expansion by distance signs.

The completed full-month preparation used the following command; add `--resume`
only when deliberately continuing the same saved run with an authorized session:

```bash
MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py prepare-pacific-months \
  --config space_launch_data/pipeline_configs/june_august_prepare.json \
  --scope full --download-sherlock --import-workers 4 \
  --out impact_modeling/two_month_authenticated_full_2026-11-30
```

This requests IFF for every June/August source day. IFF supplies headers, observed
positions and received flight-plan messages; RD/EV are not required by this
preparation. Every stage uses saved input/code/runtime identities; changed sources
create new attempts. Sample manifests cannot replace full-month manifests. Missing
authentication does not launch an empty scientific model or erase public progress.

The national filter keeps whole candidate source scopes using listed/estimated
LAX/Hawaii endpoints or a month-wide BTS carrier/flight-number hint. This deliberately
overincludes; it is not a physical-flight association or approved cohort. All source
points, conflicting metadata, flagged jumps and later blocks remain. No proximity
screen, distance-based selection, stitching, or gap repair is applied. Primary
measurement QC remains 120 seconds/750 knots; exported points still need that QC.

Month boundaries need separate evidence too: retain/reuse July 1 and July 31 sources
and acquire May 31 / September 1 context as needed for cross-fileset journeys. A
downloaded source-day list does not certify complete Pacific-day or airborne
coverage. The new monthly export currently reports fileset coverage, not resolved
cross-month physical journeys. August 1 sources can also support the July 31 UTC
boundary follow-up; they do not retroactively make the old July run complete.

The earlier public-only suite passed **281 tests**, including credential-missing continuation,
source-change resume invalidation, Hawaii station IDs, missing track populations,
unbridged later blocks and conservative route/identity handling.

## Earlier November 30 readiness snapshot

Collect **June next**, then August, retaining the June–August candidate period.
A fresh Launch Library 2 query covers June 1 through September 30 in California
time. Completed provider-status records give 8 distinct Pacific launch days in
June, 8 in July, 7 in August and 6 in September. These are catalog NET dates, not
independently verified liftoff or restriction activity. The August 1 UTC mission
is July 31 Pacific, already counted in July; it is not an additional August event.
September was checked for context and is not added to the three-month scope.

Readiness report:
`../impact_modeling/timeframe_expansion_2026-11-30_ready/index.html`.
The earlier same-day `timeframe_expansion_2026-11-30` and `_complete` directories
are development drafts; use `_ready`, which records the actual track attempt.

Public June collection completed: 42,007 reporting rows involving LAX or HNL,
including 561 LAX→HNL completed/nondiverted reporting rows with no duplicate
schedule keys. Physical identity still requires track association. The 1,437
IEM airport observations cover all 60 requested station-days. This is airport
weather availability, not en-route comparability. May/July BTS boundary records
are retained; raw files and prior July outputs are unchanged.

The first continuity sample is June 15 (Starlink 17-54), with June 8/22/29 peers.
It is selected before distance inspection by: at least three same-weekday dates
without a completed catalog launch, daytime NET, then number of such dates,
then earlier event date. Three nearest peers are requested; equal-distance ties
prefer the later date. All other weekday peers remain in the ledger, including
June 1. A same-day launch is calendar context, not an automatic exclusion or
proof of exposure. The NET ±3-hour clock is only a source-availability sample,
not a published restriction window, approved cohort or intended-passage anchor.

The bounded IFF request for June 8/15/22/29 stopped before network access because
neither SHERLOCK_COOKIE nor SHERLOCK_TOKEN is present. Its saved report is
`sherlock_expansion_sample_2026-11-30/2026-06/month_report.json`.
At that readiness snapshot, no June track continuity, new boundaries, activation/
release, launch-distance effect or forecast had been established. With an authorized local environment
session, resume this exact noninteractive sample before a full-month download:

```bash
.venv/bin/python space_launch_data/download_month.py --month 2026-06 \
  --days 8 15 22 29 --products IFF --csv-days --non-interactive \
  --workers 1 --arrow-threads 2 \
  --out space_launch_data/sherlock_expansion_sample_2026-11-30
```

Never paste session credentials into chat, source code, configuration or logs.

## Scope and original route plan

User decision, November 17, 2026: keep the study to three months and focus on
Pacific LAX-Hawaii flights. The earlier approximately six-month memo target is
reference context; the user's selected working scope is three months.
June-August 2026 is the candidate period, subject to checking source coverage.
At the November 17 snapshot, only July had the prepared flight/restriction study.
The August BTS boundary file alone was not an August flight-track or restriction
collection. The authenticated expansion above supersedes the track inventory;
new-month restriction evidence still requires review.

## What establishing routes means

Use recorded flight-plan messages and historically dated navigation data to
describe planned corridors. Review candidate comparison dates independently of
whether a flight looks shorter or longer. Flight plans and route updates do not
prove the route actually flown, a current clearance, an undisturbed normal route,
or a launch-driven diversion. Keep missing text and ambiguous fixes visible.

Use accepted observed tracks to measure actual distance over comparable coastal
sections. Retain the current 75 km LAX start and 120W/121W/122W exploratory ends
until independent passage/endpoint review supports a change. Planned paths do
not connect across a rejected observation or supply missing oceanic distance.
The source jumps, late valid blocks and original raw tracks remain unchanged.

## Existing July evidence

`../impact_modeling/route_inventory_three_month_scope_2026-11-17/index.html`
organizes the existing route records; it is not a new source acquisition.
The raw plan audit has 272 messages for all sixteen selected journeys.
Before the published study-clock start, thirteen have recorded route text.
Before derived takeoff, all sixteen have older text, but every journey also has
a newer message with unavailable route text. Those older plans cannot be
described as verified current clearances.

The existing dated-navigation report maps only supported direct/airway portions:
32 snapshots, 165 partial legs. Procedures, ambiguous identifiers and misdated
members remain unconnected. The current common-anchor screen finds no shared
resolved coastal token across all three matched comparison dates for any target.
Thus a single normal route is not yet established for these flights.

## Next acquisition and review

1. Continue from the completed June/August exports and validation above; do not
   repeat the initial sample or full acquisition. Resolve the June 1 source gap
   and cross-month tails, and obtain original restriction-notice/time-block
   evidence. A complete requested source-day list alone does not certify flights.
2. Associate source scopes to the retained monthly reporting populations and
   extend dated navigation and received-plan review to these months. Preserve
   ambiguous identities. Keep the same directed route, aircraft/time strata and
   at least three independent candidate comparison dates per launch analysis.
3. Review corridor/passage compatibility, actual component timing, weather,
   traffic context and flight/source identity. Do not select a corridor using
   shorter/longer outcomes or drop missing controls.
4. Report planned-route patterns and measured coastal-distance comparisons
   separately. Promote historical effects and future scenarios only when their
   evidence contracts pass. The scope change supplies no scientific approval.
