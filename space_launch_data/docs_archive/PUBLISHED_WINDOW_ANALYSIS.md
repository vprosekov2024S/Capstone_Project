# Published-window routing analysis

The November 10 deliverable runs observed distance comparisons using the recovered
published reservation periods. It does not wait for actual FAA activation data.
It is a descriptive launch-period study; verified activation analysis and future
forecasting keep their existing evidence requirements.

Latest result: `../impact_modeling/published_window_project_2026-11-10/index.html`.
Meeting notes: the same output's `RESULTS.md`.

## Run from the prepared project data

```bash
.venv/bin/python space_launch_data/pipeline.py published-analysis \
  --run impact_modeling/pipeline_july_2026_complete_2026-11-05 \
  --pilot impact_modeling/pilot_lax_sfo_national_2026-11-05 \
  --review impact_modeling/pilot_lax_sfo_evidence_2026-11-05 \
  --out impact_modeling/published_window_next_run
```

Use a fresh directory. The command uses existing cleaned/checked project inputs;
it does not claim new downloads. If upstream data need refreshing, run the
collection pipeline and national pilot commands in `PIPELINE.md` / `PILOT_REVIEW.md`
first. `published-analysis` is a new explicit pipeline subcommand, not an automatic
stage inside `pipeline.py run`. The current detailed report supports the previously
selected July 21 LAX → SFO pilot; other routes enter the regional screen separately.

## First results

- Five retained July 21 LAX → SFO candidate journeys averaged **39.1 km shorter**
  than the aircraft/hour-matched, equal-control-date baseline (signed total
  difference −195.5 km across those five journeys).
- Individually using July 7, 14 or 28 as baseline gives mean differences from
  −64.4 to −13.6 km per journey. This range is descriptive, not a confidence interval.
  Only July 14 meets the available surface-weather and retention screens; it
  gives a mean difference of −64.4 km. Full external-factor review is incomplete.
- No mapped target journey or aligned control journey intersects the selected
  component footprints during their published intervals (0/5 target, 0/19 controls).
  This particular sample does not demonstrate a baseline crossing to explain as
  a forced launch detour. Avoidance could occur before actual activation, and
  this screen cannot establish individual exposure or no launch impact.
- The July LAX → SFO inventory covers ten temporal slices for eight catalog missions,
  including Transporter17 disjoint/alternate attempts. Three windows have enough
  structural support for descriptive comparisons; slices are not summed as launches.
- The regional geographic-export screen attempted 136 route/window records and
  produced **28 descriptive comparisons across 20 directed routes**. It preserves
  unsupported records and reasons. These data retain the original geographic
  selection and missing-track limitations, unlike the separately audited national
  LAX → SFO population. There is no pooled regional or monthly effect estimate.

Negative differences are retained. Do not reverse their sign, truncate them to
zero or relabel the five journeys as launch-caused savings. Likewise, positive
regional differences are not evidence that a launch forced a detour.

## Estimand and matching

Membership uses independently sourced BTS scheduled departure in `[start,end)`.
No realized polygon-entry, distance or first observed overlap assigns membership.
Use exact aircraft type, Pacific hour and weekday. Each retained stratum must
have ≥3 candidate controls with the same duration and local start clock, within
the existing proposal horizon, source-extent and known-restriction guard rules.
At least three control dates must be common across the retained strata.

Within each aircraft/hour stratum, calculate the mean observed distance for each
control date and average those date means with equal weights. Subtract from the
target mean, then weight stratum differences by target journey count. This reuses
`launch_periods.group_result`'s distance estimator. It does not call the verified
historical model, promote review fields or emit affected-flight/fuel/cost forecasts.
One date cannot acquire greater weight simply by containing more flights.

The detailed pilot strata/event were selected in the earlier evidence audit,
before inspecting distance outcomes. The regional screen applies the same
structural support rule to all available route/windows and retains exclusions.
Scopes are not stitched. Existing 120-second/750-knot QC and endpoint agreement
remain unchanged. Distance is measured only along accepted observed airborne
scopes; remaining takeoff/landing tails are reported rather than interpolated.

## Sensitivity, maps and interpretation

Outputs include individual control-date comparisons, leave-one-control-out results,
and identical target/control timing shifts of ±30 minutes or trims of 30/60 minutes
at each end. The fixed pilot strata are preserved: if one disappears, the aggregate
is unavailable rather than silently changing the target population. Changed control
timing is rechecked against known reservation blocks plus the 120-minute guard.
These are assumptions, not reconstructions of actual activation.

Maps show actual accepted source trajectories and the published polygons. Control
timestamps are shifted by the target/control window-start difference solely for a
horizontal/time intersection screen. Segments are clipped inside accepted ≤120-second
links; rejected gaps are never bridged. Each component retains its own interval,
source ID, altitude text and `[start,end)` semantics. The mapped pilot components
all state SFC–UNL. Original notice authentication and amendment completeness remain
unverified; an intersection is not proof of enforced exposure.

The next substantive work is to investigate corridors with plausible baseline
interaction and improve common-segment/source coverage, identity, weather and
traffic comparability. Do not select a new event because its observed distance
difference is positive. The current analysis is useful progress without making
the missing FAA records a prerequisite for every output.

## Outputs and checks

- `index.html`, `RESULTS.md`, `summary.json`, `manifest.json`.
- Observed route/boundary, pilot distance and regional comparison PNG/SVG figures.
- Flight/stratum, individual-control, leave-one-control-out and timing CSVs.
- All-July LAX → SFO and regional route/window inventories, retaining exclusions.
- Mapped point Parquet, component GeoJSON/time blocks and footprint/time audit.

The completed suite has 140 passing tests, including equal-date weighting,
negative differences, target-mix weighting, missing fixed strata, endpoints,
half-open membership/component times, control timing contamination, regional
schema/identity and explicit CLI dispatch. Software validation does not approve
scientific review flags or certify an individual flight's operational identity.
