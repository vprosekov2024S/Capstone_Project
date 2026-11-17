# Start here: KDE Plasma / Linux

**July bulk download: Parquet daily, CSV on July 1:** see `JULY_DOWNLOAD.md`. In your active `.venv`, run `python download_month.py --month 2026-07`.

Start with a small authenticated Sherlock RD download. Do not start a six-month download yet.

## Install the code dependencies

Download/extract the updated ZIP using Ark. Open a terminal in the folder containing `collect.py` and `sherlock.py`.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

If your terminal already shows `(.venv)`, use `python` directly. Python 3.10 or later is needed. If your distribution says the venv module is missing, install its Python venv package; the package name depends on your distribution. KDE is the desktop environment and does not identify the distribution.

## Test one Sherlock download

Sign into Sherlock. In your browser's Developer Tools > Network, select the working download request and copy the Cookie request-header value locally. Do not share it. Then run:

```bash
python sherlock.py download-url --url 'https://sherlock.opendata.arc.nasa.gov/filedownload-0.0.1-SNAPSHOT/api/download/file?path=/home/data/atac/SVDataPublic/RD/USA/2026/202607/20260708,' --prompt-cookie
```

Paste the Cookie value at the hidden terminal prompt and press Enter. Nothing is displayed while you type/paste. The cookie is not saved by the script. This tests the current route using your authorized session; a successful authenticated download has not been verified in the build environment.

The script writes to `sherlock_downloads` and prints a count. Inspect `download_manifest.json`. Extract any ZIP archive with Ark, retaining its original filenames. If no original file name is returned, check the metadata before renaming it; the importer requires the facility/date/start/duration filename.

## Process only one month

For downloaded Sherlock files:

```bash
python sherlock.py parse sherlock_downloads --month 2026-07
```

The output defaults to compressed GeoParquet for tracks and compressed Parquet for the other tables. The month flag selects **source file dates**, not exact internal flight timestamp boundaries; flights can cross midnight/month boundaries. Adjacent file dates may eventually be needed for complete launch-window analysis. The parser does not download anything by itself.

For the non-Sherlock launch/BTS/weather/fuel collector, a single study month is also supported:

```bash
python -m pip install -r requirements.txt
python collect.py --month 2026-07 --sources launches flights weather fuel --format parquet
```

Processed tables default to compressed Parquet. The example month can be changed. BTS must have published that month. Flights are selected for the requested study month in Pacific time, but the collector may download adjacent monthly BTS ZIPs to handle origin-local dates correctly. A one-month study can therefore download three monthly raw ZIPs. It does not silently omit boundary flights just to avoid those files.

Fuel prices now download automatically from EIA's public workbook when no API key is set. An unavailable adjacent BTS month leaves a clearly reported coverage gap while saving the other data. Read the printed source summary and `coverage_report.json`; `incomplete` can mean a boundary gap rather than an absence of saved tables. See `NON_SHERLOCK_LINUX.md` for the full command and expected files.

The full Sherlock **automatic search/list** step is still unfinished: only the current download route is known. The old documented search endpoint returned 404. Capture the current file-list request when changing the portal's date range, without credentials, to complete date-range discovery. This is separate from the one-month processing option.

## RAM and performance

The Sherlock parser writes bounded batches directly to Parquet, avoiding a giant intermediate track CSV. Its default batch is 100,000 rows per output table. This is a row-count setting, not a hard RAM limit; headers, Python objects, compression buffers and other software also use memory. All available logical CPUs are made available to Arrow, but the Python record parser is sequential and this does not guarantee all cores will be busy.

Increasing the batch size can reduce write overhead, but it does not necessarily improve overall speed. Network and disk throughput often dominate. Do not deliberately use all RAM: once the machine swaps, performance can fall sharply.

For a larger batch after the first test:

```bash
python sherlock.py parse sherlock_downloads --month 2026-07 --batch-rows 500000
```

Use KDE System Monitor to watch memory, CPU and disk use. Reduce the batch if the machine becomes unresponsive or swap rises. The BTS panel step still loads the selected flight table into RAM for grouping; it is not a guaranteed-memory-cap implementation. Core CSVs are temporary during processing, then converted to Parquet and removed after row-count verification. Raw downloads are retained for reproducibility, so peak disk use is higher than final Parquet size.

Options:

- `--format parquet`: keep numeric lat/lon columns without geometry.
- `--format geoparquet`: default for Sherlock; WKB point geometry is added only to the track table.
- `--format csv`: available if an external tool needs CSV.
- `--threads N`: controls Arrow's CPU-thread capacity in Sherlock parsing, not the number of concurrent API downloads.

## Check the results

Open `import_report.json` or `coverage_report.json` from the output run. Any failed/partial status needs attention before analysis. For example, check RD records, selected IFF flight count, track count, and invalid track rows.

To read Parquet in Python:

```python
import pandas as pd
flights = pd.read_parquet('PATH_TO/rd_records.parquet')
```

Raw RD/EV fields are preserved as strings to avoid losing identifiers, missing-value sentinels, or version-specific meanings. Convert particular numeric fields deliberately during analysis. Track coordinate/altitude/speed columns are numeric and derived UTC timestamps are typed. GeoParquet geometry uses longitude/latitude in OGC:CRS84; verify that the source IFF uses the documented geographic coordinate defaults.
