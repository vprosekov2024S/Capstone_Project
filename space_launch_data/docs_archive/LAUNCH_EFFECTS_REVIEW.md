# Routing mechanisms and ATCSCC evidence

Latest report: `../impact_modeling/launch_effects_review_2026-11-10/index.html`.
This extends the published-window project; it does not estimate a verified causal
launch effect or promote any research review flags.

The complete recovered-component/flight viewer is at
`../output/figures/full_footprint_flight_viewer_2026-11-10/index.html`.
Its mission selector covers all eight dates and all 42 source blocks. The default
July 21 view shows all three components spanning 790km; Transporter17's distant
North Pacific component gives a 4,663km end-to-end span. These spans contain gaps
and must not be drawn as a continuously closed area. Flight colors show observed
comparison/launch-date fragments, not certified forced reroutes. Reproduce with:

```bash
.venv/bin/python space_launch_data/plot_footprint_flights.py \
  --run impact_modeling/pipeline_july_2026_complete_2026-11-05 \
  --diagnosis impact_modeling/launch_effects_review_2026-11-10 \
  --out output/figures/full_footprint_next_run
```

This view reuses the eight baseline-interacting Hawaii corridors. It does not
claim a complete affected-flight population. Each component retains all separate
validity blocks, including backup dates. Transporter17's disjoint/alternate slices
receive no pooled flight overlay. Derived exported point timestamps are explicitly
normalized to UTC, preserving their instants.

```bash
.venv/bin/python space_launch_data/pipeline.py diagnose-routing \
  --run impact_modeling/pipeline_july_2026_complete_2026-11-05 \
  --analysis impact_modeling/published_window_project_2026-11-10 \
  --out impact_modeling/launch_effects_next_run
```

The explicit `diagnose-routing` subcommand uses existing cleaned source data and
captured public ATCSCC evidence. It is not an automatic collection-runner stage.
Use fresh outputs. Saved source snapshots and prior reports remain unchanged.

## Requested shorter-flight view

`../output/figures/all_boundaries_shorter_flights_2026-11-10/index.html` shows all
recovered boundaries with the 21 individual target journeys below their matched
baselines, across 12 routes / 15 route-window cases. All 39 target differences
remain in the downloadable source table; this is a requested post-hoc display
subset, not a new effect estimate. Comparison-date means retain equal weights
within each original exact aircraft/hour stratum. The viewer includes a date
selector, 21 individual route/comparison maps and a distance-difference chart.
None of these shorter distances is attributed causally to a launch.

```bash
.venv/bin/python space_launch_data/plot_shorter_flights.py \
  --run impact_modeling/pipeline_july_2026_complete_2026-11-05 \
  --diagnosis impact_modeling/launch_effects_review_2026-11-10 \
  --out output/figures/shorter_flights_next_run
```

## What the data now show

- The 28 regional comparisons split into 13 longer and 15 shorter routing results.
  Twenty-two comparisons contain one target journey. They are not independent,
  representative estimates of a regional launch effect.
- Across those comparisons, 39 target and 128 control memberships have no observed
  horizontal/time intersection with their selected published components. Missing
  boundary tails and exposure/identity uncertainty remain; no crossing is not proof
  of no indirect launch effect or advance avoidance.
- All four exclusive distance zones add to each flight's observed distance, and
  their signed standardized differences reproduce the earlier estimator. Airport
  zones use radii 25/50/75km, nearest-airport assignment when overlapping; a separate
  100km launch-site diagnostic zone applies outside airport zones. These circles
  are explanatory assumptions, not airspace boundaries.
- The largest absolute prior difference, SAN → SFO on July16, is examined explicitly
  post hoc. Its +126.9km difference includes an en-route loop well north of the
  Vandenberg footprint. At the 50km terminal definition, the destination contribution
  is −4.8km, the launch-site vicinity +0.7km and other en-route distance +130.8km.
  Signs remain intact; component magnitudes may exceed the signed total.
- That target flight's BTS-derived/raw-clock-checked takeoff is 22:10UTC, 63 minutes
  after the recovered component interval ends at21:07UTC. Its scheduled departure
  was within the published interval. This illustrates why schedule-based association
  does not establish actual airborne exposure. It does not identify the cause of
  departure delay, the loop or NAS-coded delay minutes.

## The important population finding: overwater corridors

The expanded baseline screen retains selected source/BTS associations even when
the whole-airborne scope fails. It screens accepted observed links only, with the
original ≤120-second gap and ≤750-knot limits, never drawing across rejected gaps.
Invalid/conflicting point sets are unassessed. Missing track sections remain unknown.

From 1,264 baseline scope/window memberships, 70 intersect published component
footprints/time blocks after control-clock alignment. These represent 69 distinct
candidate control journeys on eight directed routes: BUR–HNL, LAX–HNL/KOA/LIH/OGG,
and SAN–HNL/LIH/OGG. All 70 lack an eligible whole-airborne scope, so the earlier
full-scope sample omitted precisely these plausible interaction corridors.

These are candidate baseline interactions, not affected flights, verified exposure
or eligible full-flight distance measurements. Source selection is still geographic;
physical identity, intended passage, altitude and complete amendments remain unreviewed.

Ranking uses baseline interaction and distinct control-date coverage only, never
the target distance sign. LAX → HNL for the July13 event is first: four intersecting
baseline memberships across three control dates, with two target candidate scopes.
BUR → HNL for July21 also has three intersecting control dates. The new overwater
map shows observed valid fragments, including a northward target route; it fills
no missing oceanic path and makes no forced-detour claim. The two July13 target
fragments do not intersect the components during their recovered validity, which
could reflect timing, routing or missingness rather than a verified intervention.

Next define independently justified common measurement gates/segments for these
corridors; audit the national route population and source retention, then review
aircraft, intended timing, weather and other restrictions. Do not measure an
incomplete oceanic journey as though it were a complete flight, or select a new
case because its observed added distance is positive.

## How ATCSCC helps

`review_sources/atcscc_advisory_evidence.json` now holds 23 structured evidence
records with captured text, source links, distinct time bases and unresolved
applicability. This is a bounded collection, not a complete daily archive.

| Record type | Useful evidence | What remains unverified |
| --- | --- | --- |
| Operations plan | Mission planning envelope, possible initiatives, reported status | Actual component activation/reopening |
| Published GDP | Program arrival interval, scope, rate and stated condition | Complete revisions, actual execution and flight applicability |
| Later status | Reported launch completion or continuing/cancelled program | Exact event time unless explicitly stated |
| Required reroute/FCA | If applicable to the corridor: required fixes/routes and validity | Individual clearance/compliance; such a Vandenberg-specific order has not yet been recovered |

FAA advisory006 on July14 reports Starlink15-14 launched, corroborating event
context without timestamping component reopening. On July16, advisory081 anticipates
SFO GDP cancellation, while the later advisory112 still lists it. Forecast cancellation
must not be promoted to an actual end time. The latter is preserved as a primary-domain
search extract because direct opening returned an empty advisory page.

The source-envelope audit preserves a 20-minute difference for each of two missions:
Starlink15-14's mission plan ends02:59UTC versus component union02:39UTC, and SDA's
mission plan ends21:27UTC versus component21:07UTC. Different scopes may explain
these differences. Reconcile them rather than replacing coordinates/time blocks
with the mission plan or asserting either equals actual enforcement.

Unrelated Cape Canaveral route advisories discovered during search were not assigned
to Vandenberg/Hawaii traffic. Missing search hits never mean no restriction.

## Outputs and validation

The report includes signed distance decomposition, airport-radius sensitivity,
full-route/deviation maps, schedule-versus-flight timeline, baseline corridor
priority/map, weather/advisory context, source-envelope audit and linked CSV/Parquet
provenance. Endpoint weather is observed wheels-off/on context, not approved
exogenous matching or en-route weather. Reported BTS delay categories are not
attributed to launches.

The current complete suite passes 164 tests. New checks cover distance conservation,
overlapping zones, equal-date weighting, missing fixed strata, source identity,
accepted partial links, unknown invalid points, timing alignment, dateline rejection,
separate published envelopes, CLI dispatch, plot gaps and explicit geometry revisions.
Individual-flight checks also preserve equal-date weights, missing-control
failures and the possibility that a shorter individual flight belongs to a case
whose average difference is positive. Scientific review remains incomplete.
