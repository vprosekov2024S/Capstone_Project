# Dated crossing case studies

Latest viewer:
`../impact_modeling/pacific_case_studies_2026-12-01/final/index.html`.

There are **14 case pages, 14 maps and 14 timelines**. Selection uses the complete
distinct published-polygon passage-request inventory, not shorter/longer distance.
This illustrative subset preserves the parent223-record primary cohort. It is
not14 verified affected flights, forced reroutes, violations or active encounters.

## What each page shows

- The original target and every known fixed aircraft/hour peer. All42 original
  control-date slots remain, including10 with no matching known peer. One known
  peer also lacks a measurable coastal section. Missing dates/sections have explicit
  timeline labels; they are never replaced by another date or a straight path.
- Accepted observed coastal sections only:48 case memberships /37 distinct
  candidate journey keys, of which36 source associations have plotted clips.
  Every plotted clip passes the unchanged120s/750kt QC and reproduces its original
  distance. The absent oceanic sections remain missing.
- A coastal detail map plus an overview of every recovered component that overlaps
  the target mission-plan interval, including the remote South Pacific piece.
  LAX and Vandenberg orientation markers are approximate site locations, not zones.
- Separate source-defined component/time blocks with notice IDs, altitude text,
  UTC starts/ends and source links. Five notice blocks per page give70 block
  memberships; they are not70 distinct zones. The two Area-B facility notices
  retain separate source records but identical geometry is drawn once.
- Native-date target/control timelines. Gray is the assigned planning/control
  clock, gold is recovered published validity, colored short bars are observed
  coastal sections and rust marks polygon-crossing link brackets. Gold on the
  control rows comes from that row's actual UTC dates, not a shifted target notice.
  Blank notice coverage is unknown. Each row labels its UTC date; +1d means the
  next UTC day. Delayed passages outside assigned clocks remain visible.

Gold components are a partial inventory with independent clocks, not a continuous
simultaneous closure. Original validity ends are retained, including remote
components extending beyond the target mission-plan end. All52 source catalog
blocks/alternate attempts remain in the exported master GeoJSON. Original-source
authentication, complete amendments/footprints and actual activation/release
remain unverified.

Controls on the geographic map are different dates and are overlaid only to
compare geometry. They are not approved normal/no-launch routes. Reused journeys
are not extra flights. A deduplicated request may first appear as another case's
control; the viewer finds its actual target case using journey/source identity.

## Original results remain

| Case status | Count |
| --- | ---: |
| Missing fixed aircraft/hour peer support | 7 |
| Original endpoints incompatible | 4 |
| Distance/endpoint screens pass, scientific evidence unresolved | 2 |
| A target/control coastal segment missing | 1 |

Only the two originally numerical DL427 cases display their original signed,
equally date-weighted descriptive differences. No new distance difference is
created for a blocked case, and no difference is labeled a launch saving.

## Reproduce

```bash
MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py pacific-case-studies \
  --cohort impact_modeling/pacific_cohort_evidence_2026-12-01/final \
  --tracks impact_modeling/pacific_expanded_review_2026-11-30 \
  --boundaries impact_modeling/pacific_five_case_validation_2026-11-30/restriction_recovery/parsed_daily \
  --out impact_modeling/pacific_case_studies_next
```

The default land layer is the cached Natural Earth context layer used by earlier
scientific maps. It does not reuse the old conceptual routes or circular hazard.
The stage reads explicit derived Parquet inputs and makes no network requests or
raw surveillance-file scans. Source/input/code identities are recorded.

All28 figures were checked with contact sheets and representative full-size
views. The current suite passes **386 tests**. Case-study regressions cover reused
control identities, multiple components, missing peer slots, UTC/[start,end)
boundaries, native control dates, remote components and rejected track gaps.
Independent output checks and the test log accompany the viewer.

## Code cleanup accompanying this stage

See `CODEBASE.md`. Command registration/dispatch now lives in one registry,
unrelated analyses do not load for global help, and the notice-recovery command
shares its argument builder between direct and unified invocation. All21 original
handlers and scientific/orchestration function bodies are preserved. The22nd
analysis command is this case-study stage. Source data and prior outputs remain.
