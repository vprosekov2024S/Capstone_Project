# Sherlock addition

**July bulk download: Parquet daily, CSV on July 1:** see `JULY_DOWNLOAD.md`. In your active `.venv`, run `python download_month.py --month 2026-07`.

**Current default:** Parquet for tables and GeoParquet for track points. Follow `START_HERE_LINUX.md` on Linux. Use `--format csv` to reproduce the CSV filenames described below. Parsing now needs the dependencies in `requirements.txt`.

## What the documentation establishes

Use **RD USA, IFF USA, and EV USA** when those integrated products are available for your dates. Sherlock's documentation describes USA/merged products as joining data across facilities. Individual center, TRACON, or surface products give partial views. A merged product is intended to cover an end-to-end flight, but each flight still needs a coverage/gap check.

- RD: flight-leg summaries, aircraft type, carrier classification, origin/destination, route, and track start/stop timestamps.
- IFF: flight headers (type 2), position records (type 3), and flight-plan messages (type 4).
- EV: computed events, such as takeoff/landing threshold crossings and airspace entry/exit. Event positions can be interpolated or extrapolated; they are not interchangeable with observed IFF points.
- Fuser MATM products: possible alternatives, not required in addition to IFF/RD/EV for the first implementation. Do not combine every MATM update as a separate flight. A parser requires the actual Parquet schema and source-duplication rules, which were not supplied.

Files are grouped by flights ending in a local-standard-time-based period, while internal timestamps are normally UTC. Do not assume that the date in a filename is the launch's UTC or Pacific calendar date. Download adjacent file days and filter by internal flight/event timestamps. Check completeness before choosing the final buffer.

## What works in this package

`sherlock.py parse` reads local IFF, RD, and EV CSV/CSV.GZ files. It needs no NASA token. Parquet output requires PyArrow; optional CSV parsing uses the Python standard library. It is separate from the BTS collector because these products have different identifiers, coverage, and definitions.

1. Download matching **USA** RD/IFF/EV files for a small period through the portal, if your account offers them.
2. Extract ZIP archives into `sherlock_downloads`. Keep the original filenames, including facility, date, starting time, and duration.
3. Run:

```powershell
.\.venv\Scripts\python.exe sherlock.py parse sherlock_downloads --out sherlock_processed
```

IFF selection defaults to flights involving LAX/SFO/SEA/SAN using both their listed and estimated endpoint codes. It retains the selected flights' full input tracks. It does not identify affected flights or filter only points inside closed airspace. For coastal/Pacific overflights whose endpoints are elsewhere, retain all flights and apply a later corridor selection:

```powershell
.\.venv\Scripts\python.exe sherlock.py parse sherlock_downloads --all-flights --out sherlock_processed
```

Outputs are partitioned by fileset and product:

- `flight_headers.csv`: callsign, aircraft type, endpoints and category.
- `track_points.csv`: UTC timestamp, latitude/longitude, altitude and groundspeed.
- `flight_plans.csv`: route messages and their timestamps, including amendments.
- `rd_records.csv`: all source fields and derived absolute UTC track start/stop.
- `ev_records.csv`: all source fields, unchanged, plus scoped join identifiers.
- `import_report.json`: counts, excluded categories, invalid positions, parsing status, and unit assumptions.

RD/EV retain structurally valid rows in analysis tables and preserve malformed rows separately in quarantine JSONL files. Review the import counts before analysis. To restrict them to the airport-selected IFF flights, join `sherlock_flight_id` in RD/EV to `flight_id` in `flight_headers.csv`. A flight ID is **fileset + fltKey/Msn**, not the number alone: NASA says this number is unique only within a facility/day fileset. The importer does not reconcile repeated flights across filesets or overlapping facility products. Prefer one consistent USA product stream and inspect duplicates before aggregation.

By default IFF type-3/type-4 records retain category 1 (actual) and 4 (observed). Categories for simulation, prediction, flight-plan-only and baseline are excluded from those outputs and counted. Original files remain intact. Header selection is based on endpoints, so a selected header can have no retained track points.

IFF defaults documented by NASA are geographic latitude/longitude and altitude in **hundreds of feet**. The importer preserves raw altitude and multiplies by 100. Verify the file's coordinate/unit definitions before using it; the importer does not interpret Cartesian coordinates or coordinate-definition metadata. If the source is explicitly documented as feet, use `--altitude-unit ft`. Other record types are counted but not interpreted. Inspect invalid-row counts and unexpected record types before analysis.

Track start/stop is not necessarily wheels-off/on or gate-out/in. RD contains some placeholder zero/negative timing fields; the importer preserves those original fields rather than inventing gate times. The original CSV header governs RD/EV parsing, avoiding positional shifts in documentation versions.

No distances or launch-caused impacts are calculated by this importer. Consecutive-point distances would require checking gaps, duplicate timestamps, implausible jumps, source coverage, and actual versus predicted records first. EV `FlD` is distance within the event's defined interval, not automatically whole-flight distance or launch-induced distance. Do not sum overlapping EV intervals. The analysis still needs closures, matched control periods, and sourced fuel/cost assumptions.

## Current portal download endpoint

The user supplied this URL from the logged-in portal on October 6, 2026:

```text
https://sherlock.opendata.arc.nasa.gov/filedownload-0.0.1-SNAPSHOT/api/download/file?path=/home/data/atac/SVDataPublic/RD/USA/2026/202607/20260708,
```

An unauthenticated GET returned HTTP 302 to auth.launchpad.nasa.gov. This verifies that the route responds and requires authentication; it does not verify a successful file download. The importer is offline-tested; authenticated downloads still need a local test.

The script now uses `/filedownload-0.0.1-SNAPSHOT/api/download/file` for downloads. It preserves the trailing comma in the supplied path value and URL-encodes it. It does not assume that manually guessed paths or different product/date combinations exist.

### Test the exact URL on your computer

1. Sign into Sherlock and start the same small RD download.
2. In browser Developer Tools > Network, select that request.
3. Under Request Headers, locate `Cookie`. Copy its **value only**, not the label. This is a session credential. Keep it on your computer; do not send it in chat, screenshots, email, or a shared code repository.
4. Run the following from this code folder:

```powershell
py sherlock.py download-url --url "https://sherlock.opendata.arc.nasa.gov/filedownload-0.0.1-SNAPSHOT/api/download/file?path=/home/data/atac/SVDataPublic/RD/USA/2026/202607/20260708," --prompt-cookie
```

Paste the cookie value at the terminal's hidden prompt and press Enter. The script holds it in process memory, sends it only to the fixed Sherlock HTTPS host, and does not write it to files or logs. Input is hidden; you may not see characters when pasting. This requires a normal interactive terminal.

If the session expires, sign in again and use the current value. Redirects are blocked rather than following a login page or forwarding credentials. TLS verification remains enabled. If a valid session is still rejected, report the status code without sharing the cookie.

The alternative `SHERLOCK_COOKIE` environment variable is supported for a local automated process, as is an authorized `SHERLOCK_TOKEN` bearer token. Neither is required for local file parsing. A guest password or api.nasa.gov key is not a substitute.

The output directory defaults to `sherlock_downloads`. `download_manifest.json` records file names and sizes, without credentials. Downloads may be archives; extract ZIPs and keep original filenames before using `parse`. If no filename is returned, the downloader saves a generated name and the original filename must be recovered from source metadata before importing.

### What is still needed for fully automatic date-range collection

We have the current **download** request. We still need the current **file-search/list** request and its response schema to find every available path for a date range. The package's `search` command continues to use the older documented `/bkfile/search/file/...` route, which returned 404 during an unauthenticated check. It is experimental and not a verified guest search interface.

In Developer Tools > Network, change the portal date range and search for RD USA. Find the request that returns the file list and capture its URL, method, and a small redacted response sample. Do not include cookies, Authorization headers, tokens, or signatures. That will establish file-path fields, date boundaries, and pagination, allowing automatic search plus download without manual per-file work.

If you already have a text file of exact paths returned by the portal's search, one path value per line, batch download works through the current route:

```powershell
py sherlock.py download --paths sherlock_search/paths.txt --max-files 3 --prompt-cookie
```

The cap limits the initial test to three path requests and the manifest lists remaining paths. Increase it deliberately after a sample succeeds. Directory requests may each return several files. No complete-study coverage is inferred from the number of requests.

### Legacy search adapter

The older guide lists `GET /bkfile/search/file/{startDate}/{endDate}?dataProducts=...` with YYYYMMDD dates, but does not define the response/pagination schema. The experimental adapter saves the raw response. `--path-field EXACT_FIELD_NAME` extracts absolute remote paths from an explicitly selected field only; it never guesses server filesystem paths. Confirm the current route before relying on it.

The older authentication guide describes a NASA service account, PFX certificate, and Launchpad bearer token. That separate account flow is not assumed necessary for the newly supplied browser-download route. This package does not obtain certificates or automate NASA sign-in.

## Documentation read

- https://sherlock.opendata.arc.nasa.gov/api/docs/README.md
- https://sherlock.opendata.arc.nasa.gov/api/docs/products/IFF.md
- https://sherlock.opendata.arc.nasa.gov/api/docs/products/RD.md
- https://sherlock.opendata.arc.nasa.gov/api/docs/products/EV.md
- https://sherlock.opendata.arc.nasa.gov/api/docs/APIhome.md
- https://sherlock.opendata.arc.nasa.gov/api/docs/API/filesearch.md
- https://sherlock.opendata.arc.nasa.gov/api/docs/API/file-download.md

Validation: synthetic fixtures test category filtering, IFF altitude/time conversion, compressed input, scoped IDs, quarantine preservation, paired output, parallel conversion, and resume behavior. The user successfully imported a July 8 RD sample containing 94,109 records and downloaded July 1 RD/IFF/EV through the current authenticated portal route. July 2 RD diagnostics revealed excess nonempty fields in some records. These malformed records are now quarantined without guessing a repair. No actual downloaded NASA files are available in the build environment; inspect the real import reports and quarantine files before analysis.

The importer accepts the portal suffix `_LADDfiltered`, including the observed file `RD_USA_20260708_050000_86399_LADDfiltered.csv.gz`. This label is retained in source filenames; do not assume the returned product represents all flights.
