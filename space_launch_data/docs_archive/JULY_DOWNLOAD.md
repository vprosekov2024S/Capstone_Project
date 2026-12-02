# Download July 2026 Sherlock USA data

Copy the updated Python files into your existing project folder, keeping your `.venv` and downloaded data. With your virtual environment active:

```bash
python -m pip install -r requirements.txt
python download_month.py --month 2026-07
```

The command requests RD, IFF, and EV for July 1–31 (93 day/product requests), automatically extracts matching files, and writes both Parquet and CSV. It prompts once for your current Sherlock Cookie request-header value, hidden and kept only in the process environment. Paste locally with Ctrl+Shift+V and press Enter. Never share cookies in chat.

Outputs are under `sherlock_months/2026-07/`:

- `raw/YYYYMMDD/PRODUCT/`: downloads and extracted original-named files.
- `processed/YYYYMMDD/PRODUCT/run_.../`: paired `.parquet` and `.csv` tables and an import report.
- `month_report.json`: per-request progress, source paths, and exact current output paths.

All released RD/EV rows are retained. IFF parsing includes all airports and retains ACTUAL/OBSERVED categories (1/4), excluding simulated/predicted categories from analysis tables. Original source files remain available. Track-point Parquet is GeoParquet; RD, EV, headers, and plans are ordinary Parquet. CSV tracks include latitude/longitude, without binary geometry. Compressed Parquet is typically much smaller than CSV. Raw ZIPs, extracted files, and CSV copies all require additional storage; total size cannot be known before server responses.

Daily paths are derived from the working RD July 8 portal request and the documented IFF directory layout. The current monthly inventory and EV layout have not been authenticated in this build environment. Every response must contain matching original-named files before it can be marked complete. An unavailable path, authentication failure, or unexpected response stops the run with a saved report; a 404 is not assumed to mean no data. This command does not claim to retrieve weather, Fuser, launch records, or all flights withheld by the provider. LADDfiltered filenames indicate the released subset. The report's final inventory-unverified status means all requested jobs passed, not that a server catalog was independently enumerated.

If interrupted or your session expires, sign in again if needed, then rerun the same command. Finished outputs are skipped and intact cached downloads are reused. Use only output paths referenced by successful jobs in the current month report; a failed conversion can leave earlier completed tables in an old run folder.

Optional small test:

```bash
python download_month.py --month 2026-07 --days 8
```

Optional RD-only month:

```bash
python download_month.py --month 2026-07 --products RD
```

To convert your already extracted sample into both formats:

```bash
python sherlock.py parse sherlock_downloads --month 2026-07 --all-flights --also-csv
```

Processing buffers 100,000 rows per table rather than loading a month into RAM. Arrow uses the logical CPU count for its thread capacity; Python parsing itself is sequential. Increase `--batch-rows` only if measurement shows a benefit and RAM permits it. This command does not reserve all system RAM. July filename groups are source periods, not guaranteed UTC flight coverage; analysis should filter internal timestamps and examine adjacent dates when needed.
