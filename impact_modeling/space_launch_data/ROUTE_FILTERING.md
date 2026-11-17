# Select geographic matches and comparison-route flights

`filter_sherlock_routes.py` builds an exploratory flight cohort for the Vandenberg
study. It retains **every observed circle-crossing flight**, then adds **all
available flights on directed airport pairs that repeatedly crossed the region
during comparison periods**. A selected route member stays included when all its
recorded positions are outside the circle. Full available tracks, headers, RD,
EV and flight plans can then be exported for the selected scoped IDs.

This addresses an important selection problem: a flight that normally crosses
the study area could fly around it during a restriction. Selecting only actual
inside-circle positions on the launch day could omit that flight. An outside-only
route member is a candidate to investigate, not proof of a launch-induced detour.

## Start with your existing 100 km selection

Unzip the updated code into your project, keeping your existing data directories.
The new script imports `filter_sherlock.py`, so keep both files together.
Use your activated `.venv`:

```bash
cd ~/Capstone_Project/space_launch_data
python -m pip install -r requirements.txt
```

Your previously printed 100 km report can supply all the circle-crossing IDs
without another coordinate scan. First build only the small review tables:

```bash
python filter_sherlock_routes.py --month 2026-07 \
  --region-report filtered_sherlock/2026-07/full_flights_100km_5cad9b18010f/filter_report.json \
  --plan-only
```

The radius and center are inherited from this report. The script validates every
source fingerprint, checkpoint file size and footer count. A report covering only
one day cannot stand in for the all-month selection. The circle's full-track
export does not have to be finished, but its all-month ID-selection pass must be.
The old geographic-filter outputs are read only.

The plan prints the selected airport-pair count, geographic matches, and extra
outside-only route members. It prints an output folder under
`filtered_sherlock_routes/2026-07/routes_100km_HASH/`.

After reviewing the plan, run the same command without `--plan-only` to export:

```bash
python filter_sherlock_routes.py --month 2026-07 \
  --region-report filtered_sherlock/2026-07/full_flights_100km_5cad9b18010f/filter_report.json \
  --map
```

It exports all available selected days. `--map` adds a bounded, offline PNG/SVG
map of recorded positions from the latest exported source day. It samples up to
20 geographic-match IDs and 20 outside-only route IDs, up to 2,000 positions per
ID, and displays a local view extending three screening radii from the center.
It is a visual check, not a basemap, complete traffic map, or continuous-path
reconstruction. Distances use a local geodesic azimuth/distance projection.
`--map-day 31` chooses a source day explicitly. Full data exports are never
sampled or clipped by the map.

For a small first export, add `--days 31 --map`. **`--days` restricts exports;
route learning still uses the whole available month.** It creates a distinct
default output folder because export settings differ. Map settings alone do not
change the data folder. A map failure is reported separately and does not discard
successful data exports.

## Compare a broader region

To learn routes for 200 km, omit `--region-report` and specify the radius:

```bash
python filter_sherlock_routes.py --month 2026-07 --radius-km 200 --plan-only
```

The new region needs a coordinate-selection scan across available monthly inputs.
It reads only IDs and latitude/longitude in bounded batches. Completed source
selection checkpoints are reused after interruption. Remove `--plan-only` to
export full tracks and associated records; add `--map` for the visual check.
There is no need to rerun downloads or cleaning.

100 km and 200 km are exploratory screening distances. Choose the region using
the routes and airspace relevant to the research question, and record the choice
before estimating effects. A circle does not represent a verified launch closure
or guarantee that every affected flight is captured. Launch hazard areas may
extend along a downrange corridor far from the pad.

## Exact selection rules

1. Read completed, manifest-listed cleaned Sherlock track and header files for
   the month. Preserve scoped flight IDs; callsigns are not flight keys.
2. Find IDs with at least one recorded position inside the inclusive horizontal
   WGS84 circle. No airport restriction is applied. Reuse a validated existing
   circle report if supplied.
3. Assign a directed origin-to-destination pair from cleaned normalized IATA
   fields or verified IATA/ICAO aliases in the cleaned airport table. Reverse
   directions are separate routes. Unknown/fix-like strings are not guessed
   into airport codes. Airports without resolvable IATA aliases remain unresolved.
   Geographic matches with unresolved endpoints remain selected.
4. Select comparison source days as described below. For each resolved pair,
   count unique comparison header IDs, comparison IDs with observed geographic
   matches, and distinct comparison source days with those matches.
5. A pair qualifies by default with **at least 10 crossing IDs**, **at least 3
   crossing source days**, and **at least 25% of its comparison header IDs with
   a recorded point inside the circle**. All three criteria must pass. These are
   declared screening defaults, not validated scientific cutoffs.
6. Select the union of all observed geographic-match IDs and all resolved header
   IDs belonging to qualifying pairs across the whole month. The latter includes
   inside and outside flights on both comparison and reported launch dates.
7. Export every available row for those IDs from the selected export files.
   Track latitude/longitude is not clipped in this step. Original timestamps,
   columns, geometry and CRS/encoding metadata are retained. Optional old
   source-wide geometry bounding boxes are dropped. Tracks add
   `distance_from_launch_site_km` and `inside_launch_region`.

The denominator is **comparison flight-header IDs**, not a verified count of
complete trajectories. Missing track portions can lower the measured crossing
fraction. A directed airport pair is broad and can use several airways. Conflicting
duplicate header IDs cannot be used for route expansion; their geographic matches
remain selected. `header_quality` records unresolved and conflicting headers.

Estimated endpoints are excluded from route assignment by default. Add
`--include-estimated-airports` to allow an estimated endpoint only when a listed
endpoint cannot be resolved. Its provenance remains labeled in the cohort table.
This is a separate sensitivity choice because it can change route membership.

Adjust thresholds explicitly if justified, for example:

```bash
python filter_sherlock_routes.py --month 2026-07 --radius-km 200 \
  --min-crossing-flights 10 --min-crossing-days 3 \
  --min-crossing-fraction 0.5 --plan-only
```

## Comparison-day screening

By default the script requires a completed cleaned launch table and a collected
launch-source status of `complete`. It uses all reported records, including any
scrubbed/scheduled records that are present, rather than dropping unsuccessful
attempts. It considers NET, any independently verified actual time, and the full
reported window, converted to America/Los_Angeles dates.

It excludes source-day labels matching those dates **and the preceding and
following source days**. This configurable one-day guard is conservative screening
for fileset/calendar mismatch and nearby activity. It is not exact temporal
exposure classification. `--calendar-guard-days 0` removes the neighboring-day
guard; larger values exclude more days.

The remaining dates are explicitly labeled **calendar-screened comparison
candidates**, not verified launch-free or closure-free days. NET is not verified
actual launch time. A complete API retrieval does not establish complete
historical closure coverage, scrubbed-attempt coverage, or absence of other
airspace restrictions. Historical closure windows and reviewed comparison periods
are still required for the final analysis.

Use reviewed source-day numbers explicitly when available:

```bash
python filter_sherlock_routes.py --month 2026-07 --radius-km 200 \
  --comparison-days 3 4 5 18 19 23 27 28 29 --plan-only
```

These numbers are an example matching the conservative screen for the currently
collected July calendar, not independently validated controls. Explicit dates
replace automatic calendar screening, and their provenance is recorded. Use
`--exclude-comparison-days 4 5` to remove additional dates from either method.
Unavailable dates never become zero-flight observations. July 11 stays a labeled
gap. The number of available comparison days must meet `--min-crossing-days`.

Route learning is exploratory within the same month. It does not establish a
causal treatment/control design. For a final model, freeze the candidate rules
using a prespecified baseline, and screen comparable schedules, weekdays, weather,
other disruptions and potential spillover routes before estimating effects.

## Files to inspect

| Output | Contents |
| --- | --- |
| `selected_routes.csv` and `.parquet` | Qualified directed pairs and the counts/fraction supporting selection. |
| `route_candidates.csv` and `.parquet` | All resolved pairs, including failed thresholds and their reasons. |
| `selected_flights.parquet` | Scoped IDs, source date, directed pair, airport provenance, geographic/route membership flags and selection reason. |
| `daily_selection.csv` | Per available source-day ID counts and outside-only route additions. Missing days are listed separately in the report, not written as zeros. |
| `route_filter_report.json` | Configuration, comparison dates/provenance, source fingerprints, quality/coverage notes, counts and current successful export paths. |
| `data/sherlock/.../track_points.parquet` | Full available tracks of selected IDs within the chosen export inputs. |
| `data/sherlock/.../flight_headers.parquet` | Selected original cleaned IFF headers. |
| `data/sherlock/.../rd_records.parquet` | Selected original cleaned RD summaries. |
| `data/sherlock/.../ev_records.parquet` | Selected original cleaned EV events. |
| `data/sherlock/.../flight_plans.parquet` | Selected original cleaned IFF plan records when available. No planned-trajectory geometry is inferred. |
| `sample_positions_DATE.png` and `.svg` | Optional bounded map of sampled recorded positions. |

The cohort lists the whole available month even when `--days` restricts exports.
Counts use scoped flight IDs, not guaranteed unique end-to-end physical flights.
Missing surveillance portions remain missing. Sort by flight ID and UTC time
before trajectory analysis. Related records may be missing or quarantined upstream;
the script does not invent them or force a perfect join.

`--tables tracks headers rd` omits EV/plan export if those are not needed yet.
Large outputs are compressed Parquet; only the small route/daily review tables
also have CSVs. A private, disk-backed SQLite work table bounds header-join memory
and is rebuilt on resume. Unique selected IDs remain in memory for Arrow filtering.
The original raw, processed and cleaned files are read only. The new cohort is a
separate output and does not automatically change the existing `eda.py` inputs.

Rerun the same command after interruption. Header joins/review tables are rebuilt;
validated geographic checkpoints and completed export files are reused. Changing
the cohort ID set invalidates export caches. Output folders are protected by a PID
lock; changed configurations require another default folder or another `--out`.
Progress is printed by source and export stage. `--threads 4` controls Arrow thread
capacity, not the number of parallel source files. `--batch-rows 100000` is a batch
target, not a hard RAM cap. `--refresh` forces recomputation.

Exit codes: `0` requested work finished, `3` available inputs finished with coverage
gaps, `2` error, `130` interrupted. A `--plan-only` completion means the review
tables are ready; it does not mean that tracks have been exported. Check the report's
`status` and `files` fields before analysis.

Read only successful outputs from `route_filter_report.json` for downstream EDA.
Passing a broad recursive Parquet glob would also include route/ID/checkpoint
tables that are not track data.
