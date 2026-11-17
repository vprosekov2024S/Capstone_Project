# Impact modeling — first implementation

This adds `impact_baselines.py` and `impact_model.py` to the existing project. The
first describes the available BTS data. The second measures reviewed Sherlock
flight/control pairs and identifies **restriction-consistent route-change
candidates**. Neither establishes causal launch effects on its own.

## Current results

The supplied July archive has 106,177 BTS records; 104,501 are completed,
nondiverted flights. There are 594 directed airport pairs among completed flights.
`../results/Impact_Modeling_First_Pass.html` presents the results and limitations.
CSV files contain route baselines, daily coverage and possible matching support.

| Directed route | Completed records | Median airborne min | P10–P90 min |
| --- | ---: | ---: | ---: |
| LAX → SFO | 1,113 | 55 | 51–62 |
| SFO → LAX | 1,109 | 57 | 54–60 |
| SFO → SEA | 660 | 90 | 85–100 |
| SEA → SFO | 660 | 109 | 101–120 |

These are mixed-month descriptions, including launch and non-launch periods,
not unaffected baselines or effects. The directional differences illustrate why
the same airport pair in reverse must be a separate comparison group.

Under the exploratory ±1 NET-calendar-day guard, none of the 27,433 scheduled
records on NET dates have three distinct reference days matching carrier,
directed route, Pacific weekday and two-hour departure block. 1,134 have zero,
24,003 have one and 2,296 have two. These are **support counts, not affected
flights**. A longer data period would provide more same-weekday comparisons;
multiple flights on one comparison date do not create independent weather days.
The three-flight minimum in the track module is only a screening floor, not a
sufficient number of independent dates for inference.

No Sherlock tracks or verified historical restriction features are present in
the supplied archive. Its manual restriction and track CSVs are empty templates.
Saved August BTS boundary coverage is missing and July 31 can be incomplete.
The package does not replace those gaps with estimates.

## What to measure and why

| Question | Measurement | Interpretation/check |
| --- | --- | --- |
| Which flights were exposed? | Expected 4D passage through the actual active footprint | Use intended route/time, not only the realized detour or departure time. |
| How much farther? | Observed WGS84 track km minus median comparable control km; retain signed differences | Require comparable endpoints and coverage. BTS airport-pair distance cannot answer this. |
| How much longer? | Observed surveillance span versus controls; separately BTS airborne, gate, taxi and arrival-delay outcomes | Surveillance start/end need not be takeoff/landing. Do not add overlapping delay measures. |
| Which routes changed? | Directed O/D, representative control route, sustained spatial displacement | An O/D pair can have multiple ordinary corridors. A geometric change alone is not launch attribution. |
| Did the deviation start early? | First sustained displacement interval; minutes relative to closure and expected crossing | Early deviations remain candidates when the expected crossing was during closure. |
| Was the restriction actually active? | Actual activation/release versus published NOTAM interval | Published times remain a separate evidence class, including uncertainty in reopening. |
| Did routing change before takeoff? | Earliest filed plan and subsequent amendments, aligned with advisory issue times | **Review needed:** first observed track may already follow the detour; geometric onset is then unobserved. |
| Were there other effects? | Holds, speed/altitude changes, cancellations, diversions and recovery | **Review needed:** the first geometric detector does not identify these reliably. |
| How widespread? | Unique physical flights, share of eligible traffic, route/day/airline breakdown | Resolve duplicate scoped IDs and overlapping restriction components before pooling. |

The core causal quantity is the difference between what a flight did and what
it would plausibly have done without the restriction. Great-circle airport
distance is useful context, but is not that counterfactual.

## Timing and restriction evidence

Use the existing `WINDOW_FILTERING.md` workflow and its
`restriction_windows.geojson` schema. Source each component's footprint, vertical
limits, activation and release separately. Include offshore/downrange airspace,
amendments, early releases and closures associated with scrubbed attempts. A
scrub does not prove that the airspace was never closed. A launch NET/window is
not an airspace activation interval. Archive the actual notice/advisory and any
release evidence, with issue/cancellation timestamps and time reference.

The FAA describes dynamic closing/reopening and time-based reroutes. Its ATC
order distinguishes real-time start/end notifications and different hazard-area
procedures. These support preserving both timing provenance and restriction
type rather than assuming every published area was a continuously closed zone:

- https://www.faa.gov/space/airspace_integration
- https://www.faa.gov/air_traffic/publications/atpubs/atc_html/chap9_section_3.html
- https://www.faa.gov/air_traffic/publications/atpubs/foa_html/chap20_section_7.html

All intervals are `[start, end)` in UTC. Pacific local time is for reporting and
schedule matching. File names/dates do not determine actual exposure. Use
multiple source days and retain the entire available flight, including its
upstream approach and recovery. Do not start from the old 100 km clipped cohort
when that would exclude a successful detour or offshore route.

## Run the available BTS pass

From your project folder with the virtual environment active:

```bash
python -m pip install -r requirements.txt
python impact_baselines.py --data other_data_july_2026 --out impact_baselines
```

It reads the existing saved inputs only. No new downloads, restriction
classification or BTS-to-Sherlock identity matching are performed.

## Run the track stage after supplying real evidence

First run the existing window filter after populating and validating the real
windows and independent expected passages. Obtain `flight_window_links.parquet`,
`windows_used.geojson`, and the explicit successful full-track export paths.
Do not pass a recursive Parquet glob that mixes tracks, IDs, headers and links.
The module requires canonical UTC IFF tracks, scoped flight IDs and categories
1/4. It does not stitch different scoped IDs into one journey.

Create the new review table:

```bash
python impact_model.py --write-templates impact_inputs
```

`impact_inputs/matched_controls.csv` starts empty and will not be overwritten.
One row associates a target flight, a restriction, and one distinct control ID.
Supply all columns:

| Column | Required meaning |
| --- | --- |
| `window_id`, `flight_id`, `control_flight_id` | Exact IDs from the window and cleaned source tables. |
| `measurement_scope` | `full_flight` or `common_segment`; use one scope consistently for each target/window. |
| `scope_reviewed` | `true` only after confirming complete comparable coverage or common gates, in the same direction. |
| `weather_reviewed` | `true` after comparing relevant winds/convection as well as airport conditions; document any remaining differences. |
| `other_disruptions_reviewed` | `true` after checking other closures, TMIs, congestion, runway configuration and spillovers. |
| `schedule_aircraft_reviewed` | `true` after matching O/D, carrier/flight number where possible, aircraft, weekday and intended time of day. |
| `control_identity_reviewed` | `true` after checking distinct physical flights, not duplicate records of one flight. |
| `source` | Auditable review note/reference, including matching rules and unresolved confounders. |

These are reviewer attestations, not checks the software can perform itself.
Controls whose observed spans overlap any supplied restriction plus a default
120-minute guard are excluded conservatively. That test cannot detect omitted
restrictions or upstream disruptions. Vary and document the guard; it is not an
assertion that effects last exactly two hours.

With actual files, replace the illustrative paths below:

```bash
python impact_model.py \
  --tracks /path/to/first/track_points.parquet /path/to/second/track_points.parquet \
  --windows /path/to/cohort/windows_used.geojson \
  --links /path/to/cohort/flight_window_links.parquet \
  --matches impact_inputs/matched_controls.csv \
  --expected-passages window_inputs/expected_passages.csv \
  --out impact_results/run_01
```

An empty matches table or unverified windows fail before producing effect
measurements. At least three distinct reviewed control flight IDs are required.
Use several independent comparison days and report the number of days manually;
the script's minimum controls count alone does not guarantee that.

The expected-passage CSV uses the existing window-filter schema. Points must
intersect the restriction core during its interval; a buffer-only match does not
qualify here. Evidence must have been available before the restriction and before
the lower bound of any detected early deviation. A post-reroute amendment cannot
become the pre-reroute plan. A baseline prediction used for early attribution
must also be independently validated and documented. Sparse points can skip the
footprint; supply appropriately densified predictions upstream rather than
assuming a missing point means no conflict.

## Quality rules and outputs

The module sorts only requested IDs using disk-backed DuckDB, then processes one
flight at a time. It removes identical point duplicates but flags conflicting
positions at the same timestamp. Invalid rows, fewer than three points, segments
over 120 seconds, or implied speeds above 750 knots prevent a comparable-distance
estimate. It still reports the sum of valid observed segments with an explicit
incomplete-track flag. This sum is not a repaired total. Inputs are read-only;
outputs require a new empty directory.

Comparable endpoints must be within 10 km by default, **in addition** to the
explicit scope review. Nearby endpoints alone do not prove complete coverage.
Full-trajectory distance and span comparisons are valid only for the reviewed
scope; a common-segment result must never be presented as full-flight extra km.
Distances between sampled positions approximate the actual path and can
undercount curves or holding between observations even when gap thresholds pass.

The representative route is a reviewed control whose distance is closest to the
control median. It is not the shortest route. It is densified at at most 1 km;
nearest-vertex distance can differ from continuous geodesic-path distance by up
to approximately 0.5 km. The displacement threshold is the larger of 10 km and
the pooled control-point P95 displacement plus a 2 km margin. These are
exploratory screening settings, not a significance test. A change must persist
for at least 120 seconds and three points. Onset is bracketed by the last
non-displaced and first displaced observation. If the initial observation is
already displaced, onset is left-censored and early timing is not assigned.
Sensitivity checks should vary gap, displacement and persistence assumptions.

| Output | Contents |
| --- | --- |
| `track_quality.csv` | Per-ID coverage/duplicate/gap flags and observed distance/span. |
| `control_audit.csv` | Every requested target/control pair, usability and exclusion reason. |
| `flight_window_measurements.csv` | Signed distance/time differences, reference spread, displacement/onset and evidence category. |
| `impact_report.json` | Configuration, input SHA-256 hashes, missing IDs, status counts and limitations. |

`restriction_consistent_route_change_candidate` requires a sustained displacement
whose onset interval is before/during an actual-activation window, independent
expected passage through that active core with known compatible vertical extent,
and displacement beginning by the expected passage. It is still an association,
not a proven launch-caused reroute. Unknown altitude or published-NOTAM timing
receives an uncertainty label. After-window, boundary-straddling or censored
onsets remain unresolved. No detected shape change does not establish no impact.
Timing-only effects and flights canceled before surveillance require another
outcome path. Source/header-only and fallback-only IDs are not silently counted
as exposed or unaffected.

## Statistical model to build once flight-level evidence is available

1. Freeze eligibility using pre-restriction expected paths and passage times;
   retain early detours and expected flights delayed until after reopening.
   Keep realized geography as an outcome, avoiding selection only on the detour.
2. Match within directed route and ordinary corridor, schedule/time, aircraft and
   weather. Keep each outcome separate: distance, airborne time, gate time,
   arrival delay, taxi, holding and cancellation/diversion status.
3. Report eligible/reviewed counts, route-change candidate rates, signed mean and
   median differences, IQR/P90/P95, and event totals only after resolving journey
   duplicates and overlapping components. Report both the count of matched
   flights and independent reference days. Do not replace missing outcomes with
   zero or clip negative residuals before reporting the signed distribution.
4. Model lead, active and recovery periods around actual activation and reopening.
   Predeclare lead/recovery windows and vary them. Check route changes relative
   to advisory issue times as well as closure times. Use pseudo-restriction
   windows on control dates to measure ordinary detector false positives.
5. Where a defensible unaffected comparison group exists, compare before/after
   differences with route/carrier/time effects and weather adjustments. Test
   pretrends and control spillovers before interpreting this causally. An
   unrelated route is not automatically a valid control.
6. Quantify uncertainty at the restriction/day level, preserving shared controls
   and common weather. With few events, emphasize event-level variation,
   leave-one-event-out sensitivity and the small-sample limitation. Do not treat
   thousands of same-day flights as thousands of independent launch events.
7. Estimate fuel and cost only after aircraft/time/distance effects are credible,
   using sourced aircraft burn assumptions. Avoid counting both time-based and
   distance-based estimates of the same fuel. Retain low/medium/high scenarios.

This first implementation deliberately stops at candidate measurements and
baseline support. Actual-flight validation, held-out threshold calibration,
planned-route parsing, holding/vertical effects, physical-journey reconciliation,
statistical attribution, fuel and confidence intervals remain subsequent work.

## Validation

```bash
python -m unittest discover -s tests -p test_impact_model.py -v
```

Synthetic cases cover missing segments, timestamp conflicts, duplicate points,
sustained onset, left-censoring, early deviation with later active passage,
published-versus-actual timing, look-ahead plans, end-exclusive windows and
vertical exclusion. No synthetic record is included in the real July results.
