# Filter Sherlock flights by restriction windows

`filter_sherlock_windows.py` selects **candidate flights for launch-period analysis** from the original cleaned Sherlock data. Each restriction has its own polygon, start/end time and evidence. Full available tracks are saved for the union of selected flight IDs. A separate table connects each flight ID to one or more windows.

This replaces the fixed pad-centered circle as the final selection method. It does not establish which flights were actually affected. The earlier circle and route filters remain available for exploratory maps.

## What you need first

1. The completed `cleaned/2026-07/cleaning_report.json` and its original cleaned national IFF, RD and EV outputs. Do not use the already reduced 100 km export as the input: it cannot recover flights discarded by that earlier filter.
2. Sourced historical restriction footprints and their corresponding time intervals. Include separate offshore/downrange components where the source specifies them. A launch site's location or a general warning-area map does not supply the activated restriction footprint.
3. Reviewed, equal-duration comparison windows using the same footprint and vertical limits. Review weather, traffic conditions, other restrictions and possible spillovers independently. The script rejects comparison windows overlapping any restriction supplied in the input, but cannot detect omitted restrictions.
4. Optionally, validated **expected passage points** for particular scoped Sherlock flight IDs, with expected timestamps and evidence available before each relevant window started. These are the inputs that can retain a flight whose observed path detoured around the area, or whose observed passage was delayed past the window.

The package does **not** include verified July 2026 restriction polygons, activation times, or validated expected passages. The launch catalog's NET/launch window is not substituted for a restriction interval. `Field10` is not automatically converted into a valid expected route or passage time.

## Install and create empty input templates

In your activated `.venv`:

```bash
cd ~/Capstone_Project/space_launch_data
python -m pip install -r requirements.txt
python filter_sherlock_windows.py --write-templates window_inputs
```

This writes `window_inputs/restriction_windows.geojson` and `window_inputs/expected_passages.csv`. Existing templates are never overwritten. The GeoJSON starts empty and deliberately cannot run an analysis until real features are added. The CSV is optional; an empty CSV contains no expected-passage evidence.

## Window GeoJSON format

Use a WGS84 longitude/latitude RFC 7946 FeatureCollection. Each feature must have a valid, nonempty 2D Polygon or MultiPolygon. Polygon holes and boundaries are handled explicitly; points on the boundary are included. Geometry is never automatically repaired. Dateline-crossing polygons must be split first. Polar coordinates beyond 85 degrees latitude are unsupported.

Properties:

| Property | Meaning |
| --- | --- |
| `window_id` | Unique, nonempty ID, such as a source notice ID plus interval suffix. |
| `kind` | `restriction` or `comparison`. |
| `parent_window_id` | For a comparison, the ID of its restriction. |
| `start_utc`, `end_utc` | ISO timestamps with explicit timezone, normally `Z`; end must follow start. |
| `source` | Source URL, notice identifier or auditable archival reference. |
| `time_basis` | Restriction: `actual_activation` or `published_notam`. Comparison: `reviewed_comparison`. |
| `geometry_verified`, `times_verified` | Boolean review attestations supplied by the input author. Both must be true for the normal run. The program does not independently authenticate the source. |
| `altitude_reference` | `unknown` (default), `MSL`, `pressure` or `AGL`. |
| `lower_ft`, `upper_ft` | Numeric vertical limits in feet, or null for an unknown/open limit. At least one finite limit is needed for a known vertical test. |
| `all_altitudes` | Optional boolean; use true only when supported by the source. Cannot accompany finite vertical limits. |

Use `published_notam` when the interval is the published notice window; do not label it actual activation without activation evidence. Keep these categories distinct in subsequent analysis. A comparison must have exactly the same duration, footprint and vertical properties as its parent restriction. Duplicate the parent's geometry and vertical properties when preparing it.

For **schema illustration only**, this synthetic rectangle is not an operational restriction or a July 2026 source. Its verification fields are deliberately false:

```json
{
  "type": "FeatureCollection",
  "features": [{
    "type": "Feature",
    "properties": {
      "window_id": "SYNTHETIC-DO-NOT-ANALYZE",
      "kind": "restriction",
      "start_utc": "2026-07-01T12:00:00Z",
      "end_utc": "2026-07-01T13:00:00Z",
      "source": "SYNTHETIC SCHEMA EXAMPLE ONLY",
      "time_basis": "published_notam",
      "geometry_verified": false,
      "times_verified": false,
      "altitude_reference": "unknown",
      "lower_ft": null,
      "upper_ft": null
    },
    "geometry": {
      "type": "Polygon",
      "coordinates": [[[-120.7,34.5],[-120.5,34.5],[-120.5,34.7],[-120.7,34.7],[-120.7,34.5]]]
    }
  }]
}
```

`--allow-unverified-windows` supports explicitly provisional work and retains the false flags in the output. It does not make this example real data.

## Optional expected-passage input

Supply CSV or Parquet files with these columns:

| Column | Meaning |
| --- | --- |
| `flight_id` | Exact scoped ID from the cleaned IFF file, including the source fileset prefix. A callsign alone is insufficient. |
| `timestamp_utc` | Expected passage timestamp, with explicit timezone. |
| `longitude`, `latitude` | Expected WGS84 point. |
| `evidence_kind` | `pre_restriction_plan` or `reference_prediction`. |
| `source` | Auditable source/model reference. |
| `as_of_utc` | When that prediction/plan was available, strictly before the relevant window start. |
| `altitude_ft`, `altitude_reference` | Optional expected altitude and its reference. Missing/incompatible references remain unknown. |

The caller must validate the source, flight-ID mapping and expected times. A reference prediction should describe an expected route/timing based on independent comparison information; simply copying the observed launch-period detour does not provide a counterfactual. The script checks timestamps and geometry but cannot establish that the prediction model is valid. Keep the original expected-passage inputs and model/source records with the study; the report records their paths, sizes and modification times.

Future/at-start evidence is rejected for the affected point/window pair and counted in the report. No point-to-point interpolation, airway resolution, aircraft matching or expected-time estimation is invented by this filter. Densify expected paths upstream with a documented method if sparse points could skip the footprint. Actual surveillance gaps receive the same observed-points limitation.

## Algorithm

```text
Validate each restriction and its reviewed comparison windows.
Build the polygon's outward spatial buffer and optional time guard.

For each original cleaned IFF file, in bounded batches:
    Prefilter positions by the union of window time intervals and spatial envelopes.
    For each window, test recorded positions against its polygon and buffer.
    Record one flight/window link with core, buffer, guard and altitude flags.

For supplied expected passage points:
    Reject evidence unavailable before the relevant window started.
    Test expected location/time against that window; add independent evidence flags.

For each restriction:
    Find directed airport pairs observed near its footprint in comparison windows.
    Record the number of distinct comparison flight IDs and windows supporting each pair.
    Optionally retain all available month IDs on those pairs as route-fallback candidates.
    Keep fallback-only intended timing unresolved; do not assign them to period exposure totals.

Union candidate IDs across all windows.
Export every available cleaned track point for those IDs, including points far away
and before/after the window, plus requested related tables.
Store the flight/window links separately so tracks are not copied for every window.
```

Comparisons use **directed** origin/destination pairs, such as SFO to SAN separately from SAN to SFO. Known airport aliases are normalized. Estimated endpoints are off by default; `--include-estimated-airports` explicitly permits them and records the evidence type. Unknown/conflicting endpoints do not discard actual or expected geographical matches; they cannot create route fallback evidence. A single comparison crossing can support a route: the former 10-flight/3-day/25-percent rules are not hard exclusions here. Support counts allow later sensitivity analysis.

Fallback intentionally includes IDs from all available supplied source days on those pairs, even if actual timing is outside the restriction interval. This avoids using a realized delay to eliminate a candidate. It can create many broad review links, including flights unrelated to a particular interval. **These links are not counted as timed exposure without expected-passage evidence.** No individual flight-to-flight matching across comparison and restriction days is performed.

All intervals are `[start, end)`: the start is included and the end is excluded. `--time-buffer-minutes` adds lead/recovery candidate time on both sides. Guard matches stay separate. No arbitrary temporal guard is enabled by default.

The buffer is measured outward from each restriction polygon, including downrange components, rather than from the launch pad. Each component uses a local WGS84 azimuthal-equidistant projection; distances to edges are approximate away from its center. Long components whose radius plus buffer exceeds 1,000 km are rejected and require an appropriate smaller-component geometry design. The original GeoJSON polygon defines core inclusion; its edges are densified to 0.02 degrees for buffer construction. Buffer boundaries use a 1 mm numerical tolerance. Buffers remain exploratory screening assumptions, not legal extensions of airspace restrictions.

Vertical matching only becomes known when references agree (`MSL` to `MSL`, or pressure to pressure), the necessary values exist, and a limit is supplied; explicitly sourced `all_altitudes: true` is also supported. AGL needs a terrain conversion and remains unknown here. Actual IFF altitude reference defaults to unknown: use `--track-altitude-reference` only after checking the source definition. Known vertical exclusions are retained as flags in the broad horizontal candidate cohort but cannot qualify a point through `eligible_by_expected_passage`. Unknown altitude retains a possible candidate with uncertainty; it is not a confirmed 3D conflict.

## Run after populating real window inputs

Start with selection tables only:

```bash
python filter_sherlock_windows.py --month 2026-07 \
  --windows window_inputs/restriction_windows.geojson \
  --buffer-km 50 \
  --plan-only
```

Here **50 km is an example sensitivity setting**, not a verified impact range or a recommended universal buffer. Compare documented widths such as 0, 25 and 50 km if those fit the study design. Different settings get separate output folders. Review how candidate counts and route support change.

If a populated, validated expected-passage file is available, add it to both the plan and export commands:

```bash
python filter_sherlock_windows.py --month 2026-07 \
  --windows window_inputs/restriction_windows.geojson \
  --expected-passages window_inputs/expected_passages.csv \
  --buffer-km 50 --plan-only
```

Remove `--plan-only` from the same command to export full available tracks, headers, RD, EV and available plans. Selection caches are reused, and completed exports are reused when the source profiles and selected IDs match. The process is batched, uses SQLite for evidence aggregation and caps Arrow threads at 4 by default; it does not load the month's positions into RAM. ID lists and the number of flight/window links still affect memory/disk use. Full-track output size can grow considerably with a wider cohort.

For windows near a month boundary, supply all available relevant cleaned month roots:

```bash
python filter_sherlock_windows.py --month 2026-07 \
  --cleaned cleaned/2026-06 cleaned/2026-07 cleaned/2026-08 \
  --windows window_inputs/restriction_windows.geojson \
  --buffer-km 50 --plan-only
```

Use that command only when those cleaned folders actually exist. The source fileset date is not assumed to be the calendar date of every point. Point timestamps control selection. The union export contains all available points for selected **scoped IDs** across the supplied files; the program does not stitch different IDs into one physical aircraft journey or recreate surveillance coverage outside available sources.

## Outputs and interpretation

The console prints the output folder, normally `sherlock_window_cohorts/2026-07/windows_HASH/`.

| File | Contents |
| --- | --- |
| `flight_window_links.parquet` | One row per scoped flight ID and candidate window, all independent evidence flags and window provenance. |
| `selected_flight_ids.parquet` | Deduplicated union of IDs selected anywhere. |
| `window_candidate_summary.csv` | Separate per-window observed proximity, expected-passage candidate and fallback-only unknown-timing counts. |
| `route_reference_evidence.csv` | Directed routes with distinct comparison ID/window support counts. |
| `windows_used.geojson` | Snapshot of the actual window inputs used. |
| `window_filter_report.json` | Configuration, source profiles, gaps, timestamp coverage diagnostics, selection and export manifests. |
| `data/.../*.parquet` | Requested full-track and related subsets; original schemas and GeoParquet geometry metadata retained. |

`observed_core_active` means a recorded point was inside the supplied polygon during its active interval. `observed_buffer_active` means the surrounding ring, excluding the core. Neither alone proves launch impact. Expected flags use the supplied expected points instead. `eligible_by_expected_passage` means at least one expected active point was near the footprint and was not excluded by a known vertical limit; it remains a candidate qualification, including altitude uncertainty. `expected_core_3d_known` is the stricter geometric/time/known-altitude flag, not an effect estimate.

`route_fallback` marks membership on a comparison-supported pair. `intended_timing_unresolved` stays true without qualifying expected timing. `selection_reason` is a display priority; use the individual flags because a flight can have several types of evidence. Flags are aggregated across points, so `altitude_unknown` and `known_vertical_exclusion` can both be true for different observations. Count each flight ID once per relevant window, and account for overlapping windows before pooling any totals.

Zero matches do not establish zero traffic. The report preserves July 11 and any other missing fileset dates. Footer timestamp-range overlap only says that a source could contain relevant timestamps; it does not prove continuous coverage or complete flights. Expected IDs without headers are reported; their mapping and available track exports require review. Missing/quarantined source rows remain unavailable.

Exit code 0 means processing completed without enumerated input gaps. Code 3 means useful outputs were saved with coverage gaps; July's known missing day can cause this. Code 2 means a processing/input error. These are processing statuses, not scientific completeness judgments. Rerun identical commands to resume. `--refresh` recomputes cached selections/exports. Use a separate `--out` when changing configuration.

The existing `eda.py --route-report` expects the earlier circle/route report and is **not compatible** with `window_filter_report.json`. The new per-window tables are ready for subsequent window-level EDA; no automatic measured-impact results are produced here.

## Verification

Synthetic tests cover polygon holes/multipart areas/boundaries, metric buffering, start/end and guard handling, vertical uncertainty, future evidence rejection, detours selected by expected passage, direction-sensitive rare-route fallback, multi-window links with a single full-track export, missing-day diagnostics, source changes, cache reuse and interruption/lock behavior.

```bash
python -m unittest discover -s tests -p 'test_filter_sherlock_windows.py'
```
