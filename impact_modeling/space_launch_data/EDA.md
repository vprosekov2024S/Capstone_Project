# Exploratory analysis with graphs

## Route-filtered tracks: current workflow

After your route export finishes, copy the updated `eda.py` and new
`eda_routes.py` into your project alongside `filter_sherlock.py`. Use:

```bash
cd ~/Capstone_Project/space_launch_data
python -m pip install -r requirements.txt
python eda.py --month 2026-07 \
  --route-report filtered_sherlock_routes/2026-07/routes_100km_d2b8620ee0d5/route_filter_report.json \
  --exclude-sherlock-days 11
```

This path is the completed export you printed. If using another region or
configuration, pass its printed `route_filter_report.json` path. A folder containing
that report is also accepted. A plan-only folder with no track exports is rejected.
You do not need the old missing `filtered_sherlock/.../filter_report.json`, and
you do not need to rerun downloads, cleaning or filtering.

This mode scans **actual exported track positions**, in batches. It reads only
successful manifest-listed exports after validating file sizes and footer row
counts; it never switches silently to nationwide original IFF inputs. It supports
relocated route folders by resolving `data/sherlock/...` paths first. Source files
are read only.

The report adds seven Sherlock figures:

- Daily track-bearing scoped IDs, distinguishing geographic matches from added
  route-only members. Missing/excluded source days stay gaps; July 11 is labeled.
- A local spatial map counting **unique scoped IDs per grid cell**, rather than
  letting repeated sensor hits inflate flight presence.
- Sampled recorded position traces, colored by cohort selection group. No lines
  connect missing observations.
- Full-range empirical distributions of closest recorded approach and observed
  first-to-last time span, one observation per scoped ID.
- Recorded altitude/speed maxima per scoped ID, as descriptive quality checks.
- The most represented directed airport pairs in the exported track population.
- Unique IDs with recorded positions by Pacific observation date and hour.

`--event-counts` optionally scans filtered EV labels and adds their graph. The
original BTS, weather and fuel graphs remain context from the cleaned non-Sherlock
collection when available. Their population is separate; no BTS-to-Sherlock
individual flight match is inferred. Whole-day launch NET comparison graphs/tables
are **omitted in route mode**. NET markers on remaining BTS context charts are
calendar context only.

The intended main analysis groups by **verified launch restriction windows**.
The current EDA is descriptive preparation. Neither the screening circle nor the
calendar-screened comparison source days are verified closure geometry or active
times. The summary explicitly records restriction-window analysis as pending.
There are no invented windows, affected-flight labels, rerouting estimates,
additional flown distances, fuel burn or launch-attributable cost estimates.

### Track scan, memory and resume

The first run scans each filtered track file. Per-file summaries are cached under
`eda_cache/2026-07/route_tracks/`. A disk-backed SQLite table deduplicates spatial
cell and observation-hour memberships. Each scoped ID counts once per cell/hour
across all included files. The summaries cache source fingerprints, projection,
grid and sample settings; changed inputs/settings trigger new summaries. Atomic
completion markers prevent reuse of interrupted scans. After interruption, rerun
the same command: completed source summaries are reused, and the interrupted
source restarts. Each EDA run writes a fresh report folder.

Raw track tables are never accumulated in RAM. Per-flight summaries and small
plotting tables are loaded after the batched scan; their memory scales with the
number of selected IDs. The default batch is 100,000 records and Arrow thread
capacity is four. One source is summarized at a time.

Optional controls:

```bash
python eda.py --month 2026-07 \
  --route-report filtered_sherlock_routes/2026-07/routes_100km_d2b8620ee0d5 \
  --track-batch-rows 100000 --track-threads 4 \
  --track-grid-km 10 --track-view-km 300 --event-counts
```

Maps default to three screening radii in each direction. Coordinates use a local
geodesic azimuth/distance view. The map is cropped, but input tracks remain full.
The presence map uses every valid observed position within that view. Blank map
cells mean no retained observed positions, not verified absence of aviation.
The separate trace map samples up to 20 IDs per selection group and up to 500 local
positions per ID per input file, deterministically.

`--track-cache /another/path` changes cache location; keep it outside cleaned and
filtered input folders. `--refresh-track-cache` forces another track scan.
`--track-view-km` must be at least the screening radius; `--track-grid-km` controls
spatial resolution. Dense sampling does not establish complete surveillance.

### Outputs and interpretation

Open the printed `report.html` with Dolphin or your browser. Figures are PNG/SVG,
and small aggregate tables are CSV. Important track tables include:

| Table under `tables/` | Meaning |
| --- | --- |
| `sherlock_flight_track_summary.parquet` | One row per track-bearing scoped ID: retained record count, first/last observation, observed span, closest recorded approach, inside-point count, altitude/speed extrema and selection provenance. |
| `sherlock_route_daily_ids.csv` | Unique track-bearing IDs by source fileset date; unavailable dates remain missing. |
| `sherlock_route_spatial_cells.csv` | Unique scoped-ID presence per nonempty spatial cell. |
| `sherlock_route_track_counts.csv` | Resolved airport-pair counts among exported track-bearing IDs. |
| `sherlock_route_hourly_presence.csv` | Unique IDs with observed positions per Pacific date/hour. |
| `sherlock_longest_observed_spans.csv` | Up to 50 long spans for quality review, not automatically removed outliers. |

Source-day labels and Pacific observation dates are different. Positions from an
available source file may fall on an adjacent calendar date. A missing July 11
source file does not force deletion of valid July 11 timestamps from other files.
Hourly presence is not a departure count; blank cells are not confirmed zero
traffic. Airport pairs can use multiple airways, and outside-only membership does
not prove a launch-related detour.

Observation span is **last recorded time minus first recorded time**, including
gaps. It is not complete-flight airtime. Closest approach is based on observed
positions; crossings between observations are not inferred. Missing optional
altitude/speed values are excluded from their extrema, and invalid required
coordinates/IDs/times are counted as analysis exclusions without rewriting inputs.
Multiple distinct sensor records are retained in record totals but do not multiply
flight presence in a cell/hour. Scoped IDs are not merged across different filesets
into one physical flight. No track-distance sum is computed from unsorted or
multi-sensor records.

`eda_summary.json` records validated paths, cache use, coverage, scan exclusions,
cohort-versus-track counts, date semantics and pending restriction-window analysis.
Route-only mode can run even if the original cleaned folder is absent; the
non-Sherlock context charts are then omitted.

## Original cleaned-data EDA

From your activated `.venv`:

```bash
cd ~/Capstone_Project/space_launch_data
python -m pip install -r requirements.txt
python eda.py --month 2026-07
```

The script prints the output folder under `eda/2026-07/`. Open its `report.html`
with Dolphin or your browser. Each figure is also saved as PNG and SVG;
summary tables are small CSVs, and `eda_summary.json` records the findings and gaps.
The source datasets stay as Parquet.

For the verified July 11 gap in Sherlock's public catalog, exclude that date
from Sherlock EDA and label it explicitly in the time-series graphs:

```bash
python eda.py --month 2026-07 --exclude-sherlock-days 11
```

This option applies to Sherlock fileset dates only. Sherlock totals, aircraft
counts, optional event counts, and plots use the remaining available dates.
The day remains on the time axis as a shaded, labeled gap, with missing values
in the daily record-count table. It is never counted as zero traffic. BTS,
weather, fuel and launch-calendar data for July 11 stay included. Downloaded
and cleaned files are not modified; collection and cleaning do not need rerunning.
The EDA report records excluded dates and the number of fileset dates available.

If you put the cleaned files elsewhere:

```bash
python eda.py --month 2026-07 --cleaned /absolute/path/to/cleaned/2026-07
```

The input folder must contain `cleaning_report.json`. Only successfully closed,
validated outputs listed in that report are read. If cleaning is unfinished,
the report names exclusions and the figures describe available outputs only.
Run EDA again after cleaning finishes to get a new, complete run folder.

BTS graphs show daily traffic, mean and median arrival delays, the full delay
distribution, airport comparisons, departure hours, route delays, and launch
calendar comparisons. Additional graphs show routine airport weather and EIA
fuel-price observations. The late-arrival denominator excludes cancellations,
diversions and missing arrival delays. Negative delays are valid early arrivals.
Traffic and cancellation plots retain scheduled cancelled flights.

Sherlock graphs summarize available cleaned record counts, airport header matches,
and reported aircraft types. Track counts come from Parquet metadata: the billions
of trajectory rows are not loaded into RAM. Header columns are read in batches.
Sherlock dates are source fileset dates, whereas BTS dates are Pacific scheduled
departure dates. Header counts across filesets are not globally unique flights.

To also count and plot the EV labels, scanning one column in bounded batches:

```bash
python eda.py --month 2026-07 --event-counts
```

This optional step reads every available cleaned EV file, so takes longer.
Without `--route-report`, the default EDA does not scan track positions or compute
flight-path distances. Use the route-filtered mode above for position-based EDA.

Interpret launch comparisons as descriptions. NET date is not a verified actual
launch time or an airspace-closure exposure window. Weather, weekday, route mix,
carriers and network disruptions can explain differences. The unavailable August
BTS boundary can affect July 31; the script includes a separate comparison table
excluding the last day. Missing Sherlock July 11 outputs remain gaps.

The EIA benchmark is Gulf Coast jet-fuel spot price, not airline purchase price.
No weekend/holiday prices, flights or missing weather are imputed. These figures
do not estimate launch-related causal impacts, fuel burn or dollar costs.
