# Five fixed Pacific comparisons: evidence review

The later full-population audit covers all 223 primary target/window records:
`COHORT_EVIDENCE_AUDIT.md` and
`../impact_modeling/pacific_cohort_evidence_2026-12-01/final/index.html`.
It preserves these five cases and expands the timing-request inventory to 14
distinct candidate journeys, without approving effects or changing controls.

## December 1 timing follow-up

Latest follow-up: `../impact_modeling/pacific_evidence_followup_2026-12-01/review/index.html`.
The original report below remains a preserved snapshot. All five cases, original
controls and 20 memberships / 16 distinct candidate journeys are unchanged; the
223-record parent population remains intact.

- Two distinct DL427 journeys produce source-link request brackets, not exact
  entry/exit estimates: August12 **03:24:38–03:26:25 UTC** (CARF08/114) and August19
  **03:22:51–03:24:36.1 UTC** (CARF08/303). Nine/eight accepted hit links respectively;
  each journey appears twice as target/control. Separate components and disjoint
  runs remain separate. Actual activation/release is still unknown.
- Read only the first five lines of all 11 previously audited raw gzip files:
  IFF2.15 / ATAC SkyViewer Flight Processor4.9.184. Before/after metadata identities
  match the earlier literal-row audit. These are not full-file content hashes or
  accuracy calibration. The exact-version NASA clarification remains unsent.
- Review of the captured FAA bundle found one explicit mission-status line:
  Starlink17-50 success reported August19 08:45UTC, after the target passage.
  Success wording supplies no actual component release time.
- A Vandenberg search-index excerpt offers an announced USSF-366 launch-window
  lead: August15 14:52–18:52Pacific, conditionally August15 21:52–August16 01:52UTC.
  AS804's August14 service-date control coastal segment occurs earlier on August15
  about11:27–11:42UTC. The original announcement returned403 and was not captured;
  the excerpt remains unconfirmed. No FAA plan/component or earlier unrestricted
  airspace is established, and the control remains unapproved.
- Reviewed MaxQ15-20/15-22 pages yielded no new CARF text. Near-coastal15-20 and all
  15-22 component coverage remain missing. Denied sources were not bypassed.

The timing chart was visually inspected. The current suite passes **345 tests**,
including source gaps, disjoint requests, UTC boundaries, reused memberships,
raw-header identity and conditional calendar conversion. No causal effects,
measurement corrections or scientific approvals were created. FAA and NASA
requests in the report are drafts and have not been sent.

```bash
MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py pacific-evidence-followup \
  --case impact_modeling/pacific_five_case_validation_2026-11-30 \
  --boundaries impact_modeling/pacific_five_case_validation_2026-11-30/restriction_recovery/parsed_daily \
  --faa-manifest impact_modeling/pacific_faa_context_complete_2026-11-30/source_manifest.json \
  --leads space_launch_data/review_sources/pacific_followup_leads_2026-12-01.json \
  --out impact_modeling/pacific_evidence_followup_next
```

## November 30 full review

Latest report:
`../impact_modeling/pacific_five_case_validation_2026-11-30/final/index.html`.
This follows `EXPANDED_PACIFIC_REVIEW.md`. All five prior primary distance-screen
passes and all original controls remain. This diagnostic subset does not replace
the 223-record primary population or become an impact-model cohort.

## What ran

- Five cases / 20 target-control memberships / 16 distinct candidate journey keys.
- Original distances independently reproduced and decomposed into endpoint chord
  plus observed path excess. Both are diagnostics, not corrections or circling
  subtraction. No original track, source choice, gate or control date changed.
- Point-spacing sensitivity at factors 1, 2 and 4 retained endpoints and enforced
  the existing 120s/750kt QC. Unmeasurable thinned peers remain missing; dates are
  equally weighted. Thinning is not a formal position-error bound.
- All 63 requested gate-bracketing raw IFF rows matched literal timestamps and
  coordinates across 11 exact raw gzip files. Before/after metadata identities
  were checked; entire large sources were not content-hashed. coord1/coord2
  accuracy literals are 0.5 (32 rows) or 5.0 (31); all altitude-accuracy fields are
  blank. Units/default codes and calibrated uncertainty remain unverified. Do not
  convert these literals to metres, NM, degrees or confidence intervals without
  source-specific evidence. The exact unsent clarification is in the report.
- Twenty-three archived GFS f000 cycles / 138 bounded GRIB ranges yielded 1,380
  model-cell values at six fixed sites, four wind pressure levels and surface
  CAPE/whole-atmosphere simulated reflectivity. All 240 fixed-date wind comparison
  cells remain. These are model estimates, not direct weather observations or a
  distance/time/fuel correction. Coastal modeled vector differences have case
  medians about 8.1–13.8kt, maxima about 12.3–22.5kt; no weather approval follows.
- Sixteen IEM SIGMET/CWA captures yielded 7,647 processed polygons, with 50
  geometry/source records unassessed. No recovered polygon/time intersection was
  found for the 20 memberships. This does not establish clear weather, complete
  oceanic weather coverage or complete cancellation/revision history. IEM
  documents beta CWA parsing and unprocessed cancellation statements.
- FAA review retains 493 literal context facts around observed coastal clocks.

## Control and measurement findings

The August 11 and August 18 DL427 cases use each other's launch-period journey
as a control. Two control memberships overlap another mission's published plan
on its catalog Pacific launch date. Both must be reviewed before calling them
unaffected controls; no automatic exclusion or replacement is applied. The AS804
case has one control-day mission without a matching plan (USSF-366), which remains
unknown rather than unrestricted. All five cases remain unvalidated.

Original signed differences remain about -31 to -289 metres. Endpoints differ by
up to 8.31km at the entry gate and 0.67km at the airport gate, within the existing
10km exploratory screen. These are actual endpoint separations, not estimated
position error. Individual segment lengths change by up to about 0.22km at
factor-2 thinning and 0.47km at factor-4 thinning. Comparative changes are shown
separately. Neither this sensitivity nor source bracket lengths defines true
measurement uncertainty. A launch-driven saving is not established.

## New partial restriction recovery

An independent public archive supplied literal CARF/ICAO notice transcriptions:
`../impact_modeling/pacific_five_case_validation_2026-11-30/restriction_recovery/parsed_daily/`.
There are **28 notice records / 52 component-time blocks**:

| Mission group | Notices | Independent published blocks |
| --- | ---: | ---: |
| 17-49 | 13 | 19 |
| 17-50 | 13 | 19 |
| 15-20 | 2 | 14 |

The snapshots include explicit coordinates, SFC–UNL limits and source-specific
UTC intervals, preserving separate primary/backup dates. Seven daily periods
are expanded from item D, not joined across their inactive gaps. The limited
parser handles single dates, explicit date ranges and simple daily clocks;
FAA ICAO NOTAM format training documents that DLY is optional. Unsupported
curves, ambiguous schedules, cancellations and dateline geometries are rejected.
Current strict re-parsing reproduces all 28 records / 52 blocks.

No original FAA archive was accessed. Notamify direct retrieval returned 403 and
requests to that site stopped. Public Space Notices pages were independently
captured. A missing/empty entry page was not treated as evidence of no restrictions.
All primary-source authentication, complete-footprint/history and actual
activation/release fields remain false. The marine examples were not substituted
for airspace notices. Starlink 15-22's component records remain missing here.

Four component-hit memberships represent **two distinct candidate journeys**:
DL427 on August 11 / August 18 service dates, each appearing once as target and
once as the other case's control. Accepted links intersect archived Area A
geometry during 02:00–06:23 UTC validity on August 12 / August 19, respectively.
This is not proof of actual activation, violation, enforcement or forced rerouting;
the airspace may have been released before passage. Do not count four affected
flights or infer reopening from the published end. Missing components remain unknown.

## Reproduce

Use explicit saved inputs and fresh output directories. Sources, intermediate
attempts and original reports are preserved. Current command sequence:

```bash
MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py prepare-pacific-case-validation \
  --out impact_modeling/pacific_five_case_next

.venv/bin/python space_launch_data/pacific_case_sources.py \
  --case impact_modeling/pacific_five_case_next \
  --out impact_modeling/pacific_five_case_next/sources

.venv/bin/python space_launch_data/pacific_raw_accuracy.py \
  --requests impact_modeling/pacific_five_case_next/raw_accuracy_requests.csv \
  --out impact_modeling/pacific_five_case_next/raw_accuracy

.venv/bin/python space_launch_data/pipeline.py recover-pacific-archived-notices \
  --sources impact_modeling/pacific_five_case_validation_2026-11-30/restriction_recovery \
  --out impact_modeling/pacific_archived_notices_next

MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py validate-pacific-cases \
  --case impact_modeling/pacific_five_case_next \
  --boundaries impact_modeling/pacific_archived_notices_next \
  --out impact_modeling/pacific_five_case_next/final
```

The latest `final/VALIDATION.json` verifies original baselines, 16 accepted clips,
48 thinning records, source identities, 63 raw rows and all notice blocks. Three
figures were visually inspected. **333 tests pass.** Raw large-file identities
remain metadata-only. No scientific flags, distances, controls or causal effects
were promoted. Exact component/activation and NASA accuracy requests are unsent.

Next evidence: authenticated notice/amendment/attempt history and actual release
covering the two Area A passages; missing 15-20 coastal / 15-22 components;
control-day USSF-366 timing/identity; direct or independently supported weather and
traffic applicability; calibrated source accuracy and physical-flight identity.
