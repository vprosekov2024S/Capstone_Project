"""Unit tests for flight normalization, weather/launch collection, HTTP caching, and panel aggregation."""
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from datetime import date
from unittest.mock import patch
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pandas as pd
import collect as c


def fixture_flight(**updates):
    """Build a synthetic BTS flight row dictionary with optional field overrides."""
    row = dict(FlightDate='2025-01-01', Reporting_Airline='XX', Flight_Number_Reporting_Airline='1',
               Origin='JFK', Dest='LAX', CRSDepTime='0130', Cancelled='0', Diverted='0',
               AirTime='330', ActualElapsedTime='370', CRSElapsedTime='360', DepDelay='1500',
               ArrDelay='1510', TaxiOut='25', TaxiIn='15', Distance='2475', Tail_Number='NTEST')
    row.update(updates)
    return row


class TestProcessing(unittest.TestCase):
    """Test suite for BTS flight normalization, weather/launch ingestion, and HTTP cache validation."""

    def test_cross_midnight_and_more_than_day_delay(self):
        """Verify normalize_flights handles cross-midnight local times, multi-day delays, and column renaming."""
        # DepDelay=1500 min (25h) pushes 01:30 EST on 2025-01-01 to 07:30Z on 2025-01-02 (2024-12-31 Pacific).
        f = c.normalize_flights(pd.DataFrame([fixture_flight()]), {'JFK':'America/New_York'})
        self.assertEqual(f.iloc[0].scheduled_departure_pacific_date, '2024-12-31')
        self.assertEqual(str(f.iloc[0].actual_departure_utc_derived), '2025-01-02 07:30:00+00:00')
        self.assertEqual(str(f.iloc[0].wheels_on_utc_derived), '2025-01-02 13:25:00+00:00')
        self.assertEqual(f.iloc[0].airport_pair_distance_miles, 2475)
        self.assertNotIn('Distance', f.columns)

    def test_2400_and_invalid_clock(self):
        """Verify 2400 rolls to midnight of the next day while invalid clock strings remain unresolved."""
        f = c.normalize_flights(pd.DataFrame([fixture_flight(CRSDepTime='2400'), fixture_flight(CRSDepTime='2360')]), {'JFK':'America/New_York'})
        self.assertEqual(str(f.iloc[0].scheduled_departure_utc), '2025-01-02 05:00:00+00:00')
        self.assertTrue(f.iloc[1].departure_time_unresolved)

    def test_dst_ambiguous_nonexistent_and_unknown_airport(self):
        """Verify ambiguous DST, nonexistent DST, and unknown airport times are marked departure_time_unresolved."""
        rows = [fixture_flight(FlightDate='2025-11-02', CRSDepTime='0130'),  # Fall-back ambiguous DST hour.
                fixture_flight(FlightDate='2025-03-09', CRSDepTime='0230'),  # Spring-forward nonexistent DST hour.
                fixture_flight(Origin='ZZZ')]
        f = c.normalize_flights(pd.DataFrame(rows), {'JFK':'America/New_York'})
        self.assertTrue(f.departure_time_unresolved.all())

    def test_cancellation_and_diversion_not_zero_airtime(self):
        """Verify cancelled and diverted flights retain NaN arrival/airtime and missing launch counts stay NaN."""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            rows = [fixture_flight(Cancelled='1', AirTime='', ActualElapsedTime='', DepDelay=''),
                    fixture_flight(Diverted='1', Flight_Number_Reporting_Airline='2', AirTime='120')]
            f = c.normalize_flights(pd.DataFrame(rows), {'JFK':'America/New_York'})
            self.assertTrue(f.actual_arrival_utc_derived.isna().all())
            c.write_csv(out/'flights.csv', f)
            report = c.build_panel(out, None, False)
            panel = pd.read_csv(out/'route_day_panel.csv')
            self.assertEqual(report['flight_rows'], 2)
            self.assertTrue(panel.total_airtime_min.isna().all())
            self.assertTrue(panel.completed_launch_attempts_on_date.isna().all())

    def test_duplicate_flights_stop_aggregation(self):
        """Verify duplicate flight rows raise SourceError during panel aggregation."""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            f = c.normalize_flights(pd.DataFrame([fixture_flight(), fixture_flight()]), {'JFK':'America/New_York'})
            c.write_csv(out/'flights.csv', f)
            with self.assertRaises(c.SourceError):
                c.build_panel(out, None, False)

    def test_launch_time_not_falsely_called_actual(self):
        """Verify launch_frame converts NET to Pacific date, sets completed_attempt, and leaves actual_launch_utc_verified NaN."""
        f = c.launch_frame([{'id':'1', 'net':'2025-01-02T02:00:00Z', 'status':{'id':3},
                             'pad':{'location':{'name':'Vandenberg'}}},
                            {'id':'2', 'net':'2025-01-03T02:00:00Z', 'status':{'id':2}}])
        self.assertEqual(f.iloc[0].net_pacific_date, '2025-01-01')
        self.assertTrue(f.iloc[0].completed_attempt)
        self.assertFalse(f.iloc[1].completed_attempt)
        self.assertTrue(f.actual_launch_utc_verified.isna().all())

    def test_months_cross_year(self):
        """Verify months generator yields month tuples across a year boundary."""
        got = list(c.months(date(2024,12,31), date(2025,2,1)))
        self.assertEqual([a.month for a,b in got], [12,1,2])

    def test_pagination_count_and_next(self):
        """Verify HTTP.pages aggregates paginated results and raises SourceError on count mismatch."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pages = [root/'p0.json', root/'p1.json']
            pages[0].write_text(json.dumps({'count':2,'results':[{'id':1}], 'next':c.LL+'locations/?offset=1'}))
            pages[1].write_text(json.dumps({'count':2,'results':[{'id':2}], 'next':None}))
            http = c.HTTP(root)
            with patch.object(http, 'fetch', side_effect=pages):
                self.assertEqual(len(http.pages('x','locations/',{})), 2)
            pages[1].write_text(json.dumps({'count':3,'results':[{'id':2}], 'next':None}))
            with patch.object(http,'fetch',side_effect=pages), self.assertRaises(c.SourceError):
                http.pages('x','locations/',{})

    def test_flights_local_zip_and_panel_integration(self):
        """Verify collect_flights filters a local BTS zip archive and build_panel aggregates LAX-SEA without double counting."""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); out=root/'out'; out.mkdir()
            archive=root/'On_Time_Reporting_Carrier_On_Time_Performance_1987_present_2025_1.zip'
            rows=[fixture_flight(FlightDate='2025-01-15',CRSDepTime='0800',DepDelay='10',ArrDelay='20'),
                  fixture_flight(FlightDate='2025-01-15',CRSDepTime='0900',DepDelay='5',ArrDelay='15',Origin='LAX',Dest='SEA',Flight_Number_Reporting_Airline='2'),
                  fixture_flight(FlightDate='2025-01-15',Origin='JFK',Dest='BOS')]
            with zipfile.ZipFile(archive,'w') as z:
                z.writestr('flights.csv',pd.DataFrame(rows).to_csv(index=False))
            coverage=c.collect_flights(c.HTTP(root/'raw'),out,date(2025,1,14),date(2025,1,16),['LAX','SEA'],{'JFK':'America/New_York','LAX':c.PACIFIC},root)
            self.assertEqual(coverage[0]['status'],'complete')
            self.assertEqual(coverage[0]['retained_rows'],2)
            launches=c.launch_frame([{'id':'1','net':'2025-01-15T20:00:00Z','status':{'id':3}}])
            report=c.build_panel(out,launches,False)
            self.assertEqual(report['panel_rows'],2)
            panel=pd.read_csv(out/'route_day_panel.csv')
            self.assertEqual(panel.scheduled_flights.sum(),2)  # LAX-SEA counted once
            self.assertTrue(panel.completed_launch_attempts_on_date.eq(1).all())

    def test_failed_month_discards_previously_parsed_chunks(self):
        """Verify a chunk read failure discards partial monthly output and records failed coverage."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); out = root / 'out'; out.mkdir()
            archive = root / 'On_Time_Reporting_Carrier_On_Time_Performance_1987_present_2025_1.zip'
            with zipfile.ZipFile(archive, 'w') as z:
                z.writestr('flights.csv', 'placeholder')
            def chunks(*args, **kwargs):
                """Yield one synthetic chunk before raising ValueError to simulate a malformed later chunk."""
                yield pd.DataFrame([fixture_flight(FlightDate='2025-01-15', CRSDepTime='0800')])
                raise ValueError('simulated malformed later chunk')
            with patch('collect.pd.read_csv', side_effect=chunks):
                with self.assertRaisesRegex(c.SourceError, 'No flight records'):
                    c.collect_flights(c.HTTP(root/'raw'), out, date(2025,1,14), date(2025,1,16), ['LAX'], {'JFK':'America/New_York'}, root)
            self.assertFalse((out/'flights.csv').exists())
            self.assertFalse((out/'bts_2025-01.csv.part').exists())
            self.assertEqual(pd.read_csv(out/'bts_month_coverage.csv').iloc[0]['status'], 'failed')

    def test_missing_weather_days_are_visible(self):
        """Verify collect_weather records station-days without observations and leaves minimum visibility NaN."""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); raw=root/'weather.csv'
            raw.write_text('station,valid,tmpf,sknt,gust,vsby\nLAX,2025-01-15 08:00,60,5,M,10\n')
            http=c.HTTP(root/'raw')
            with patch.object(http,'fetch',return_value=raw):
                result=c.collect_weather(http,root,date(2025,1,15),date(2025,1,16),['LAX','SEA'])
            self.assertEqual(result['station_days_without_observations'],3)
            frame=pd.read_csv(root/'weather_daily.csv')
            self.assertTrue(frame.loc[frame.weather_observation_count.eq(0),'visibility_miles_min'].isna().all())

    def test_cache_does_not_reuse_wrong_request(self):
        """Verify HTTP.fetch reuses valid cached files by SHA-256 metadata and invalidates corrupted cache files."""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); path=root/'test.txt'; path.write_text('data')
            c.write_json(root/'test.txt.meta.json',{'request':{'url':'https://example.com/a','parameters':{}},'sha256':c.digest(path)})
            http=c.HTTP(root)
            with patch('collect.urlopen', side_effect=AssertionError('network should not be used')):
                self.assertEqual(http.fetch('test.txt','https://example.com/a'),path)
            path.write_text('corrupted')
            with patch('collect.urlopen',side_effect=AssertionError('cache invalidated')):
                with self.assertRaisesRegex(AssertionError,'cache invalidated'):
                    http.fetch('test.txt','https://example.com/a')

if __name__ == '__main__':
    unittest.main()
