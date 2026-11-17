# Clean the processed July data

In your activated `.venv`, with the updated `clean_data.py` and requirements in your existing project:

```bash
cd ~/Capstone_Project/space_launch_data
python -m pip install -r requirements.txt
python clean_data.py --month 2026-07 --workers 2 --arrow-threads 1 --memory-gb 2
```

The default is to clean both Sherlock and the most recent matching non-Sherlock run. It reads only completed Parquet outputs listed by Sherlock's monthly report, so stale importer runs and first-day CSV copies are not counted twice. It writes to `cleaned/2026-07/`, with `sherlock/` and `non_sherlock/` subfolders, per-file `.quality.json` reports, and a combined `cleaning_report.json`. Original raw and processed files are retained.

For the non-Sherlock tables alone:

```bash
python clean_data.py --month 2026-07 --sources non-sherlock --workers 2
```

An explicit input run can be selected with `--non-sherlock-run data/.../run_...`. That folder must have a matching coverage report and airport list. Without this option, the most recent matching run that contains `flights.parquet` is selected.

## Cleaning rules

- Trim text, standardize the case of airport codes, callsigns, and aircraft-type fields, and preserve identifiers as strings.
- Replace blank and question-mark placeholders with nulls. Weather `M` becomes null; precipitation `T` becomes a trace flag with unknown numeric amount, not zero.
- Convert known numerical columns and published UTC timestamps to numerical and UTC timestamp types. Calendar date fields become date types.
- Apply NASA's documented RD missing-value conventions to the corresponding fields: `-9999999` times, `-99999.898` feeder-fix distance, and unpopulated zeros in OAG/gate/taxi placeholders. Valid zeros elsewhere remain. `NONE` airspace values and unknown categorical codes remain distinct from missing values.
- Validate coordinate ranges, nonnegative physical quantities such as speed/airtime, weather direction/humidity ranges, and binary BTS flags. Invalid cells become null and are counted. Valid negative arrival/departure delays, temperatures, altitudes, and event descent rates remain.
- Add `origin_iata`, `destination_iata`, and separate estimated-airport columns to Sherlock headers, plans, and RD records using the available airport metadata. Unrecognized codes/fix names stay in the source fields; they are not guessed as airports.
- Preserve canceled/diverted flights, clear their derived operating timestamps, and recompute completed-flight and elapsed-minus-schedule fields.
- Flag reversed RD track times, disagreement between reported duration and computed surveillance span, and records without corresponding IFF headers. These flags do not establish complete flight coverage.
- Rebuild IFF point geometry as longitude/latitude WKB and preserve GeoParquet metadata.
- Quarantine rows without required keys and track points without valid coordinates/timestamps. Quarantine Parquet files preserve original values and a zero-based source row number.
- Remove identical **cleaned** rows within each individual source file, including duplicates across processing batches. Different source/sensor hits at the same timestamp remain. Different records that share a supposedly unique key remain and are reported as conflicting duplicate groups.
- Rebuild weather/day and route/carrier/day summaries from the cleaned parent tables. Conflicting BTS flight keys stop route aggregation.

## Resources and restart behavior

The cleaner reads batches of 100,000 rows. Smaller tables use at most two concurrent workers; track files and source files over 1 GiB run one at a time in a separate phase. `--workers` values above two are capped and the effective schedule is printed. `--memory-gb` is a DuckDB budget **per worker**, with additional Arrow/Python memory outside that budget. The GPU is not used.

Full deduplication splits normalized tables with at least two million rows into hash buckets on disk, then compares complete rows within each bucket. Hash collisions do not cause records to be dropped: the hash only chooses a bucket and SQL DISTINCT compares all actual columns. Bucket results are combined in batches with the original GeoParquet metadata. This avoids one large distinct operation over tens of millions of rows. Smaller tables use a single distinct query.

Deduplication and temporary disk writes may dominate processing time on large IFF files. The cleaner needs space for cleaned copies, active intermediate files, and spill files. It deletes its own temporary files after a successful job and reclaims recognized leftover spill directories while holding the output-directory lock. No CSV copies of tracks are generated. Named progress messages replace overlapping DuckDB terminal progress bars.

Repeat the same command to reuse completed outputs whose source path, size, modification time, row count, schema, airport mapping, header reference and cleaning configuration are unchanged. Cleaning-rule version 1.0 is retained by this execution-only fix, so valid completed outputs from the previous cleaner can be reused. This is a metadata-based restart check, not a full input-content checksum.

The updated cleaner saves `.normalization.json` after a file's normalization stage completes. If duplicate checking fails later, it keeps that validated stage for the next attempt. Interrupted normalization still restarts from the beginning. Intermediate files from the old cleaner without matching checkpoint metadata are not trusted for reuse. `--refresh` forces reprocessing.

Only a bounded number of tasks are submitted. A worker-pool crash stops new submissions, records active tasks as incomplete, and marks unscheduled files as not started rather than reporting them all as parsing failures. Original input files and completed outputs remain available.

`--mode quick` performs normalization, validation and quarantine, but skips identical-row removal. The report records the mode. Output rows are not globally sorted; order by flight ID and time when building trajectories. Records from separate daily files/filesets are not merged or deduplicated across those files.

Only one cleaner should use an output directory at once. A normal interruption releases `cleaning.lock`. If a crash leaves a PID lock behind, the next run reclaims it only after checking that its process no longer exists. An unrecognized lock requires verifying no cleaner is running before removing it.

## Limits to retain in analysis

The existing July 11 Sherlock gap and missing August BTS boundary month stay in the report. Upstream importer quarantines are reported separately from additional cleaning quarantines. Cleaning cannot replace unavailable data.

EV state and distance fields depend on event type; zero can mean non-applicable. The cleaner preserves those values and does not infer EV event-time basis or altitude units. It does not convert `tEv` to an absolute timestamp or `aEv` to feet. IFF altitude follows the original importer conversion; verify the source definitions before using altitude quantitatively.

Launch NET remains a scheduled timestamp. Historical closure windows/geometries, independently verified actual launch times, cross-source BTS-to-Sherlock flight matching, and sourced aircraft fuel-burn/cost assumptions still need separate work. No causal or dollar-impact results are created by cleaning.

The report's null counts describe retained rows before identical-row removal. Per-file rows account for input, quarantine, retained rows, removed duplicates, and final output. Summary rows are listed separately from source-table totals. Exit code 3 means cleaning completed with pre-existing coverage gaps; exit code 2 means a cleaning or summary step failed.
