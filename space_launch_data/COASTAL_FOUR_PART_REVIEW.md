# Four-part coastal follow-up — November 17, 2026

Latest report:
`../impact_modeling/coastal_study_2026-11-17/index.html`.
Run `pipeline.py coastal-study-review` to reproduce all four analyses. The
original four July 13 targets and twelve July 6/20/27 controls are retained;
the work builds on `PLAN_ROUTE_REVIEW.md` and the existing national cohort.
No source observations or earlier reports are overwritten.

## 1. Dated navigation and route maps

Downloaded the FAA's individual archived FIX, NAV, AWY, DP, STAR and APT CSV
groups for the June 11 and July 9 cycles. The July 6 control uses June data;
July 13/20/27 use July data. Every used CSV member's effective-date column is
checked. Exact cycle-boundary dates are rejected until their UTC effectivity
time is established; the study dates do not fall on those boundaries.

Date checking found that June-labelled AWY, DP and STAR files contain May 14
effective-date rows. The full combined June CSV subscription was independently
retrieved and has the same discrepancy. Four member types are withheld in both
snapshots (eight rejected member snapshots), pending confirmation of their
applicability. Valid June FIX/NAV/APT members remain usable; rejecting an airway
member does not erase independently dated waypoint data. No May or July airway
definition is substituted for a missing June definition.
`navigation_source_date_audit.csv` records every acceptance/rejection and source.

The 32 recorded-route snapshots resolve 209 coordinate-token instances and
produce 165 partial planned legs. Fourteen identifier instances remain
ambiguous: LNY, SNS and OGG can name an airport or nearby navaid with different
coordinates. No nearest-track guess resolves them. Published SID/STAR metadata
are retained, but missing runway/vector/curved-leg geometry is not replaced
with a chord. Only explicitly direct legs and checked airway subsequences are
drawn; airway gaps or unresolved intermediate points withhold the whole airway
subsequence. Internal explicit latitude/longitude tokens are preserved.

Each journey can be viewed at either receipt-time cutoff. The map shows:

- Dashed teal: resolved partial recorded-plan legs, not a certified current
  clearance, no-launch route or observed trajectory.
- Blue: QC-passing observed links within the assigned study clock. Grey: accepted
  links at other times. Clipping is for display only, using accepted adjacent
  observations; rejected links remain gaps and are never bridged.
- Rose: published component blocks overlapping that date's study clock. Dashed
  grey on control dates is explicitly target-footprint reference, not an active
  control-day restriction. All 42 original independent component/time blocks
  remain in the exported catalog, with source IDs, dates, altitude text and flags.

At the predeparture cutoff, no target has a common resolved offshore coastal
waypoint among its explicit route tokens across all three fixed
same-aircraft/Pacific-hour control dates.
The pre-clock-start American slice also lacks all three control route texts.
This diagnostic does not approve new passage anchors or change the primary gates.

### Accepted observed links and published times

All sixteen memberships are retained in a new partial-link screen. UAL2390 and
DAL443 have accepted observed links intersecting published Area A during its
component validity and the assigned study clock. Both have intersecting links
before the first rejected source jump; later good links remain separate diagnostics
and do not repair the primary distance segment. Nine UAL links bracket crossings
between 02:11:10 and 02:13:10 UTC; the pre-rejection DAL links run approximately
02:13:46–02:15:04 UTC. These are source-link bounds, not exact entry/exit estimates.

Three targets have partial clock-period observations to screen; AAL1313 has no
accepted clock-period links and remains unknown. Where no recovered block exists
in a control's clock, the screen records that limitation rather than classifying
the airspace as unrestricted. Overlapping component/link memberships are not
summed as unique affected flights.

The [FAA July 14 advisory 006](https://www.fly.faa.gov/adv/adv_otherdis?adv_date=07142026&advn=6)
was issued at 01:32 UTC and reported the launch completed. The accepted-link
overlaps occur afterward; actual component release remains unknown. Consequently
these are published-footprint/time diagnostics, not verified active-restriction
encounters, violations, forced reroutes or causal affected-flight counts.
`observed_published_intersecting_links.csv` preserves every link/component and
its relation to the first rejected link. The complete membership/missingness
table is `observed_published_passage_memberships.csv`.

## 2. Source-jump corroboration

The earlier raw/imported/cleaned audit localized all twelve checked jumps upstream
of numeric import/cleaning. This follow-up searches all other recorded candidate
associations for each journey, from four minutes before its rejected pair to
four minutes after. None has an additional contemporaneous observation in the
available national extracts. There are 32 observed scopes among the 103 candidate
associations for these sixteen journeys; source scopes are not certified physical
flight identities, and same-provider alternatives would not establish independence.

No repair is supported, no point is dropped and the 120-second / 750-knot QC stays
unchanged. Version-specific numeric status definitions and independent positions
are still needed. `source_corroboration_availability.csv` preserves exact search
intervals and counts; `unsent_source_requests.csv` contains the specific requests.
The original `source_jump_review_2026-11-16` report retains raw line references.

## 3. Weather and ATCSCC review

Retained all eight relevant UTC day indexes (study dates plus previous dates),
with 1,478 advisory entries. A documented title/control-element/issuance-time
screen captured 159 public FAA records, all with readable raw text. The report
exports 226 line-level context facts; complete search/revision history and
actual flight applicability remain unverified. Index presence, issue time and
literal plan clocks are distinct from actual program operation.

The captured early July 14 operations plan lists regional ZLA/ZOA thunderstorm
context and a ZOA LEO/LEO 2 reservation entry. Six captured plans repeat the latter
entry, from the preceding evening through the morning. Its footprint, altitude
and repetition/calendar applicability remain unresolved. Generic possible oceanic
route closures are not automatically Pacific closures. Third-airport GDPs are not
assigned to LAX-HNL, and late LAX arrival-delay/ground-stop publications do not
establish disruption during the earlier coastal window. Full captures and literal
line references remain available for revision/applicability review.

New NOAA GFS f000 model analyses cover 00/06/12 UTC on all four dates, sampled at
six fixed coastal/Pacific locations. They include U/V winds at 250/300/500/700 hPa,
surface CAPE and simulated composite reflectivity: 720 model-cell samples from
72 bounded GRIB chunks. Exact HTTP range responses are required; full-file
fallback downloads are refused. The review re-decodes the stored chunks and
checks zero lead, time, level, units, cell coordinates and numerical values.

Seventy-two fixed site/time/level wind comparisons preserve all three equally
weighted control dates. Missing target or control cells stay in the design as
unknown. At 300 hPa the target-versus-control-mean vector differences range about
9.9-39.9 knots across sampled cells/times. This is modeled context, not observed
headwind on a flight, confirmed convection, proof of weather incompatibility or
a correction to flown distance. CAPE/reflectivity fields do not certify storms.

The prior surface evidence is retained: 28/32 endpoint samples have complete
time/field screens. Four target Honolulu samples include variable-direction winds
and cannot supply the existing numeric-vector comparison. No fixed flight pair
has complete surface-vector evidence at both endpoints. Model analyses do not
replace those surface observations or promote weather-review flags.

## 4. Distance calculation and eligibility

Recomputed all 48 source/gate records under the unchanged primary 121W and
120W/122W sensitivity designs, reproducing earlier statuses and distances.
The 75 km LAX departure gate and 10 km endpoint screen are unchanged. Four of
sixteen primary segments remain measurable; every target still lacks a complete
compatible fixed three-date comparison. The 120W sensitivity has three endpoint
review failures and one missing-segment case. No signed difference is substituted
for an unavailable comparison, and no scientific review flag is promoted.

Pairwise available endpoint separations span about 22-450 km at the exit, beyond
the 10 km screen. Their CSV explains why apparent route-length differences would
compare different geographic scopes. A synthetic complete/compatible fixture in
the regression suite does produce a descriptive distance comparison, confirming
that the stage is functional rather than permanently withholding every result.

The scope audit also finds that all four July 6 controls have temporal overlap
with Transporter 17's published blocks later in their BTS-derived airborne
periods. Their assigned coastal clock has no overlapping recovered block. These
are different scopes; neither result establishes spatial/altitude exposure,
actual activation, complete restriction coverage or automatic control exclusion.
One target and five controls departing after their study clocks remain retained.

No launch-caused distance effect or forecast is established. Published-window
descriptive work remains authorized, with the unsupported comparisons and exact
evidence requests recorded rather than interpreted as zero effect.

## Reproduce

After the existing national cohort and route-message preparation, use recorded
public snapshots:

```bash
MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py coastal-study-review \
  --out impact_modeling/coastal_four_part_next_run
```

To fetch fresh public navigation, advisory and weather reference snapshots first:

```bash
MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py coastal-study-review \
  --collect --out impact_modeling/coastal_four_part_fresh_sources
```

`--run`, `--coastal`, `--plans`, `--evidence`, `--sources`, `--advisories`, `--gfs`
and `--land` override the explicit dated defaults. This command is a follow-up
to the unified runner, not an automatic `pipeline.py run` stage. `--collect`
fetches public references; it does not obtain new authenticated surveillance or
invent the missing independent observations. Install the updated requirements
for the ecCodes GRIB decoder. No historical NOTAM-archive access is attempted.

Source collectors can also be run separately: `coastal_sources.py`,
`coastal_advisory_sources.py` and `coastal_gfs.py`, each with a fresh `--out`.
The latter uses bounded source ranges rather than entire global model files.

## Validation and provenance

All 241 active tests pass, including 25 new checks for dated/ambiguous navigation,
misdated airway data, unbridged procedure/airway gaps, exact temporal boundaries,
missing fixed dates/cells, duplicate model cells, range-response handling,
same-provider corroboration limits and functional distance comparisons.
The new maps and model-wind figure were visually inspected. The final report
contains `VALIDATION.json` and the complete `test_results.txt`.

Public snapshots, selected point inputs, code and derived inputs are content
hashed. Original multi-gigabyte surveillance identities remain metadata-only
in their parent manifests, not content-hash guarantees. Historical collection
code identities are retained in source manifests; the current decoder independently
checks the saved weather chunks. Prior outputs remain intact.

Primary reference pages: [FAA June cycle](https://www.faa.gov/air_traffic/flight_info/aeronav/Aero_Data/NASR_Subscription/2026-06-11/),
[FAA July cycle](https://www.faa.gov/air_traffic/flight_info/aeronav/Aero_Data/NASR_Subscription/2026-07-09/),
[FAA ATCSCC archive](https://www.fly.faa.gov/adv/advAdvisoryForm),
[NOAA GFS distribution](https://registry.opendata.aws/noaa-gfs-bdp-pds/).
