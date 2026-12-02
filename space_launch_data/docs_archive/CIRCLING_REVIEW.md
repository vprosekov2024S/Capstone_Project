# Circling and measurement-scope review — November 11, 2026

November 16 follow-up: `../impact_modeling/progress_review_2026-11-16_final/index.html`
retains all 39 target records but withholds displayed segment differences for 23
endpoint-review cases and one unavailable comparison. The SKW6330 -11.9 km value
below remains a raw scope sensitivity, not an approved comparison. The new audit
locates five detected intervals wholly outside and two partly overlapping default
segments; the same detector finds zero qualifying closed-turn candidates in all
163 measurable default segments. Causes and remaining vectoring remain unresolved.
The expanded active suite passes 179 tests. Earlier outputs remain intact.

Latest report: `../impact_modeling/circling_review_2026-11-11/index.html`.
This extends the published-window analysis using existing observations; it does
not collect new surveillance or establish restriction activation.

```bash
.venv/bin/python space_launch_data/pipeline.py circling-review \
  --run impact_modeling/pipeline_july_2026_complete_2026-11-05 \
  --diagnosis impact_modeling/launch_effects_review_2026-11-10 \
  --out impact_modeling/circling_next_run
```

## What is measured

All 39 target journeys and the original 128 comparison journeys are retained.
The analysis checks each of the 167 observed scopes against its original distance,
with the unchanged 120-second-gap / 750-knot QC. It never bridges a rejected link,
reconstructs a hypothetical route, or selects only shorter flights.

Circling geometry candidates require at least 300° signed turning in 2–12 minutes,
at least 5 km path length, net turning at least 60% of absolute turning, and an
endpoint chord no longer than 60% of the observed path. Bearing changes adjoining
links shorter than 100 m are ignored. Detected intervals share no links. This is
an exploratory closed-turn detector: it does not identify all vectoring, recover
complete holding episodes, establish an ATC clearance, or identify a cause.

The airport-gate sensitivity measures the observed route from its first outward
75 km departure-airport crossing to its first inward 150 km arrival-airport
crossing. It retains every observed turn inside that segment. It excludes later
arrival routing even if the aircraft re-exits the arrival circle. Alternate
departure/arrival radii are 75/100, 75/200 and 100/150 km. These are exploratory
measurement assumptions, not verified passage anchors or published restriction
boundaries. Routes with overlapping gates or missing crossings are unavailable.
Gate points are interpolated only within accepted consecutive observed links.

Each target keeps its original aircraft/hour peer set and equal comparison-date
weights. Missing any original peer makes the corresponding comparison unavailable;
no control is discarded to obtain a convenient sign. The existing 10 km endpoint
screen is reported separately from whether the segment can be measured.

A separate strong sensitivity subtracts detected path-minus-chord proxies from
both target and control distance totals. This proxy is not a measured replacement
route. It could remove circling caused by the launch itself and cannot serve as
an approved nuisance correction. Weather, runway configuration, traffic-program
applicability and flight-specific ATC instructions still need review.

## Results and interpretation

Seven source scopes have detected circling candidates: six comparison flights
and one target flight. `circle_review_context.csv` records each UTC interval,
original membership, captured advisory IDs, unknown applicability and exact
evidence needed to investigate the cause.

The default fixed segment supports 38 of 39 original target comparisons; only 15
meet the existing 10 km endpoint screen. All scope/scientific approval flags stay
false. This does not make those 15 causal estimates.

For the previously discussed SKW6330 LAX → SFO flight on July 21:

| Measurement | Target minus equal-date comparison baseline |
| --- | ---: |
| Original whole observed scope | −118.6 km |
| 75 km departure / 150 km arrival segment | −11.9 km |
| Alternate gate choices | −10.2 to −12.2 km |
| Whole-scope all-detected-loop-proxy subtraction scenario | −58.8 km |

The fixed-segment example fails the endpoint screen. Its smaller difference
shows dependence on airport-area routing and measurement scope, not a verified
launch-caused saving. The reduction from 118.6 to 11.9 km cannot all be attributed
to circling: the fixed segment also excludes other departure/arrival travel.
The circling candidates on July 14 and July 28 comparison flights are plausible
contributors to the unusually long raw baseline, but their causes remain unknown.

## Validation and next evidence

The active suite passes 174 tests, including ten new circling/scope tests covering
distance conservation, unchanged raw paths, month boundaries, missed gate entry
between observed hits, first-arrival entry, overlapping/missing gates, rejected
gaps/speed jumps/invalid points, nonoverlapping episodes and fixed control weights.
Both generated figures were visually inspected; `VALIDATION.json` records the
real-run distance, membership, source identity and segment checks.

Next, review the seven episode intervals against flight-specific ATC, traffic,
weather and runway evidence before marking any turn unrelated to a launch.
Resolve crossing-endpoint compatibility independently of the observed outcome;
do not tune gates until a preferred distance difference appears. Continue the
baseline-interacting Hawaii common-segment feasibility work documented in
`LAUNCH_EFFECTS_REVIEW.md` without inferring whole-flight distance across gaps.
