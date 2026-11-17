"""Buffered CSV/Parquet output; optional GeoParquet WKB points."""
import csv
import json
import struct
from datetime import datetime
from pathlib import Path


class TableWriter:
    def __init__(self, directory, name, fields, args, spatial=False):
        self.format=getattr(args,'format','csv')
        self.batch_rows=getattr(args,'batch_rows',100000)
        self.fields=list(fields)
        self.rows=0
        self.buffer=[]
        self.spatial=spatial and self.format=='geoparquet'
        self.path=Path(directory)/(name+('.csv' if self.format=='csv' else '.parquet'))
        self.tmp=self.path.with_suffix(self.path.suffix+'.part')
        self.csvfile=None
        self.extra_csv=None
        if self.format=='csv':
            self.csvfile=self.tmp.open('w',newline='',encoding='utf-8')
            self.writer=csv.DictWriter(self.csvfile,fieldnames=self.fields)
            self.writer.writeheader()
        else:
            import pyarrow as pa
            import pyarrow.parquet as pq
            self.pa=pa
            floats={'latitude','longitude','altitude_ft','ground_speed_knots'}
            times={'timestamp_utc','track_start_utc','track_stop_utc'}
            self.time_fields=set(self.fields)&times
            self.string_fields=set(self.fields)-floats-times
            self.schema=pa.schema([(f,pa.float64() if f in floats else pa.timestamp('us',tz='UTC') if f in times else pa.string()) for f in self.fields])
            if self.spatial:
                self.schema=self.schema.append(pa.field('geometry',pa.binary()))
                geo={'version':'1.1.0','primary_column':'geometry','columns':{'geometry':{'encoding':'WKB','geometry_types':['Point']}}}
                # Omitted CRS means OGC:CRS84, longitude then latitude.
                self.schema=self.schema.with_metadata({b'geo':json.dumps(geo).encode()})
            self.writer=pq.ParquetWriter(self.tmp,self.schema,compression='zstd',use_dictionary=True)
            if getattr(args,'also_csv',False):
                self.extra_path=self.path.with_suffix('.csv')
                self.extra_tmp=self.extra_path.with_suffix('.csv.part')
                self.extra_csv=self.extra_tmp.open('w',newline='',encoding='utf-8')
                self.extra_writer=csv.DictWriter(self.extra_csv,fieldnames=self.fields)
                self.extra_writer.writeheader()

    def writeheader(self):
        pass

    def writerow(self,row):
        if self.extra_csv:self.extra_writer.writerow(row)
        if self.format=='csv':
            self.writer.writerow(row)
        else:
            record={}
            for f in self.fields:
                value=row.get(f)
                if f in self.time_fields:
                    value=datetime.fromisoformat(value) if value else None
                elif f in self.string_fields:
                    value=None if value is None else str(value)
                record[f]=value
            if self.spatial:
                lon,lat=row.get('longitude'),row.get('latitude')
                record['geometry']=struct.pack('<BIdd',1,1,lon,lat) if lon is not None and lat is not None else None
            self.buffer.append(record)
            if len(self.buffer)>=self.batch_rows:
                self.flush()
        self.rows+=1

    def writerows(self,rows):
        for row in rows:self.writerow(row)

    def flush(self):
        if self.buffer:
            self.writer.write_table(self.pa.Table.from_pylist(self.buffer,schema=self.schema),row_group_size=self.batch_rows)
            self.buffer.clear()

    def __enter__(self):return self

    def __exit__(self,typ,value,tb):
        try:
            if typ is None and self.format!='csv':self.flush()
        finally:
            if self.csvfile:self.csvfile.close()
            else:self.writer.close()
            if self.extra_csv:self.extra_csv.close()
        if typ is None:self.tmp.replace(self.path)
        else:self.tmp.unlink(missing_ok=True)
        if self.extra_csv:
            if typ is None:self.extra_tmp.replace(self.extra_path)
            else:self.extra_tmp.unlink(missing_ok=True)
