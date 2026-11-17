# LAX-Honolulu coastal feasibility - November 16, 2026

Latest report: `../impact_modeling/coastal_lax_hnl_complete_2026-11-16/index.html`.
National population audit: `../impact_modeling/pilot_lax_hnl_national_2026-11-16/index.html`.
These follow the unified July run; they reuse available national surveillance and
public BTS data, rather than downloading new data or approving scientific inputs.

## What changed

The earlier geographic export is insufficient for this pilot's population. The
national audit finds 603 reporting records and 600 completed, nondiverted July
LAX-HNL journeys. Of these, 598 have national header candidates. None supplies an
eligible whole-airborne scope under the existing rules; this does not mean no
useful partial segment exists or no launch effect occurred.

For the preselected July 13 window and July 6/20/27 controls, there are four target
and twelve comparison journeys. Eight of those sixteen BTS journey keys are absent
from the earlier geographic candidate inventory. This supersedes its two-target /
six-control inventory for this route/event, not the earlier regional results for
other routes. Source-scope absence and journey-key absence are counted separately.

## Fixed geometric design and results

Before inspecting distance outcomes, the primary exploratory segment was defined
from the first outward crossing of 75 km around LAX to the first westward crossing
of 121W. The exit is the next full westward meridian beyond the selected published
component extent of 120.65W. It is a measurement assumption, not an independently
reviewed intended-passage anchor. All 120W/121W/122W sensitivity variants are
reported without selecting a preferred result by its sign.

Only the initial QC-passing observed prefix may supply these gates. A rejected
link after the exit does not invalidate a fully observed coastal segment. A bad
link before the exit cannot be crossed, interpolated over or replaced by a later
block. Invalid/conflicting point sets remain unassessed. No oceanic path is filled.

| Exit meridian | Measurable selected scopes / 16 | Target comparison support |
| --- | ---: | --- |
| 120W sensitivity | 15 | Three targets fail endpoint comparability; one lacks a required segment |
| 121W primary | 4 | All four targets lack a complete fixed peer set |
| 122W sensitivity | 2 | All four targets lack a complete fixed peer set |

The national pilot's original selected-scope rule is preserved. All 103 header/BTS
source alternatives for the sixteen journeys were audited separately; none of the
nonselected alternatives adds a usable primary segment. Missing observations and
identity limitations remain explicit. No scopes are stitched or selected by distance.

Every target keeps same-aircraft/Pacific-hour peers on all three fixed dates,
including missing peers. Date means receive equal weights. The existing 10 km
crossing-endpoint screen applies. No target has a supported distance comparison
under any of these designs, so no signed launch-distance estimate is published.

One measured control segment intersects a published polygon/time block after
clock alignment. That diagnostic is not actual control-day exposure, proof of
activation or a causal affected-flight count. Realized entry is not required for
population membership. Circling inside a measured segment is retained and audited.

## Specific data-quality finding and next step

All twelve primary failures reach a rejected speed link before 121W. The first
rejected intervals span about 1.5-15.3 seconds and imply approximately 778-1,641
knots, exceeding the unchanged 750-knot rule. These are not simply long gaps in
otherwise accepted oceanic tracking. Some later observations exist, but connecting
them across the rejected links would produce invalid distance measurements.

`missing_coastal_track_requests.csv` records each journey/source association,
last accepted prefix position/time, next rejected position/time, implied speed,
failure reason and exact requested corroboration. The next useful work is source
identity/position review around those pairs; do not drop points or raise the speed
limit merely to obtain more passes. Review gate-crossing comparability separately.
The four-window evidence request ledger also preserves actual activation/release,
amendments, LAX/PHNL weather, coastal/oceanic winds/convection, applicable traffic
programs, identity and intended-passage questions.

## Reproduce and verify

```bash
MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pilot_route_review.py \
  --run impact_modeling/pipeline_july_2026_complete_2026-11-05 \
  --origin LAX --destination HNL \
  --out impact_modeling/pilot_lax_hnl_next_run

MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py coastal-feasibility \
  --run impact_modeling/pipeline_july_2026_complete_2026-11-05 \
  --pilot impact_modeling/pilot_lax_hnl_next_run \
  --out impact_modeling/coastal_lax_hnl_next_run
```

The national extraction reads explicit source paths recorded in the unified
cleaning manifest. The follow-up records its derived point inputs, source hashes,
helper identities, population decisions and gate assumptions. Original large
national track identities remain metadata-only, not content hashes. Neither the
national pilot nor this explicit follow-up is automatically rerun by `pipeline.py run`.

All 189 active tests pass, including ten new checks for partial-scope QC, a gap
after versus before the exit, UTC month boundaries, rejected speed links, missing
departure coverage, endpoint comparability, fixed peers, duplicate journeys,
nonfinite distances and equal-date weighting. The figure was visually inspected;
`VALIDATION.json` records real-run population and segment checks. No scientific
approval flag was promoted. Dated previous evidence and outputs remain intact.
