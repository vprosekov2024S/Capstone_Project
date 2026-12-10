"""Expanded-month boundaries, fixed peers, missingness and source identity."""
from pathlib import Path
import sys
import tempfile
import unittest
import json
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pacific_expanded_review import (arrival_segment, plan_intervals, select_plan_windows,
                                    fixed_dates, shift_window, safe_fixed_comparison, month_matching)
from coastal_feasibility import GEOD


class ArrivalTests(unittest.TestCase):
    """Test arrival-segment gate clipping, gap QC, and truncated-tail handling."""
    def track(self):
        """Build a synthetic eastbound arrival track DataFrame crossing -121 degrees longitude."""
        # 121 points at 30s spacing span -124W to -118W across UTC midnight on 2026-08-31.
        return pd.DataFrame(dict(longitude=np.linspace(-124,-118,121),latitude=33.,category=1,
            timestamp_utc=pd.date_range('2026-08-31T23:50Z',periods=121,freq='30s')))

    def test_arrival_gates_preserve_distance_and_utc_month_boundary(self):
        """Verify arrival_segment clips from -121 degrees to 75 km of destination, preserves UTC month boundaries, and leaves source intact."""
        f=self.track();old=f.copy(deep=True);result,clip=arrival_segment(f,(-118,33))
        self.assertEqual(result['status'],'observed_coastal_segment')
        self.assertAlmostEqual(clip.longitude.iloc[0],-121,places=8)
        self.assertAlmostEqual(GEOD.inv(-118,33,clip.longitude.iloc[-1],clip.latitude.iloc[-1])[2]/1000,75,places=8)
        self.assertEqual(result['start_utc'].month,9)
        self.assertFalse(result['actual_activation_verified']);pd.testing.assert_frame_equal(f,old)

    def test_ocean_gap_before_gate_allowed_but_inside_segment_rejected(self):
        """Verify gaps before the -121 arrival gate are tolerated while gaps inside the coastal arrival segment fail QC."""
        f=self.track();f.timestamp_utc=f.timestamp_utc.where(f.index<20,f.timestamp_utc+pd.Timedelta(minutes=8))
        self.assertEqual(arrival_segment(f,(-118,33))[0]['status'],'observed_coastal_segment')
        f=self.track();f.timestamp_utc=f.timestamp_utc.where(f.index<80,f.timestamp_utc+pd.Timedelta(minutes=8))
        result,clip=arrival_segment(f,(-118,33));self.assertEqual(result['status'],'entry_gate_not_observed_in_suffix');self.assertIsNone(clip)

    def test_speed_jump_or_invalid_point_is_never_repaired(self):
        """Verify arrival_segment rejects impossible speed jumps and NaN coordinates without repairing source points."""
        f=self.track();f.loc[80,'longitude']=-145
        self.assertIsNone(arrival_segment(f,(-118,33))[1])
        f=self.track();f.loc[80,'latitude']=np.nan
        self.assertEqual(arrival_segment(f,(-118,33))[0]['status'],'invalid_or_conflicting_source_points')

    def test_missing_arrival_tail_cannot_supply_airport_gate(self):
        """Verify tracks truncated before the destination airport gate return arrival_suffix_missing."""
        self.assertEqual(arrival_segment(self.track().iloc[:-30],(-118,33))[0]['status'],'arrival_suffix_missing')


class PlanTests(unittest.TestCase):
    """Test operations-plan parsing, pre-start revision selection, and fixed control dates."""
    def event(self):
        """Return a synthetic Vandenberg Starlink launch metadata dictionary."""
        return dict(launch_id='e',name='Falcon 9 Block 5 | Starlink Group 17-54',pacific_date='2026-06-15')

    def text(self):
        """Return synthetic multi-mission operations plan notice text covering Vandenberg and Cape Canaveral."""
        return 'SPACEX STARLINK 17-54, VANDENBERG SFB, CA\nPRIMARY:\t06/15/26\t1400Z-1843Z\nBACKUP:\t06/16/26\t1400Z-1843Z\n\nSPACEX STARLINK 10-54, CAPE CANAVERAL SFS, FL\nPRIMARY: 06/15/26 0800Z-1200Z\n'

    def test_named_mission_primary_backup_and_date_are_separate(self):
        """Verify plan_intervals separates primary and backup intervals for the named mission without setting activation or geometry flags."""
        rows=plan_intervals(self.text(),self.event(),'2026-06-15T12:00Z','u','p')
        self.assertEqual(len(rows),2);self.assertEqual([r['attempt_label'] for r in rows],['primary','backup'])
        self.assertEqual(str(rows[1]['start_utc']),'2026-06-16 14:00:00+00:00')
        self.assertFalse(any(r['actual_activation_verified'] for r in rows))
        self.assertFalse(any(r['component_geometry_available'] for r in rows))

    def test_other_mission_and_missing_geometry_are_not_filled(self):
        """Verify plan_intervals returns an empty list when the notice text names a different mission."""
        self.assertEqual(plan_intervals(self.text().replace('17-54','17-55'),self.event(),'2026-06-15T12:00Z','u','p'),[])

    def test_latest_prestart_revision_not_later_status_and_no_backup_shift(self):
        """Verify select_plan_windows picks the latest pre-start revision and marks unmatched event dates as missing."""
        rows=[]
        for issue,url in [('2026-06-15T12:00Z','a'),('2026-06-15T13:00Z','b'),('2026-06-15T15:00Z','c')]:
            rows.extend(plan_intervals(self.text(),self.event(),issue,url,'p'))
        f=pd.DataFrame(rows)
        for c in ['issued_utc','start_utc','end_utc']:f[c]=pd.to_datetime(f[c],utc=True)
        # Issue c at 15:00Z is after window start (14:00Z) so pre-start revision b (13:00Z) wins.
        chosen=select_plan_windows(f,pd.DataFrame([self.event()])).iloc[0]
        self.assertEqual(chosen.url,'b');self.assertEqual(chosen.attempt_label,'primary')
        event=self.event();event['pacific_date']='2026-06-17'
        self.assertEqual(select_plan_windows(f,pd.DataFrame([event])).iloc[0].status,'published_plan_interval_missing')

    def test_midnight_and_pacific_date_remain_distinct(self):
        """Verify plan_intervals rolls overnight UTC end times forward and shift_window preserves Pacific-date window duration."""
        rows=plan_intervals('SPACEX STARLINK 17-54, VANDENBERG SFB, CA\nPRIMARY: 06/16/26 2330Z-0130Z\n',self.event(),'2026-06-16T12:00Z','u','p')
        self.assertEqual(rows[0]['end_utc'],pd.Timestamp('2026-06-17T01:30Z'))
        a,b=shift_window(pd.Timestamp('2026-08-01T03:00Z'),pd.Timestamp('2026-08-01T07:30Z'),'2026-07-24')
        self.assertEqual(a,pd.Timestamp('2026-07-25T03:00Z'));self.assertEqual(b-a,pd.Timedelta(hours=4.5))

    def test_fixed_dates_preserve_unselected_and_tie_rule(self):
        """Verify fixed_dates selects the three nearest same-weekday controls by tie-break while returning all candidate dates."""
        selected,all_dates=fixed_dates('2026-06-15')
        self.assertEqual(selected,['2026-06-22','2026-06-08','2026-06-29'])
        self.assertIn('2026-06-01',all_dates)


class PeerTests(unittest.TestCase):
    """Test fixed-peer missingness guards and pipeline dispatch for expanded-pacific-review."""
    def fixture(self):
        """Create a synthetic usable target segment and three matched control-window peer segments."""
        t=dict(flight_key='t',aircraft_type='B738',pacific_hour=8,status='observed_coastal_segment',distance_km=200.,
            start_longitude=-119.,start_latitude=33.,end_longitude=-121.,end_latitude=33.,measurement_candidate_usable=True)
        p=pd.DataFrame([dict(t,flight_key=w,window_id=w,distance_km=d) for w,d in [('a',100.),('b',200.),('c',300.)]])
        return t,p

    def test_unknown_peer_aircraft_blocks_instead_of_dropping(self):
        """Verify an unresolved aircraft_type on a peer blocks safe_fixed_comparison rather than dropping that peer."""
        t,p=self.fixture();p.loc[1,'aircraft_type']=None
        r=safe_fixed_comparison(t,p,['a','b','c'])
        self.assertEqual(r['status'],'unresolved_peer_aircraft_population');self.assertNotIn('signed_difference_km',r)

    def test_missing_peer_identity_blocks_and_equal_dates_stay_equal(self):
        """Verify safe_fixed_comparison computes zero difference on balanced fixtures and blocks when a peer is unusable."""
        # Equal-date control average is (100 + 200 + 300) / 3 = 200 km, matching target distance.
        t,p=self.fixture();self.assertEqual(safe_fixed_comparison(t,p,['a','b','c'])['signed_difference_km'],0.)
        p.loc[1,'measurement_candidate_usable']=False
        self.assertEqual(safe_fixed_comparison(t,p,['a','b','c'])['status'],'missing_target_or_fixed_peer_segment')

    def test_pipeline_dispatch(self):
        """Verify the pipeline CLI dispatches expanded-pacific-review to pacific_expanded_review.run."""
        import pipeline
        with patch('pacific_expanded_review.run') as run:
            self.assertEqual(pipeline.main(['expanded-pacific-review','--sources','captured','--out','fresh']),0)
        run.assert_called_once()


class MatchingTests(unittest.TestCase):
    """Test ambiguity rejection when multiple BTS journeys match one Sherlock source."""
    def test_one_source_supporting_two_bts_journeys_never_becomes_usable(self):
        """Verify a single Sherlock track matching two BTS journeys produces no usable measurement candidates or reviewed identities."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);filtered=root/'filtered';clean=root/'clean';filtered.mkdir();clean.mkdir()
            origin=pd.Timestamp('2026-06-15T12:00Z');arrival=pd.Timestamp('2026-06-15T14:00Z')
            # Both BTS rows share carrier UA and flight number 1, creating an ambiguous 1-to-2 source match.
            bts=pd.DataFrame([dict(flight_key=k,Reporting_Airline='UA',Flight_Number_Reporting_Airline=1,Origin='LAX',Dest='HNL',
                completed_nondiverted=True,scheduled_departure_utc=origin,wheels_off_utc_derived=origin,
                wheels_on_utc_derived=arrival,WheelsOff=500,WheelsOn=400,Tail_Number='N1') for k in ['journey1','journey2']])
            bts.to_parquet(filtered/'bts_route_population.parquet')
            h=pd.DataFrame([dict(flight_id='source',callsign='UAL1',aircraft_type='B738',origin_iata='LAX',destination_iata='HNL',
                estimated_origin_iata='LAX',estimated_destination_iata='HNL')]);h.to_parquet(filtered/'flight_headers.parquet')
            pd.DataFrame(dict(flight_id='source',longitude=np.linspace(-118,-124,121),latitude=33.,category=1,
                timestamp_utc=pd.date_range(origin,periods=121,freq='30s'))).to_parquet(filtered/'track_points.parquet')
            (filtered/'provenance.json').write_text(json.dumps(dict(outputs=[dict(kind='flight_headers',output=str(filtered/'flight_headers.parquet'))])))
            airports=pd.DataFrame([dict(iata='LAX',lon=-118.,lat=33.,tz='America/Los_Angeles'),dict(iata='HNL',lon=-157.,lat=21.,tz='Pacific/Honolulu')])
            airports.to_parquet(clean/'airports.parquet');pd.DataFrame(dict(station=['LAX'],observed_utc=[origin])).to_parquet(clean/'weather.parquet')
            (clean/'cleaning_report.json').write_text(json.dumps(dict(files={'a':dict(kind='airports',output=str(clean/'airports.parquet')),'w':dict(kind='weather_observations',output=str(clean/'weather.parquet'))})))
            population,segments,_,_,_=month_matching('2026-06',filtered,clean,pd.DataFrame([dict(iata='UA',icao='UAL')]),root/'out')
            self.assertEqual(len(population),2);self.assertFalse(segments.measurement_candidate_usable.any())
            self.assertFalse(segments.physical_identity_reviewed.any());self.assertEqual(len(segments),6)


if __name__=='__main__':unittest.main()
