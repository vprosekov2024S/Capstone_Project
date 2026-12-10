"""Convert finished collector CSV tables to compressed Parquet in bounded batches."""
import csv
from pathlib import Path


def compact_tables(directory):
    """Stream collector CSV tables in 8 MiB batches into ZSTD-compressed Parquet files."""
    import pyarrow as pa
    import pyarrow.csv as pc
    import pyarrow.parquet as pq
    numeric={'AirTime','ActualElapsedTime','CRSElapsedTime','DepDelay','ArrDelay','DepDelayMinutes','ArrDelayMinutes','TaxiOut','TaxiIn','airport_pair_distance_miles','Cancelled','Diverted','CarrierDelay','WeatherDelay','NASDelay','SecurityDelay','LateAircraftDelay','elapsed_minus_schedule_min','scheduled_departure_pacific_hour','status_id','latitude','longitude','lat','lon','jet_fuel_spot_usd_per_us_gallon'}
    bools={'completed_attempt','completed_nondiverted','departure_time_unresolved','launch_calendar_available'}
    stats=('mean_','total_','wind_','visibility_','temp_','gust_')
    converted=[]
    for source in sorted(Path(directory).glob('*.csv')):
        with source.open(encoding='utf-8-sig',newline='') as f:columns=next(csv.reader(f))
        # In route_day_panel, completed_nondiverted is an aggregated count rather than a per-flight boolean.
        table_bools=bools-{'completed_nondiverted'} if source.stem=='route_day_panel' else bools
        types={c:pa.bool_() if c in table_bools else pa.float64() if c in numeric or c.startswith(stats) or c in {'scheduled_flights','completed_nondiverted','observed_airtime_flights','cancelled','diverted','completed_launch_attempts_on_date','weather_observation_count'} else pa.string() for c in columns}
        target=source.with_suffix('.parquet');temp=target.with_suffix('.parquet.part')
        # Bounded 8 MiB read blocks keep peak Arrow memory low during CSV-to-Parquet conversion.
        reader=pc.open_csv(source,read_options=pc.ReadOptions(block_size=8*1024*1024),convert_options=pc.ConvertOptions(column_types=types,strings_can_be_null=True))
        rows=0
        try:
            with pq.ParquetWriter(temp,reader.schema,compression='zstd') as writer:
                for batch in reader:
                    writer.write_batch(batch);rows+=batch.num_rows
            # Verify footer row count before atomically replacing target and removing intermediate CSV.
            if pq.ParquetFile(temp).metadata.num_rows!=rows:raise RuntimeError('Parquet row-count validation failed')
            temp.replace(target)
            converted.append({'table':target.name,'rows':rows,'bytes':target.stat().st_size,'csv_bytes':source.stat().st_size})
            source.unlink()  # Raw source downloads remain retained in the raw cache.
        except Exception:
            temp.unlink(missing_ok=True)
            raise
    return converted
