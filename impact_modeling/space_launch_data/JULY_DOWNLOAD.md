# Download July 2026 Sherlock USA data

Copy the updated Python files into your existing project folder, keeping your `.venv` and downloaded data. With your virtual environment active:

```bash
python -m pip install -r requirements.txt
python download_month.py --month 2026-07
```

The command requests RD, IFF, and EV for July 1–31 (93 day/product requests), automatically extracts matching files, and writes Parquet every day and CSV copies on July 1 only. It prompts once for your current Sherlock Cookie request-header value, hidden and kept only in the process environment. Paste locally with Ctrl+Shift+V and press Enter. Never share cookies in chat.

Outputs are under `sherlock_months/2026-07/`:

- `raw/YYYYMMDD/PRODUCT/`: downloads and extracted original-named files.
- `processed/YYYYMMDD/PRODUCT/run_.../`: `.parquet` tables and an import report; July 1 also has `.csv` copies.
- `month_report.json`: per-request progress, source paths, and exact current output paths.

Structurally valid released RD/EV rows are retained in analysis tables. Malformed records are preserved separately in quarantine JSONL files. IFF parsing includes all airports and retains ACTUAL/OBSERVED categories (1/4), excluding simulated/predicted categories from analysis tables. Original source files remain available. Track-point Parquet is GeoParquet; RD, EV, headers, and plans are ordinary Parquet. CSV tracks include latitude/longitude, without binary geometry. Compressed Parquet is typically much smaller than CSV. Raw ZIPs, extracted files, and CSV copies all require additional storage; total size cannot be known before server responses.

Daily paths are derived from the working RD July 8 portal request and the documented IFF directory layout. The current monthly inventory and EV layout have not been authenticated in this build environment. Every response must contain matching original-named files before it can be marked complete. An empty ZIP or a response with no matching files is recorded as a coverage gap and other jobs continue. Authentication failures and other fatal errors stop new jobs; active conversions are allowed to finish before exit. A 404 is not assumed to mean no data. This command does not claim to retrieve weather, Fuser, launch records, or all flights withheld by the provider. LADDfiltered filenames indicate the released subset. The report's final inventory-unverified status means all requested jobs passed, not that a server catalog was independently enumerated.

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

Processing buffers 100,000 rows per table rather than loading a month into RAM. By default four separate worker processes extract and convert independent files while NASA downloads remain sequential. Each worker has Arrow thread capacity of two. Increase `--batch-rows` only if measurement shows a benefit and RAM permits it. This command does not reserve all system RAM. July filename groups are source periods, not guaranteed UTC flight coverage; analysis should filter internal timestamps and examine adjacent dates when needed.

## CSV policy and upgrading a running download

The default is `--csv-days 1`: July 1 gets both formats, July 2–31 get Parquet only. This means calendar day 1 even if a subset starts on another day. For no CSV, use `--csv-days` with no values. To select extra CSV days, use `--csv-days 1 8`.

Stop the old downloader with Ctrl+C before replacing `download_month.py`, then rerun the same command. Completed day-1 paired outputs are skipped; other completed Parquet outputs are reused even if old CSV copies are missing. Cached downloads are reused. An interrupted conversion restarts from its source file; it cannot resume midway through the records. Existing CSV copies and partial old run folders are not automatically removed. Only use completed output paths in the current month report.

## Parallel processing on a 5800X3D with 32 GB RAM

```bash
python download_month.py --month 2026-07 --csv-days 1 --workers 4 --arrow-threads 2
```

Up to four day/product conversions run in separate processes. More than one ready file is needed to keep multiple workers busy: one IFF file still parses sequentially in its own worker. The parent makes one NASA download request at a time while conversions proceed. Four workers is a starting setting, not a guarantee about peak memory: each IFF worker also stores a header dictionary and per-table buffers. Monitor RAM and disk activity; use `--workers 2` if memory pressure or swapping develops. `--workers 1` restores sequential conversion. There is no GPU acceleration, and speedup depends on source file sizes, download latency and disk throughput. Worker processes do not receive credentials as task arguments and clear session variables before processing local files.

The log identifies active worker PIDs and reports IFF header-scan and track-processing progress every million source records. Finished conversions are recorded individually, even when completed out of order. On interruption or failure, active conversions stop and can be restarted from cached downloads.

## Malformed RD/EV records

A row with more or fewer fields than its header, or a missing flight key, is quarantined instead of guessed, truncated, or allowed to stop the month. Valid rows continue into Parquet and the selected CSV copies. The quarantine file (`rd_quarantine.jsonl` or `ev_quarantine.jsonl`) preserves every parsed field, the header, source filename, physical ending line number, field counts and reason; the unchanged original source is retained in `raw/`. Review these records before treating the tables as complete flight coverage. Header/schema errors and unrecoverable CSV parsing errors still stop the run.

Each import report records input records, retained rows and quarantined rows. Runs and jobs with quarantined records use `complete_with_quarantine`; the month report aggregates the counts and uses `requested_jobs_complete_with_quarantine_inventory_unverified`. These statuses support resuming, but do not mean the malformed records were repaired or included in the analysis. Resume checks also require the quarantine files to exist.

## Cookie input before worker startup

For runs that need new downloads, the script prompts for credentials before launching any workers, and downloads the first uncached file to check access. A rejected session stops before expensive cached conversions restart. If all required files are already cached, no cookie prompt or test request is needed. Later session expiry can still stop a run.

On Fedora KDE Wayland, you can avoid terminal pasting by installing `wl-clipboard` if needed (`sudo dnf install wl-clipboard`), copying the complete Cookie request-header VALUE from a successful browser download, and then running:

```bash
python download_month.py --month 2026-07 --csv-days 1 --workers 8 --arrow-threads 1 --cookie-clipboard
```

The command reads the Wayland clipboard locally using `wl-paste`. It does not print or save the cookie. Copy the value after copying the command so the clipboard contains the cookie when Python starts. Never use a truncated cookie or the browser's cookie-storage table; use the full request header from the successful download. Clipboard mode avoids possible long-line truncation in terminal input, but cannot make an expired session valid.

## Empty archives and coverage gaps

A 22-byte ZIP with zero entries contains no files. It is preserved and marked `gap_empty_archive`, not counted as complete. A nonempty response with no matching original-named files is marked `gap_unrecognized_files`. Both cases continue other day/product jobs. Neither establishes that the data cannot be obtained through another portal path. Inspect the portal before claiming a missing flight day.

The month report lists these jobs under `coverage_gaps`, uses `incomplete_due_to_coverage_gaps`, and the command returns exit code 3 after other jobs finish. A normal resume reuses cached responses; to request new downloads for previously gap-marked jobs use:

```bash
python download_month.py --month 2026-07 --csv-days 1 --workers 8 --arrow-threads 1 --retry-gaps
```

For other fatal errors, the program stops submitting new jobs and waits for active conversions to finish so their results can be saved. Ctrl+C remains an immediate stop of active conversions. Completed work is reused on resume; unfinished conversions still restart from their sources.
