# Expanded Pacific study: four-part follow-up

This four-part report: `../impact_modeling/pacific_lax_clock_review_2026-11-30/index.html`.
The later `FIVE_CASE_VALIDATION.md` and
`../impact_modeling/pacific_five_case_validation_2026-11-30/final/index.html`
add source accuracy, wind/control checks and partial recovery of 28 archived
notices / 52 component-time blocks. That supersedes this report's zero-recovered
new-boundary inventory, while leaving all original comparisons unchanged.
Original matching, gate map and departure-clock pass:
`../impact_modeling/pacific_expanded_review_2026-11-30/index.html`.
July results are preserved. The study period remains June–August 2026.

## 1. Candidate flight matching

All 4,328 new-month reporting rows remain, including 41 cancelled/diverted rows.
There are 4,210 journeys with candidate identity support. Carrier/flight number
and source-time overlap define candidate pairs, with endpoint disagreements,
duplicate reporting/header keys, multi-journey source identities, missing points
and raw WheelsOff/WheelsOn checks retained. Source IDs are namespaced by file.
This is not verified physical identity or a scientific approval.

One source scope per reporting key is selected using the earlier airborne/
boundary-coverage rule, never coastal distance or its sign. Each month's
`all_source_segments.csv` retains every alternative. Scopes are not stitched.

## 2. Comparable coastal sections

The unchanged exploratory gates are 75km around LAX and 121W, with 120W/122W
sensitivity. Outbound uses the first QC-contiguous departure prefix; inbound uses
the last QC-contiguous arrival suffix. A rejected link outside both gates may be
outside the measurement, but a rejected link inside cannot be bridged or replaced
by a later block. QC remains 120s maximum gap / 750kt implied speed.

There are 3,111 measurable selected primary candidates: 1,625 June / 1,486 August.
All 12,984 journey/gate rows remain, including failures. Three circling episodes
on two candidate journeys remain uncorrected. Exact UTCs/callsigns and unsent
cause-review requests are in `circling_followup_requests.csv`. No chord subtraction
is applied, and missing oceanic sections remain missing.

## 3. Restriction and timing sources

Public FAA ATCSCC collection saved all 63 requested UTC-day indexes. A bounded
title screen selected 1,235 advisories. Three transient failures were retried in
`../impact_modeling/pacific_faa_context_complete_2026-11-30/`; its manifest references
original captures and retries, preserving previous failed attempts.

There are 1,678 literal named Vandenberg primary/backup plan-history records.
Fourteen of fifteen missions have a matching published planning interval;
USSF-366 remains unresolved. The selected clock is the latest publication issued
no later than its start, on the catalog event's Pacific date. Primary/backup dates
and all revisions remain separate. Later completion reports do not set the clock.
The retries changed no selected interval (`planning_window_retry_changes.csv`).

These are **published FAA mission-plan clocks**, not component NOTAM validity,
activation, reopening or liftoff. No new component geometry/time blocks or actual
activation/release records were recovered. Previous MaxQ captures and a fresh
independent public map/history audit remain leads. Historical launch catalog
entries, undated shapes and marine warnings are not historical airspace blocks.
See `restriction_boundary_coverage.csv`, `restriction_component_blocks.geojson`
and exact **unsent** `restriction_evidence_requests.csv`. The denied historical
FAA NOTAM archive was not accessed or bypassed.

## 4. Fixed-control descriptive comparisons

The original departure-clock pass exposed an inbound timing mismatch: the LAX
coastal section may occur hours after Hawaii departure. That original pass is
preserved. A separate sensitivity was declared before computing its results:
scheduled LAX departure outbound / scheduled LAX arrival inbound. Inbound UTC
arrival uses scheduled departure plus CRS elapsed and is checked against raw
CRSArrTime at LAX. Actual delay and observed distance do not assign membership.
This schedule proxy is not an approved intended-passage anchor.

Three nearest within-month Pacific weekdays are fixed before distance inspection;
later dates win equal-distance ties. All other weekday candidates remain visible.
Other launch days are flagged as unresolved context, not automatically discarded.
Missing peers/unknown aircraft can block a result. Route/aircraft/hour strata and
the 10km crossing-endpoint screen are unchanged. Date means receive equal weights.

| Primary target/window records | Count |
| --- | ---: |
| Missing target or fixed peer segment | 87 |
| Missing fixed aircraft/hour peers | 68 |
| Gate endpoints differ | 59 |
| Identity/clock/route unresolved | 4 |
| Distance screens pass | 5 |
| Total | 223 |

All five passing primary measured segments overlap their assigned planning clock.
This is not active exposure proof. Their differences are only about -0.03 to
-0.29km, below the 10km endpoint-screen tolerance and not a resolved causal signal
or accuracy claim. Three have complete endpoint surface samples; one passes the
exploratory surface-pattern screen. All still need en-route weather, traffic,
physical identity, intended-passage and component activation review.

Across all gates, 14/670 records have numerical comparisons. Do not count gate
variants as independent flights. The context audit retains 563 window/route/hour
population rows and 390 retention checks; 139 exceed the exploratory 20pp flag.
These flags do not exclude flights or dates. Three published endpoint program/
proposal/cancellation records have no candidate destination/time overlap. This
bounded search does not prove absence of traffic restrictions, complete revision
history or actual departure-scope applicability. All scientific flags stay false.

## Reproduce and validate

Use fresh output directories. Reusing completed local preparation requires no
NASA session. Public FAA collection is separate:

```bash
.venv/bin/python space_launch_data/pacific_review_sources.py \
  --out impact_modeling/pacific_faa_context_next

MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py expanded-pacific-review \
  --config space_launch_data/pipeline_configs/pacific_expanded_review.json \
  --sources impact_modeling/pacific_faa_context_complete_2026-11-30 \
  --out impact_modeling/pacific_expanded_review_next

MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py pacific-lax-clock-review \
  --review impact_modeling/pacific_expanded_review_next \
  --sources impact_modeling/pacific_faa_context_complete_2026-11-30 \
  --out impact_modeling/pacific_lax_clock_review_next
```

The latest run's `validation_tools/validate_review.py` independently checks all
14 equal-date baselines, remeasures 24 clips, verifies 4,328 keys / 12,984 gate rows /
2,640 memberships and produces the five primary weather/retention summaries.
All 310 tests pass; both figures were visually inspected. Code snapshots and
hashes accompany both runs. Analysis-table hashes do not replace the large raw
archives' metadata-only identities.

Remaining evidence: June 1 surveillance and boundary tails; USSF-366 planning
association; original component vertices/altitudes/independent time blocks and
amendment/attempt history; actual activation/release; physical identity and
passage anchors; en-route weather and advisory applicability. No causal launch
effect or forecast has been established.
