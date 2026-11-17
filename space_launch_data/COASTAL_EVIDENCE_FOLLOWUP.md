# Coastal source and weather follow-up — November 16, 2026

Latest combined report:
`../impact_modeling/coastal_evidence_followup_2026-11-16_complete/index.html`.
Underlying source audit:
`../impact_modeling/source_jump_review_2026-11-16/index.html`.
This continues `COASTAL_FEASIBILITY.md`; it does not replace the national
population or change the measurement design to obtain usable comparisons.

## Original-source diagnosis

All 12 first-rejected speed links in the primary LAX-to-121W design were traced
through six original compressed IFF sources, imported Parquet and cleaned Parquet.
The 24 checked link endpoints match across those stages, including UTC time,
coordinates, reported speed and literal source/status/category fields. The
selected raw header metadata also matches for all 12 associations. This is a
bounded observation-level audit, not a complete validation of those large files
or a certification of physical flight identity.

Eleven links change source identifier, eleven follow literal track status `1`,
and ten have both patterns. Their implied speeds remain approximately 778–1,641
knots. The checked jumps were not introduced by our numeric importer or cleaner.
They remain rejected under the unchanged 750-knot / 120-second track QC.
Reported ground speed is not independent corroboration: its derivation is unknown.

The captured [NASA IFF format reference](https://sherlock.opendata.arc.nasa.gov/api/docs/products/IFF.md)
defines the columns, but gives no numeric `0`/`1` track-status semantics. Its `C`
coast example does not establish that numeric `1` means coast. No point was removed,
no rejected link was bridged and no route was repaired. Provider follow-up needs
the version-specific status definitions, handoff rules and original surveillance
messages/accuracy/identity evidence. Exact UTC pairs, source files and decompressed
line numbers are recorded in `source_requests.csv`, `point_roundtrip_evidence.csv`
and `provider_questions.csv` in the source audit. These are unsent requests.

## Weather acquisition issue fixed

The collector previously requested `HNL` from IEM and received only Los Angeles
observations. The provider's [Hawaii station table](https://mesonet.agron.iastate.edu/sites/networks.php?network=HI_ASOS&station=PHNL)
identifies Honolulu as `PHNL`. The collector now uses this explicit mapping,
preserves `provider_station=PHNL`, and exposes canonical `station=HNL` plus
`requested_airport=HNL` for downstream airport joins. Other returned station IDs
are rejected rather than silently assigned to Honolulu. Mainland IDs are unchanged.

The corrected July collection contains 744 Honolulu and 741 Los Angeles routine
observations: 1,485 rows and observations on all 62 requested station-days.
The request-specific raw response has its own hashed filename; the earlier
741-row response is preserved. This fixes station retrieval, not en-route weather.
Collection artifacts are under
`../impact_modeling/coastal_weather_collection_2026-11-16/2026-07-01_2026-07-31_HNL-LAX/run_20261117T021454_431656Z/`.
The run timestamp is November 17 UTC; this project work session is November 16 local.

## Surface evidence without changing the population

All four July 13 targets and twelve July 6/20/27 controls remain. Two separate
time scopes are reported:

- Eight station/window samples during the published target interval and the
  aligned control intervals. All eight have complete time/field screens.
- Thirty-two individual flight endpoint samples, using an explicitly exploratory
  ±30-minute interval around BTS-derived wheels-off at LAX and wheels-on at HNL.
  These are derived endpoint clocks, not directly observed surveillance bounds.
  Twenty-eight have complete time/field screens.

The four incomplete endpoint samples are target-day Honolulu arrivals. Their
retained METARs contain `VRB04KT` / `VRB05KT` observations. These are observed
variable winds, not missing station coverage, zero winds or proof of severe weather.
They do not provide the numeric direction needed by the existing vector screen.
Consequently none of the 12 fixed target/control pairs has complete numeric
weather-vector evidence at both endpoints. No peer is dropped to obtain a pass.
The existing 90-minute bracketing/gap rule and exploratory 10-knot wind-vector,
3-mile visibility and 1,000-foot low-ceiling thresholds are retained.

The report exports underlying endpoint METAR records, incomplete fields, all fixed
peer comparisons and the separate published-clock samples. Surface evidence does
not establish coastal/oceanic winds or convection, traffic/advisory comparability,
restriction activation or independent identity. All scientific review flags remain
false. The primary segment remains measurable for 4/16 journeys; no distance
effect or forecast has been estimated from this cohort.

## Reproduce

```bash
MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py source-jump-review \
  --run impact_modeling/pipeline_july_2026_complete_2026-11-05 \
  --pilot impact_modeling/pilot_lax_hnl_national_2026-11-16 \
  --coastal impact_modeling/coastal_lax_hnl_complete_2026-11-16 \
  --out impact_modeling/source_jump_next_run

.venv/bin/python space_launch_data/collect.py --month 2026-07 \
  --airports LAX HNL --sources weather \
  --out impact_modeling/coastal_weather_collection_next_run

MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py coastal-weather-review \
  --coastal impact_modeling/coastal_lax_hnl_complete_2026-11-16 \
  --pilot impact_modeling/pilot_lax_hnl_national_2026-11-16 \
  --weather WEATHER_COLLECTION_RUN_DIRECTORY \
  --jumps impact_modeling/source_jump_next_run \
  --format-reference impact_modeling/coastal_evidence_followup_2026-11-16_complete/references/NASA_IFF_format.md \
  --out impact_modeling/coastal_evidence_next_run
```

The collector prints its dated run directory; use that directory for `--weather`.
The NASA reference is an explicit captured input, with URL, UTC capture date and
hash. These two review commands are explicit pipeline follow-ups, not automatic
`run` stages. Missing external evidence still permits useful descriptive work;
it does not permit approval of unsupported tracks or scientific inputs.

## Validation

All 203 active tests pass, including regression checks for literal raw field
round-trips, provider station identity, UTC arrival endpoints, missing clocks,
variable wind direction, duplicate populations and a completely missing control
date. Missing peers cannot redefine the original three-date design. Both new
figures were visually checked. `VALIDATION.json` records source/cache identity
checks and population/field checks; `test_results.txt` contains the full suite.
Large raw and imported/cleaned track files retain metadata-only identities, not
content-hash guarantees. Raw selected excerpts and public weather snapshots are
content-hashed. No scientific approval is inferred from passing software tests.
