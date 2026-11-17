# Collect July's non-Sherlock data

Copy the updated code files into `~/Capstone_Project/space_launch_data`, then use your existing activated `.venv`:

```bash
cd ~/Capstone_Project/space_launch_data
python -m pip install -r requirements.txt
python collect.py --month 2026-07 --airports LAX SFO SEA SAN --sources launches flights weather fuel --format parquet
```

No EIA key is required. Fuel mode defaults to `auto`: it uses the API when a key is set, otherwise EIA's official public XLS workbook. If API retrieval fails, it tries the workbook. Use `--fuel-source xls` to request the workbook directly.

The program prints cache/download progress, retained flight counts, and a final source summary. It reuses intact raw downloads in `data/2026-07-01_2026-07-31_LAX-SAN-SEA-SFO/raw` and creates a fresh `run_...` folder of processed tables. The Parquet option removes each temporary CSV after successful conversion and row-count verification. Earlier runs remain available.

Expected tables include `launches.parquet`, `flights.parquet`, `weather_observations.parquet`, `weather_daily.parquet`, `fuel_prices.parquet`, `route_day_panel.parquet`, and `airports.parquet`. `fuel_source.json`, `coverage_report.json`, and `source_manifest.json` preserve provenance and limitations.

BTS files use origin-local dates. The collector checks adjacent months to find flights scheduled on the requested Pacific dates. If an adjacent file is unavailable, the terminal identifies it as a boundary gap, keeps the available data, and reports partial flight coverage with exit code 2. That gap is not relabeled complete. Failed downloads and parsing errors remain visible.

Launch NET times need independent verification before measuring impacts. Fuel prices are a Gulf Coast spot benchmark, not an airline's purchase price. No aircraft fuel-burn assumptions or dollar impacts are inferred.
