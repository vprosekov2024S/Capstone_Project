"""Tests for route-filtered Sherlock EDA summaries, SQLite spatial/hour caches, and manifest checks."""

import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import eda
import eda_routes as e
from test_filter_sherlock_routes import Fixture
import filter_sherlock_routes as routes


class Capture:
    """Stub figure collector that closes figures and records output metadata."""

    def __init__(self):
        """Initialize an empty list of captured figure entries."""
        self.items=[]
    def save(self,fig,slug,caption):
        """Close the figure and append its metadata entry."""
        eda.plt.close(fig); self.items.append(dict(file=slug,title=slug,caption=caption))


def fixture(root):
    """Build a synthetic route-filter run in root and return its inventory artifacts."""
    data=Fixture(root)
    output=root/'filtered'
    assert routes.main(data.arguments(output))==3
    path=output/'route_filter_report.json'
    report,region,files,_=e.inventory(path,'2026-07')
    track=next(item for item in files.values() if item['kind']=='track_points')
    return data,output,path,report,region,files,track


class RouteEDATests(unittest.TestCase):
    """Unit and integration tests for eda_routes.py metrics, SQLite caching, and CLI mode."""

    def test_flight_summaries_count_all_points_and_preserve_outside_only_members(self):
        """Verify flight summaries retain outside-only route members and keep excluded days as NaN."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);_,output,path,_,region,_,_=fixture(root)
            target=root/'eda'; target.mkdir(); tables=target/'tables'; tables.mkdir()
            capture=Capture(); summary={}; notes=[]
            metrics=e.run(path,'2026-07',eda.month_days('2026-07'),capture,tables,summary,notes,
                          cache_root=root/'cache',batch_rows=1,excluded_days=[11],event_counts=True)
            self.assertEqual(len(metrics),4)
            self.assertEqual(metrics.track_points.sum(),5)
            good=metrics.loc[metrics.flight_id.str.endswith('|good')].iloc[0]
            self.assertEqual(good.track_points,2)
            self.assertEqual(good.observed_span_minutes,1)
            # Closest approach of the |good flight on day 7 is 300 km from launch site.
            self.assertAlmostEqual(good.closest_approach_km,300,places=6)
            self.assertEqual(good.inside_region_points,0)
            self.assertEqual(good.selection_reason,'route_only')
            self.assertFalse(good.observed_inside_export)
            self.assertTrue(pd.isna(good.max_ground_speed_knots))
            daily=pd.read_csv(tables/'sherlock_route_daily_ids.csv').set_index('date')
            self.assertTrue(pd.isna(daily.loc['2026-07-11','track_bearing_ids']))
            self.assertEqual(daily.loc['2026-07-07','track_bearing_ids'],4)
            self.assertEqual(daily.loc['2026-07-07','route_only_ids'],2)
            self.assertEqual(len(capture.items),7)
            self.assertEqual(summary['sherlock_routes']['restriction_window_analysis'],'pending_verified_airspace_boundaries_and_active_times')
            self.assertTrue(any('without EvType' in note for note in notes))
            self.assertEqual(str(metrics.first_observed_utc.dtype),'datetime64[ns, UTC]')

    def test_unique_spatial_presence_and_hours_do_not_count_duplicate_hits_or_files(self):
        """Verify SQLite grid cells and active hours deduplicate repeated hits within and across merged files."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);_,_,_,_,region,_,track=fixture(root)
            cache=root/'cache';cache.mkdir()
            first=e.summarize_file(track,region,cache,set(),300,10,batch_rows=1)
            with sqlite3.connect(first['cache']) as db:
                cells=db.execute('SELECT COUNT(*) FROM cells').fetchone()[0]
                hours=db.execute('SELECT COUNT(*) FROM hours').fetchone()[0]
            source=Path(track['resolved_path']); original=pq.read_table(source)
            duplicate=root/'duplicate.parquet'
            pq.write_table(pa.concat_tables([original,original,original]),duplicate)
            item={**track,'resolved_path':str(duplicate),'profile':e.geo.profile(duplicate)}
            second=e.summarize_file(item,region,cache,set(),300,10,batch_rows=2)
            with sqlite3.connect(second['cache']) as db:
                # Replicating rows 3x triples track_points (5 -> 15) without multiplying unique cells/hours.
                self.assertEqual(db.execute('SELECT COUNT(*) FROM cells').fetchone()[0],cells)
                self.assertEqual(db.execute('SELECT COUNT(*) FROM hours').fetchone()[0],hours)
                self.assertEqual(db.execute('SELECT SUM(track_points) FROM stats').fetchone()[0],15)
            global_db=e.create_database(root/'global.sqlite')
            try:
                e.merge_cache(global_db,first,'2026-07-07')
                e.merge_cache(global_db,second,'2026-07-08')
                self.assertEqual(global_db.execute('SELECT COUNT(*) FROM cells').fetchone()[0],cells)
                self.assertEqual(global_db.execute('SELECT COUNT(*) FROM hours').fetchone()[0],hours)
                self.assertEqual(global_db.execute('SELECT COUNT(*) FROM days').fetchone()[0],8)
                self.assertEqual(global_db.execute('SELECT SUM(track_points) FROM stats').fetchone()[0],20)
            finally:
                global_db.close()

    def test_cache_reuse_and_changed_source_do_not_reuse_stale_results(self):
        """Verify summarize_file hits the SQLite cache for unchanged inputs and recomputes when source profile changes."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);_,_,_,_,region,_,track=fixture(root)
            cache=root/'cache';cache.mkdir()
            first=e.summarize_file(track,region,cache,set(),300,10,batch_rows=2)
            with patch.object(e.pq,'ParquetFile',side_effect=AssertionError('cached tracks should not be rescanned')):
                second=e.summarize_file(track,region,cache,set(),300,10)
            self.assertTrue(second['cache_used'])
            self.assertEqual(first['cache'],second['cache'])
            source=Path(track['resolved_path']);table=pq.read_table(source)
            pq.write_table(pa.concat_tables([table,table]),source)
            changed={**track,'profile':e.geo.profile(source)}
            third=e.summarize_file(changed,region,cache,set(),300,10)
            self.assertFalse(third['cache_used'])
            self.assertNotEqual(third['cache'],first['cache'])
            self.assertEqual(third['analyzed_rows'],10)

    def test_unsorted_times_and_missing_optional_values_do_not_erase_valid_extrema(self):
        """Verify out-of-order timestamps and null optional fields preserve valid min/max altitude and approach extrema."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);_,_,_,_,region,_,track=fixture(root)
            source=Path(track['resolved_path']); original=pq.read_table(source)
            table=original.filter(pa.compute.ends_with(original['flight_id'],'|good')).take(pa.array([1,0]))
            table=table.set_column(table.schema.get_field_index('altitude_ft'),'altitude_ft',pa.array([30000.,None]))
            table=table.set_column(table.schema.get_field_index('distance_from_launch_site_km'),'distance_from_launch_site_km',pa.array([400.,None]))
            pq.write_table(table,source)
            cache=root/'cache';cache.mkdir()
            result=e.summarize_file({**track,'profile':e.geo.profile(source)},region,cache,set(),300,10,batch_rows=1)
            with sqlite3.connect(result['cache']) as db:
                row=db.execute('SELECT * FROM stats').fetchone()
            values=dict(zip(e.STAT_COLUMNS,row))
            self.assertEqual(values['last_us']-values['first_us'],60_000_000)
            self.assertEqual(values['altitude_max_ft'],30000.)
            self.assertEqual(values['altitude_min_ft'],30000.)
            self.assertEqual(values['altitude_observations'],1)
            self.assertEqual(values['closest_approach_km'],400.)
            self.assertEqual(result['missing_distance_rows'],1)

    def test_inventory_uses_only_manifest_files_and_supports_relocation(self):
        """Verify inventory ignores unlisted files, resolves relocated outputs, and fails when no track files are complete."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);_,output,path,report,_,files,_=fixture(root)
            pq.write_table(pa.table({'not_tracks':[1]}),output/'stale_unlisted.parquet')
            data=json.loads(path.read_text())
            for item in data['files'].values(): item['output']='/missing/old/location.parquet'
            path.write_text(json.dumps(data))
            _,_,relocated,issues=e.inventory(path,'2026-07')
            self.assertEqual(len(relocated),len(files))
            self.assertFalse(issues)
            for item in data['files'].values():
                if item['kind']=='track_points': item['status']='processing'
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError,'No validated exported track files'):
                e.inventory(path,'2026-07')

    def test_cohort_hash_and_invalid_required_coordinates_are_checked(self):
        """Verify cohort_table rejects mismatched selection hashes and summarize_file filters invalid coordinates."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);_,output,_,report,region,_,track=fixture(root)
            report['selection']['selection_sha256']='wrong'
            with self.assertRaisesRegex(ValueError,'hash differs'):
                e.cohort_table(output,report)
            path=Path(track['resolved_path']);table=pq.read_table(path)
            coords=table['latitude'].to_pylist();coords[0]=91.;coords[1]=None
            table=table.set_column(table.schema.get_field_index('latitude'),'latitude',pa.array(coords,type=pa.float64()))
            pq.write_table(table,path)
            cache=root/'cache';cache.mkdir()
            result=e.summarize_file({**track,'profile':e.geo.profile(path)},region,cache,set(),300,10)
            # Out-of-range (91 deg) and null latitudes are excluded from analyzed_rows.
            self.assertEqual(result['invalid_required_rows'],2)
            self.assertEqual(result['analyzed_rows'],3)

    def test_interrupted_scan_does_not_publish_complete_cache(self):
        """Verify exceptions during track scanning leave no SQLite or metadata cache files published."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);_,_,_,_,region,_,track=fixture(root)
            cache=root/'cache';cache.mkdir()
            with patch.object(e,'unique_pairs',side_effect=RuntimeError('interruption')):
                with self.assertRaises(RuntimeError):
                    e.summarize_file(track,region,cache,set(),300,10)
            self.assertFalse(list(cache.glob('*.sqlite')))
            self.assertFalse(list(cache.glob('*.json')))

    def test_main_route_mode_uses_filtered_tracks_and_does_not_call_national_sherlock_eda(self):
        """Verify eda.main with --route-report invokes route EDA without running national Sherlock EDA."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);data,output,path,_,_,_,_=fixture(root)
            with patch.object(eda,'sherlock_eda',side_effect=AssertionError('national EDA must not run')):
                code=eda.main(['--month','2026-07','--cleaned',str(data.clean),'--route-report',str(path),
                               '--out',str(root/'eda'),'--track-cache',str(root/'cache'),'--exclude-sherlock-days','11'])
            self.assertEqual(code,0)
            summary=json.loads((root/'eda'/'eda_summary.json').read_text())
            self.assertEqual(summary['sherlock_routes']['track_bearing_scoped_ids'],4)
            self.assertNotIn('launch_date_comparison',summary)
            self.assertIn('2026-07-11',summary['excluded_sherlock_fileset_dates'])
            self.assertTrue((root/'eda'/'report.html').is_file())

    def test_filtered_event_labels_count_records_and_keep_unknown_labels(self):
        """Verify route event summarization aggregates EvType frequencies and labels nulls as Unknown."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);_,output,path,_,_,_,_=fixture(root)
            report=json.loads(path.read_text())
            item=next(item for item in report['files'].values() if item['kind']=='ev_records')
            source=Path(item['output']);table=pq.read_table(source)
            table=table.append_column('EvType',pa.array(['EV_TEST','EV_TEST',None,'EV_OTHER']))
            pq.write_table(table,source);item['output_bytes']=source.stat().st_size
            path.write_text(json.dumps(report))
            target=root/'eda';target.mkdir();tables=target/'tables';tables.mkdir()
            summary={};capture=Capture()
            e.run(path,'2026-07',eda.month_days('2026-07'),capture,tables,summary,[],cache_root=root/'cache',event_counts=True)
            events=pd.read_csv(tables/'sherlock_route_event_types.csv').set_index('EvType')
            self.assertEqual(events.event_records.sum(),4)
            self.assertEqual(events.loc['Unknown','event_records'],1)
            self.assertEqual(events.loc['EV_TEST','event_records'],2)
            self.assertEqual(summary['sherlock_routes']['event_rows_scanned'],4)
            self.assertEqual(len(capture.items),8)

    def test_empty_export_is_distinguished_from_a_missing_source_day(self):
        """Verify an empty exported day yields 0 track-bearing IDs while a missing day remains NaN."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);_,output,path,_,_,_,_=fixture(root)
            report=json.loads(path.read_text())
            item=next(item for item in report['files'].values() if item['kind']=='track_points')
            source=Path(item['output']);pq.write_table(pq.read_table(source).slice(0,0),source)
            item.update(retained_rows=0,output_bytes=source.stat().st_size)
            path.write_text(json.dumps(report))
            target=root/'eda';target.mkdir();tables=target/'tables';tables.mkdir();summary={}
            e.run(path,'2026-07',eda.month_days('2026-07'),Capture(),tables,summary,[],cache_root=root/'cache')
            self.assertEqual(summary['sherlock_routes']['track_bearing_scoped_ids'],0)
            daily=pd.read_csv(tables/'sherlock_route_daily_ids.csv').set_index('date')
            self.assertEqual(daily.loc['2026-07-07','track_bearing_ids'],0)
            self.assertTrue(pd.isna(daily.loc['2026-07-11','track_bearing_ids']))


if __name__=='__main__': unittest.main()
