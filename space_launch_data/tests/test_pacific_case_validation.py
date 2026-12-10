"""Five-case diagnostics must conserve distances, peers, timing and missingness."""
from pathlib import Path
import csv
import gzip
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
from shapely.geometry import Polygon,mapping

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pacific_case_validation import geometry_metrics,equal_date_decomposition,thinning_metrics,gfs_cycles
from pacific_case_evidence import interval_overlap,plan_overlap_review,parse_weather_kml,warning_hits,wind_comparisons,sampling_comparisons
from pacific_raw_accuracy import literal_match,scan


def track():
    """Build a synthetic 21-point track DataFrame crossing the August-to-September UTC boundary."""
    return pd.DataFrame(dict(longitude=np.linspace(-121,-120.8,21),latitude=34.,category=1,
        timestamp_utc=pd.date_range('2026-08-31T23:55Z',periods=21,freq='40s')))


class GeometryTests(unittest.TestCase):
    """Test suite for track geometry decomposition, thinning checks, and equal-date peer comparisons."""

    def test_decomposition_and_thinning_preserve_original_and_month_boundary(self):
        """Verify geometry_metrics decomposes distance without mutating input data, gfs_cycles spans the month boundary, and coarse thinning marks quality_ok false."""
        f=track();old=f.copy(deep=True);g=geometry_metrics(f)
        self.assertAlmostEqual(g['distance_km'],g['gate_chord_km']+g['observed_path_excess_km'])
        self.assertFalse(g['used_to_correct_distance']);pd.testing.assert_frame_equal(f,old)
        self.assertEqual(gfs_cycles(f.timestamp_utc.iloc[0],f.timestamp_utc.iloc[-1]),list(pd.to_datetime(['2026-08-31T18:00Z','2026-09-01T00:00Z','2026-09-01T06:00Z'])))
        self.assertFalse(thinning_metrics(f,4)['quality_ok']);self.assertIsNone(thinning_metrics(f,4)['distance_km'])
        self.assertFalse(thinning_metrics(f,4)['formal_uncertainty_bound'])

    def fixture(self):
        """Build a synthetic target-and-three-control-date fixture where control date b has two peer flights."""
        rows=[];measure=[]
        for aid,w,role,d,c in [('t','t','target',210.,200.),('a','a','control',100.,90.),('b1','b','control',500.,480.),('b2','b','control',500.,480.),('c','c','control',300.,270.)]:
            rows.append(dict(case_id='case',case_flight_key='t',association_id=aid,flight_key=aid,window_id=w,role=role))
            measure.append(dict(association_id=aid,distance_km=d,gate_chord_km=c,observed_path_excess_km=d-c,
                start_longitude=-121,start_latitude=34,end_longitude=-119.2,end_latitude=34))
        return pd.DataFrame(rows),pd.DataFrame(measure)

    def test_equal_date_geometry_contributions_sum_without_pooled_weights(self):
        """Verify equal_date_decomposition computes signed distance, chord, and path-excess differences using equal control-date weights."""
        # Equal date weights: date 'b' (500 km, 2 peers) averages with 'a' (100) and 'c' (300) to 300; 210 - 300 = -90.
        members,measure=self.fixture();r=equal_date_decomposition(members,measure).iloc[0]
        self.assertAlmostEqual(r.signed_distance_difference_km,-90.)
        self.assertAlmostEqual(r.signed_gate_chord_difference_km,-80.)
        self.assertAlmostEqual(r.signed_path_excess_difference_km,-10.)
        self.assertEqual(r.controls,3);self.assertEqual(r.peer_memberships,4)
        self.assertFalse(r.distance_correction_applied)

    def test_missing_or_duplicate_geometry_cannot_change_the_baseline(self):
        """Verify equal_date_decomposition raises ValueError when any required geometry metric is NaN or duplicated."""
        m,g=self.fixture();g.loc[1,'distance_km']=np.nan
        with self.assertRaises(ValueError):equal_date_decomposition(m,g)
        m,g=self.fixture()
        with self.assertRaises(ValueError):equal_date_decomposition(m,pd.concat([g,g.iloc[[0]]]))

    def test_missing_thinned_peer_is_not_dropped(self):
        """Verify sampling_comparisons withholds signed difference as NaN at thinning steps where any fixed peer fails quality checks."""
        m,g=self.fixture();rows=[]
        for r in g.to_dict('records'):
            for step in [1,2,4]:rows.append(dict(association_id=r['association_id'],thinning_step=step,quality_ok=True,distance_km=r['distance_km']))
        f=pd.DataFrame(rows);f.loc[f.association_id.eq('b1')&f.thinning_step.eq(2),'quality_ok']=False
        r=sampling_comparisons(m,f).set_index('thinning_step')
        self.assertFalse(r.loc[2,'all_fixed_members_measurable']);self.assertTrue(pd.isna(r.loc[2,'signed_difference_km']))
        self.assertEqual(r.loc[1,'signed_difference_km'],-90.)


class ControlTests(unittest.TestCase):
    """Test suite for half-open interval overlap and pre-start advisory evidence rules."""

    def test_half_open_and_other_mission_overlap_are_not_activation(self):
        """Verify interval_overlap is half-open and plan_overlap_review flags pre-start other-mission overlaps for review without claiming activation."""
        # Half-open [02:00Z, 03:00Z) and [03:00Z, 04:00Z) share only endpoint 03:00Z and do not overlap.
        self.assertFalse(interval_overlap('2026-08-12T02:00Z','2026-08-12T03:00Z','2026-08-12T03:00Z','2026-08-12T04:00Z'))
        m=pd.DataFrame([dict(case_id='a',case_flight_key='target',event_id='A',flight_key='peer',association_id='p',role='control')])
        geometry=pd.DataFrame([dict(association_id='p',start_utc='2026-08-19T03:00Z',end_utc='2026-08-19T03:20Z')])
        h=pd.DataFrame([dict(event_id='B',name='other',attempt_label='primary',start_utc='2026-08-19T02:00Z',end_utc='2026-08-19T06:43Z',issued_utc='2026-08-18T23:00Z',url='source')])
        cal=pd.DataFrame([dict(launch_id='B',pacific_date='2026-08-18')])
        hits,summary=plan_overlap_review(m,geometry,h,cal)
        self.assertTrue(summary.other_catalog_day_plan_overlap.iloc[0]);self.assertTrue(summary.control_review_required.iloc[0])
        self.assertFalse(hits.actual_activation_verified.any());self.assertFalse(hits.actual_control_exposure_verified.any())

    def test_post_start_plan_record_cannot_be_used_as_prestart_evidence(self):
        """Verify plan_overlap_review excludes advisories issued after window start and sets no_recovered_overlap_does_not_prove_unaffected true."""
        m=pd.DataFrame([dict(case_id='a',case_flight_key='target',event_id='A',flight_key='peer',association_id='p',role='control')])
        geometry=pd.DataFrame([dict(association_id='p',start_utc='2026-08-19T03:00Z',end_utc='2026-08-19T03:20Z')])
        h=pd.DataFrame([dict(event_id='B',name='other',attempt_label='primary',start_utc='2026-08-19T02:00Z',end_utc='2026-08-19T06:43Z',issued_utc='2026-08-19T05:00Z',url='source')])
        _,s=plan_overlap_review(m,geometry,h,pd.DataFrame([dict(launch_id='B',pacific_date='2026-08-18')]))
        self.assertFalse(s.other_catalog_day_plan_overlap.iloc[0]);self.assertTrue(s.no_recovered_overlap_does_not_prove_unaffected.iloc[0])


class WarningTests(unittest.TestCase):
    """Test suite for weather polygon boundary overlaps and antimeridian KML rejection."""

    def test_warning_touching_end_time_is_not_a_time_hit(self):
        """Verify warning_hits returns zero when a weather polygon starts exactly at the track's final timestamp."""
        f=track();a=f.timestamp_utc.iloc[-1]
        feature=dict(properties=dict(start_utc=a,end_utc=a+pd.Timedelta(hours=1)),geometry=mapping(Polygon([(-122,33),(-120,33),(-120,35),(-122,35),(-122,33)])))
        self.assertEqual(warning_hits(f,feature),0)

    def test_dateline_or_missing_date_warns_unassessed_instead_of_clear(self):
        """Verify parse_weather_kml records an unassessed gap instead of features when a KML polygon crosses the antimeridian."""
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)/'x.kml'
            p.write_text('<kml xmlns="http://www.opengis.net/kml/2.2"><Placemark><ExtendedData><SchemaData><SimpleData name="ISSUE">2026-08-22T00:00Z</SimpleData><SimpleData name="EXPIRE">2026-08-22T02:00Z</SimpleData></SchemaData></ExtendedData><Polygon><outerBoundaryIs><LinearRing><coordinates>179,30 -179,30 -179,32 179,30</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark></kml>')
            features,gaps=parse_weather_kml(p,'sigmets');self.assertEqual(features,[]);self.assertEqual(len(gaps),1)


class WindTests(unittest.TestCase):
    """Test suite for GFS modeled wind equal-date comparison and duplicate cell rejection."""

    def fixture(self):
        """Build synthetic target and control-date memberships, segment geometries, and 300 hPa GFS wind samples."""
        members=[];geo=[];samples=[]
        for day,role,u in [('05','target',10.),('12','control',2.),('19','control',4.),('26','control',6.)]:
            aid=day;members.append(dict(case_id='case',association_id=aid,role=role,window_id=day))
            geo.append(dict(association_id=aid,start_utc=f'2026-08-{day}T01:00Z',end_utc=f'2026-08-{day}T01:20Z'))
            for hour in ['00','06']:
                for parameter,value in [('UGRD',u),('VGRD',0.)]:samples.append(dict(analysis_utc=f'2026-08-{day}T{hour}:00Z',site='coastal_entry',pressure_or_level=300,parameter=parameter,value=value,units='m s**-1'))
        return pd.DataFrame(members),pd.DataFrame(geo),pd.DataFrame(samples)
    def test_missing_model_cells_remain_and_winds_never_correct_distance(self):
        """Verify wind_comparisons computes equal-date modeled wind vector differences without distance correction and sets NaN when any peer date is missing."""
        m,g,s=self.fixture();r=wind_comparisons(m,g,s)
        self.assertEqual(len(r),48);cell=r[r.site.eq('coastal_entry')&r.pressure_hpa.eq(300)]
        self.assertTrue(cell.all_fixed_members_and_dates_available.all())
        self.assertAlmostEqual(cell.modeled_vector_difference_knots.iloc[0],6*3600/1852)  # 6 m/s converted to knots.
        self.assertFalse(r.used_to_correct_distance.any());self.assertFalse(r.weather_reviewed.any())
        r=wind_comparisons(m,g,s[~s.analysis_utc.str.contains('08-19')]);cell=r[r.site.eq('coastal_entry')&r.pressure_hpa.eq(300)]
        self.assertFalse(cell.all_fixed_members_and_dates_available.any());self.assertTrue(cell.modeled_vector_difference_knots.isna().all())
    def test_duplicate_model_cell_is_not_averaged(self):
        """Verify wind_comparisons raises ValueError when duplicate model cells exist for the same analysis time, site, and pressure."""
        m,g,s=self.fixture()
        with self.assertRaises(ValueError):wind_comparisons(m,g,pd.concat([s,s.iloc[[0]]]))


class LiteralTests(unittest.TestCase):
    """Test suite for raw gzipped IFF literal accuracy parsing and validation pipeline dispatch."""

    def test_quoted_csv_prefix_and_unknown_accuracy_literal_are_preserved(self):
        """Verify literal_match and scan decode quoted gzipped IFF rows, preserve raw coord1_accuracy_literal, and leave accuracy verification flags false."""
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'raw.csv.gz';raw=['']*22
            raw[0]='3';raw[1]='1785585600.000001';raw[2]='5';raw[9]='34.1';raw[10]='-121.1';raw[13]='100';raw[14]='';raw[15]='0';raw[21]='1'
            with gzip.open(path,'wt',newline='') as f:csv.writer(f,quoting=csv.QUOTE_ALL).writerow(raw)
            request=dict(fltKey='5',timestamp_utc=pd.to_datetime(1785585600.000001,unit='s',utc=True),latitude=34.1,longitude=-121.1)
            self.assertTrue(literal_match(raw,request));rows,status=scan((str(path),[request]))
            self.assertEqual(status['matches'],1);self.assertEqual(rows[0]['coord1_accuracy_literal'],'100')
            self.assertFalse(rows[0]['position_accuracy_verified']);self.assertFalse(rows[0]['accuracy_units_or_missing_sentinel_verified'])

    def test_pipeline_dispatches_prepare_and_finish_with_explicit_paths(self):
        """Verify pipeline.main dispatches prepare-pacific-case-validation and validate-pacific-cases to their respective handlers and returns zero."""
        import pipeline
        with patch('pacific_case_validation.prepare') as prepare:
            self.assertEqual(pipeline.main(['prepare-pacific-case-validation','--out','fresh']),0)
        prepare.assert_called_once()
        with patch('pacific_case_evidence.finish') as finish:
            self.assertEqual(pipeline.main(['validate-pacific-cases','--case','prepared','--out','fresh']),0)
        finish.assert_called_once()


if __name__=='__main__':unittest.main()
