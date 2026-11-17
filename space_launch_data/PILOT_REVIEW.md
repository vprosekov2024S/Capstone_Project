# LAX → SFO national-track pilot, November 5, 2026

Latest evidence report:
`../impact_modeling/pilot_lax_sfo_evidence_2026-11-05/index.html`.
Population extraction:
`../impact_modeling/pilot_lax_sfo_national_2026-11-05/index.html`.
These extend the completed unified July pipeline; no research approval is inferred.
The earlier `pilot_lax_sfo_2026-11-05` draft did not filter contaminated proposals
in its support counts. Use the national/evidence outputs above, which do.

## Reproduce from the unified run

```bash
.venv/bin/python space_launch_data/pilot_route_review.py \
  --run impact_modeling/pipeline_july_2026_complete_2026-11-05 \
  --out impact_modeling/pilot_national_next
.venv/bin/python space_launch_data/pilot_route_context.py \
  --pilot impact_modeling/pilot_national_next \
  --out impact_modeling/pilot_evidence_next
```

Use fresh output directories. The first command reads explicit national source
paths from the unified cleaning manifest, extracts only candidate IDs and five
track columns, clips to independently sourced BTS airborne bounds, and applies
existing QC. It does not download missing surveillance. The second command reuses
that result and the unified cleaned weather, applying surface, population and
captured-advisory checks. These are explicit follow-up commands; they are not yet
additional stages in the unified runner. Do not claim that `pipeline.py run`
automatically executes this national-route pilot.

## Population and measurement

The target population is available BTS reporting-carrier LAX → SFO records.
Completed/nondiverted journeys enter the candidate airborne estimand; cancelled
and diverted records remain visible in the population audit. This is not a census
of all commercial traffic. Header identity candidates use mapped ICAO callsign
carrier and numeric flight number plus source timestamp bounds. Selection has no
launch-distance, polygon-entry or header-route requirement. Header route conflicts
remain evidence that prevents passing the scope screen; airport endpoints and
independent raw BTS clocks must also agree.

There are 1,118 reporting records, 1,113 completed/nondiverted journeys, 1,102
journeys with header candidates, 1,085 observed source/BTS associations, and 862
journeys passing candidate airborne scope QC. Eleven completed journeys lack
header candidates; 240 have candidates but lack a passing eligible scope. Five
reporting records are cancelled. No newly eligible scope is absent from the
earlier geographic export for this route. This does not prove the geographic
selection is harmless on other routes or that missing flights have no effect.

Scope QC remains 120 seconds maximum gap, 750 knots maximum implied speed,
≤120 seconds missing at each BTS airborne boundary and ≤10 km to each airport.
Source scopes supporting multiple BTS journeys are rejected as ambiguous. One
scope per physical BTS key is selected by passing QC and boundary coverage,
never distance. No source scopes are stitched or missing paths interpolated.
All identity/scope/cohort/timing scientific review flags remain false.

Scheduled BTS departure is the predeclared `[start,end)` membership anchor.
Realized delay, first observed overlap, polygon entry and added distance do not
assign membership. This is a pilot scheduling estimand, not evidence of intended
passage through a restriction or proof of individual exposure. Actual activation
and a reviewed passage/exposure design are still necessary.

## Pilot selection and current evidence

Only control proposals passing the existing temporal source-extent and known
reservation/120-minute guard screens count. Source footer extent is an upper
bound on availability, not proof of continuous surveillance or a complete event
population. Exact aircraft type, Pacific weekday/hour and equal-duration weekly
windows define candidate strata. Require three common controls across retained
strata; control sets for different strata cannot simply be added together.

Before inspecting distance outcomes, retain strata with ≥3 candidate controls,
exclude multi-interval or source-extent-incomplete events, and choose the event
with the most retained launch journeys (earliest date breaks ties). Excluded
strata narrow the pilot population and need selection-bias review.

This selects July 21's published reservation, 14:00–18:30 UTC / 07:00–11:30 PDT,
with five retained aircraft/hour strata and five candidate journeys. Three
additional launch-side strata lack three controls and are excluded explicitly.
July 7, 14 and 28 are the three common candidate control dates. Fifteen
stratum/control pairs have comparable endpoints and complete endpoint surface
observations; only the five July 14 pairs pass both the exploratory surface
pattern and retention-difference screens. July 21 retains 8/11 scheduled completed
route journeys, versus 10/10, 9/11 and 11/11 on July 7, 14 and 28 respectively.
Those route-level retention comparisons include all aircraft/time strata, so
they are a population diagnostic rather than a group-specific approval.

New public FAA primary-domain captures identify SFO GDP publications on all four
dates, all at program rate 36; scopes, conditions, periods and subsequent revisions
are not identical. July 14 also has a ZOA LEO/LEO 2 reservation issue whose geometry,
altitude and actual LAX–SFO applicability remain unresolved. A July 7 20:00 plan
reports the GDP cancelled but does not timestamp the actual cancellation.
`review_sources/pilot_advisory_evidence.json` preserves these captures separately
from the older comparison ledger. Published program timing is not actual flight
applicability or launch-closure timing. Neither automatically exclude GDP days
nor treat equal published rates as proof of comparability.

## Next evidence to obtain

Actual component activation/reopening and complete amendment/attempt history are
still unavailable. The [FAA February 29, 2024 joint CDM executive summary, pages 6–7](https://tfmlearning.faa.gov/assets/media/SpaceOPS/FAA%20ATO%20Aviation%20and%20Space%20Joint%20CDM%20Meeting%20-%20Executive%20Summary%20-%20February%2029%202024%20FINAL.pdf)
identifies an AJR-1800 source used by AJR-G's Space Launch Impact Report with
planned/actual times and geometries. Public availability of a July 2026 export
has not been established. A limited local and connected Drive search did not
find the required export. Do not retry the denied historical NOTAM origin.

`review_sources/actual_closure_request.md` is a ready-to-review request for the
CNA sponsor/FAA custodian, covering all eight missions, component geometry,
activation/release, attempts/amendments and related traffic initiatives. **It has
not been sent.** Sending requires explicit user authorization.

Continue with authoritative timing, complete GDP/reroute revisions and applicability,
LEO geometry, en-route winds/weather, physical identity and differential missing
population evidence. Only one candidate control currently passes the available
weather/retention screens; actual timing alone cannot make this model eligible.
Seek additional comparable dates with surveillance, or document/review a justified
comparison redesign and sensitivity; do not loosen rules just to obtain an effect.
No model inputs were promoted and no historical launch effect was estimated.
