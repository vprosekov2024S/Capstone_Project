# TM3 flight and comparison preparation

The November 5 run is in
`../impact_modeling/cohort_preparation_2026-11-05/review.html`.
It advances flight/route/scope selection and comparison planning. It does not
approve research cohorts, estimate launch impacts or generate forecasts.

## What the real-data run established

- Screened all 31,306 source-scoped tracks against local BTS records using a
  documented eight-carrier code subset, exact numeric flight identifier and
  directed airport pair, and overlapping observed/BTS airborne times.
- Found 7,333 unique associations; 5,514 recovered a previously unresolved route
  using estimated header airports corroborated by that independent record match.
  An association remains distinct from certified physical/commercial identity.
- Derived UTC airborne bounds in the existing collector use scheduled departure,
  departure delay, taxi-out and BTS AirTime. All 7,333 also agree with separate raw
  WheelsOff/WheelsOn clocks in each airport's timezone, within one minute.
- Clipped only to those independently sourced bounds and reran unchanged
  120-second gap / 750-knot QC. No missing segment was joined or interpolated.
- Retained 4,935 candidate observed airborne scopes across 79 directed routes.
  Of these, 3,744 failed whole-scope QC before the airborne clipping. Original
  failures remain in `flight_scope_review.csv`; neither the old diagnostics nor
  the primary QC thresholds were changed.
- Checked endpoints within 10 km of the airport and observed boundary coverage
  within 120 seconds. Among selected candidates the largest missing boundary
  spans are 96.112 seconds after takeoff and 64.57 seconds before landing. These
  tails remain unobserved; the candidate distance does not include an invented
  continuation. No scope/commercial/cohort/timing review flag is approved.
- Proposed 160 weekly comparison pairs around 10 separate published temporal
  slices. Thirty-two proposals fit observed source bounds and avoid all recovered
  reservation blocks, including alternate attempts, with a two-hour guard.
- Created 1,141 candidate flight/window rows and prepared their observed-distance
  measurements. The same aircraft/route/Pacific-weekday/two-hour strata yield
  47 groups with three candidate control dates. Fourteen of those groups have
  partial launch-side source extent, leaving **33 planning-support candidates**.
  These are not 33 validated effects or complete launch events.
- Inventoried endpoint weather and BTS traffic for 589 candidate route/windows.
  Surface station observations do not establish en-route weather coverage.

The 33-group screen is an upper bound before intended-passage timing, consistent
population selection, endpoint comparability and external-factor review. Different
strata may use different control dates; the final impact model additionally
requires a common set of three reviewed controls across retained event strata.

## Immediate route priorities and known gaps

The largest candidate route sets are LAX → SFO (862), SAN → SFO (534),
SFO → SAN (390), SAN → SJC (375) and LAX → SJC (328). These are data-availability
priorities, not affected-flight counts. LAX → SFO and SAN → SFO provide practical
pilot review sets because both endpoints also occur in the local weather sample.

The July 10 Pacific evening reservation extends beyond the available July 10
source file into the missing July 11 source file. The July 31 evening reservation
extends into missing August 1 source data. Those whole event populations are
incomplete even if individual observed flights pass QC. Exact UTC requests for
these and missing comparison periods are in `additional_data_requests.csv`.

Transporter 17 has three disjoint slices touching its Pacific launch date,
including a distant North Pacific component and an alternate attempt beginning
late that evening. They are retained separately, not treated as one continuous
closure. Actual activation and attempt association must be resolved before
choosing the final event interval. The current model requires one reviewed
contiguous analysis interval per event; do not sum slices as independent events.

Restriction membership uses broad observed airborne overlap rather than requiring
entry into a polygon. The proposed reference time is first observed overlap, not
independently supported intended restriction passage. This avoids automatically
excluding reroutes that never entered a reservation, but it cannot establish
exposure or classify a flight as affected.

The upstream 100 km route-selection export may omit detours or routes that never
entered that selection region. Commercial identity, route completeness and
selection bias still need review before promoting the candidate cohort.
Unmapped/alphanumeric callsigns and missing BTS associations remain unresolved;
they are not declared noncommercial or absent traffic.

## Remaining evidence before impact estimation

1. Confirm physical/commercial identity and a consistent complete-flight or
   common-segment population. Review the observed boundary tails explicitly.
2. Obtain actual reservation activation/release and amendment/attempt history.
   Published notice times remain a planning basis only. See
   `review_sources/restriction_timing_followup.md` for a bounded public FAA
   advisory follow-up and an SFO disruption requiring review.
3. Establish intended-passage/selection anchors, common event-level control sets,
   weather including relevant en-route conditions, traffic and other restrictions.
4. Resolve partial source dates and the multi-interval event design before final
   population counts or projection eligibility are asserted.
5. Promote only supported inputs to the main model, then run historical estimates,
   placebos/sensitivity and, afterward, the sourced scenario simulation.

## Reproduce

From `/home/victorprosekov/Capstone_Project`, use fresh output directories:

```bash
.venv/bin/python space_launch_data/build_cohort_candidates.py \
  --route-export space_launch_data/filtered_sherlock_routes/2026-07/routes_100km_d2b8620ee0d5 \
  --diagnosis impact_modeling/track_diagnosis_2026-11-03 \
  --bts space_launch_data/cleaned/2026-07/non_sherlock/flights.parquet \
  --airports space_launch_data/cleaned/2026-07/non_sherlock/airports.parquet \
  --restrictions space_launch_data/restrictions/july_2026/restriction_windows.geojson \
  --out impact_modeling/cohort_preparation_new_run

.venv/bin/python space_launch_data/memo_pipeline.py prepare \
  --tracks impact_modeling/cohort_preparation_new_run/airborne_track_points.parquet \
  --cohort impact_modeling/cohort_preparation_new_run/flight_cohorts.csv \
  --out impact_modeling/cohort_preparation_new_run/prepared

.venv/bin/python -m unittest discover -s space_launch_data/tests -v
```

The builder saves identity associations, source/clock/scope checks, original QC
outcomes, clipped observations, component links, provisional cohorts, broad/fine
support audits, external-factor availability, source bounds and exact data
requests. Input/code identities and configuration are in `manifest.json`.
Large track identities use path/size/mtime, explicitly not content hashes.

`flight_cohorts.csv` has the preparation-stage schema; the richer
`flight_cohort_candidates.csv` contains additional evidence and measured values.
The main `memo_inputs/*.csv` remain empty review templates. Generated draft
windows/cohorts and false review flags are not silently installed as approved
research inputs. `prepare` can measure these drafts; the historical model cannot
interpret them as verified activation or reviewed comparable populations.
