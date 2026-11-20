# Technical memo implementation

**Unified pipeline completed, November 5:** `PIPELINE.md` documents the
single-command `pipeline.py` runner and its existing-data, refreshed-public-data
and authenticated-from-source configurations. The latest unified report is
`../impact_modeling/pipeline_july_2026_complete_2026-11-05/index.html`.
The new collection-enabled run has 124,484 flight records, 7,417 weather
observations, 6,350 candidate scopes and 1,424 prepared draft observations.
Its evidence review supersedes the initial 33-group audit below with 49 groups /
172 pairs, still without a three-control group passing all available checks.
All 113 tests pass; reviewed historical/prediction stages are wired and tested
but remain blocked on actual research evidence in the real dataset.

**Comparison evidence audit completed, November 5:**
`COMPARISON_REVIEW.md` and
`../impact_modeling/comparison_review_2026-11-05/review.html` record 118 pair checks
for the 33 initial support groups. Endpoint checks pass at group level, but
surface-weather availability, captured FAA evidence and traffic-retention
differences leave no group with three controls passing all available checks.
The two individually passing pairs belong to an alternate-date Transporter
slice, not a verified completed-launch restriction. All research review flags
remain false; 96 active-project tests pass. `AGENTS.md` at the project root
documents the handoff and next evidence work.

**Flight/comparison preparation completed, November 5:**
`COHORT_PREPARATION.md` documents the reproducible real-data run and
`../impact_modeling/cohort_preparation_2026-11-05/review.html` contains the evidence.
There are 4,935 candidate airborne scopes across 79 routes and 1,141 populated
draft flight/window rows. Preparation succeeds on those drafts. Thirty-three
route/type/weekday/time groups have three candidate control dates and launch-side
source extent; activation, identity, cohort, intended-passage and external-factor
reviews remain unapproved. These counts are preparation results, not launch
impacts. The main manual input templates remain empty.

**Historical boundary catalog:** `restrictions/july_2026/README.md` documents
recovered archived CARF polygons, independent time blocks, altitude limits and
source provenance for the July launch register. Launch-day polygons were recovered
for all eight dates; original-source and actual-activation verification remain
incomplete. The catalog never fills missing dates with the conceptual map's circle.

**Track-failure diagnosis completed:** see
`../impact_modeling/track_diagnosis_2026-11-03/FINDINGS.md` and `diagnosis.html`.
The reproducible `diagnose_tracks.py` command is documented there. It separates
gap/speed failures, measures severity, inventories contiguous blocks, checks
route/date coverage and endpoint proximity, and tests alternative thresholds
without changing the primary QC rules. Candidate scopes retain false review flags.

The active implementation lives in this `space_launch_data` directory. Start with
`memo_pipeline.py --help`. It adds the TM3 **launch period analysis** and
**scenario based simulation** to the existing collector, cleaning and EDA tools.
The separate `impact_modeling/space_launch_data` package remains an earlier
individual-flight comparison implementation.

This is a first implementation of the analysis software, not completed research
results. The attached TM3 dated October 1, 2026 and revised TM2 from
`Tech_Memo_2_Overleaf_Project.zip` supply the requirements. TM3's selected methods
and conditional secondary outcomes take precedence over older TM2 draft targets.
The alternative modeling/prediction methods were evaluated in the memos; TM3
explicitly selects only one method for each component for implementation.

## What is implemented

| Memo requirement | Implementation | Evidence still required |
| --- | --- | --- |
| Data collection and consistent UTC, identifiers and units | Existing `collect.py`, `download_month.py`, `sherlock.py`, `clean_data.py`; new `audit` inventory | Expanded historical coverage; independently verified launch and FAA restriction history |
| EDA and route/period selection | Existing `eda.py` and `eda_routes.py`; new readiness, observation and comparison audits | Reviewed route population and reasons for exclusions |
| Keep scheduled, actual launch and restriction timing separate | Existing launch fields; `audit` exports launch catalog candidates separately from `windows.csv` | Actual activation/release evidence; NET is never converted to closure timing |
| Equal-duration comparisons with route, weekday, time and aircraft matching | `suggest-controls`, `model`, `comparison_audit.csv` | Sources/reviews of weather, traffic, unrelated restrictions and comparable scope |
| At least three independent non-launch windows per route group | `model` requires three distinct control dates and common windows across retained strata | More months may be necessary; many flights on one day do not create independent windows |
| Complete tracks or comparable observed segments | `prepare`, WGS84 distance, gap/jump/duplicate QC, endpoint checks | Full-flight or common-gate review; missing oceanic sections are never filled |
| Preserve launch-period route mix | `launch_periods.py`: event total is sum of launch counts times route-stratum mean differences | Representative cohort and measurement-scope review |
| Unusual routing above non-launch p95 | `flight_flags.csv`, event flagged counts and excess flagged counts | Reviewed timing alignment; flags are associations, not proven causation |
| Placebos, matching sensitivity and whole-window uncertainty | `placebo_impacts.csv`, `sensitivity`, conditional event distance intervals; pooled whole-event bootstrap when >=3 complete events | Four controls needed to test each placebo against three others; more events for reliable inference |
| Low, expected and high launch/traffic scenarios | `predict`, per-year sourced scenario rows, joint historical-event draws, mean/median/p05/p95 | Sourced Vandenberg counts or explicit team assumptions; traffic inputs documented separately |
| Held-out historical events and MAE | Leave-one-event-out validation at >=8 eligible events | Larger independent event sample; simulation expectation ties historical-average expectation |
| Time/fuel/cost when supported; sensitivity | Reviewed direct time, otherwise explicit distance/speed approximation; multiple cost assumption rows | Fleet/phase-appropriate fuel and nonfuel rates, fuel price and speed documentation |
| Reproducible reporting | Run manifests, input and code hashes, dependency versions, HTML tables | Final reviewed results, figures, written conclusions and course deliverables |

## Current local data

The November 3 inventory is in
`../impact_modeling/memo_readiness_2026-11-03/readiness.html` and `readiness.json`.
It found 30 original cleaned track files with 1,990,074,970 positions and 30
route-selected exports with 27,894,386 positions. These overlap and must not be
added together. File footers establish availability, not scientific usability.

The initial July EDA reports eight candidate launch records and no independently
verified actual liftoff times. The saved manual restriction, comparison, scenario
and cost inputs are empty. Missing August BTS boundary data and the July 11
Sherlock source gap remain recorded in readiness.json. A small real-track QC
smoke check measured 22,811 positions from 20 scoped IDs in one route-selected
file: seven passed the default contiguous-track check. The subsequent full-track
diagnosis and November 5 airborne-scope run supersede this smoke check for coverage
planning. That convenience sample
does not establish a usable-flight rate or an effect, and continuity does not
establish a complete flight.

## Commands

Run these from `/home/victorprosekov/Capstone_Project`. The existing virtual
environment already has the required libraries. `requirements.txt` now declares
NumPy explicitly. Research runs require populated, reviewed inputs.

```bash
.venv/bin/python space_launch_data/memo_pipeline.py --help

# Already created: space_launch_data/memo_inputs/*.csv.
# Use a different directory if making another set; files are never overwritten.
.venv/bin/python space_launch_data/memo_pipeline.py init --out space_launch_data/new_memo_inputs

# Metadata inventory; does not load all track positions.
.venv/bin/python space_launch_data/memo_pipeline.py audit --out impact_modeling/readiness_next_run

# Raw track measurements can run before research cohorts are reviewed.
# This computes observed distance and QC, without assigning launch exposure.
.venv/bin/python space_launch_data/memo_pipeline.py measure \
  --tracks /absolute/path/to/track_points.parquet \
  --out impact_modeling/measurements_run01

# After entering verified launch intervals, propose nearby weekly controls.
# These proposals remain unreviewed, and may lack actual flight data.
.venv/bin/python space_launch_data/memo_pipeline.py suggest-controls \
  --windows space_launch_data/memo_inputs/windows.csv \
  --weeks 8 --out impact_modeling/control_proposals

# Supply explicit canonical track-point files from the inventory, never a glob
# mixing tracks, headers, plans and previously derived outputs.
.venv/bin/python space_launch_data/memo_pipeline.py prepare \
  --tracks /absolute/path/to/track_points.parquet \
  --cohort space_launch_data/memo_inputs/flight_cohorts.csv \
  --out impact_modeling/prepared_run01

.venv/bin/python space_launch_data/memo_pipeline.py model \
  --windows space_launch_data/memo_inputs/windows.csv \
  --comparisons space_launch_data/memo_inputs/comparisons.csv \
  --observations impact_modeling/prepared_run01/observations.csv \
  --out impact_modeling/period_run01

.venv/bin/python space_launch_data/memo_pipeline.py sensitivity \
  --windows space_launch_data/memo_inputs/windows.csv \
  --comparisons space_launch_data/memo_inputs/comparisons.csv \
  --observations impact_modeling/prepared_run01/observations.csv \
  --out impact_modeling/sensitivity_run01

.venv/bin/python space_launch_data/memo_pipeline.py predict \
  --events impact_modeling/period_run01/historical_event_impacts.csv \
  --scenarios space_launch_data/memo_inputs/forecast_scenarios.csv \
  --out impact_modeling/prediction_run01

# Optional: add --costs space_launch_data/memo_inputs/cost_assumptions.csv
# to predict after supplying documented rates/prices/speeds.

.venv/bin/python space_launch_data/memo_pipeline.py report \
  --inputs impact_modeling/period_run01 impact_modeling/prediction_run01 \
  --out impact_modeling/report_run01

.venv/bin/python -m unittest discover -s space_launch_data/tests -v
```

`measure` writes `track_metrics.parquet`, `track_quality.csv` and
`measurement_summary.json`. Its IDs are source-scoped track identifiers, not
reviewed physical flight counts. Passing QC establishes contiguous observed
coverage only. It does not establish complete-flight coverage or comparability.
Reviewed cohorts remain necessary for `prepare` and launch-period analysis.

Each stage uses a fresh output directory. Numeric simulation seeds, options,
small input hashes, implementation hashes and dependency versions are saved.
Track inputs use explicit paths, byte sizes and modification times instead of
reading approximately 95 GB a second time to hash them. These identities are
metadata, not guarantees of unchanged content; retain the original data and
upstream source manifests. `prepare` filters requested IDs and uses a disk-backed
DuckDB sort with a 1 GB memory budget, then processes one flight at a time. Its
temporary sort can require substantial free disk space.

## Input contract

The files in `memo_inputs/` have headers only. No historical windows, review
approvals, costs or future forecasts have been invented.

### windows.csv

One row per launch analysis interval or non-launch comparison interval:

- `window_id`: unique identifier. Duplicate intervals cannot count as separate
  windows. `kind` is `launch` or `control`.
- `event_id`: nonempty and unique among launch rows. This version uses one
  contiguous analysis interval per event. Complex multi-interval/component
  events require a reviewed upstream cohort/interval design; do not add their
  impacts together if flights overlap.
- `start_utc`, `end_utc`: timezone-qualified timestamps, interpreted as
  `[start, end)`. Only actual FAA activation intervals qualify for launch analysis;
  set launch `time_basis` to `actual_activation` with `timing_source` evidence.
  Published NOTAM validity or scheduled launch time alone does not qualify.
- `timing_verified`, `weather_reviewed`, `traffic_reviewed`,
  `other_restrictions_reviewed`, `restriction_catalog_reviewed`: explicit `true`
  only after the stated check. Weather review includes relevant en-route winds
  and convection; surface conditions alone may be insufficient. Keep major
  unresolved disruptions out. `review_source` records sources, matching rules,
  geography/altitude coverage and unresolved limitations.
- `restriction_catalog_reviewed`: review of the completeness of the supplied
  restriction calendar, including scrubbed attempts and other relevant closures.
  The program can only screen against the calendar supplied to it.
- `projection_reviewed`: for a launch, explicit representativeness approval for
  using its retained cohort as an event in future projections. This does not
  establish causal validity. It is insufficient unless all candidate route
  groups and launch flights have usable support.

Record all known restriction intervals as launch rows even when their other
reviews are incomplete: they still exclude overlapping control intervals.
Non-launch disruptions also require the supplied review; an incomplete catalog
cannot establish untreated controls. Separate restriction footprints, vertical
limits, sources, scheduled NET and actual liftoff evidence must remain in your
upstream catalog. This module consumes reviewed membership; it does not infer
four-dimensional exposure or reconstruct historic FAA notices from NET.

### comparisons.csv

`launch_window_id`, `control_window_id`, `comparison_reviewed`, `source` associate
one launch interval with one independently reviewed control interval. The model
also checks equal duration, Pacific weekday and local start clock, default
eight-week proximity, at least three distinct control dates, and no overlap with
cataloged launch restrictions plus a configurable default 120-minute guard.
These defaults are analysis assumptions; sensitivity runs vary them.

Use the same catalog to generate proposals with `suggest-controls`, review the
proposals, then use the resulting catalog and comparison table consistently.
Candidate proposals are not observations and have every review flag false.

### flight_cohorts.csv

One row per physical flight in a window. The cohort must be selected consistently
from eligible commercial traffic, without choosing only obvious detours.

- `flight_id`: exact source-scoped ID in canonical track tables.
  `physical_flight_id`: reviewed journey identity; duplicated source scopes must
  not create extra physical flights. This version selects one scoped track per
  physical flight/window and does not stitch different scoped IDs automatically.
- `window_id`, `origin`, `destination`, `aircraft_category`: directed route and
  comparable aircraft group. Preserve reverse directions as separate groups.
- `measurement_scope`: `full_flight` or `common_segment`. `scope_id` identifies the
  same complete-flight scope or common gates consistently across matching flights.
  Supply tracks already clipped to the reviewed common gates for common segments.
  Do not label oceanic partial tracks as full flights.
- `scope_reviewed`, `cohort_reviewed`: explicit checks of comparable geographic
  coverage, direction, physical identity, commercial-traffic eligibility and
  population selection. The software checks endpoints within a configurable
  default 10 km of the first target's endpoints; it cannot certify completeness.
- `reference_time_utc`: reviewed intended passage or selection-anchor time in the
  interval. `timing_aligned` affirms alignment with the restriction/comparison
  period. Early reroutes can qualify using independent expected passage evidence;
  realized entry into the restricted polygon is not required. Record evidence
  and remaining concerns in `source`.
- `direct_time_min`, `direct_time_reviewed`: optional independently checked
  airborne time, or in-flight time between the same common gates. Use the same
  time definition in both launch and comparison flights. Leave blank/false when
  unavailable. Never copy surveillance duration, gate delay or overlapping delay
  measures into this field as airborne time.

The program stratifies on directed route, aircraft category, scope, Pacific
reference weekday and a default two-hour reference-time block. `prepare` rejects
incomplete distance if there are missing/invalid coordinates, unsupported
predicted/simulated categories, conflicting timestamps, gaps over 120 seconds,
or implied ground speeds over 750 knots. These QC defaults need project review.
Identical coordinate/time duplicates are removed. Rejected tracks remain in
audits with missing distance, never zero.

### forecast_scenarios.csv

Each modeled `year` needs `scenario` values `low`, `expected` and `high`.
`annual_launch_count` is a nonnegative integer specific to Vandenberg;
`traffic_multiplier` is a separate nonnegative commercial-traffic multiplier.
`launch_count_basis` is `published_vandenberg` or `team_assumption` and
`source_or_assumption` documents it. `traffic_basis` is `published_forecast` or
`team_assumption`, with `traffic_source_or_assumption` documented independently.
Add additional years for a longer projection horizon. National space launch
totals cannot be entered as Vandenberg forecasts without an explicit documented
team allocation assumption.

#### 2027 Falcon launch and traffic assumptions

The Department of the Air Force's October 2025 Final EIS gives an illustrative
Vandenberg Falcon cadence of 82 launches in 2026 and 100 in 2027. The low case
holds the 2026 planning level at 82 in 2027 to represent a delayed ramp. The
expected case uses the team midpoint, (82 + 100) / 2 = 91. The high case uses
the published 2027 planning estimate of 100. These are conditional cases. The
counts cover Falcon 9 and Falcon Heavy at Vandenberg. The EIS's 2027 example
includes 95 Falcon 9 and five Falcon Heavy launches. [Final EIS, Table 2.1-1,
printed p. 2-5](https://www.vsfbfalconlauncheis.com/Portals/falconprogrameis/PublicDocuments/FEIS%20Documents/VSFBFalcon100LaunchFinalEIS20251014.pdf#page=33)

All three cases apply `1.018 = 1 + 0.018` once to scale from the project's 2026
historical commercial-flight population to 2027. Keeping traffic fixed across
the three cases isolates the assumed launch-count change. The FAA's 1.8% is a
long-run annual growth rate for operations at large hubs, where most activity
is commercial. Applying it to the study's LAX–Hawaii traffic is a team assumption
using a proxy for route growth. [FAA Aerospace Forecast FY 2026–2046, FAA
Operations, printed p. 41](https://www.faa.gov/data_research/aviation/aerospace_forecasts/FY_2026-2046_Full_Forecast_Document_Tables.pdf#page=44)

For a separate traffic sensitivity test, hold launch count and the historical
sample fixed and vary the multiplier:

| Multiplier | Basis |
| --- | --- |
| 1.016 | FAA long-run commercial operations growth at FAA and contract towers, about 1.6%. |
| 1.018 | Central case using FAA large-hub operations growth, about 1.8%. |
| 1.021 | Upper team sensitivity, informed by FAA Table 33's 2.1% air-carrier TRACON operations growth for FY 2026–2036. |

[FAA Aerospace Forecast, printed pp. 41 and 125](https://www.faa.gov/data_research/aviation/aerospace_forecasts/FY_2026-2046_Full_Forecast_Document_Tables.pdf)

Before running the projection, verify vehicle type by historical event and
check that the approved event sample represents the Falcon 9/Heavy mix and
corridor exposure implied by the annual counts. The simulator draws one eligible
event per assumed launch and does not filter by vehicle or model a separate
exposure probability. If the eligible sample covers only a subset of launches
or restriction types, resolve that mismatch before scaling to the site-wide
Falcon cadence.

### cost_assumptions.csv (optional)

One row per `assumption_id` supplies `fuel_us_gallons_per_minute`,
`nonfuel_usd_per_minute`, `fuel_price_usd_per_gallon`, optional
`speed_km_per_min`, `nonfuel_rate_excludes_fuel=true`, and
`source_or_assumption`. Document every rate/price/speed, its applicable flight
phase, fleet weighting and whether it is a source value or assumption.

These are explicit fleet/phase aggregate sensitivity assumptions. They are not
an aircraft-specific fuel model. Choose rates appropriate to the same airborne
or common-segment scope used in the impacts. Direct time is used when available
for the complete historical sample. Otherwise a positive documented ground-speed
assumption is required to estimate time as distance/speed. Fuel is time times
fuel-use rate; cost is fuel times price plus time times the **nonfuel** rate.
Signed differences remain signed; savings are not silently truncated.

## Interpretation and validation limits

The route-stratum baseline distance is the mean of control-window mean distances,
giving each independent window equal weight. The event total is
`sum(n_launch_group * (mean_launch_group - mean_baseline_group))`. The p95
threshold pools comparable control flights; the normal flagged share averages
the per-control-window flagged shares. The code reports the raw unusual-routing
flag count and the baseline-adjusted excess count separately. Neither is an
exact causal affected-flight count.

For coherent whole-window bootstrapping, every retained route stratum in an event
uses a common set of at least three reviewed control dates. This conservative
first version can discard sparse groups even when a more flexible matching
design might retain them. `route_group_impacts.csv` records that reason.
Partial-cohort event estimates are reported separately and are ineligible for
prediction. Missing tracks or missing control support cannot create zero effects.

Per-event 95% distance intervals resample **whole control windows across all
retained route groups together**, conditional on the observed launch window. They
do not include all launch-side or measurement uncertainty. A separate pooled
mean-per-event interval resamples whole events when at least three complete events
are present. Reuse of controls across events can create residual dependence;
small samples and these intervals do not establish causal validity. Placebo
outputs require four usable controls so each placebo retains three comparisons.

Scenario draws preserve event distance, raw flags, excess flags and optional time
together. At least two projection-reviewed complete events are needed. Optional
time is omitted for the whole simulation when any retained event lacks it, rather
than sampling time from a different subset. Timing/closure stratification is
deferred until the historical sample supports it. Scenario ranges condition on
the observed historical distribution and stated future assumptions; unobserved
event types and all measurement uncertainty are not represented.

Leave-one-event-out validation starts at eight eligible events. Its analytic
simulation expectation is the training-event mean, so it equals the historical
average comparator. TM3's target of beating that comparator is **not achieved**
by this unstratified design. More information and independently validated
stratification would be needed to justify a different expectation.

Existing EDA figures/maps remain available under `space_launch_data/eda/`.
The new report stage presents checked run tables, coverage, prediction checks,
assumptions and limitations. It does not draft the final course report or certify
weather reviews, causal effects, exact affected-flight counts or forecast accuracy.

## Remaining research work

1. Source and archive historical FAA restrictions, actual activation/release and
   geometry/altitude evidence; complete weather, traffic and disruption reviews.
2. Select a defensible route population and study period, aiming at roughly six
   months where usable data support it. Compare provider coverage before further
   large downloads; current July files do not supply six months of evidence.
3. Resolve physical journeys, complete-flight/common-gate coverage and cohort
   eligibility. Review intended timing independently of observed detours.
4. Run historical analysis, examine support, placebos and sensitivity; investigate
   excluded groups before approving event representativeness for prediction.
5. Document future Vandenberg counts, traffic assumptions and optional cost-rate
   sources. Evaluate holdouts when there are enough events.
6. Integrate reviewed results and existing maps into TM4 and final deliverables.
