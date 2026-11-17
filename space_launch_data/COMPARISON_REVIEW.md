# TM3 comparison evidence review

The November 5 review is in
`../impact_modeling/comparison_review_2026-11-05/review.html`.
The new reproducible stage is `review_comparisons.py`. It advances review of the
prepared candidates; it does not promote them to verified research inputs.

## Results

| Check | Result |
| --- | ---: |
| Candidate route/type/weekday/time groups examined | 33 |
| Candidate group/control pairs examined | 118 |
| Groups with at least three endpoint-compatible controls | 33 |
| Published slices with three controls common to all preselected groups | 4 of 6 |
| Pairs with complete bracketing endpoint surface samples | 39 |
| Pairs meeting the exploratory surface pattern screen | 8 |
| Pairs with relevant captured FAA evidence requiring resolution | 64 |
| Pairs with candidate-retention differences above 20 percentage points | 45 |
| Pairs passing all available diagnostic checks | 2 |
| Groups with three such controls | 0 |
| Scientifically eligible events | 0 |

These checks overlap; their counts must not be subtracted sequentially as if they
were independent exclusions. The two pairs passing available checks belong to
the July 8 UTC Transporter reservation slice (July 7 late evening Pacific), an
alternate-date slice rather than a confirmed completed-launch restriction period.
Neither pair is a verified launch comparison.

The common-control intersection retains every preselected group, including groups
with no passing controls. The first July event and the July 16 event lose common
structural support even before external-factor screening. Individual groups
having three controls does not imply that all event strata share three dates.

## What was checked

- Exact directed route, aircraft type, measurement scope, Pacific weekday and
  two-hour provisional reference block.
- Observed endpoints within the impact model's existing 10 km comparability rule.
- Real station observations bracketing each period with no gap over 90 minutes.
  All four cloud layers are inspected. Missing wind direction, cloud height or
  boundary observations remain missing, not clear/calm conditions.
- Surface wind-vector, visibility and ceiling pattern differences. The base
  screen uses 10 knots maximum vector difference, 3 miles maximum difference in
  minimum visibility, matched below-1,000-foot ceiling presence and no observed
  thunderstorm/funnel code. These are exploratory analysis assumptions, not
  operational aviation criteria. Wind limits of 5/10/15 knots and ceiling
  thresholds of 500/1,000/2,000 feet are exported as sensitivity checks.
- Candidate retention against the locally available BTS completed/nondiverted
  route sample with derived airborne overlap, restricted to the same eight
  mapped operators. Unsupported operators and missing airborne bounds are
  reported separately. A difference above 20 percentage points flags selection
  review; it does not establish a population-wide commercial-flight capture rate.
- A bounded set of public FAA GDP/operations-plan records. Published program
  periods, plan-reported active intervals, snapshots and unresolved regional/day
  schedules remain different evidence types. A GDP for arrivals is not assigned
  automatically to outbound traffic. No source absence is treated as clearance.

Distance distributions are exported for candidate-scope context only. No distance
or delay outcome is used to select control periods, and no additional-distance
or affected-flight effect is estimated from the unverified intervals.

## FAA findings and limits

The evidence ledger is `review_sources/comparison_advisory_evidence.json`.
It links official sources and saved web extracts/search excerpts; failed full
opens are also retained. The search and revision/cancellation history are incomplete.

Examples requiring review include SFO GDPs around candidate periods and the
July 16 ZOA LEO/LEO 2 altitude-reservation listing. The latter's exact footprint,
dates and repetition are unresolved, so it is a regional/day review flag, not
a fabricated daily interval or proof a route crossed another closure.

The July 21 FAA GDP publication has a 15:00–20:59 UTC program period, overlapping
the proposed launch-period comparisons. Flight-specific scope and actual program
operation/revisions still require evidence. The FAA July 21 operations plan also
uses an outer launch planning envelope ending at 18:43, while the recovered CARF
catalog's latest component ends at 18:30. Keep both source statements and resolve
amendments; do not silently overwrite the component times with an advisory envelope.

An unresolved advisory flag blocks the *available-checks* label in this first
screen. It does not prove the comparison is permanently unusable. Comparable,
documented GDP/traffic conditions could support a justified comparison after
review. Do not discard an entire calendar day, infer a clean day from no search
hit, or change thresholds merely to obtain three passing controls.

## Next work

1. Use `remaining_evidence_requests.csv` to fill missing endpoint station histories,
   route/altitude wind and convective information, and complete restriction and
   advisory revision/cancellation history for the exact periods.
2. Reconcile retained/missing traffic and physical/commercial identity before
   making population claims. Review intended passage separately from first
   observed overlap.
3. Resolve documented SFO programmes and regional reservations, including whether
   target/control conditions are comparable, instead of assuming no disruption.
4. Expand nearby-week/month coverage or predeclare a narrower supported route
   population when three justified independent controls are unavailable. Retain
   exclusions and selection reasons and do not choose routes by observed effects.
5. Recompute common control sets only after those checks. Actual restriction
   activation remains necessary before running TM3 historical impact estimates.

Historical NOTAM archive browser access was previously denied by its origin
permission gate; it was not retried or bypassed. This review uses a different,
authorized public FAA advisory source and does not resolve that original-source gap.

## Reproduce

From `/home/victorprosekov/Capstone_Project`, use a fresh output directory:

```bash
.venv/bin/python space_launch_data/review_comparisons.py \
  --preparation impact_modeling/cohort_preparation_2026-11-05 \
  --out impact_modeling/comparison_review_new_run

.venv/bin/python -m unittest discover -s space_launch_data/tests -v
```

The source preparation must include `prepared/observations.csv`. The script uses
the local BTS/weather data, mapped carrier subset and saved FAA evidence ledger.
Its manifest records source/code hashes and the exploratory thresholds.

The completed active suite has **96 passing tests**, including missing/bracketing
weather, internal weather gaps, multiple cloud layers, vector wind wraparound,
convection, directional/half-open GDP relevance, unresolved day versus snapshot
evidence, empty-set common controls and BTS denominator boundaries. The evidence
matrix was visually inspected. False scientific review flags remain unchanged.
