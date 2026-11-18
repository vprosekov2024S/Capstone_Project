# Two-flight source and timing case study — November 17, 2026

Report: `../impact_modeling/two_flight_cases_2026-11-17/index.html`.
This continues the national LAX–HNL study with the two July 13 Pacific journeys
that showed accepted-link overlaps with published Area A: UAL2390 and DAL443.
They were selected after those overlaps were found. All sixteen parent journeys,
four targets / twelve controls, and the fixed July 6/20/27 comparison dates remain
in the exported population. The case illustrations do not replace that design.

## What was implemented and run

`pipeline.py two-flight-case-study` now produces two annotated source maps,
a primary-attempt timeline, all 35 received route-message rows, 640 original
point-to-literal-IFF line matches, provider availability and source-position
comparisons. UTC and Pacific event times are both exported. All 42 original
component/time blocks are preserved unchanged in the GeoJSON catalog.

`collect_case_adsb.py` retrieves bounded public reference/license snapshots and
per-aircraft traces. Direct trace URLs were unavailable, so two daily split-tar
releases were captured: production 0 and staging 0 for July 14 UTC. Each release
is approximately 4 GB; downloads checked provider sizes and SHA-256 digests.
Only the two requested aircraft trace members were extracted, without applying
archive paths to the filesystem. Raw releases and earlier outputs stay intact.

`adsb_case_review.py` decodes the Readsb trace schema, including decimal UTC
offsets, source type, sparse callsign context, ground/unknown altitude and raw
flags. No future callsign is backfilled. Stale/unknown/ground positions, recent
contradictory callsigns, duplicate or reversed timestamps, new-leg boundaries,
gaps above 120 seconds and implied speeds above 750 knots block comparisons.
Missing callsign context stays a conditional hex-only association. Physical
identity is not approved by matching registration metadata alone.

Original source timestamps are compared only with exact eligible other-provider
positions or adjacent eligible geodesic brackets. There is no extrapolation,
point deletion, oceanic gap bridging or splice into Sherlock/model inputs.
Original IFF numeric status values remain literal; their semantics are unresolved.

## What the evidence says

- Both provider snapshots have 360 records in United's assigned 01:16–02:39 UTC
  clock. They are replicas from the same provider, not independent replications.
- United's original pre-jump point at 02:15:13.856 UTC differs by 3.410228 km
  from the interpolated ADS-B position. Its next original point at 02:15:29.134
  differs by 0.275145 km. These are cross-source position differences with
  interpolation/identity/error limitations, not measured ground-truth errors.
- Neither snapshot contains Delta's early-flight clock observations. The first
  retained Delta-aircraft observations are after 18:13 UTC. Missing coverage does
  not disprove the original identity or indicate no restriction effect.
- United's recorded text changes from LAXX1/ROSIN to ZILLI5/FICKY at 01:56:43.895,
  followed by a present-position/radial-prefixed message at 02:03:36.816 UTC.
  Delta's messages change at 02:00:25.682, 02:06:21.118, 02:08:11.858 and
  02:08:20.795 UTC. Receipt chronology is not current-clearance validity; text
  changes as a flight progresses do not prove a launch-driven route change.

The first original intersecting links start at 02:11:10.021 for United and
02:13:46.244 UTC for Delta. Nine United links and six Delta links precede each
first rejected jump; five more Delta links occur in a later separate accepted
block. Link bounds are not exact entry/exit estimates. Twenty link rows represent
two diagnostic memberships, not twenty affected flights.

## Restriction and launch times

Captured FAA mission plans list the primary envelope as July 14 01:16–02:59 UTC,
with a distinct July 15 backup envelope. Published component A ends at 02:38;
B ends at 02:39. The chart derives those intervals from saved source records and
shows the primary attempt; backup intervals remain in the event/envelope ledgers.
Intervals retain `[start,end)` semantics, sources, altitude text and UTC/Pacific
dates. Disjoint or alternate-attempt blocks are not merged or counted as launches.

[FAA advisory 006](https://www.fly.faa.gov/adv/adv_otherdis?adv_date=07142026&advn=6)
was published at 01:32 UTC and says the rocket has launched. Original accepted-link
overlaps follow about 39–42 minutes later. Publication time is neither actual
liftoff nor a component-release timestamp. The bounded captured-text search did
not obtain actual Area A activation/release; full revision/applicability history
remains unverified. No historical NOTAM-archive denial was bypassed.

There is no verified active encounter, violation, forced reroute, causal distance
effect or forecast. No circling proxy or distance correction is applied. Original
common-segment comparison failures remain unresolved.

## Reproduce

From the project root, using the existing prepared cohort and captured snapshots:

```bash
MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py two-flight-case-study \
  --out impact_modeling/two_flight_cases_next_run
```

`--study`, `--coastal`, `--plans`, `--pilot`, `--jumps`, `--adsb`,
`--adsb-fallback` and `--land` override explicit dated defaults. This is an explicit
follow-up to `pipeline.py run`; it does not silently obtain authenticated data.
Absent provider snapshots remain unknown, rather than blocking other case work.

For a justified fresh acquisition, use separate empty output directories:

```bash
.venv/bin/python space_launch_data/collect_case_adsb.py --archive \
  --out impact_modeling/case_adsb_sources_next
.venv/bin/python space_launch_data/collect_case_adsb.py --archive \
  --release v2026.07.14-planes-readsb-staging-0 \
  --out impact_modeling/case_adsb_fallback_sources_next
```

These commands intentionally support only the two predeclared aircraft and
July 14 releases, with a 4.2 GB cap per release. Do not repeat the downloads to
seek a better numerical result. Source manifests retain URLs, retrieval times,
digests, archive offsets and missing responses. Historical collection-code
identities remain unchanged even when the current collector gains fixes.

ADSB.lol data and derived trace/position tables are attributed to
[ADSB.lol historical open data](https://www.adsb.lol/docs/open-data/historical),
ODbL-1.0; captured licenses remain alongside the snapshots. The
[Readsb trace schema](https://github.com/wiedehopf/readsb/blob/dev/README-json.md#trace-jsons)
was captured for interpreting source fields. Different providers may share
broadcast/receiver errors; no error independence is asserted.

## Validation and next evidence

All 259 active tests pass, including eighteen new UTC precision, identity,
missingness, no-bridge, route-conflict, source-time and runner checks. All three
figures were visually inspected. `VALIDATION.json` checks 207 source/code
identities, 640 point matches against literal IFF, four exact trace members
against archive bytes, 504 available cross-source position comparisons, all
sixteen parent memberships, all 42 blocks and 48 UTC/Pacific ledger rows.
`validate_report.py`, `test_results.txt` and output content identities accompany
the report. Large current source identities are metadata-only; recorded download
hash checks and exact member checks are not guarantees that entire large files
remain unchanged now. All scientific flags remain false.

The next specific evidence is actual component activation/release over the
recorded passages, independent Delta/fixed-control positions and version-specific
IFF source/status semantics. `unsent_case_evidence_requests.csv` records the exact
case keys/times. It is an unsent draft; no agency or researcher was contacted.
