# Endpoint and recorded-route review

Latest report:
`../impact_modeling/pacific_endpoint_review_2026-12-01/final/index.html`.
This follows `COHORT_EVIDENCE_AUDIT.md`. It diagnoses all **59 original endpoint
failures**, preserving 250 case-member memberships / 191 fixed target-peer pairs
and 189 distinct selected source associations. The parent 223-record primary
cohort, original controls, gates, tracks and results remain intact.

## What the boundaries mean

The original coastal measurement uses a circle 75km around LAX and the offshore
121W meridian. Flights must cross comparable points on both gates: every fixed
peer must lie within 10km of the target at each endpoint. This is a measurement
comparison screen, not a launch restriction boundary or proof of intended passage.

All 59 endpoint failures exceed 10km at **121W**. Fifty-three also exceed the
screen at the 75km airport gate; six fail only offshore. No case fails only at
the airport gate. Maximum target-to-peer separations reach about131.3km at the
airport circle and408.4km at121W. This locates the incompatibility; it does not
establish why routes differ, whether a turn was unrelated circling or whether
a launch changed the route. Crossing-location variation could itself contain
the outcome of rerouting, so it must not be automatically removed as a nuisance.

## Recorded route text

The stage reads **33 existing cleaned IFF plan tables / 3,555 message rows** for
the exact original selected scopes. No national downloads or raw-gzip scans occur.
Other callsigns/source filenames remain in the audit but cannot supply snapshots.
Route text is retained literally. Normalization changes only case/whitespace and
the explicit destination's trailing ETA, preserving coordinates and interior slash
fields. Procedure tokens are recorded text, not decoded flown paths.

Snapshots are strictly earlier than the cutoff; exact-cutoff messages are excluded.
Latest tied conflicting routes and newer missing route messages remain unresolved.
An older usable message cannot become a current clearance when a later message
has unknown route text. Every scientific/current-clearance flag remains false.

| Snapshot basis | Available memberships /250 | Complete fixed cases /59 | Target-peer pairs with both contexts /191 |
| --- | ---: | ---: | ---: |
| Before assigned published planning-clock start | 108 | 12 | 63 |
| Before BTS-derived wheels-off | 6 | 0 | 0 |

Among189 distinct selected scopes,128 have no captured eligible message before
derived wheels-off,57 have messages but missing latest route text, and four have
usable pre-off context (six reused memberships). Missing captured messages/text
do not mean no plan was filed. First captured-message time is not route filing
time. The requests retain exact source IDs and derived cutoff UTCs.

Of63 pre-planning-clock pairs with both route texts, five normalized strings match
and58 differ. Sixty pairs have both arrival-procedure tokens:24 match and36 differ.
These are source-text diagnostics, not reroute counts or explanations. Coordinate
updates, amendments and procedures can change text; the earlier complete plan and
clearance history remains unknown. No full fixed case has pre-off route context,
so this source does not establish an independent intended route for these cases.

## Declared common-section feasibility

Before computing these new feasibility results, the scope was recorded in
`../impact_modeling/pacific_endpoint_review_2026-12-01/scope_declaration.json`.
Both120W and121W were already declared study meridians. The new sensitivity keeps
only their intervening section inside the original accepted primary coastal clip,
reuses the original121W crossing exactly and finds the first direction-consistent
120W crossing. It retains the10km endpoint screen,120s/750kt QC and every fixed peer.
It excludes part of the original scope and potentially part of a launch footprint;
it is not a corrected track, circling subtraction or approved replacement study.

The test covers **all223 primary target records** and all original fixed dates.
All516 measurable source associations have an observed section. At case level:

| New scope feasibility | Records |
| --- | ---: |
| Original selected target/control clip unavailable | 89 |
| Fixed metadata peers missing | 70 |
| New section endpoints still differ | 59 |
| New section endpoint screen passes | 5 |

These are new-scope status categories with their own ordering; they do not replace
the original87/68/59/5/4 counts. **All59 original endpoint failures still fail.**
The five passes are the same original distance-screen cases. No new signed distance
difference, launch effect or approved comparison was created. Further gate tuning
was not performed. Rejected links, oceanic gaps and observed turns were preserved.

## Outside records and validation

The report includes the14 distinct published-component passage requests, exact
route-history requests and a plain-text sponsor/FAA and NASA draft. These are
**unsent**. Actual activation/release, complete/amended original notices,
independent intended passage, physical identity, source accuracy and complete
weather/traffic attribution remain unresolved. The NASA draft explicitly concerns
the earlier audited IFF2.15 / ATAC SkyViewer4.9.184 files; that build/accuracy is
not generalized to all189 scopes.

The full suite passes **372 tests**. Tests cover endpoint direction, preservation
of the original121W gate, gap rejection, fixed missing peers, exact UTC cutoffs,
route tie/missingness, ETA-only differences, source/callsign conflicts and pipeline
dispatch. The endpoint figure was visually inspected. Independent delivered-output
checks are saved beside the report in `VALIDATION.json`.

```bash
MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py pacific-endpoint-review \
  --cohort impact_modeling/pacific_cohort_evidence_2026-12-01/final \
  --tracks impact_modeling/pacific_expanded_review_2026-11-30 \
  --declaration impact_modeling/pacific_endpoint_review_2026-12-01/scope_declaration.json \
  --out impact_modeling/pacific_endpoint_review_next
```

Next: obtain complete earlier plan/clearance and component-status histories using
the exact request ledgers, and investigate route/weather/traffic explanations
without using the observed distance sign to select peers or redefine gates.
