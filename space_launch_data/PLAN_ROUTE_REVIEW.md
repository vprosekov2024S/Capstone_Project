# Recorded coastal flight-plan routes — November 16, 2026

Latest report:
`../impact_modeling/coastal_plan_routes_2026-11-16_complete/index.html`.
This follows `COASTAL_FEASIBILITY.md` and `COASTAL_EVIDENCE_FOLLOWUP.md`, using
the same four July 13 targets and twelve July 6/20/27 controls. No journey,
fixed control date or rejected track link is removed or replaced.

## New evidence

The source audit extracts 272 type-4 plan messages for the 16 selected national
source associations from six original compressed IFF files. Every message keeps
its original decompressed line number, receipt time, source, message type,
literal callsign, route text and coordination fields. All 272 fall within the
existing importer category rule (1/4).

The literal raw/imported message multisets match on timestamp, callsign,
aircraft, origin, destination, route and category for all 16 associations.
Imported records transformed by the existing cleaner also match the cleaned
message multisets. The cleaner intentionally changes question-mark placeholders
to null; that is recorded missingness, not a changed route. Counts/duplicate
multiplicity are checked rather than relying on set membership.

Thirty-four messages have literal callsigns different from the selected header
(numeric strings or `UNKN` in this sample). None carries usable route text.
All remain in the source audit; snapshots use only the exact selected callsign.
These literal differences are unresolved source/identity context, not proof of
another physical flight or a reason to merge/delete track observations.

## Chronology and missing fields

The report computes two fixed snapshots per journey, using messages strictly
before each cutoff:

- Before the published target start / aligned control start: route text exists
  for all four targets and nine controls (13/16). The three unavailable cases
  remain unavailable. Their later messages cannot be pulled back into this cutoff.
- Before BTS-derived wheels-off: an earlier nonempty route exists for all 16.
  However, every journey has a newer message with unavailable route text. The
  older route is displayed with its age and this warning; it is not promoted to
  a verified current clearance.

Same-time conflicting route texts produce an unresolved snapshot, never an
arbitrary chosen route. The observed population has no such tie at the selected
snapshots. Same-aircraft/Pacific-hour peers on all three original dates remain
in the 24 text-comparison rows (12 pairs × two cutoffs), including missing texts.

Only case/whitespace and a trailing destination `PHNL/HHMM[SS]` or `HNL/HHMM[SS]`
ETA are normalized for text keys. Original strings and internal coordinate/slash
tokens remain intact. Different text is not proof of different geometric paths:
airway expansion, source representation, procedure choice and updates all need
review. The [NASA IFF reference](https://sherlock.opendata.arc.nasa.gov/api/docs/products/IFF.md)
identifies these as received flight-plan messages, including updates; receipt
time is not clearance validity or actual route passage.

## Scheduled population versus flight timing

`flight_window_timing.csv` retains every original schedule-selected journey and
separately compares its BTS-derived wheels-off/on interval to its published-clock
study interval, using `[start,end)` semantics. Missing, reversed or inconsistent
endpoint clocks remain unknown rather than zero. The report shows late actual
departures explicitly, preserving them in the cohort and peer sets.

Three targets and seven controls have positive derived airborne overlap. One
target and five controls depart after their assigned clock interval ends.
The target AAL1313 wheels-off is derived as July 14 04:39 UTC, two hours after
the published 02:39 UTC end; it remains a schedule-selected cohort member.

Zero derived-clock overlap does not establish zero launch impact. Planning or
delays can precede the interval, actual activation/release is unresolved, and the
source association is not independently certified physical identity. The timing
table is a diagnostic, not a new outcome-selected exposure/exclusion rule.

## What this enables next

The recorded coastal route tokens supply concrete candidates for independently
dated navigation-data and intended-passage review. For example, the target UAL2390
message before the clock start contains `LAXX1.ROSIN..FICKY`, while its three
candidate dates contain `SUMMR2.DINTY..DUETS` with differing later tokens. This is
recorded planned-route context, not a measured diversion or a normal-route
counterfactual. Coordinates, historical procedure revisions and source/time
applicability must be established before mapping named fixes or comparing geometry.
Do not substitute present-day navigation coordinates for July data silently.

The original coastal measurement remains available for only 4/16 journeys. The
source jumps remain rejected under 120-second / 750-knot QC. No planned route
fills missing observed track, no full oceanic distance is estimated, and no
scientific flag is promoted. Actual closure timing and weather/advisory review
remain separate evidence tasks.

## Reproduce

```bash
MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py plan-route-review \
  --run impact_modeling/pipeline_july_2026_complete_2026-11-05 \
  --pilot impact_modeling/pilot_lax_hnl_national_2026-11-16 \
  --coastal impact_modeling/coastal_lax_hnl_complete_2026-11-16 \
  --evidence impact_modeling/coastal_evidence_followup_2026-11-16_complete \
  --format-reference impact_modeling/coastal_evidence_followup_2026-11-16_complete/references/NASA_IFF_format.md \
  --out impact_modeling/coastal_plan_routes_next_run
```

This is an explicit pipeline follow-up, not an automatic `run` stage. It reads
only selected source paths from the recorded cleaning/acquisition manifests and
checks plan Parquet schemas before querying. Large source files use metadata-only
identities; extracted raw lines, implementation and small inputs are hashed.
Earlier outputs and source files remain intact.

## Validation

The complete active suite passes 216 tests, including 13 new checks for raw plan
fields, unknown-to-null cleaning, duplicate multiplicity, exact UTC cutoffs,
same-time route conflicts, nonmatching callsigns, missing fixed dates and
half-open/unknown derived flight timing. The new timeline was visually checked.
`VALIDATION.json` records source identities, source round-trips, fixed populations,
snapshot chronology, unchanged flags and independently recomputed clock overlaps;
`test_results.txt` preserves the full suite output.
