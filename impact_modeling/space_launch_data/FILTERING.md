# Keep full available tracks for flights passing near the launch pad

For an expanded cohort that also retains outside-only flights on repeatedly
observed comparison routes, use `filter_sherlock_routes.py`; see
`ROUTE_FILTERING.md`. This original circle filter remains available unchanged.

`filter_sherlock.py` selects **flights**, then keeps their full available tracks.
The default `--mode full-flights` works in two passes:

1. Find scoped `flight_id` values with at least one observed position inside the circle.
2. Read the selected input files again and retain **every track point for those
   IDs**, including positions outside the circle, before entering and after leaving.

A flight with 1,000 available points and 3 inside the circle retains all 1,000
points. Selection is shared across selected input files: an ID can qualify in one
file and have additional positions retained from another file.

The default center
is **Vandenberg SLC-4E, latitude 34.6320, longitude -120.6107**, from SpaceX's
[Falcon Payload User's Guide](https://www.spacex.com/assets/media/falcon-users-guide-2025-05-09.pdf),
printed page 63 (PDF page 73). The collected July launch records identify SLC-4E.
The center can be changed for another pad.

The default/example radius is **100 km**, an exploratory screening choice that
you should adjust to your research question. It is not a verified closure radius.
The selection uses horizontal WGS84 geodesic distance, not degrees or aircraft altitude.
A conservative box prunes candidate positions during flight selection, followed
by an exact geodesic-distance test. Points on the radius qualify within numerical
precision. The second pass filters by ID only and does not clip coordinates. All airports
are eligible; this is not limited to LAX, SFO, SEA and SAN.

Install the updated requirements in your activated `.venv`, then test one day:

```bash
cd ~/Capstone_Project/space_launch_data
python -m pip install -r requirements.txt
python filter_sherlock.py --month 2026-07 --days 31 --radius-km 100
```

Process all available July files by removing `--days 31`:

```bash
python filter_sherlock.py --month 2026-07 --radius-km 100
```

Selection checkpoints and track results are reused when inputs, region and the
selected flight-ID set are unchanged. Expanding the selected dates can change
that ID set, requiring track results to be recomputed for correctness.
The script prints its output directory
under `filtered_sherlock/2026-07/full_flights_100km_HASH/`. Each source file gets its own
filtered `track_points.parquet` and small `.filter.json` sidecar. `filter_report.json`
lists selected input/output paths, retained counts, settings and coverage gaps.
`selected_flight_ids.parquet` lists selected IDs for joins to original headers,
RD and EV records. Selection checkpoints are under `selection/`. Older clipped
outputs remain separate and are not reused as full tracks.
Only completed cleaned files listed in `cleaning_report.json` are used; original
raw/processed/cleaned files stay in place. July 11's unavailable source remains a
coverage gap. Exit code 3 means available files finished but selected input
coverage is incomplete; it is not a zero-traffic observation.

The output keeps every original track column and adds
**`distance_from_launch_site_km`** and **`inside_launch_region`**. Distances greater
than the radius are expected because available tracks are retained outside the circle.
Flight IDs, UTC timestamp types, geometry values,
CRS and geometry encoding metadata are retained. Optional source-wide GeoParquet
bounding boxes are omitted because they describe a different set of points.

Optional arguments:

- `--radius-km 200`: a different radius; each region gets a separate default folder.
- `--mode full-flights`: the default, keeping all available points for qualifying IDs.
- `--mode points`: optional older behavior, clipping individual positions to the circle.
- `--center-lat 34.6320 --center-lon -120.6107`: specify another center explicitly.
- `--cleaned /path/to/cleaned/2026-07`: input folder containing `cleaning_report.json`.
- `--out filtered_sherlock/my_circle`: explicit output folder. Different region
  settings require a different folder to prevent mixing selections.
- `--threads 4`: Arrow thread capacity. Files run one at a time; geodesic distance
  calculations use vectorized arrays within each batch.
- `--batch-rows 100000`: batch target, not a hard RAM limit. The scanner uses
  limited read-ahead and buffered reads with raw-data pre-buffering disabled;
  it never loads a full track table into pandas. Selected identifiers are kept
  in memory for membership checks; coordinates are processed in batches.
- `--dry-run`: list available inputs and coverage without scanning positions.
- `--refresh`: recompute outputs. Otherwise completed matching files are reused;
  an interrupted source file restarts on the next run.

Source fileset dates select files. Points near midnight are not discarded merely
because their UTC or Pacific date differs from the source fileset date.

Read only successful outputs listed in the current report. A folder can also
contain cached days from an earlier day selection:

```python
import json
from pathlib import Path
import pyarrow.dataset as ds

report_path = Path("PASTE_PRINTED_OUTPUT_FOLDER/filter_report.json")
report = json.loads(report_path.read_text())
paths = [item["output"] for item in report["files"].values()
         if item.get("status") == "complete"]
if paths:
    dataset = ds.dataset(paths, format="parquet")
    for batch in dataset.scanner(
        columns=["flight_id", "timestamp_utc", "latitude", "longitude",
                 "distance_from_launch_site_km", "inside_launch_region"],
        batch_size=100000, batch_readahead=2, fragment_readahead=1
    ).to_batches():
        # Analyze this batch; do not accumulate every batch in RAM.
        print(batch.num_rows)
```

A complete source with no matching observations produces a valid empty Parquet
file. An unavailable input day produces a coverage gap. RD/EV tables and flight
headers are not copied by this position filter.

These are **full available tracks within the selected inputs** for matching
scoped IDs. A one-day run only searches that day's selected files. Missing
surveillance portions remain missing, and different fileset IDs are not merged
into one physical flight. Availability does not establish complete
departure-to-arrival coverage. Points may need sorting by flight ID and timestamp.
The filter does not infer
crossings between observations, interpolate positions, apply closure times or
altitude limits, or establish launch impact. Flights avoiding the circle can
still be relevant to a rerouting study; retain the broader comparison population.

Implementation references: [Arrow batch filtering](https://arrow.apache.org/docs/python/generated/pyarrow.dataset.Scanner.html),
[pyproj geodesic distances](https://pyproj4.github.io/pyproj/stable/api/geod.html),
and [GeoParquet metadata](https://geoparquet.org/releases/v1.1.0/).
