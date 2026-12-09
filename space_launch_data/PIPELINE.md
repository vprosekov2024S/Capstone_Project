# Complete data and analysis pipeline

## Native-date weather and traffic comparison

Latest: `../impact_modeling/pacific_weather_traffic_2026-12-01/review/index.html`;
method/reproduction: `WEATHER_TRAFFIC_REVIEW.md`.
`pipeline.py pacific-weather-traffic` reuses the original case-study membership,
cached model payloads, weather polygons and FAA captures. It samples accepted
observed anchors and the original fixed grid, preserves all fixed dates/missing
peers, and separates actual passage context from assigned-slot context. Optional
`--collect-missing` requests only missing public GFS byte ranges. Six of14 cases
have complete model contrasts; none is scientifically approved. All403 tests pass.

## Dated case-study maps and timelines

Latest: `../impact_modeling/pacific_case_studies_2026-12-01/final/index.html`;
reproduction: `CASE_STUDIES.md`. `pipeline.py pacific-case-studies` uses the full
distinct published-crossing request inventory, original case/control ledgers and
accepted coastal clips to produce14 dated case pages. It retains missing fixed
peer dates, every independent target component clock, remote footprint pieces and
native control dates. These are descriptive source illustrations, not active
encounter or affected-flight claims. Original results and the parent223 population
remain unchanged. Current suite:386 passing tests; all28 figures visually checked.

Analysis command registration/dispatch is centralized in `pipeline_commands.py`.
Global help does not import unrelated analyses. `plan`/`run`, evidence gates,
resume identity checks and the21 established analysis handlers are preserved.
See `CODEBASE.md` for entry points, module groups and cleanup validation.

## Endpoint and recorded-route review

Latest: `../impact_modeling/pacific_endpoint_review_2026-12-01/final/index.html`;
method/reproduction: `ENDPOINT_REVIEW.md`. `pipeline.py pacific-endpoint-review`
diagnoses all59 original endpoint failures, reads exact selected-source cleaned
plan tables with strict pre-cutoff snapshots, and tests prior-declared120W–121W
common-section feasibility across all223 primary records. All59 still fail the
offshore endpoint screen; no additional comparison is approved. No complete case
has captured usable pre-off route text. Source/plan missingness, fixed dates and
original results remain intact. The report includes unsent FAA/NASA/route-history
requests. No raw scans, network calls, gate tuning or scientific promotion occur.
Current full suite:372 passing tests.

## Full primary-cohort evidence audit

Latest: `../impact_modeling/pacific_cohort_evidence_2026-12-01/final/index.html`;
method and command: `COHORT_EVIDENCE_AUDIT.md`. The new explicit
`pipeline.py pacific-cohort-evidence` stage retains all 223 primary target records,
669 original control-date slots and 880 window memberships. It reproduces original
statuses/numerical results, audits selected observed clips and existing weather/
published-component availability, and writes an evidence request for every target.
Fourteen distinct candidate journeys have accepted links crossing recovered
published polygons/validity; they are not verified active encounters or affected
flights. No downloads, raw surveillance scans, track corrections, control
replacements or scientific approvals occur. Current full suite: 358 passing tests.

## Precise published-polygon timing follow-up

Latest: `../impact_modeling/pacific_evidence_followup_2026-12-01/review/index.html`.
`pipeline.py pacific-evidence-followup` reuses the fixed five-case membership,
accepted coastal clips, parsed published component blocks and existing FAA
captures. It creates source-link passage brackets, deduplicated unsent FAA
requests, a literal source-format header audit and an unsent NASA clarification.
Optional `--leads` preserves reviewed search excerpts and conditional calendar
conversion separately from operational timing records. It performs no downloads
or scientific promotion. Exact reproduction is in `FIVE_CASE_VALIDATION.md`.
Current suite: 345 tests passing. Activation/release, calibrated accuracy and
missing coastal component records remain unresolved.

## Five-case evidence validation

Latest: `../impact_modeling/pacific_five_case_validation_2026-11-30/final/index.html`;
method/reproduction: `FIVE_CASE_VALIDATION.md`. New explicit stages:
`prepare-pacific-case-validation`, `recover-pacific-archived-notices` and
`validate-pacific-cases`. `pacific_case_sources.py` captures bounded GFS and archived
weather products; `pacific_raw_accuracy.py` audits exact raw gate observations.
These reuse the completed matching/measurement outputs and preserve all controls.
They do not rerun an empty impact model or promote scientific review fields.

The five-case review reproduces original distances, identifies two DL427 control
memberships overlapping other published launch plans, and recovers 28 archived
source transcriptions / 52 component-time blocks for three missions. Source
authentication, complete footprints/history, actual activation/release, calibrated
position accuracy and complete weather/traffic comparability remain unresolved.
Four published-block hit memberships are two candidate journeys reused across
cases, not four affected flights. All five comparisons remain unvalidated.
The current suite passes 333 tests; three figures were visually inspected.

## Expanded flight and comparison review

Latest four-part report:
`../impact_modeling/pacific_lax_clock_review_2026-11-30/index.html`.
See `EXPANDED_PACIFIC_REVIEW.md` for reproduction and limitations.
`pacific_review_sources.py` captures public FAA planning/context records;
`pipeline.py expanded-pacific-review` matches new-month candidates, measures both
coastal directions and preserves the original departure-clock comparisons;
`pipeline.py pacific-lax-clock-review` adds a separately declared scheduled LAX
endpoint-clock sensitivity, revisions, surface weather, population retention,
traffic-program context and circling follow-ups. These stages reuse completed
local preparation; do not download the national archives again.

There are 4,210 candidate identity-supported journeys / 3,111 measurable primary
coastal candidates among 4,328 reporting rows. Fourteen missions have published
FAA planning clocks; no new component geometries or actual activation/release
records were recovered. Five of 223 primary target/window records pass distance
screens, and one passes the exploratory surface-pattern screen. All scientific
approvals remain false. The current suite passes 310 tests.

## June and August preparation

`prepare-pacific-months` acquires/imports, cleans and filters the two additional
months using `pipeline_configs/june_august_prepare.json`. The latest completed
run is `../impact_modeling/two_month_authenticated_full_2026-11-30/index.html`:
June has 29/30 requested IFF source days and August has 31/31. June 1 returned an
empty archive and remains unknown. Both months were cleaned and filtered:
3,648,594 / 3,739,630 candidate track points and 2,286 / 2,042 public reporting
rows. The process exited 0 with `completed_with_research_gaps`. The earlier
`two_month_pipeline_2026-11-30` report is a pre-authentication snapshot, superseded
for acquisition status. See `THREE_MONTH_ROUTE_PLAN.md` for commands, source paths,
counts, partial-weather supersession and boundary-tail limitations.

The `filter-pacific-routes` follow-up exports all candidate source observations,
including later blocks, using national endpoint/callsign candidates rather than
a geographic screen. This is conservative data preparation, not a physical-flight
association or scientific approval. It neither bridges rejected links nor relaxes
the unchanged 120-second/750-knot measurement QC. Missing sources are explicit.
All 60 available daily imports passed size/schema/selection-signature and sampled
raw-point checks (960 points); that preparation-stage suite passed 285 tests. The
completed run includes `VALIDATION.json`, `import_checks/` and `test_results.log`.
Large raw source identities remain metadata-based, not full-content hashes.
All national raw archives and headers remain; the optional importer prefilter
writes position/plan rows for conservative Pacific candidates only, so these
point tables must not be called unfiltered national data. Downloads were
sequential, with four local import workers. Credentials were transient and the
job exited without saving them. No scientific review fields were promoted.

Earlier November 30 readiness: June was selected next (8 completed catalog Pacific
launch days, versus August 7). Its public collection preceded an authenticated
sample and the completed full run above. The readiness report remains a source/
calendar snapshot: `../impact_modeling/timeframe_expansion_2026-11-30_ready/index.html`.

```bash
.venv/bin/python space_launch_data/pipeline.py expansion-readiness \
  --launch-run CAPTURED_LAUNCH_COLLECTION_RUN \
  --collection-run JUNE_FLIGHT_WEATHER_COLLECTION_RUN \
  --track-report space_launch_data/sherlock_expansion_sample_2026-11-30/2026-06/month_report.json \
  --month 2026-06 --out NEW_READINESS_DIRECTORY
```

Use the two exact collection-run paths recorded in the report's `provenance.json`;
the capitalized values above are placeholders. This explicit follow-up audits
captured sources. It does not download or approve tracks, restriction times or
distance effects. Counts deduplicate catalog identities and use Pacific dates;
an incomplete calendar remains unknown. That earlier snapshot passed 268 tests.

Latest two-flight case study:
`../impact_modeling/two_flight_cases_2026-11-17/index.html`.
See `TWO_FLIGHT_CASE_STUDY.md` for source acquisition, source-position comparisons,
literal route chronology and the unknown component-release evidence.

```bash
MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py two-flight-case-study \
  --out impact_modeling/two_flight_cases_next_run
```

This explicit follow-up reuses captured sources, preserves the original 16-flight
cohort/three dates and never repairs tracks or approves scientific flags.
The two illustrated flights were selected after published-area overlaps; this is
not an effect-estimation population. Public ADS-B collection is a separate bounded
command, documented in the case-study note. Current full suite: 259 passing tests;
lower counts describe earlier completed runs.

Latest four-part follow-up:
`../impact_modeling/coastal_study_2026-11-17/index.html`.
`COASTAL_FOUR_PART_REVIEW.md` documents the dated route maps, rejected-link
corroboration search, weather/ATCSCC context and fixed-control distance checks.

```bash
MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py coastal-study-review \
  --out impact_modeling/coastal_four_part_next_run
```

Add `--collect` to fetch fresh public reference snapshots into that new output.
This reuses the prepared national cohort; it does not retrieve new authenticated
surveillance or promote evidence flags. The updated requirements include ecCodes
for bounded GRIB decoding. This remains an explicit follow-up to `run`.
Latest active suite: 241 passing tests; lower counts below describe earlier runs.

Latest recorded-plan follow-up:
`../impact_modeling/coastal_plan_routes_2026-11-16_complete/index.html`.
See `PLAN_ROUTE_REVIEW.md` for the reproducible `plan-route-review` command.
It audits recorded route-message text, source round-trips and UTC cutoffs for the
same 16 national coastal journeys, retaining missing messages and fixed peers.
It does not infer a no-launch route, map undated navigation fixes, repair tracks
or change scientific review flags. It remains an explicit follow-up to `run`.
That recorded-plan stage passed 216 tests; the current count is at the top.

Latest source/weather follow-up:
`../impact_modeling/coastal_evidence_followup_2026-11-16_complete/index.html`.
See `COASTAL_EVIDENCE_FOLLOWUP.md` for complete commands, source identities and
limits. The new explicit subcommands are `source-jump-review` (original IFF
round-trip diagnosis) and `coastal-weather-review` (fixed-population endpoint
surface evidence). Neither is an automatic `run` stage or a track repair.
The collector's HNL-to-IEM-PHNL mapping now retrieves Honolulu weather while
retaining the provider station ID. Raw cache entries remain request-specific.
That coastal-weather stage passed 203 tests; the current count is at the top.

The latest national LAX-HNL coastal feasibility audit is
`../impact_modeling/coastal_lax_hnl_complete_2026-11-16/index.html`; see
`COASTAL_FEASIBILITY.md`. It finds eight additional study-window journey keys
outside the earlier geographic inventory and records the exact speed-rejected
links limiting common segments. Reproduce after the national-route extraction:

```bash
.venv/bin/python space_launch_data/pipeline.py coastal-feasibility \
  --run impact_modeling/pipeline_july_2026_complete_2026-11-05 \
  --pilot impact_modeling/pilot_lax_hnl_national_2026-11-16 \
  --out impact_modeling/coastal_lax_hnl_next_run
```

This is an explicit follow-up subcommand, not an automatic `run` stage. No
scientific review flag is changed. The active suite now passes 189 tests.

The latest memo-alignment/progress dashboard is
`../impact_modeling/progress_review_2026-11-16_final/index.html`; its shareable PDF
is `../output/pdf/Project_Progress_2026-11-16_final.pdf`. It retains the 39 targets
and withholds incompatible/unavailable segment comparison numbers, preserving
raw sensitivities in its audit CSV. This is a presentation/evidence screen, not
a causal correction. Reproduce the data and HTML with:

```bash
.venv/bin/python space_launch_data/pipeline.py progress-review \
  --out impact_modeling/progress_next_run
```

The PDF renderer is `progress_report_pdf.py`, using ReportLab from the bundled
PDF Python runtime. It reads the progress output via `--source` and requires a
fresh `--out` PDF path. The current active suite passes 179 tests.

The November 11 circling/scope follow-up is at
`../impact_modeling/circling_review_2026-11-11/index.html`; see `CIRCLING_REVIEW.md`.
It retains the original tracks and comparisons, detects circling candidates and
tests fixed airport-gate segments without assigning their causes. Reproduce it:

```bash
.venv/bin/python space_launch_data/pipeline.py circling-review \
  --run impact_modeling/pipeline_july_2026_complete_2026-11-05 \
  --diagnosis impact_modeling/launch_effects_review_2026-11-10 \
  --out impact_modeling/circling_next_run
```

This explicit follow-up subcommand is not an automatic `run` stage and does not
promote scientific review flags or feed diagnostic adjustments into the model.

The current numerical project result is
`../impact_modeling/published_window_project_2026-11-10/index.html`.
It contains published-window descriptive distance comparisons and observed route
maps. Run it from the existing prepared data with:

```bash
.venv/bin/python space_launch_data/pipeline.py published-analysis \
  --run impact_modeling/pipeline_july_2026_complete_2026-11-05 \
  --pilot impact_modeling/pilot_lax_sfo_national_2026-11-05 \
  --review impact_modeling/pilot_lax_sfo_evidence_2026-11-05 \
  --out impact_modeling/published_window_next_run
```

`PUBLISHED_WINDOW_ANALYSIS.md` explains the estimand, results and limitations.
This explicit subcommand runs without actual activation records; it does not
promote evidence flags or change the verified historical-model gate. It analyzes
already prepared inputs rather than claiming new collection.

To investigate where those differences occur and incorporate captured ATCSCC
context, run:

```bash
.venv/bin/python space_launch_data/pipeline.py diagnose-routing \
  --run impact_modeling/pipeline_july_2026_complete_2026-11-05 \
  --analysis impact_modeling/published_window_project_2026-11-10 \
  --out impact_modeling/launch_effects_next_run
```

The latest diagnosis is `../impact_modeling/launch_effects_review_2026-11-10/index.html`;
see `LAUNCH_EFFECTS_REVIEW.md`. It adds baseline interaction screening of reliable
partial tracks, selects overwater corridors by baseline coverage and preserves
mission-plan/component timing differences. No activation or review flag is promoted.

Run the whole configured workflow from the project root with one command:

```bash
.venv/bin/python space_launch_data/pipeline.py run \
  --config space_launch_data/pipeline_configs/july_collect.json \
  --out impact_modeling/pipeline_next_run
```

The completed November 5 run is at
`../impact_modeling/pipeline_july_2026_complete_2026-11-05/index.html`.
It gathered public data, cleaned the public tables, reused validated available
Sherlock tracks, rebuilt archived published restrictions, prepared and reviewed
candidate observations, and produced a unified report.

The next national-route pilot is documented in `PILOT_REVIEW.md`. Its reproducible
follow-up commands extract LAX → SFO candidates from national surveillance without
the geographic export screen, then select and review common control periods.
The latest report is
`../impact_modeling/pilot_lax_sfo_evidence_2026-11-05/index.html`.
This follow-up is not yet wired as an automatic unified-runner stage. It selected
July 21 for further evidence work; verified impact analysis remains ineligible.

## What runs

| Stage | Work |
| --- | --- |
| Public collection | Launch Library launch records, BTS flights and boundary months, IEM airport weather; optional existing collector sources |
| Track collection | Existing Sherlock source inventory, or authorized noninteractive IFF downloading using an environment session |
| Cleaning | Normalize types, UTC timestamps and units; quarantine invalid records; remove exact duplicates using existing cleaner rules |
| Restrictions | Rebuild saved July CARF notices locally, or import a supplied compatible catalog; retain source polygons and component time blocks |
| Route selection | Reuse a validated export, or build one from cleaned observed tracks |
| Measurement/diagnosis | Existing 120-second-gap/750-knot QC, retained rejection reasons and comparable-scope diagnostics |
| Candidate cohorts | BTS association, raw-clock checks, observed airborne clipping, physical-scope deduplication and provisional flight/window membership |
| Preparation | Recompute observed distances for the populated candidate cohort |
| Comparison review | Endpoint/time/aircraft matching, common controls, surface-weather and traffic-retention checks, captured FAA evidence and remaining data requests |
| Historical model | Automatically run launch-period analysis when supplied reviewed inputs meet the research contract |
| Sensitivity | Automatically run comparison-rule sensitivity after eligible historical events exist |
| Prediction | Automatically run joint historical-event simulation when at least two projection-eligible events and sourced scenario inputs exist |
| Reporting | One `index.html`, `summary.json`, full stage state, source identities, commands, logs and linked stage reports |

The runner orchestrates the existing modules; there is one implementation of the
distance/model/simulation calculations. Reviewed common-segment tracks can be
supplied through `research.track_paths`; otherwise research preparation uses the
candidate run's observed BTS-bounded tracks. Common-segment inputs must already
be clipped to the reviewed common gates.

## Configurations

- `pipeline_configs/july_collect.json`: collect or reuse cached public data,
  freshly clean the public tables, and combine them with the supplied unchanged
  cleaned Sherlock data. The ten-airport set includes previously missing endpoint
  weather stations. Existing source gaps remain in the resulting report.
- `pipeline_configs/july_local.json`: use the supplied previously collected and
  cleaned datasets. This is an offline processing/reproduction configuration and
  does not claim new retrievals.
- `pipeline_configs/july_from_sources.json`: public collection, authenticated
  Sherlock collection, full cleaning, new route selection, then downstream stages.
  It uses environment credentials and can process large national track archives.
  It does not silently reuse a small route export as a new national collection.

Each configuration defines one study month per run. The saved archive adapter is
specifically for July 2026. For other months, change the source locations and use
`restrictions.mode = "existing"` with a compatible month-appropriate catalog.
The runner does not invent cross-month track coverage; the July 31 evening period
still needs August 1 surveillance data even though the BTS boundary file is now
available. A larger multi-month study requires corresponding supplied/acquired
track and restriction coverage and a reviewed cohort design.

`workspace_root` is resolved relative to the JSON file. Other configured paths
are relative to that workspace root, so commands can be invoked from another
working directory using absolute command/config paths. The bundled examples
reference this workspace's existing source directories and optional QC caches;
update those paths when moving the project. A missing/invalid optional QC cache
causes recomputation rather than an assumption that QC passed.

Inspect a plan without downloading or processing:

```bash
.venv/bin/python space_launch_data/pipeline.py plan \
  --config space_launch_data/pipeline_configs/july_collect.json
```

Dependencies are the existing `requirements.txt`, installed in the active project
virtual environment. Runtime library versions are recorded in the pipeline state
and child manifests. Numeric seeds and bootstrap/simulation sizes are configured
under `settings`.

## Authentication and retrieval

Public launch/BTS/weather collection needs no account. Fuel/registry remain
optional collector sources; fleet/phase cost rates are separate research inputs.
For authenticated track acquisition, set `SHERLOCK_COOKIE` or `SHERLOCK_TOKEN`
privately in the process environment. Do not put credentials in JSON or chat.
The pipeline never requests interactive cookie input or reads the clipboard.
Missing sessions produce a blocked acquisition stage, and failed acquisitions
retain their source report/log for correction.

HTTP requests have bounded attempts/timeouts. The shared `pipeline_raw_cache/`
stores response identities and checksums. Different station/request parameters
get distinct cache files. Refreshing a changed response preserves the previous
raw bytes and metadata under `snapshots/`. Cached response manifests use their
actual current file paths even when a cache was relocated.

During testing, an existing collector filename collision was found. The original
four-station raw response was recovered byte-for-byte against its original SHA-256;
the expanded response was preserved separately. Processed source and cleaned
tables were not changed. `pipeline_raw_cache/cache_repair.json` records the repair.
The earlier expanded-run draft's raw path/hash can be resolved through that ledger;
use the final `pipeline_july_2026_complete_2026-11-05` report for the corrected run.

Historical FAA NOTAM archive browser-origin access was previously denied. No
automated workaround is included. Saved notice imports and authorized public FAA
advisories are distinct from authenticated actual activation/release evidence.
En-route weather and complete historical advisory/restriction revisions are not
automatically supplied by endpoint METAR collection.

## Resume, retry and exit status

Resume the same run with the same configuration:

```bash
.venv/bin/python space_launch_data/pipeline.py run \
  --config space_launch_data/pipeline_configs/july_collect.json \
  --out impact_modeling/pipeline_next_run --resume
```

Stages reuse results only when recorded inputs, source/code identity, runtime,
settings and output identities match. Changed inputs or corrupted small outputs
invalidate checkpoints. Large track identities are explicitly metadata-only
(path, size, modification time), not content hashes. Existing QC caches additionally
check their recorded scientific implementation and source identities. Each rerun
attempt gets a separate folder; prior attempts and error logs remain intact.

An unchanged incomplete source stage is retained on ordinary resume. After
correcting credentials/provider availability, add `--retry-incomplete` to retry
partial/blocked stages. Changing the study configuration requires a new output
directory, preserving the previous run's identity. A lock prevents two active
runners writing the same output; subprocess timeouts stop the stage process group.

Exit codes:

- **0:** the workflow completed, possibly with explicitly reported research gaps.
- **1:** a real execution, invalid-input or configuration failure; inspect the
  failed stage and its log.
- **2:** with `--require-impact`, execution completed but no eligible impact
  estimate was produced. Use this option when a scheduled/CI job requires an
  actual historical result rather than successful data processing alone.

## Research evidence gate

The public processing stages run with the available data. Historical effect
estimation additionally requires populated reviewed `windows`, `comparisons` and
`cohorts` files in the configuration. Launch windows must have actual-activation
timing and evidence for the existing review fields. Candidate flags remain false
until the stated evidence exists. The model still applies its matching, support,
scope and endpoint checks; passing the input gate does not guarantee eligibility.

The historical `memo_inputs/` files remain empty review templates. Generated candidate
files contain data and evidence for curation; they are not automatically relabeled
as reviewed research. `research_inputs/readiness.json` explains missing reviewed
inputs. Comparison-stage `remaining_evidence_requests.csv` identifies exact
route/window data needs. `memo_inputs/forecast_scenarios.csv` supplies conditional
2027 Falcon counts and traffic assumptions. The eligible historical event sample
must support that projection scope.

## Verified current output

The collection-enabled run produced 124,484 flight records and 7,417 weather
observations. It downloaded the missing August BTS boundary ZIP, with zero
additional boundary rows falling inside the July study selection. It prepared
6,350 candidate airborne scopes across 104 routes and 1,424 candidate flight/window
rows. The comparison review examined 172 pairs across 49 initial support groups.
Six pairs pass available diagnostic checks; no group has three such controls.
Actual launch restriction timing and other review evidence remain unresolved,
so no launch impact or forecast has been estimated.

The November 5 run passed **113 active-project tests**, including request-cache preservation,
noninteractive credential handling, stale/corrupt checkpoints, failure/retry,
locking, credential rejection and a synthetic orchestration check of the full
reviewed-input → model → sensitivity → prediction chain. Numerical analysis is
also covered by the existing model/prediction tests. Both real local and
collection-enabled runs completed; unchanged final resume reused all stages
in under one second on this workspace.

The expanded November 11 suite passes **174 tests**; see `CIRCLING_REVIEW.md` for
the latest scope/circling checks and real-data validation.
