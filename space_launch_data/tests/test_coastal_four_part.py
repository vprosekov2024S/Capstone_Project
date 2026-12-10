"""Dated navigation, source availability, time bounds and fixed-peer integrity."""
import sys
from pathlib import Path
import unittest
import tempfile
import zipfile
from unittest.mock import patch
from collections import defaultdict
import numpy as np
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from historical_navigation import Navigation,cycle_for,coordinate_token,resolve_route,csv_member
from coastal_advisory_sources import Links
from coastal_gfs import indexed_ranges,range_bytes
from coastal_evidence_checks import observed_links_in_window,corroboration,wind_context,recompute_distances,fact_kind,observed_published_passage
from coastal_study_review import overlapping_components
import pipeline


class NavigationTests(unittest.TestCase):
    """Test suite for AIRAC navigation cycle selection, coordinate parsing, and route resolution."""

    def nav(self):
        """Build a minimal synthetic Navigation fixture with fixes A, B, C, procedure SID1, and airway R1."""
        n=Navigation.__new__(Navigation);n.cycle='2026-07-09';n.points=defaultdict(list)
        for name,lon in [('A',-120),('B',-121),('C',-122)]:n.points[name]=[dict(longitude=lon,latitude=33.,group='FIX')]
        n.procedures={'SID1'}
        n.airways=pd.DataFrame([dict(AWY_ID='R1',AWY_LOCATION='C',AIRWAY_STRING='A B C')])
        n.airway_segments=pd.DataFrame([dict(AWY_ID='R1',AWY_LOCATION='C',FROM_POINT=x,TO_POINT=y,AWY_SEG_GAP_FLAG='N') for x,y in [('A','B'),('B','C')]])
        return n

    def test_july_control_uses_june_cycle_and_later_cases_use_july(self):
        """Verify cycle_for maps pre-effective July timestamps to the June cycle, later timestamps to July, and raises ValueError on boundary or out-of-range dates."""
        self.assertEqual(cycle_for('2026-07-07T01:16Z'),'2026-06-11')
        self.assertEqual(cycle_for('2026-07-14T01:16Z'),'2026-07-09')
        with self.assertRaises(ValueError):cycle_for('2026-07-09T01:16Z')  # Ambiguous AIRAC effective-date boundary.
        with self.assertRaises(ValueError):cycle_for('2026-08-07T01:16Z')

    def test_explicit_coordinates_preserve_hemispheres_and_reject_invalid_minutes(self):
        """Verify coordinate_token preserves hemisphere signs, returns None for fix names, and rejects out-of-range minutes or latitudes."""
        self.assertEqual(coordinate_token('2700N/13000W'),(-130,27))
        self.assertEqual(coordinate_token('2730S/13030E'),(130.5,-27.5))
        with self.assertRaises(ValueError):coordinate_token('2760N/13000W')
        with self.assertRaises(ValueError):coordinate_token('9001N/13000W')
        self.assertIsNone(coordinate_token('FICKY'))

    def test_ambiguous_identifier_is_not_chosen_by_nearest_track(self):
        """Verify ambiguous duplicate point identifiers return ambiguous_navigation_id and leave direct-leg endpoints unresolved."""
        n=self.nav();n.points['A'].append(dict(longitude=-100,latitude=40,group='APT'))
        self.assertEqual(n.point('A')['status'],'ambiguous_navigation_id')
        _,legs,gaps=resolve_route('A..B',n);self.assertEqual(legs,[])
        self.assertTrue(any(g['status']=='direct_leg_endpoint_unresolved' for g in gaps))

    def test_unknown_procedure_is_not_replaced_with_airport_chord(self):
        """Verify resolve_route flags unresolved procedures as procedure_metadata_only and resolves only the explicit trailing leg."""
        _,legs,gaps=resolve_route('A.SID1.B..C',self.nav())
        self.assertEqual(len(legs),1);self.assertEqual(legs[0]['start_token'],'B')
        self.assertTrue(any(g['status']=='procedure_metadata_only' for g in gaps))

    def test_direct_leg_and_forward_reverse_airway_use_documented_subsequence(self):
        """Verify airway and resolve_route follow documented point sequences in both forward and reverse directions."""
        n=self.nav();self.assertEqual(n.airway('R1','C','A'),['C','B','A'])
        _,legs,_=resolve_route('A.R1.C',n)
        self.assertEqual([(l['start_token'],l['end_token']) for l in legs],[('A','B'),('B','C')])

    def test_airway_gap_or_missing_intermediate_point_cannot_be_bridged(self):
        """Verify airway legs with AWY_SEG_GAP_FLAG='Y' or missing intermediate points cannot be bridged."""
        n=self.nav();n.airway_segments.loc[0,'AWY_SEG_GAP_FLAG']='Y'  # NASR gap flag forbids bridging A->C.
        self.assertIsNone(n.airway('R1','A','C'));self.assertEqual(resolve_route('A.R1.C',n)[1],[])
        n=self.nav();del n.points['B'];self.assertEqual(resolve_route('A.R1.C',n)[1],[])

    def test_misdated_airway_member_is_rejected_even_if_filename_matches(self):
        """Verify csv_member raises ValueError when an archive's EFF_DATE mismatches the requested AIRAC cycle."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);folder=root/'raw/nasr/2026-07-09';folder.mkdir(parents=True)
            with zipfile.ZipFile(folder/'AWY.zip','w') as z:z.writestr('AWY_BASE.csv','EFF_DATE,AWY_ID\n2026/08/06,R1\n')
            with self.assertRaises(ValueError):csv_member(root,'2026-07-09','AWY','AWY_BASE.csv')

    def test_valid_waypoint_member_survives_other_unavailable_or_misdated_members(self):
        """Verify Navigation keeps valid FIX entries when AWY fails effective-date validation and records the rejection in source_audit."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);folder=root/'raw/nasr/2026-07-09';folder.mkdir(parents=True)
            with zipfile.ZipFile(folder/'FIX.zip','w') as z:z.writestr('FIX_BASE.csv','EFF_DATE,FIX_ID,LAT_DECIMAL,LONG_DECIMAL\n2026/07/09,A,33,-120\n')
            with zipfile.ZipFile(folder/'AWY.zip','w') as z:z.writestr('AWY_BASE.csv','EFF_DATE,AWY_ID,AWY_LOCATION,AIRWAY_STRING\n2026/06/11,R1,C,A B\n')
            n=Navigation(root,'2026-07-09')
            self.assertEqual(n.point('A')['longitude'],-120);self.assertTrue(n.airways.empty)
            self.assertTrue(any(r['status'].startswith('rejected') for r in n.source_audit))

    def test_combined_replacement_requires_matching_effective_date(self):
        """Verify Navigation accepts ALL_CSV.zip airway replacement when standalone AWY.zip is misdated and ALL_CSV.zip matches the cycle date."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);folder=root/'raw/nasr/2026-07-09';folder.mkdir(parents=True)
            with zipfile.ZipFile(folder/'AWY.zip','w') as z:z.writestr('AWY_BASE.csv','EFF_DATE,AWY_ID,AWY_LOCATION,AIRWAY_STRING\n2026/06/11,R1,C,A B\n')
            with zipfile.ZipFile(folder/'ALL_CSV.zip','w') as z:z.writestr('AWY_BASE.csv','EFF_DATE,AWY_ID,AWY_LOCATION,AIRWAY_STRING\n2026/07/09,R1,C,A B\n')
            n=Navigation(root,'2026-07-09');self.assertEqual(n.airways.AWY_ID.tolist(),['R1'])
            self.assertTrue(any(r['status'].startswith('accepted') and r['archive'].endswith('ALL_CSV.zip') for r in n.source_audit))


class ContextTests(unittest.TestCase):
    """Test suite for advisory HTML parsing, equal-date wind context, corroboration, and component intervals."""

    def test_advisory_index_uses_title_and_issuance_cells_not_number_link_text(self):
        """Verify Links extracts advisory title text, advisory number, and sent timestamp from HTML table cells rather than link number text."""
        p=Links();p.feed('<table><tr><td><a href="/adv/adv_otherdis?advn=6">006</a></td><td>DCC</td><td>07/14/26</td><td>OPERATIONS <b>PLAN</b></td><td>07/14/26 01:32</td></tr></table>')
        self.assertEqual(p.links[0]['text'],'OPERATIONS PLAN');self.assertEqual(p.links[0]['advisory_number'],'006')
        self.assertEqual(p.links[0]['sent_time'],'07/14/26 01:32')

    def test_advisory_facts_do_not_upgrade_generic_oceanic_or_altrv(self):
        """Verify fact_kind keeps generic oceanic, ALTRV, and launch-status advisories unconfirmed or non-activation and returns None for airport delays."""
        self.assertIn('not_confirmed_Pacific',fact_kind('AFTER 1000 - OCEANIC RTES POSSIBLE'))
        self.assertIn('unresolved',fact_kind('ZOA - ALTRV LEO 1730Z-0300Z UNTIL 07/18/26'))
        self.assertIn('not_activation',fact_kind('THE STARLINK ROCKET HAS LAUNCHED'))
        self.assertIsNone(fact_kind('SFO GROUND DELAY PROGRAM'))

    def wind_fixture(self):
        """Build a four-date 300 hPa UGRD and VGRD wind DataFrame for one target date and three control dates."""
        rows=[]
        for day,u in [('20260707',1.),('20260714',5.),('20260721',2.),('20260728',3.)]:
            for parameter,value in [('UGRD',u),('VGRD',0.)]:
                rows.append(dict(day_utc=day,cycle_hour_utc=0,site='LAX_coast',pressure_or_level=300,parameter=parameter,value=value,units='m s**-1'))
        return pd.DataFrame(rows)

    def test_wind_uses_equal_fixed_dates_and_does_not_correct_distance(self):
        """Verify wind_context averages the three fixed control dates equally without setting weather_reviewed or used_to_correct_distance."""
        r=wind_context(self.wind_fixture());self.assertEqual(len(r),72)
        cell=r[r.site.eq('LAX_coast')&r.cycle_hour_utc.eq(0)&r.pressure_hpa.eq(300)].iloc[0]
        # Equal control-date weights: mean of [1, 2, 3] is 2 m/s, giving target difference 5 - 2 = 3 m/s.
        self.assertEqual(cell.equal_date_control_u_ms,2);self.assertEqual(cell.wind_vector_difference_ms,3)
        self.assertFalse(cell.weather_reviewed);self.assertFalse(cell.used_to_correct_distance)

    def test_missing_control_or_target_cell_is_not_dropped_or_zero_filled(self):
        """Verify wind_context marks all_fixed_dates_available false and sets wind_vector_difference_ms to NaN when any target or control cell is missing."""
        for missing in ['20260721','20260714']:
            f=self.wind_fixture();r=wind_context(f[f.day_utc.ne(missing)])
            self.assertEqual(len(r),72);cell=r[r.site.eq('LAX_coast')&r.cycle_hour_utc.eq(0)&r.pressure_hpa.eq(300)].iloc[0]
            self.assertFalse(cell.all_fixed_dates_available);self.assertTrue(pd.isna(cell.wind_vector_difference_ms))

    def test_duplicate_wind_cell_cannot_silently_average(self):
        """Verify wind_context raises ValueError when duplicate wind rows exist for the same site, cycle, and level."""
        f=self.wind_fixture()
        with self.assertRaises(ValueError):wind_context(pd.concat([f,f.iloc[[0]]]))

    def test_same_provider_nearby_point_is_candidate_not_supported_repair(self):
        """Verify corroboration counts contemporaneous same-provider alternative points while keeping provider_independence_verified and repair_supported false."""
        request=pd.DataFrame([dict(flight_key='journey',association_id='selected',prefix_end_utc='2026-07-14T02:00Z',rejected_next_utc='2026-07-14T02:00:10Z')])
        alt=pd.DataFrame([dict(flight_key='journey',association_id='other'),dict(flight_key='unrelated',association_id='unrelated')])
        pts=pd.DataFrame([dict(flight_id=k,timestamp_utc=pd.Timestamp(t),longitude=-120,latitude=33,category='1') for k,t in [('other','2026-07-14T02:00:05Z'),('other','2026-07-14T03:00Z'),('unrelated','2026-07-14T02:00:05Z')]])
        r,candidates=corroboration(request,alt,pts);self.assertEqual(r.iloc[0].contemporaneous_alternative_points,1)
        self.assertEqual(len(candidates),1);self.assertFalse(r.iloc[0].provider_independence_verified);self.assertFalse(r.iloc[0].repair_supported)

    def test_published_component_overlap_is_half_open_and_blocks_remain_separate(self):
        """Verify overlapping_components uses half-open UTC intervals, preserves duplicate published blocks separately, and rejects zero-width windows."""
        def f(a,b):
            """Build a synthetic GeoJSON feature dict for a one-hour UTC window on 2026-07-14."""
            return dict(properties=dict(start_utc='2026-07-14T0'+a+':00Z',end_utc='2026-07-14T0'+b+':00Z'))
        features=[f('1','2'),f('2','3'),f('2','3')]
        # Half-open [start, end) excludes [01:00, 02:00) and retains both [02:00, 03:00) component blocks.
        self.assertEqual(len(overlapping_components(features,'2026-07-14T02:00Z','2026-07-14T03:00Z')),2)
        with self.assertRaises(ValueError):overlapping_components(features,'2026-07-14T02:00Z','2026-07-14T02:00Z')


class WeatherSourceTests(unittest.TestCase):
    """Test suite for GFS .idx byte-range parsing and HTTP 206 partial-content validation."""

    def index(self):
        """Build a synthetic GFS .idx listing containing REFC, multi-level UGRD/VGRD, CAPE, and OTHER entries."""
        fields=[('REFC','entire atmosphere')]
        for p in [250,300,500,700]:fields += [('UGRD',str(p)+' mb'),('VGRD',str(p)+' mb')]
        fields += [('CAPE','surface'),('OTHER','surface')]
        return '\n'.join(f'{i+1}:{i*100}:d=2026071400:{parameter}:{level}:anl:' for i,(parameter,level) in enumerate(fields))

    def test_index_ranges_are_bounded_and_require_both_wind_components(self):
        """Verify indexed_ranges computes bounded byte ranges per variable pair and rejects missing VGRD components or non-monotonic offsets."""
        r=indexed_ranges(self.index());self.assertEqual(len(r),6)
        wind=[x for x in r if x['label']=='wind_250'][0];self.assertEqual(wind['end']-wind['start']+1,200)
        with self.assertRaises(ValueError):indexed_ranges(self.index().replace(':VGRD:250 mb:',':OTHER:250 mb:'))
        with self.assertRaises(ValueError):indexed_ranges(self.index().replace('100:','0:',1))

    def test_ignored_or_wrong_range_is_refused_before_reading_full_file(self):
        """Verify range_bytes rejects non-206 responses before calling read, accepts matching 206 Content-Range responses, and rejects mismatched ranges."""
        class Response:
            """Minimal mock HTTP response tracking whether body bytes were read."""

            status=200;headers={};read_called=False
            def read(self,n):
                """Record that read was called and return synthetic GRIB bytes."""
                self.read_called=True;return b'GRIBdata7777'
        r=Response()
        with self.assertRaises(ValueError):range_bytes(r,10,21)
        self.assertFalse(r.read_called)  # Non-206 status must fail before reading body bytes.
        r.status=206;r.headers={'Content-Range':'bytes 10-21/1000'}
        self.assertEqual(range_bytes(r,10,21),b'GRIBdata7777')
        with self.assertRaises(ValueError):range_bytes(r,11,22)


class DistanceTests(unittest.TestCase):
    """Test suite for segment distance recomputation, window clipping, and published passage hits."""

    def fixture(self):
        """Build a balanced four-window population, window table, and 30-second track fixture for distance recomputation tests."""
        population=pd.DataFrame([dict(flight_key=k,association_id=k,window_id=w,role=role,identity_unambiguous=True,
            raw_clock_consistent=True,aircraft_type='B738',pacific_hour=18) for k,w,role in [('t','target','target'),('c1','c1','control'),('c2','c2','control'),('c3','c3','control')]])
        windows=pd.DataFrame([dict(window_id=w,kind=k) for w,k in [('target','launch'),('c1','control'),('c2','control'),('c3','control')]])
        points=pd.concat([pd.DataFrame(dict(flight_id=k,longitude=np.linspace(-118,-124,121),latitude=33.,category='1',
            timestamp_utc=pd.date_range('2026-07-14T01:00Z',periods=121,freq='30s'))) for k in population.association_id],ignore_index=True)
        return population,windows,points

    def test_fully_observed_compatible_fixture_can_produce_descriptive_difference(self):
        """Verify recompute_distances yields zero descriptive difference on identical tracks while keeping causal_effect_estimated and scope_reviewed false."""
        p,w,t=self.fixture();m,c,e=recompute_distances(p,w,t,(-118,33))
        self.assertEqual(len(m),12);self.assertEqual(len(c),3)
        self.assertTrue(c.status.eq('exploratory_segment_comparison').all());self.assertTrue(np.allclose(c.signed_difference_km,0,rtol=0,atol=1e-10))
        self.assertFalse(c.causal_effect_estimated.any());self.assertFalse(e.scope_reviewed.any())

    def test_missing_fixed_peer_withholds_comparison_instead_of_dropping_date(self):
        """Verify recompute_distances withholds signed differences as NaN with missing_target_or_fixed_peer_segment when any fixed control peer track is absent."""
        p,w,t=self.fixture();m,c,_=recompute_distances(p,w,t[t.flight_id.ne('c3')],(-118,33))
        self.assertTrue(c.status.eq('missing_target_or_fixed_peer_segment').all());self.assertTrue(c.signed_difference_km.isna().all())
        self.assertEqual(len(m),12)

    def test_display_time_clipping_preserves_rejected_gaps(self):
        """Verify observed_links_in_window interpolates accepted links to display bounds, excludes half-open end matches, and drops excessive jump segments."""
        t=pd.DataFrame(dict(longitude=[0.,.01,.02],latitude=0.,category='1',timestamp_utc=pd.date_range('2026-07-14T01:00Z',periods=3,freq='60s')))
        links=observed_links_in_window(t,'2026-07-14T01:00:30Z','2026-07-14T01:01:30Z')
        self.assertEqual(links.shape,(2,2,2));self.assertAlmostEqual(links[0,0,0],.005,places=6)
        self.assertAlmostEqual(links[1,1,0],.015,places=6)
        self.assertEqual(len(observed_links_in_window(t,'2026-07-14T01:02Z','2026-07-14T01:03Z')),0)
        t.loc[1,'longitude']=10.  # 10-degree jump in 60s exceeds 750kt QC limit and prevents interpolation.
        self.assertEqual(len(observed_links_in_window(t,'2026-07-14T01:00Z','2026-07-14T01:02Z')),0)

    def passage_fixture(self):
        """Build a single-flight track and GeoJSON component polygon fixture for published passage intersection checks."""
        p=pd.DataFrame([dict(flight_key='t',association_id='t',role='target',window_id='w')]);w=pd.DataFrame([dict(window_id='w',start_utc='2026-07-14T01:00Z',end_utc='2026-07-14T01:01Z')])
        t=pd.DataFrame(dict(flight_id='t',longitude=[0.,.01],latitude=0.,category='1',timestamp_utc=pd.date_range('2026-07-14T01:00Z',periods=2,freq='60s')))
        f=dict(type='Feature',properties=dict(window_id='component',start_utc='2026-07-14T01:00Z',end_utc='2026-07-14T01:01Z'),geometry=dict(type='Polygon',coordinates=[[[.005,-.01],[.015,-.01],[.015,.01],[.005,.01],[.005,-.01]]]))
        return p,w,t,[f]

    def test_partial_published_intersection_deduplicates_membership_and_never_approves_exposure(self):
        """Verify observed_published_passage deduplicates repeated component polygons per membership and leaves actual_exposure_verified false."""
        p,w,t,f=self.passage_fixture();members,hits=observed_published_passage(p,w,t,[*f,*f])
        self.assertTrue(members.iloc[0].observed_component_intersection);self.assertEqual(members.iloc[0].intersecting_accepted_links,1)
        self.assertEqual(len(members),1);self.assertFalse(members.actual_exposure_verified.any());self.assertTrue(hits.before_first_rejected_link.all())

    def test_touch_only_at_excluded_component_end_is_not_a_hit(self):
        """Verify observed_published_passage does not count links touching only the polygon's excluded end boundary."""
        p,w,t,f=self.passage_fixture();f[0]['geometry']['coordinates']=[[[.01,-.01],[.02,-.01],[.02,.01],[.01,.01],[.01,-.01]]]
        members,hits=observed_published_passage(p,w,t,f)
        # Polygon starts at lon 0.01 where track link [0, 0.01] ends at excluded [start, end) time boundary.
        self.assertFalse(members.iloc[0].observed_component_intersection);self.assertTrue(hits.empty)

    def test_missing_clock_links_or_recovered_blocks_stay_unknown(self):
        """Verify observed_published_passage leaves observed_component_intersection as None when track QC fails or no published blocks are recovered."""
        p,w,t,f=self.passage_fixture();t.loc[1,'longitude']=10.
        members,_=observed_published_passage(p,w,t,f);self.assertIsNone(members.iloc[0].observed_component_intersection)
        p,w,t,f=self.passage_fixture();members,_=observed_published_passage(p,w,t,[])
        self.assertIsNone(members.iloc[0].observed_component_intersection);self.assertEqual(members.iloc[0].status,'no_recovered_component_blocks_in_study_clock')

    def test_native_pipeline_dispatch(self):
        """Verify pipeline.main dispatches coastal-study-review to coastal_study_review.run and returns zero."""
        with patch('coastal_study_review.run') as run:
            self.assertEqual(pipeline.main(['coastal-study-review','--out','new-output']),0)
        run.assert_called_once()


if __name__=='__main__':unittest.main()
