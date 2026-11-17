# Vandenberg space-launch data collector

**July bulk download: Parquet daily, CSV on July 1:** see `JULY_DOWNLOAD.md`. In your active `.venv`, run `python download_month.py --month 2026-07`.

**Linux/KDE setup and one-month testing:** follow `START_HERE_LINUX.md`. Core tables now default to Parquet; CSV paths below describe the optional `--format csv` output and intermediate processing layout.

**Clean all processed July tables:** see `CLEANING.md`. Run `python clean_data.py --month 2026-07 --workers 2 --arrow-threads 1 --memory-gb 2` in the activated `.venv`. It retains originals, cleans in batches, removes identical rows within files, writes quality/quarantine reports, and rebuilds summaries from cleaned data. Large track files run one at a time with partitioned duplicate checks and normalization checkpoints.

**EDA with exportable graphs:** see `EDA.md`. After updating requirements, run `python eda.py --month 2026-07`. It writes an HTML report, PNG/SVG figures, small summary CSVs and coverage notes from completed cleaned outputs. Sherlock track volumes use Parquet metadata without loading trajectory rows; optional `--event-counts` scans only EV labels in batches.

**Select flights around the launch pad:** see `FILTERING.md`. Run `python filter_sherlock.py --month 2026-07 --radius-km 100` to select flight IDs with an observed point inside the circle around Vandenberg SLC-4E, then keep all available track points for those IDs, including points outside the circle. It processes files in batches, preserves GeoParquet, and adds distance/inside-region fields. `--mode points` is the optional clipped-position mode.

**Keep potentially relevant routes, including outside-only flights:** see `ROUTE_FILTERING.md` and `filter_sherlock_routes.py`. It retains geographic matches and adds all flights on directed airport pairs that repeatedly crossed the region during explicitly recorded comparison periods. Start with `--plan-only` to review selected routes and added flight counts; a prior whole-month circle report can be reused without rescanning coordinates. Full tracks, headers, RD, EV and available plans can then be exported, with an optional sampled map. The cohort is exploratory and does not establish launch impacts.

**EDA of the route-filtered positions:** run `python eda.py --month 2026-07 --route-report PATH/route_filter_report.json --exclude-sherlock-days 11`; see `EDA.md`. The new `eda_routes.py` scans exported positions in batches, caches per-source summaries, and plots daily IDs, unique flight presence maps, sampled positions, closest approach, observation spans, altitude/speed, airport pairs and hourly presence. Existing non-Sherlock context remains separate. Restriction-window analysis stays pending verified boundaries and active times.

**Select candidates by actual restriction footprints and time windows:** see `WINDOW_FILTERING.md` and `filter_sherlock_windows.py`. Generate empty inputs with `python filter_sherlock_windows.py --write-templates window_inputs`, then populate sourced polygons, intervals and reviewed comparison windows. The new filter uses explicit spatial buffers, optional prior expected-passage evidence, and comparison-route fallback with unresolved timing flags. It exports full available tracks once and stores many-to-many flight/window evidence separately. Verified historical restriction inputs are still needed; no bounds or activation times are fabricated.

To exclude July 11 from Sherlock EDA while retaining its labeled gap, use `python eda.py --month 2026-07 --exclude-sherlock-days 11`. Other sources' July 11 records stay included.

**Sherlock update:** See `SHERLOCK.md` and `sherlock.py` for an RD/IFF/EV file importer and the documented, experimental API adapter. The current portal download route is configured and supports a session cookie entered privately in your terminal. Authenticated downloading remains unverified; the older search endpoint returned 404, so automatic file discovery still needs its current route.

Collect launch records, flight times, weather, fuel prices, and optional aircraft make/model data for the CNA West Coast project. Default airports: **LAX, SFO, SEA, SAN**. No OpenSky account is required.

This is a data-collection package, not a finished causal impact model. It can support launch-day comparisons of reported domestic flight time. It cannot, by itself, measure actual rerouting, identify every affected flight, or meet the full flight-track/closure requirements in TM3. Those inputs are explicitly listed as gaps.

## 1. Install

Use Python 3.10 or newer. Unzip this folder and open a terminal inside it.

Windows PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Linux/macOS:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

You do not need to activate the environment. The commands above avoid PowerShell activation-policy problems.

## 2. Run a small download first

Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe collect.py --start 2026-01-01 --end 2026-01-07 --sources launches weather
```

Linux/macOS: replace `.\.venv\Scripts\python.exe` with `.venv/bin/python` in the commands below.

The dates are examples, not a claim that your team has selected this study period. Dates are inclusive and interpreted in America/Los_Angeles. Pick a historical period for which BTS files are published. The BTS fields page showed July 2026 as the latest available data when checked October 6, 2026; the code does not assume that availability forever.

## 3. Download six months of the no-key datasets

```powershell
.\.venv\Scripts\python.exe collect.py --start 2026-01-01 --end 2026-06-30 --sources launches flights weather
```

This downloads monthly flight ZIPs, filters flights whose origin OR destination is a study airport, and writes compressed Parquet tables by default. CSVs are temporary unless `--format csv` is selected. A flight between two study airports appears once in the flight table. The raw BTS ZIPs retain the nationwide data if you later need other airports.

BTS is a bulk HTTPS download endpoint, not a JSON REST API. Launches and weather use queryable APIs. Fuel uses the EIA API when a key is available, with automatic fallback to EIA's official public daily XLS workbook. All are called from Python; no website clicking is required unless a provider blocks automated access.

BTS can take longer than the other sources. Allow disk space for multiple monthly ZIPs, expanded filtered CSVs, and raw weather. Buffer months adjacent to your dates may also be downloaded to convert origin-local dates correctly. For six complete calendar months, this can mean eight monthly ZIPs. Nothing is uploaded to the providers.

## 4. Add fuel prices

Fuel prices are collected automatically without an API key. Install the updated requirements, which include `xlrd` for reading EIA's public workbook. In an activated Linux `.venv`, run:

```bash
python -m pip install -r requirements.txt
python collect.py --month 2026-07 --sources launches flights weather fuel --format parquet
```

`--fuel-source auto` is the default. It uses the API when `EIA_API_KEY` is set and falls back to the public workbook on API errors; with no key it uses the workbook directly. `--fuel-source xls` forces the public download, and `--fuel-source api` requires a key and disables fallback. Both modes record provenance and leave missing price dates unfilled.

For optional API access, get an EIA key from https://www.eia.gov/opendata/register.php and set it in the terminal. Do not paste it into collect.py.

Windows PowerShell:

```powershell
$env:EIA_API_KEY="YOUR_EIA_KEY"
.\.venv\Scripts\python.exe collect.py --start 2026-01-01 --end 2026-06-30
```

Linux/macOS:

```bash
export EIA_API_KEY="YOUR_EIA_KEY"
python collect.py --start 2026-01-01 --end 2026-06-30
```

Without `--sources`, the requested sources are launches, flights, weather, and fuel. The default fuel mode does not require an EIA key. The script removes API keys from request logs and strips EIA's echoed request metadata before saving responses. `fuel_source.json` records whether the API or public workbook supplied the table.

The downloaded series is **US Gulf Coast kerosene-type jet fuel spot price, USD per US gallon**. It is a benchmark, not the price paid by an airline at LAX. Missing weekends/holidays are left missing. Any later price carry-forward rule must be stated in your analysis.

## 5. Optional aircraft lookup

```powershell
.\.venv\Scripts\python.exe collect.py --start 2026-01-01 --end 2026-06-30 --sources launches flights weather fuel registry
```

This adds the FAA's current aircraft registry and an extracted tail-number/make/model table. The raw FAA archive contains additional fields; the extracted table omits owner information. Join the extracted table to flights on `Tail_Number`, after checking historical validity.

The FAA registry is refreshed over time. It is NOT a historical aircraft assignment database. A tail number may have been reassigned, and missing/deregistered aircraft will not be resolved reliably. Do not automatically treat current make/model information as the aircraft that operated an old flight. FAA make/model codes are also not the same as ICAO aircraft-type codes.

## Endpoints used

| Dataset | Endpoint | Access | What it provides |
| --- | --- | --- | --- |
| Vandenberg location | `https://ll.thespacedevs.com/2.3.0/locations/` | No key | Resolves Vandenberg location IDs by name |
| Launch records | `https://ll.thespacedevs.com/2.3.0/launches/` | No key, rate limited | NET, published launch windows, status, mission name, vehicle, provider |
| Flight performance | `https://transtats.bts.gov/PREZIP/On_Time_Reporting_Carrier_On_Time_Performance_1987_present_YEAR_MONTH.zip` | No key | Monthly reporting-carrier flight records; code also tries the historical parenthesized filename on 404 |
| Airport weather | `https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py` | No key | Historical routine ASOS/METAR observations, queried by station and UTC dates |
| Fuel prices | `https://api.eia.gov/v2/petroleum/pri/spt/data/` | EIA key | Daily jet-fuel benchmark, series `EER_EPJK_PF4_RGC_DPG` |
| Fuel fallback | `https://www.eia.gov/dnav/pet/hist_xls/EER_EPJK_PF4_RGC_DPGd.xls` | No key | Official EIA daily workbook for the same fuel series |
| Airport metadata | `https://raw.githubusercontent.com/mborsetti/airportsdata/main/airportsdata/airports.csv` | No key | Airport coordinates, identifiers, and IANA time zones |
| Aircraft registry | `https://registry.faa.gov/database/ReleasableAircraft.zip` | No key, optional | Current N-number to manufacturer/model mapping |

LL2 requests are paginated and use the production API. Its published unauthenticated allowance is 15 calls/hour; do not repeatedly refresh. The development mirror is not substituted for research data. If a provider asks for a wait longer than 60 seconds, the script stops that source and tells you to retry later. It respects shorter Retry-After values and retains successful cached responses.

## Outputs

The console prints the exact output folder. Within `data/`, each date range and airport set has a raw cache and dated processed runs. Repeating a command reuses validated raw downloads and creates a fresh processed run, so a failed rerun cannot make stale processed files look current. Do not run concurrent commands against the same cache.

| File | Purpose |
| --- | --- |
| `launches.csv` | All returned Vandenberg launch records in the date range; completion flag and Pacific date |
| `flights.csv` | Filtered BTS flight records, original available fields, derived UTC timestamps, stable comparison key |
| `route_day_panel.csv` | One row per Pacific scheduled-departure date, origin, destination, and reporting airline |
| `airports.csv` | Airport metadata snapshot used for timestamp conversion |
| `weather_observations.csv` | Routine weather observations with original measurements and raw METAR where returned |
| `weather_daily.csv` | Station/date summaries and observation counts, including missing station-days |
| `fuel_prices.csv` | EIA daily benchmark and units, from the API or public workbook |
| `fuel_source.json` | Fuel retrieval method, source URL, series, units, and missing-value counts |
| `aircraft_registry_current.csv` | Optional current tail-number/make/model lookup |
| `bts_month_coverage.csv` | Success/failure and row counts for every requested BTS month |
| `weather_month_coverage.csv` | Success/failure for each weather request interval |
| `coverage_report.json` | Source status, processing counts, unresolved times, missing essential project inputs |
| `source_manifest.json` | Source requests without secrets, retrieval times, hashes, and cache use |
| `manual_inputs/` | Empty CSV schemas for the inputs described below |

A file is written only if the corresponding step succeeds. Inspect `coverage_report.json` and the month coverage tables before using any result. A partially available source is not a complete sample. Missing months can bias comparisons even if a CSV exists.

### Important column meanings

- `FlightDate` is the original BTS flight date associated with the departure airport's local schedule.
- `scheduled_departure_pacific_date` converts that scheduled departure to West Coast time. The daily panel uses this date consistently. It is NOT the arrival date or the date a flight crossed a hazard area.
- `scheduled_departure_utc` uses airport time zones, including DST. `2400` becomes midnight of the next date. Unknown zones and ambiguous/nonexistent DST wall times remain missing and are counted.
- Actual departure UTC is derived from scheduled departure plus signed `DepDelay`. Wheels-off is derived by adding `TaxiOut`; wheels-on adds `AirTime`; arrival adds `ActualElapsedTime` to departure. These are derived timestamps, not independent observations. Original clock fields are preserved for checking. Derived actual times are blank for cancelled/diverted records.
- `AirTime` is airborne minutes. `ActualElapsedTime` is gate-to-gate minutes. Neither measures a launch-caused increment by itself.
- `airport_pair_distance_miles` is the renamed BTS `Distance` field. It describes distance between airports. **It is not distance flown and must not be used to calculate observed extra distance.**
- `elapsed_minus_schedule_min` is actual minus scheduled gate-to-gate time, not a causal launch effect and not an airborne-time difference.
- `net_utc` is the provider's current NET field. It is deliberately not renamed to actual liftoff. `actual_launch_utc_verified` is blank until separately verified. Published launch windows are NOT FAA closure windows.
- `completed_attempt` includes LL2 status IDs 3, 4, and 7: successful, failed, and partially failed launches. Planned records remain in the table but do not count as completed launches.
- `completed_launch_attempts_on_date` is a date-level event indicator, not an affected-flight count. If launch collection fails, it stays missing rather than becoming zero.
- `total_airtime_min` sums available valid completed, nondiverted flight air times. Use `observed_airtime_flights` and missingness counts alongside it; all-missing totals remain blank. Use means and traffic counts together because a larger total may simply reflect more flights.
- Weather summaries use routine reports only, to avoid overweighting airports with many special reports. `M` and `T` values remain in raw observations; numeric summaries do not interpret missing measurements as zero. Daily weather is only a preliminary control, not conditions along a flight's full route.
- Weather is collected for requested study airports. An inbound flight's remote origin may have no weather in this run. Add airports using `--airports` if needed, noting this also expands flight selection.

## What still needs separate data

The script creates empty, clearly labeled CSV schemas in `manual_inputs/`. **It does not populate these with guessed observations and does not automatically ingest them into the panel.** They document the fields needed for the next analysis stage.

1. **Airspace restrictions:** verified start/end UTC, restriction IDs, polygon/altitude information, sources, and links to launches, reentries, and scrubbed attempts. A launch schedule cannot reconstruct all closures. Record each active interval separately; a long NOTAM validity period is not necessarily continuously active closure time. A GeoJSON sidecar can hold geometry and altitude properties.
2. **Flight trajectories and planned routes:** timestamped latitude/longitude/altitude and aircraft type. BTS does not cover all international, oceanic, cargo, or overflight traffic. Flights involving the four airports are candidate traffic, not the full West Coast impacted population. NASA Sherlock is a possible access route, but requires onboarding and dataset-access verification; this package does not invent a public Sherlock endpoint or assume your account has access. See https://www.nasa.gov/ames/aviationsystems/sherlock-open-data-portal-onboarding-guide/.
3. **Verified launch times:** actual UTC liftoff with a supporting source, separate from NET and previously published schedules. The LL2 snapshot is not a complete history of schedule changes.
4. **Fuel burn and operating cost:** aircraft/phase-specific fuel burn in US gallons/minute and nonfuel cost in USD/minute, with sources. Do not multiply all gate delay by airborne fuel burn. If an operating-cost source already includes fuel, do not add fuel again.
5. **Forecast inputs:** sourced annual launch counts and traffic multipliers for low/medium/high scenarios. Future values are assumptions or forecasts, not historical API observations.
6. **Comparison windows:** your memo requires at least three equal-duration non-launch windows per eligible launch/route group, with route/time/weekday/season/aircraft matching and weather, traffic, and unrelated-restriction checks. The daily panel is a starting dataset, not that completed window analysis. Use verified closure windows to build it once available.

For a supported estimate, compute a matched baseline first, then an incremental time/distance. Fuel and cost can subsequently use the documented rates. Raw launch/non-launch differences, total flight time, NASDelay, and departure delays must not all be labeled launch impacts. Overlapping launch windows must be handled so the same flights/costs are not counted multiple times.

## Troubleshooting

- **BTS 404:** the month may not be published or the provider's naming may have changed. Check https://transtats.bts.gov/PREZIP/ and https://transtats.bts.gov/Fields.asp?gnoyr_VQ=FGJ. The code tries the two known filename patterns; it does not silently substitute a different dataset.
- **BTS blocks automated downloads:** download the Reporting Carrier On-Time Performance ZIPs manually, preserve their filenames, and run with `--bts-local-dir bts_downloads`. The source manifest records their hashes. Do not mix marketing-carrier files with reporting-carrier files.
- **429 / Retry later:** wait for the provider's reset and repeat the same command. Successful raw downloads are reused.
- **Missing EIA key:** the default `--fuel-source auto` downloads the public workbook automatically. Install the updated requirements if `xlrd` is missing.
- **Unavailable BTS boundary month:** available study-month flights are saved. The report distinguishes `study` and `boundary` months and flags possible missing Pacific-date boundary flights; it does not claim complete coverage. A 404 does not establish why the provider omitted a month.
- **Updated source data:** use `--refresh` to replace cached responses. Previously created processed runs remain available for comparison.
- **Incomplete status / exit code 2:** some requested data or processing failed or was skipped; inspect the report. This exit code intentionally prevents automated workflows from treating a partial download as complete.
- **A source not requested:** it will not appear as downloaded in that run; request all desired sources together for an integrated panel.

## Validation

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Tests use small synthetic inputs, clearly confined to the test suite; they are never mixed with downloaded research data. They cover time conversion, midnight/2400, multi-day delays, DST/unknown zones, cancellations/diversions, duplicate keys, pagination, cache integrity, missing weather coverage, and the BTS ZIP-to-panel workflow.

The package was checked against provider documentation on October 6, 2026. Offline processing tests passed in the build environment. A full live multi-source download was not validated there because external network requests returned gateway errors. Run the small download above on your computer first. Provider schemas and permissions can change; source failures are reported rather than silently treated as valid empty datasets.

## Source documentation

- Launch Library 2: https://ll.thespacedevs.com/docs/
- LL2 launch endpoints/filters: https://ll.thespacedevs.com/2.3.0/launches/?format=api
- BTS field definitions: https://transtats.bts.gov/Fields.asp?gnoyr_VQ=FGJ
- BTS dataset coverage: https://transtats.bts.gov/DatabaseInfo.asp?QO_VQ=EFD
- IEM API arguments: https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py?help=
- EIA API: https://www.eia.gov/opendata/documentation.php
- EIA series browser: https://www.eia.gov/opendata/browser/petroleum/pri/spt
- Airport metadata project: https://github.com/mborsetti/airportsdata
- FAA registry: https://www.faa.gov/licenses_certificates/aircraft_certification/aircraft_registry/releasable_aircraft_download
