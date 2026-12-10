"""Unit tests for GFS wind contrasts, FAA traffic advisory parsing, and warning context."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pacific_weather_traffic import (airport_mentions,regional_lines,observed_anchors,
    wind_contrasts,range_inventory,warning_context,traffic_context)
from pacific_weather_traffic import complete_cell_summary
from pacific_comparison_context import airport_program


class WeatherTrafficTests(unittest.TestCase):
    """Test FAA line parsing, native GFS wind anchors, equal-date wind contrasts, and traffic context guards."""
    def wind_fixture(self,missing=False,extra=False):
        """Build synthetic member, control-date, and GFS wind sample DataFrames for contrast tests."""
        rows=[]
        for key,role,window,u in [('t','target','target',10.),('a','control','d1',0.),
                                  ('b','control','d2',6.),('c','control','d3',12.)]:
            if missing and key=='c':continue
            rows.append(dict(case_id='case',flight_key=key,association_id=key,role=role,window_id=window,
                coastal_segment_measurable=True,measured_start_utc='2026-08-12T02:00Z',measured_end_utc='2026-08-12T02:10Z',u=u))
        if extra:
            r=dict(rows[1]);r.update(flight_key='a2',association_id='a2',u=6.);rows.append(r)
        members=pd.DataFrame(rows)
        samples=pd.DataFrame([dict(association_id=r['association_id'],anchor='offshore_gate',analysis_utc='2026-08-12T00:00Z',
            pressure_or_level=250,parameter=k,units='m s**-1',value=r['u'] if k=='UGRD' else 0.) for r in rows for k in ['UGRD','VGRD']])
        dates=pd.DataFrame([dict(case_id='case',control_window_id=k) for k in ['d1','d2','d3']])
        return members,dates,samples

    def track(self):
        """Return a three-point synthetic coastal track DataFrame."""
        return pd.DataFrame(dict(association_id=['s']*3,timestamp_utc=pd.to_datetime([
            '2026-08-12T02:00:00Z','2026-08-12T02:00:40Z','2026-08-12T02:01:40Z']),
            longitude=[-121.,-120.9,-120.8],latitude=[34.]*3,category=[1]*3))

    def test_full_airport_names_do_not_become_another_airports_code(self):
        """Verify airport_mentions distinguishes full airport city names like San Francisco from SAN."""
        self.assertEqual(airport_mentions('Delays to SAN\nFRANCISCO AIRPORT'),['SFO'])
        self.assertEqual(airport_mentions('SAN DIEGO and LOS ANGELES'),['LAX','SAN'])

    def test_literal_line_audit_resolves_split_san_francisco_name(self):
        """Verify regional_lines resolves multi-line San Francisco Airport mentions while preserving literal line text."""
        facts=regional_lines('CONSTRAINED FACILITIES: ZOA\nUSERS EXPECT DELAYS TO SAN\nFRANCISCO AIRPORT OF 15 MINUTES')
        line=next(r for r in facts if r['source_line']==2)
        self.assertEqual(line['airport_mentions'],'SFO')
        self.assertEqual(line['literal_text'],'USERS EXPECT DELAYS TO SAN')

    def test_regional_weather_scope_and_forecast_clock_remain_literal(self):
        """Verify regional_lines captures literal regional weather scopes and forecast time qualifiers without verifying disruption."""
        f=regional_lines('EN ROUTE CONSTRAINTS:\nZOA/ZLA - TSTMS\nTERMINAL PLANNED:\nAFTER 1500 -SFO GDP POSSIBLE')
        self.assertEqual(f[0]['regional_mentions'],'ZLA;ZOA')
        self.assertEqual(f[0]['fact_kind'],'regional_weather_wording')
        self.assertEqual(f[1]['literal_time_qualifier'],'AFTER 1500')
        self.assertNotIn('actual_disruption_verified',f[1])

    def test_oceanic_reservation_retains_zan_scope(self):
        """Verify regional_lines preserves ZAN and KZAK oceanic airspace mentions on ALTRV lines."""
        f=regional_lines('ZAN - KZAK ALTRV UNTIL 08/21/26 2200Z')[0]
        self.assertEqual(f['regional_mentions'],'KZAK;ZAN')
        self.assertEqual(f['fact_kind'],'reservation_or_launch_context')

    def test_mixed_case_acronym_heading_keeps_equipment_out_of_traffic_section(self):
        """Verify regional_lines recognizes mixed-case SIRs headings as a separate equipment section."""
        facts=regional_lines('CDRS/SWAP/CAPPING/TUNNELING/HOTLINE/DIVERSION RECOVERY:\nNONE\nRUNWAY/EQUIPMENT/POSSIBLE SYSTEM IMPACT REPORTS(SIRs):\nSFO - RWY CLOSED')
        self.assertEqual(facts[0]['section'],'RUNWAY/EQUIPMENT/POSSIBLE SYSTEM IMPACT REPORTS(SIRs)')

    def test_native_midpoint_is_on_an_accepted_link_not_an_oceanic_chord(self):
        """Verify observed_anchors interpolates the coastal midpoint along accepted QC links with its GFS before-cycle."""
        # Track spans 100s total (02:00:00Z to 02:01:40Z); distance midpoint occurs at 02:00:50Z.
        points=self.track()
        from memo_tracks import track_metrics
        members=pd.DataFrame([dict(association_id='s',flight_key='flight',Origin='HNL',
            coastal_segment_measurable=True,distance_km=track_metrics(points)['distance_km'])])
        result=observed_anchors(points,members)
        middle=result[result.anchor.eq('coastal_midpoint')].iloc[0]
        self.assertEqual(middle.anchor_time_utc,pd.Timestamp('2026-08-12T02:00:50Z'))
        self.assertGreater(middle.longitude,-120.9);self.assertLess(middle.longitude,-120.8)
        self.assertEqual(middle.before_cycle,pd.Timestamp('2026-08-12T00:00Z'))

    def test_rejected_link_cannot_supply_native_weather_anchors(self):
        """Verify observed_anchors raises ValueError when the track contains a rejected time gap."""
        points=self.track();points.loc[2,'timestamp_utc']+=pd.Timedelta(minutes=5)
        m=pd.DataFrame([dict(association_id='s',flight_key='f',Origin='HNL',coastal_segment_measurable=True,distance_km=1.)])
        with self.assertRaises(ValueError):observed_anchors(points,m)

    def test_every_date_is_equally_weighted_with_multiple_peers(self):
        """Verify wind_contrasts weights control dates equally when one date has multiple peers and keeps weather_reviewed false."""
        members,dates,samples=self.wind_fixture(extra=True)
        rows=wind_contrasts(members,dates,samples,native=True)
        cell=rows[(rows.phase=='before')&(rows.anchor_or_site=='offshore_gate')&(rows.pressure_hpa==250)].iloc[0]
        self.assertTrue(cell.all_fixed_members_and_cells_available)
        # Equal-date control mean: date d1 averages (0 + 6)/2 = 3 m/s, so (3 + 6 + 12)/3 = 7 m/s; target 10 - 7 = 3 m/s.
        self.assertAlmostEqual(cell.equal_date_control_u_ms,7.)
        self.assertAlmostEqual(cell.modeled_vector_difference_knots,3.*3600/1852)
        self.assertFalse(cell.weather_reviewed)

    def test_missing_peer_date_withholds_contrast_without_dropping_case(self):
        """Verify a missing control date keeps all 24 grid cells in output with NaN vector differences."""
        # 24 cells = 2 phases (before/after) * 3 anchors * 4 pressure levels.
        rows=wind_contrasts(*self.wind_fixture(missing=True),native=True)
        self.assertEqual(len(rows),24)
        self.assertFalse(rows.all_fixed_members_and_cells_available.any())
        self.assertTrue(rows.modeled_vector_difference_knots.isna().all())

    def test_missing_declared_cell_cannot_be_dropped_from_case_median(self):
        """Verify complete_cell_summary returns None when any of the expected cells is NaN."""
        values=[1.]*24
        self.assertEqual(complete_cell_summary(values,24),(1.,1.))
        values[2]=np.nan
        self.assertEqual(complete_cell_summary(values,24),(None,None))

    def test_missing_model_field_withholds_only_that_cell(self):
        """Verify a missing VGRD component prevents all_fixed_members_and_cells_available from passing."""
        m,d,s=self.wind_fixture();s=s[~(s.association_id.eq('b')&s.parameter.eq('VGRD'))]
        r=wind_contrasts(m,d,s,native=True)
        self.assertFalse(r.all_fixed_members_and_cells_available.any())

    def test_duplicate_model_cells_or_changed_units_are_rejected(self):
        """Verify wind_contrasts raises ValueError on duplicate model rows or unexpected wind units."""
        m,d,s=self.wind_fixture()
        with self.assertRaises(ValueError):wind_contrasts(m,d,pd.concat([s,s.iloc[:1]]),native=True)
        s.loc[0,'units']='knots'
        with self.assertRaises(ValueError):wind_contrasts(m,d,s,native=True)

    def test_conflicting_cached_payloads_cannot_silently_choose_latest(self):
        """Verify range_inventory raises ValueError when cached manifests report conflicting SHA-256 hashes for a cycle."""
        r=dict(status='retrieved',analysis_utc='2026-08-12T00:00Z',byte_range={'label':'wind_250'},identity={'sha256':'a'})
        other=dict(r,identity={'sha256':'b'})
        with self.assertRaises(ValueError):range_inventory([{'records':[r,other]}],{pd.Timestamp('2026-08-12T00:00Z')})

    def test_regional_program_parser_extension_preserves_original_default(self):
        """Verify airport_program ignores non-default airports unless explicitly passed and keeps applicability unreviewed."""
        record=dict(title='CDM PROPOSED GROUND DELAY PROGRAM',url='source',issued_utc='2026-08-12T01:00Z',path='capture',sha256='hash')
        text='CTL ELEMENT: SFO\nANTICIPATED CUMULATIVE PROGRAM PERIOD: 12/0200Z - 12/0600Z\n'
        self.assertIsNone(airport_program(record,text))
        result=airport_program(record,text,airports={'SFO'})
        self.assertEqual(result['airport'],'SFO');self.assertEqual(result['program_kind'],'proposed')
        self.assertFalse(result['actual_applicability_reviewed'])

    def test_absent_observed_coast_is_unknown_not_zero_warning_hits(self):
        """Verify unmeasurable coastal segments leave recovered_horizontal_validity_hits as NaN rather than zero."""
        m=pd.DataFrame([dict(case_id='c',flight_key='f',association_id='s',role='control',coastal_segment_measurable=False)])
        rows,_=warning_context(m,self.track().iloc[:0],[])
        self.assertTrue(pd.isna(rows.iloc[0].recovered_horizontal_validity_hits))

    def test_empty_faa_archive_retains_member_and_missing_control_slot_contexts(self):
        """Verify traffic_context retains target and missing control slot rows with empty advisory facts when FAA records are empty."""
        m=pd.DataFrame([dict(case_id='c',flight_key='f',association_id='s',role='target',window_id='t',Dest='LAX',
            coastal_segment_measurable=False,measured_start_utc=None,measured_end_utc=None)])
        d=pd.DataFrame([dict(case_id='c',control_window_id='d',start_utc='2026-08-12T02:00Z',end_utc='2026-08-12T06:00Z')])
        p=pd.DataFrame([dict(flight_key='f',wheels_on_utc_derived=pd.Timestamp('2026-08-12T03:00Z'))])
        facts,context,_,_=traffic_context({'records':[]},m,d,p)
        self.assertEqual(len(context),2);self.assertTrue(facts.empty)
        self.assertIn('source_url',facts.columns)
        self.assertFalse(context.traffic_reviewed.any())

    def test_pipeline_dispatch(self):
        """Verify the pipeline CLI dispatches pacific-weather-traffic to pacific_weather_traffic.run."""
        import pipeline
        with patch('pacific_weather_traffic.run') as run:
            self.assertEqual(pipeline.main(['pacific-weather-traffic','--cases','cases','--cached-case','cache',
                '--faa-manifest','faa.json','--review','review','--declaration','d.json','--out','fresh']),0)
        run.assert_called_once()


if __name__=='__main__':unittest.main()
