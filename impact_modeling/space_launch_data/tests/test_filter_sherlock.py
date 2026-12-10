"""Tests for WGS84 circle geographic filtering, GeoParquet output, and full-flight retention."""

from datetime import datetime, timezone
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import filter_sherlock as f


def points(region,distances,bearings=None):
    """Generate WGS84 forward-geodesic (lon, lat) coordinates at given distances (meters) from region center."""
    bearings=bearings or [90]*len(distances)
    lon,lat,_=f.GEOD.fwd([region.center_lon]*len(distances),[region.center_lat]*len(distances),bearings,distances)
    return list(zip(lon,lat))


def table(coords):
    """Build a synthetic WKB GeoParquet track_points Arrow table for the given coordinates."""
    n=len(coords)
    geo=dict(version="1.1.0",primary_column="geometry",columns={"geometry":dict(
        encoding="WKB",geometry_types=["Point"],bbox=[-180,-90,180,90])})
    return pa.table({"flight_id":pa.array(["scope|001"]*n,type=pa.string()),
        "timestamp_utc":pa.array([datetime(2026,8,1,1,tzinfo=timezone.utc)]*n,type=pa.timestamp("us",tz="UTC")),
        "longitude":pa.array([p[0] for p in coords],type=pa.float64()),
        "latitude":pa.array([p[1] for p in coords],type=pa.float64()),
        "altitude_ft":pa.array([30000.]*n),"source":pa.array(["TEST"]*n,type=pa.string()),
        "geometry":pa.array([struct.pack("<BIdd",1,1,*p) if all(x is not None and np.isfinite(x) for x in p) else None for p in coords],type=pa.binary())
    }).replace_schema_metadata({b"geo":json.dumps(geo).encode()})


def job(path,day="2026-07-31"):
    """Create a manifest job descriptor pointing to path for the given fileset date."""
    return dict(id=f"sherlock/{day.replace('-','')}/IFF/run/scope/iff/track_points.parquet",
        source=str(path),fileset_date=day,input_profile=f.profile(path))


class GeographicFilterTests(unittest.TestCase):
    """Unit and CLI tests for filter_sherlock.py spatial predicates, caching, and full-flight selection."""

    def test_circle_includes_edge_excludes_corner_and_keeps_geometry_time_and_ids(self):
        """Verify geodesic circle boundary inclusion, candidate-box corner rejection, and GeoParquet metadata."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);region=f.Circle(f.DEFAULT_CENTER_LAT,f.DEFAULT_CENTER_LON,100).validate()
            coords=points(region,[0,50_000,100_000,100_010])
            # Inside the candidate box, but outside the circle.
            coords.append((region.center_lon+.9,region.center_lat+.8))
            coords.extend([(None,region.center_lat),(float('nan'),region.center_lat),(region.center_lon,91.)])
            src=root/'source.parquet';original=table(coords);pq.write_table(original,src,row_group_size=2)
            before=src.read_bytes();target=root/'out'/'track_points.parquet'
            result=f.filter_file(job(src),target,region,batch_rows=2)
            out=pq.read_table(target)
            # Only 0 km, 50 km, and exact 100 km points fall within the 100 km circle.
            self.assertEqual(result['matched_rows'],3)
            self.assertEqual(result['outside_or_invalid_coordinate_rows'],5)
            self.assertEqual(out['flight_id'].to_pylist(),['scope|001']*3)
            self.assertTrue(out['timestamp_utc'].equals(original['timestamp_utc'].slice(0,3)))
            self.assertEqual(str(out.schema.field('timestamp_utc').type),'timestamp[us, tz=UTC]')
            self.assertEqual(out['geometry'].to_pylist(),original['geometry'].slice(0,3).to_pylist())
            self.assertTrue(np.allclose(out[f.DISTANCE_COLUMN].to_numpy(),[0,50,100],atol=1e-8))
            geo=json.loads(out.schema.metadata[b'geo'])
            self.assertNotIn('bbox',geo['columns']['geometry'])
            self.assertEqual(geo['columns']['geometry']['encoding'],'WKB')
            self.assertEqual(src.read_bytes(),before)

    def test_candidate_box_never_drops_circle_boundary_at_dateline_or_poles(self):
        """Verify Arrow predicate candidate boxes retain all circle perimeter points near the dateline and poles."""
        for region in [f.Circle(0,179.8,100),f.Circle(89.8,100,100),
                       f.Circle(-89.8,-179,500),f.Circle(34.632,-120.6107,100)]:
            bearings=list(range(0,360,5))
            coords=points(region,[region.radius_km*1000]*len(bearings),bearings)
            candidates=ds.dataset(table(coords)).scanner(filter=region.expression()).to_table()
            self.assertEqual(len(candidates),len(coords),region)
            selected=region.select_batch(candidates.to_batches()[0])
            self.assertEqual(selected.num_rows,len(coords),region)

    def test_resume_and_radius_change(self):
        """Verify filter_file reuses cached GeoParquet outputs when unchanged and recomputes when radius changes."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);region=f.Circle(34.632,-120.6107,100)
            src=root/'source.parquet';pq.write_table(table(points(region,[0,80_000,150_000])),src)
            target=root/'filtered.parquet';source_job=job(src)
            first=f.filter_file(source_job,target,region,batch_rows=1)
            self.assertEqual(first['matched_rows'],2)
            with patch.object(f.ds,'dataset',side_effect=AssertionError('cached output should not scan')):
                resumed=f.filter_file(source_job,target,region,batch_rows=1)
            self.assertTrue(resumed['cache_used'])
            changed=f.filter_file(source_job,target,f.Circle(34.632,-120.6107,200),batch_rows=1)
            self.assertEqual(changed['matched_rows'],3)
            self.assertFalse(changed['cache_used'])

    def test_no_matches_produces_valid_empty_geoparquet(self):
        """Verify zero-match inputs still emit a schema-valid empty GeoParquet with distance column."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src=root/'source.parquet';region=f.Circle(34.632,-120.6107,10)
            pq.write_table(table([(-73,40)]),src)
            result=f.filter_file(job(src),root/'out.parquet',region,batch_rows=1)
            out=pq.read_table(result['output'])
            self.assertEqual(out.num_rows,0)
            self.assertIn('geometry',out.column_names)
            self.assertIn(f.DISTANCE_COLUMN,out.column_names)
            self.assertEqual(result['observed_coordinate_extent_lon_lat'],None)

    def test_failed_scan_does_not_publish_a_partial_file(self):
        """Verify exceptions mid-scan clean up temporary .part files without publishing the target."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src=root/'source.parquet';region=f.Circle(34.632,-120.6107,100)
            pq.write_table(table(points(region,[0,50_000])),src)
            target=root/'out.parquet'
            with patch.object(f.Circle,'select_batch',side_effect=RuntimeError('interrupted fixture')):
                with self.assertRaisesRegex(RuntimeError,'interrupted'):
                    f.filter_file(job(src),target,region,batch_rows=1)
            self.assertFalse(target.exists())
            self.assertFalse(target.with_suffix('.parquet.part').exists())

    def test_cli_uses_manifest_reports_missing_day_and_resumes(self):
        """Verify CLI full-flights mode tracks missing dates, resumes from cache, and blocks mismatched region overrides."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);cleaned=root/'cleaned';cleaned.mkdir()
            key='sherlock/20260731/IFF/run/scope/iff/track_points.parquet'
            src=cleaned/key;src.parent.mkdir(parents=True)
            region=f.Circle(f.DEFAULT_CENTER_LAT,f.DEFAULT_CENTER_LON,100)
            pq.write_table(table(points(region,[0,150_000])),src)
            report=dict(month='2026-07',status='cleaning_complete_with_coverage_gaps',
                coverage_gaps=[dict(source='sherlock',job='11/IFF',details='gap_empty_archive')],
                files={key:dict(kind='track_points',status='complete',output='/old/location/track_points.parquet',
                    output_rows=2,bytes=src.stat().st_size)})
            (cleaned/'cleaning_report.json').write_text(json.dumps(report))
            out=root/'filtered'
            command=['--month','2026-07','--days','11','31','--cleaned',str(cleaned),'--out',str(out),'--radius-km','100','--batch-rows','1']
            # Exit code 3 indicates completion with missing/gap coverage dates.
            self.assertEqual(f.main(command),3)
            result=json.loads((out/'filter_report.json').read_text())
            self.assertEqual(result['missing_fileset_dates'],['2026-07-11'])
            self.assertEqual(result['matched_rows'],2)
            self.assertEqual(result['retained_outside_region_rows'],1)
            self.assertEqual(result['flight_selection']['selected_flight_ids'],1)
            self.assertEqual(result['configuration']['selection_mode'],'full-flights')
            self.assertEqual(result['configuration']['shape'],'circle')
            self.assertEqual(len(result['files']),1)
            self.assertEqual(f.main(command),3)
            result=json.loads((out/'filter_report.json').read_text())
            self.assertTrue(result['files'][key]['cache_used'])
            # A different region must not mix into the same output folder.
            self.assertEqual(f.main(command+['--radius-km','200']),2)

    def test_invalid_region_rejected(self):
        """Verify out-of-range coordinates, non-positive radius, and NaN radius fail Circle.validate."""
        for region in [f.Circle(91,0,100),f.Circle(0,181,100),f.Circle(0,0,0),f.Circle(0,0,float('nan'))]:
            with self.assertRaises(ValueError):region.validate()

    def test_full_flights_keeps_outside_points_and_matches_ids_across_input_files(self):
        """Verify full-flights selection keeps outside-region points for crossing IDs and caches selection checkpoints."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);region=f.Circle(34.632,-120.6107,100);jobs=[]
            specs=[('2026-07-30',[500_000,500_000],['scope|001','scope|003']),
                   ('2026-07-31',[50_000,500_000,90_000,300_000,500_000],
                    ['scope|001','scope|001','scope|002','scope|002','scope|003'])]
            originals={}
            for day,distances,ids in specs:
                source=root/(day+'.parquet');data=table(points(region,distances))
                data=data.set_column(data.schema.get_field_index('flight_id'),'flight_id',pa.array(ids))
                pq.write_table(data,source,row_group_size=1);jobs.append(job(source,day));originals[day]=data
            out=root/'output';out.mkdir()
            ids,digest,selection=f.select_flights(jobs,region,out,batch_rows=1)
            self.assertEqual(ids.to_pylist(),['scope|001','scope|002'])
            self.assertEqual(selection['inside_region_points'],2)
            retained=outside=0
            for source_job in jobs:
                target=out/source_job['id']
                result=f.filter_file(source_job,target,region,batch_rows=1,selected_ids=ids,selection_sha256=digest)
                data=pq.read_table(target);retained+=len(data);outside+=result['retained_outside_region_rows']
                self.assertTrue(all(value in ['scope|001','scope|002'] for value in data['flight_id'].to_pylist()))
                self.assertTrue(any(not value for value in data[f.INSIDE_COLUMN].to_pylist()))
                self.assertTrue(any(value>100 for value in data[f.DISTANCE_COLUMN].to_pylist()))
            self.assertEqual(retained,5)
            self.assertEqual(outside,3)
            # Selection checkpoints avoid another coordinate scan on resume.
            with patch.object(f,'scan',side_effect=AssertionError('selection should be cached')):
                resumed_ids,resumed_digest,_=f.select_flights(jobs,region,out,batch_rows=1)
            self.assertTrue(ids.equals(resumed_ids));self.assertEqual(digest,resumed_digest)

    def test_empty_selected_ids_never_falls_back_to_clipping(self):
        """Verify passing an empty selected_ids array exports zero rows rather than falling back to point clipping."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src=root/'source.parquet';region=f.Circle(34.632,-120.6107,100)
            pq.write_table(table(points(region,[0,50_000])),src)
            result=f.filter_file(job(src),root/'out.parquet',region,selected_ids=pa.array([],type=pa.string()),selection_sha256='empty')
            self.assertEqual(result['selection_mode'],'full-flights')
            self.assertEqual(result['retained_rows'],0)

    def test_changed_global_selection_invalidates_retained_track_cache(self):
        """Verify changing selection_sha256 invalidates cached full-flight track exports."""
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src=root/'source.parquet';region=f.Circle(34.632,-120.6107,100)
            data=table(points(region,[0,500_000]))
            data=data.set_column(data.schema.get_field_index('flight_id'),'flight_id',pa.array(['scope|001','scope|002']))
            pq.write_table(data,src);source_job=job(src);target=root/'out.parquet'
            result=f.filter_file(source_job,target,region,selected_ids=pa.array(['scope|001']),selection_sha256='first')
            self.assertEqual(result['retained_rows'],1)
            result=f.filter_file(source_job,target,region,selected_ids=pa.array(['scope|001','scope|002']),selection_sha256='second')
            self.assertEqual(result['retained_rows'],2)
            self.assertFalse(result['cache_used'])


if __name__=='__main__':unittest.main()
