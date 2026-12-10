"""Tests for BTS flight, launch calendar, weather, and EIA fuel collection and panel building."""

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
    """Unit and integration tests for collect.py normalization, caching, and panel aggregation."""

    def test_cross_midnight_and_more_than_day_delay(self):
        """Verify Pacific-date rollback across midnight and >24h departure delay timestamp arithmetic."""
        f = c.normalize_flights(pd.DataFrame([fixture_flight()]), {'JFK':'America/New_York'})
        # 01:30 EST on 2025-01-01 is 22:30 PST on 2024-12-31.
        self.assertEqual(f.iloc[0].scheduled_departure_pacific_date, '2024-12-31')
        self.assertEqual(str(f.iloc[0].actual_departure_utc_derived), '2025-01-02 07:30:00+00:00')
        self.assertEqual(str(f.iloc[0].wheels_on_utc_derived), '2025-01-02 13:25:00+00:00')
        self.assertEqual(f.iloc[0].airport_pair_distance_miles, 2475)
        self.assertNotIn('Distance', f.columns)

    def test_2400_and_invalid_clock(self):
        """Verify 2400 rolls forward to next-day 00:00 while invalid HHMM strings stay unresolved."""
        f = c.normalize_flights(pd.DataFrame([fixture_flight(CRSDepTime='2400'), fixture_flight(CRSDepTime='2360')]), {'JFK':'America/New_York'})
        self.assertEqual(str(f.iloc[0].scheduled_departure_utc), '2025-01-02 05:00:00+00:00')
        self.assertTrue(f.iloc[1].departure_time_unresolved)

    def test_dst_ambiguous_nonexistent_and_unknown_airport(self):
        """Verify DST fall-back, spring-forward, and unknown-timezone origins mark departure_time_unresolved."""
        rows = [fixture_flight(FlightDate='2025-11-02', CRSDepTime='0130'),
                fixture_flight(FlightDate='2025-03-09', CRSDepTime='0230'),
                fixture_flight(Origin='ZZZ')]
        f = c.normalize_flights(pd.DataFrame(rows), {'JFK':'America/New_York'})
        self.assertTrue(f.departure_time_unresolved.all())

    def test_cancellation_and_diversion_not_zero_airtime(self):
        """Verify cancelled/diverted flights keep missing airtime rather than zero-filling panel totals."""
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
            # Missing airtime and missing launch data remain NaN instead of zero.
            self.assertTrue(panel.total_airtime_min.isna().all())
            self.assertTrue(panel.completed_launch_attempts_on_date.isna().all())

    def test_duplicate_flights_stop_aggregation(self):
        """Verify duplicate flight keys raise SourceError before building route-day panel aggregates."""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            f = c.normalize_flights(pd.DataFrame([fixture_flight(), fixture_flight()]), {'JFK':'America/New_York'})
            c.write_csv(out/'flights.csv', f)
            with self.assertRaises(c.SourceError):
                c.build_panel(out, None, False)

    def test_launch_time_not_falsely_called_actual(self):
        """Verify NET launch timestamps do not populate actual_launch_utc_verified."""
        f = c.launch_frame([{'id':'1', 'net':'2025-01-02T02:00:00Z', 'status':{'id':3},
                             'pad':{'location':{'name':'Vandenberg'}}},
                            {'id':'2', 'net':'2025-01-03T02:00:00Z', 'status':{'id':2}}])
        self.assertEqual(f.iloc[0].net_pacific_date, '2025-01-01')
        self.assertTrue(f.iloc[0].completed_attempt)
        self.assertFalse(f.iloc[1].completed_attempt)
        self.assertTrue(f.actual_launch_utc_verified.isna().all())

    def test_months_cross_year(self):
        """Verify month iteration spans year boundaries in order."""
        got = list(c.months(date(2024,12,31), date(2025,2,1)))
        self.assertEqual([a.month for a,b in got], [12,1,2])

    def test_pagination_count_and_next(self):
        """Verify HTTP pagination validates result counts across pages and fails on mismatch."""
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
        """Verify end-to-end local BTS ZIP ingestion, airport filtering, and launch-joined panel counts."""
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
        """Verify mid-file chunk errors discard partial outputs and mark the month failed in coverage."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); out = root / 'out'; out.mkdir()
            archive = root / 'On_Time_Reporting_Carrier_On_Time_Performance_1987_present_2025_1.zip'
            with zipfile.ZipFile(archive, 'w') as z:
                z.writestr('flights.csv', 'placeholder')
            def chunks(*args, **kwargs):
                """Yield one valid chunk then raise ValueError to simulate a truncated CSV."""
                yield pd.DataFrame([fixture_flight(FlightDate='2025-01-15', CRSDepTime='0800')])
                raise ValueError('simulated malformed later chunk')
            with patch('collect.pd.read_csv', side_effect=chunks):
                with self.assertRaisesRegex(c.SourceError, 'No flight records'):
                    c.collect_flights(c.HTTP(root/'raw'), out, date(2025,1,14), date(2025,1,16), ['LAX'], {'JFK':'America/New_York'}, root)
            self.assertFalse((out/'flights.csv').exists())
            self.assertFalse((out/'bts_2025-01.csv.part').exists())
            self.assertEqual(pd.read_csv(out/'bts_month_coverage.csv').iloc[0]['status'], 'failed')

    def test_missing_weather_days_are_visible(self):
        """Verify days or stations lacking weather rows remain explicit with zero observation counts and NaN metrics."""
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
        """Verify HTTP cache hits match SHA-256 metadata and re-fetch when cached bytes are corrupted."""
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

    def test_public_fuel_without_key_filters_dates_and_preserves_gaps(self):
        """Verify public EIA XLS fallback filters to the requested date range and retains missing price rows."""
        raw = pd.DataFrame([
            ['Back to Contents', 'Data 1'], ['Sourcekey', c.FUEL_SERIES],
            ['Date', 'Jet Fuel (Dollars per Gallon)'],
            [pd.Timestamp('2026-06-30'), 2.7], [pd.Timestamp('2026-07-01'), 2.755],
            [pd.Timestamp('2026-07-02'), None], [pd.Timestamp('2026-08-03'), 3.9]])
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', {'EIA_API_KEY': ''}):
            root = Path(tmp); http = c.HTTP(root/'raw')
            with patch.object(http, 'fetch', return_value=root/'fuel.xls'), patch('collect.pd.read_excel', return_value=raw):
                result = c.collect_fuel(http, root, date(2026,7,1), date(2026,7,31))
            self.assertEqual(result['method'], 'public_xls')
            self.assertEqual(result['status'], 'partial')
            self.assertEqual(result['missing_price_values'], 1)
            frame = pd.read_csv(root/'fuel_prices.csv')
            self.assertEqual(frame.date.tolist(), ['2026-07-01', '2026-07-02'])
            self.assertTrue(pd.isna(frame.iloc[1].jet_fuel_spot_usd_per_us_gallon))
            self.assertEqual(json.loads((root/'fuel_source.json').read_text())['units'], '$/GAL')

    def test_fuel_api_failure_uses_public_workbook(self):
        """Verify EIA API errors fall back cleanly to the public workbook collector."""
        with patch.dict('os.environ', {'EIA_API_KEY': 'test-key'}):
            with patch('collect.collect_fuel_api', side_effect=c.SourceError('HTTP 403')), patch(
                'collect.collect_fuel_xls', return_value={'status':'complete','rows':2,'method':'public_xls'}
            ) as fallback, tempfile.TemporaryDirectory() as tmp:
                result = c.collect_fuel(None, Path(tmp), date(2026,7,1), date(2026,7,31))
                fallback.assert_called_once()
                self.assertEqual(result['api_status'], 'failed')
                self.assertEqual(result['status'], 'complete')

    def test_fuel_api_success_does_not_fetch_workbook(self):
        """Verify successful EIA API retrieval skips fetching the public XLS workbook."""
        with patch.dict('os.environ', {'EIA_API_KEY': 'test-key'}):
            with patch('collect.collect_fuel_api', return_value={'status':'complete','method':'api_v2'}), patch(
                'collect.collect_fuel_xls', side_effect=AssertionError('unexpected workbook request')
            ):
                self.assertEqual(c.collect_fuel(None, Path('.'), date(2026,7,1), date(2026,7,31))['method'], 'api_v2')

    def test_public_fuel_rejects_wrong_series(self):
        """Verify unexpected EIA series identifiers fail validation without writing fuel_prices.csv."""
        raw = pd.DataFrame([['Contents','Data'], ['Sourcekey','WRONG'], ['Date','Dollars per Gallon'],
                            [pd.Timestamp('2026-07-01'),2.755]])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); http = c.HTTP(root/'raw')
            with patch.object(http, 'fetch', return_value=root/'fuel.xls'), patch('collect.pd.read_excel', return_value=raw):
                with self.assertRaisesRegex(c.SourceError, 'schema or fuel series'):
                    c.collect_fuel_xls(http, root, date(2026,7,1), date(2026,7,31))
            self.assertFalse((root/'fuel_prices.csv').exists())

    def test_fuel_rejects_duplicate_dates_and_wrong_period(self):
        """Verify save_fuel rejects duplicate date keys and empty period selections."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            frame = pd.DataFrame({'date':['2026-07-01','2026-07-01'],
                                  'jet_fuel_spot_usd_per_us_gallon':[2.755,2.8]})
            with self.assertRaisesRegex(c.SourceError, 'Duplicate'):
                c.save_fuel(frame, root, date(2026,7,1), date(2026,7,31), 'public_xls', c.EIA_XLS)
            with self.assertRaisesRegex(c.SourceError, 'No EIA fuel prices'):
                c.save_fuel(frame, root, date(2026,8,1), date(2026,8,31), 'public_xls', c.EIA_XLS)

    def test_unavailable_boundary_months_keep_study_flights(self):
        """Verify unavailable boundary months are recorded as unavailable without failing the study month."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); out = root/'out'; out.mkdir()
            archive = root/'july.zip'
            with zipfile.ZipFile(archive, 'w') as z:
                z.writestr('flights.csv', pd.DataFrame([fixture_flight(FlightDate='2026-07-15', CRSDepTime='0800')]).to_csv(index=False))
            def get_zip(http, year, month):
                """Return the July archive and raise BTSUnavailable for adjacent boundary months."""
                if month == 7:
                    return archive
                raise c.BTSUnavailable(f'BTS {year}-{month:02d} not found')
            with patch('collect.get_bts_zip', side_effect=get_zip):
                coverage = c.collect_flights(c.HTTP(root/'raw'), out, date(2026,7,1), date(2026,7,31), ['LAX'], {'JFK':'America/New_York'})
            # Boundary months (June/August) remain labeled unavailable while July completes.
            self.assertEqual([r['status'] for r in coverage], ['unavailable','complete','unavailable'])
            self.assertEqual([r['role'] for r in coverage], ['boundary','study','boundary'])
            self.assertEqual(len(pd.read_csv(out/'flights.csv')), 1)

if __name__ == '__main__':
    unittest.main()
