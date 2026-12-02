# Case-study weather and traffic context

Latest report:
`../impact_modeling/pacific_weather_traffic_2026-12-01/review/index.html`.
The original14 case-study journeys /48 memberships /42 fixed control-date slots
remain, including10 slots without a matching known peer and one member without
a measurable coastal segment. The parent223-record primary cohort is unchanged.

## What ran

The stage reuses existing GFS payloads, parsed warning polygons and the captured
FAA advisory bundle. Only one missing model cycle was downloaded: **August5,2026
00UTC**, using six bounded byte ranges from NOAA's public GFS archive. No full
GRIB file, raw surveillance archive, authenticated NASA download or denied NOTAM
source was requested. Existing source snapshots remain in place.

Thirty-six accepted source scopes supply108 observed anchor requests: original
offshore121W gate, coastal-time midpoint interpolated inside an accepted link,
and original75km LAX gate. These positions are derived from the unchanged coastal
clips, not planned-route lines, repaired points or paths across oceanic gaps.

Ten native UTC model cycles /60 cached-and-new payload ranges produce **2,160
native-anchor cells**. The two f000 analyses bracket each coastal midpoint; both
phases and250/300/500/700hPa pressure levels remain. All fields retain their source
units and nearest-grid coordinates/distances. The largest native nearest-grid
offset is about16.7km, which is model sampling geometry, not surveillance accuracy.
Aircraft pressure level is unknown; no level is selected as actual flight altitude.

Controls are averaged within each original date, then all three dates receive
equal weights. Every known peer remains; a missing peer date, segment or model
field withholds its contrast. There are **336 native comparison cells**,144 with
complete support across six cases. The other eight cases remain unavailable for
complete wind comparison. No controls are replaced or excluded.

## What the wind results mean

Across the six complete cases, median native-anchor modeled vector differences
range about **7.3–9.7knots**, with maxima about15.4–26.7knots across the retained
anchors, pressure levels and analysis phases. The plotted dot is the median and
the line extends to the maximum cell value; it is not a confidence interval.

The orange sensitivity reuses the original three fixed coastal sites, giving
case medians about **6.7–8.3knots** and maxima about12.3–20.3knots. Full six-site
coastal/oceanic fixed-grid comparisons are exported:672 cells /288 complete cells.
Fixed locations/levels come from the earlier source design and were not tuned
using these contrasts or distance signs.

Observed-anchor sampling changes location when the aircraft paths differ. It is
therefore not an independent weather control. Fixed-site results provide a
location-constant context check, but neither series proves meteorological
comparability, actual flight-level winds, why a route changed or a launch effect.
No wind-based distance/time/fuel correction or scientific approval was applied.

## Warning and traffic review

- Reused7,647 parsed IEM weather polygon records, preserving50 unassessed source/
  geometry records and unresolved oceanic/cancellation completeness. No recovered
  processed horizontal polygon/validity hit occurs on the measured case-study
  sections. The unavailable coastal member stays unknown. This is not clear-
  weather proof, a vertical weather review or complete warning-history coverage.
- The existing1,235-record FAA bundle remains a bounded title-screened archive.
  The case review links **39 distinct captured advisory sources** to3,499 literal
  fact-context memberships. Repeated facts across flights/slots are not independent
  advisory events or disruption counts.
- All48 observed-member contexts and42 separately labeled assigned-control-slot
  contexts remain. The unavailable observed segment has no invented passage time.
  Missing-peer slots may have planning context, but that does not create a flight.
- Every fact retains section, literal source line, issue UTC and before/during/
  after relation. The latest earlier operations plan is marked. Forecast words
  and later messages do not become verified disruptions at passage time.
- Examples include regional ZOA/ZLA thunderstorm wording in the August12 01:30UTC
  plan and ZAN/KZAK reservation wording in the August19 01:19UTC plan. Regional
  center names are not route-specific weather or Hawaii-reservation applicability.
  Source links and all exact qualifiers remain in the report.
- Full airport names are resolved before codes, including across line breaks:
  `SAN FRANCISCO` maps toSFO, notSAN. Equipment headings containing mixed-case
  `SIRs` retain the correct section. Proposed programs and cancellations remain
  distinct from published program records; departure scopes stay unreviewed.
- No captured airport-program record has a destination/time candidate overlap
  for these flights' derived arrivals. This bounded negative screen is not proof
  that LAX/Hawaii traffic was unrestricted, advisories were complete or no EDCT/
  delay occurred. The68 original target-peer endpoint surface checks remain.

All weather, traffic, physical/exposure, accuracy and causal review fields remain
false. Actual component activation/release and complete earlier route/clearance
history are still missing. The sponsor/FAA/NASA requests remain unsent.

## Reproduce

```bash
MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py pacific-weather-traffic \
  --cases impact_modeling/pacific_case_studies_2026-12-01/final \
  --cached-case impact_modeling/pacific_five_case_validation_2026-11-30 \
  --faa-manifest impact_modeling/pacific_faa_context_complete_2026-11-30/source_manifest.json \
  --review impact_modeling/pacific_lax_clock_review_2026-11-30 \
  --declaration impact_modeling/pacific_weather_traffic_2026-12-01/scope_declaration.json \
  --extra-gfs impact_modeling/pacific_weather_traffic_2026-12-01/acquisition_01/source_manifest.json \
  --out impact_modeling/pacific_weather_traffic_next
```

Use `--collect-missing` to request only missing declared public cycle/range pairs
when explicit extra manifests are unavailable. Responses must honor exact206 byte
ranges; full-file fallback is refused. Existing source conflicts fail rather than
silently replacing snapshots. The decoder's optional `sites=` and program parser's
optional `airports=` preserve their earlier default behavior. Before-change helper
snapshots remain under this run's `source_baseline/`.

The full active suite passes **403 tests**. Regression checks cover equal-date
weights with multiple peers, missing peers/cells, units, source conflicts, accepted-
link anchors, split airport names, section attribution and unchanged default
program scope. The wind figure was visually inspected. Independent output checks,
source identities and the test log accompany the final report.
