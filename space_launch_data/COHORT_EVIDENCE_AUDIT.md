# Full primary-cohort evidence audit

The later `ENDPOINT_REVIEW.md` and
`../impact_modeling/pacific_endpoint_review_2026-12-01/final/index.html`
diagnose all59 endpoint failures and recorded plan context. Every failure differs
at121W; the declared120W–121W sensitivity resolves none. Original results below
remain unchanged.

Latest report:
`../impact_modeling/pacific_cohort_evidence_2026-12-01/final/index.html`.
This extends the fixed five-case review to **all 223 original June/August
target/window records**. July remains the existing separate study. This is not
a completed three-month impact analysis or a new approved model cohort.

## Preserved population and comparisons

- All 223 target records retain their original status and available signed
  differences. All five numerical baselines reproduce with equal control-date
  weights. No track, selected source, gate, control date or QC rule changed.
- All **669 fixed control-date slots** remain, including 115 without a known
  route/aircraft/hour peer in the retained reporting population. These are not
  zero traffic or replacements with another date. Seventy cases lack at least
  one such date, including two whose original identity failure takes precedence.
- All **880 primary window memberships / 721 distinct reporting-journey keys**
  remain. Window reuse is not extra physical flights. There are 170 measurable
  target memberships and 477 measurable control memberships, representing 516
  distinct selected source associations. Every available accepted clip's
  original distance was reproduced without bridging links or filling gaps.
- The 15-mission inventory includes two missions with no primary target record.
  Those absences do not establish zero affected flights or zero impact.

Original status counts remain 87 missing target/control segments, 68 missing
fixed aircraft/hour controls, 59 endpoint failures, five distance-screen passes
and four unresolved target identity/clock/metadata cases. These are the original
ordered status categories, not an exhaustive list of every evidence gap.

## Overlapping evidence screens

| Screen | Target/window records |
| --- | ---: |
| Known metadata peers on all three original dates | 153 |
| Target and all fixed peers have measurable coastal segments | 64 |
| Complete endpoint surface samples for every fixed peer comparison | 55 |
| Exploratory endpoint surface pattern passes | 20 |
| Required cached wind cycles have all fixed site/pressure/vector cells | 11 |
| Bounded warning queries exist for every member's coastal UTC date | 23 |

These screens overlap and are not a sequential approval funnel. In particular,
surface observations can exist when a coastal track is missing. Among the five
distance/endpoint-screen passes, three have complete surface samples and one
passes the exploratory surface pattern, reproducing the earlier five-case review.
None is scientifically approved. Model availability does not prove comparable
en-route conditions; warning-query availability does not establish clear weather,
complete oceanic coverage or cancellation/revision completeness. Eighty-five
case/control-date slots have missing/incomplete retention evidence; flags are
diagnostic and never automatically exclude dates or flights.

## Expanded published-polygon requests

Accepted links on **14 distinct candidate journeys** cross recovered published
Area-A polygons during their validity: eight on August12UTC (CARF08/114), six
on August19UTC (CARF08/303). Each appears in two target/control window contexts,
so there are 28 hit memberships, not 28 flights. The 14 separate request brackets
are retained in `distinct_published_passage_requests.csv`.

The earliest/latest source-link bracket endpoints are August12
02:46:14–04:17:28.79UTC and August19 03:18:39–05:15:39UTC. These are **envelopes
across separate journeys**, not continuous occupation, exact polygon crossing
times or observed activation intervals. Individual intervals remain separate.
This expands the evidence requests beyond the earlier two DL427 illustrations;
it does not select a replacement study population or establish active encounters,
violations, forced reroutes or an affected-flight count. Realized polygon entry
is not the sole exposure rule; a flight avoiding a restriction may never enter it.

Missing polygons and missing tracks remain unknown. Source notice authentication,
complete mission footprints/amendment history, actual activation/release,
calibrated positional accuracy, physical identity, independent intended passage
and complete weather/traffic review remain unresolved. Every target has a
specific request row in `remaining_evidence_requests.csv`; requests are unsent.

## Reproduce and verify

```bash
MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py pacific-cohort-evidence \
  --review impact_modeling/pacific_lax_clock_review_2026-11-30 \
  --tracks impact_modeling/pacific_expanded_review_2026-11-30 \
  --boundaries impact_modeling/pacific_five_case_validation_2026-11-30/restriction_recovery/parsed_daily \
  --case-sources impact_modeling/pacific_five_case_validation_2026-11-30 \
  --out impact_modeling/pacific_cohort_evidence_next
```

The stage uses explicit existing source paths, canonical Parquet schema checks,
fresh output directories and input/code SHA-256 identities. It makes no network
requests or raw surveillance-file reads. No scientific flags are promoted.
The current full suite passes **358 tests**. The status figure was visually
inspected. Tests cover missing fixed dates/peers, incomplete surface/retention
evidence, source substitution, duplicated memberships, date shifts, model-cell
missingness, unchanged numerical outcomes and pipeline dispatch.

Next: use the 14 separate passage requests for authenticated component status
history, investigate the 59 endpoint incompatibilities using independent route
and passage evidence, and use the cohort-wide request ledger for bounded source
follow-up. Do not relax endpoint/QC thresholds or replace unavailable peers to
create more numerical comparisons.
