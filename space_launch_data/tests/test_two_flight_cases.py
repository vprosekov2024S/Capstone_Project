"""Different-provider comparisons preserve missingness, source rows and time bases."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from adsb_case_review import decode_trace,link_quality,compare_positions,chosen_trace
from collect_case_adsb import Joined
from two_flight_case_study import route_evolution,published_bars,mission_evidence
from plan_route_review import snapshot
import pipeline


class TraceTests(unittest.TestCase):
    """Test ADS-B trace decoding, link QC flags, cross-provider interpolation, and trace selection."""
    def trace(self,rows=None):
        """Decode a synthetic ADS-B trace dict into a DataFrame using decode_trace."""
        if rows is None:rows=[self.row(0,0),self.row(60,.01),self.row(120,.02)]
        return decode_trace(dict(icao='abc123',timestamp=1783987200.01,trace=rows),'abc123')[1]

    def row(self,seconds,lon,flags=0,alt=10000,detail=None):
        """Build a raw 10-element ADS-B trace sample list for a given offset and longitude."""
        return [seconds,33.,lon,alt,400.,270.,flags,0,detail,'adsb_icao']

    def original(self,*times):
        """Build a synthetic original-track DataFrame at specified second offsets from 2026-07-14T00:00:00.010Z."""
        return pd.DataFrame([dict(timestamp_utc=pd.Timestamp('2026-07-14T00:00:00.010Z')+pd.Timedelta(seconds=x),latitude=33.,longitude=.005) for x in times])

    def test_decimal_seconds_preserve_nanosecond_utc(self):
        """Verify decode_trace preserves nanosecond precision when adding decimal seconds to the base timestamp."""
        f=self.trace([self.row(.001234567,0)])
        self.assertEqual(f.iloc[0].timestamp_utc,pd.Timestamp('2026-07-14T00:00:00.011234567Z'))

    def test_raw_ground_numeric_and_null_altitudes_round_trip_parquet(self):
        """Verify raw_altitude_json preserves ground, integer, and null altitude values through a Parquet round trip."""
        f=self.trace([self.row(0,0,alt='ground'),self.row(60,.01,alt=10000),self.row(120,.02,alt=None)])
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'trace.parquet';f.to_parquet(path,index=False)
            self.assertEqual([json.loads(x) for x in pd.read_parquet(path).raw_altitude_json],['ground',10000,None])

    def test_callsign_never_backfilled_and_new_leg_clears_context(self):
        """Verify decode_trace avoids backfilling prior callsigns, tracks context age, clears context on new-leg flags, and disqualifies the affected link."""
        f=self.trace([self.row(0,0),self.row(30,.005,detail={'flight':'UAL2390 '}),self.row(60,.01),self.row(90,.015,flags=2)])
        self.assertIsNone(f.iloc[0].callsign_context)
        self.assertEqual(f.iloc[2].callsign_context,'UAL2390')
        self.assertEqual(f.iloc[2].callsign_context_age_seconds,30)
        self.assertIsNone(f.iloc[3].callsign_context)
        self.assertFalse(link_quality(f,'UAL2390')[1][-1])

    def test_stale_position_breaks_both_links_without_deletion(self):
        """Verify link_quality retains all points while marking both links adjacent to a stale position flag as ineligible."""
        f=self.trace([self.row(0,0),self.row(60,.01,flags=1),self.row(120,.02)])
        kept,good,_=link_quality(f,'UAL2390')
        self.assertEqual(len(kept),3);self.assertEqual(good.tolist(),[False,False])

    def test_unknown_flags_altitude_and_ground_are_ineligible(self):
        """Verify link_quality marks links involving missing flags, null altitudes, or ground altitudes as ineligible."""
        for kwargs in [dict(flags=None),dict(alt=None),dict(alt='ground')]:
            with self.subTest(kwargs=kwargs):
                f=self.trace([self.row(0,0),self.row(60,.01,**kwargs)])
                self.assertEqual(link_quality(f,'UAL2390')[1].tolist(),[False])

    def test_gap_limit_and_rejected_speed_are_unchanged(self):
        """Verify link_quality accepts links up to exactly 120 seconds and rejects gaps over 120 seconds or excessive implied speeds."""
        # Exact 120s passes; 120.001s gap and 1-degree/1s jump (>750 kt) fail QC.
        self.assertTrue(link_quality(self.trace([self.row(0,0),self.row(120,.01)]),'UAL2390')[1][0])
        self.assertFalse(link_quality(self.trace([self.row(0,0),self.row(120.001,.01)]),'UAL2390')[1][0])
        self.assertFalse(link_quality(self.trace([self.row(0,0),self.row(1,1)]),'UAL2390')[1][0])

    def test_recent_contradictory_callsign_blocks_comparison(self):
        """Verify compare_positions returns other_provider_bracket_rejected when the comparison trace carries a conflicting callsign."""
        f=self.trace([self.row(0,0,detail={'flight':'OTHER'}),self.row(60,.01)])
        result,_=compare_positions(self.original(30),f,'UAL2390')
        self.assertEqual(result.iloc[0].other_provider_comparison_status,'other_provider_bracket_rejected')

    def test_duplicate_or_reversed_times_never_select_arbitrary_point(self):
        """Verify compare_positions flags duplicate or reversed provider timestamps as timestamp_order_or_identity_conflict."""
        for times in [(0,0),(60,0)]:
            f=self.trace([self.row(times[0],0),self.row(times[1],.01)])
            result,_=compare_positions(self.original(0),f,'UAL2390')
            self.assertEqual(result.iloc[0].other_provider_comparison_status,'timestamp_order_or_identity_conflict')

    def test_adjacent_interpolation_without_extrapolation_or_repair(self):
        """Verify compare_positions interpolates strictly inside adjacent brackets without extrapolation while keeping repair_applied and physical_identity_reviewed false."""
        # Offsets -1 and 121 fall outside [0, 120] and must not extrapolate; offset 30 interpolates to 0.005 lon.
        result,_=compare_positions(self.original(-1,30,121),self.trace(),'UAL2390')
        self.assertEqual(result.other_provider_comparison_status.tolist(),['no_other_provider_bracket','other_provider_position_comparison','no_other_provider_bracket'])
        self.assertAlmostEqual(result.iloc[1].other_longitude,.005,places=7)
        self.assertTrue(result.repair_applied.eq(False).all())
        self.assertTrue(result.physical_identity_reviewed.eq(False).all())

    def test_missing_provider_keeps_every_original_point_unknown(self):
        """Verify compare_positions preserves all original points with NaN position differences when the comparison trace is empty."""
        result,_=compare_positions(self.original(0,30),self.trace([]),'UAL2390')
        self.assertEqual(len(result),2);self.assertTrue(result.position_difference_km.isna().all())

    def test_wrong_aircraft_hex_is_rejected(self):
        """Verify decode_trace raises ValueError when the trace icao hex mismatches the requested aircraft hex."""
        with self.assertRaises(ValueError):decode_trace(dict(icao='other',timestamp=0,trace=[]),'abc123')

    def test_duplicate_trace_members_withhold_selection_and_direct_is_supported(self):
        """Verify chosen_trace returns direct trace paths when unambiguous and returns None when extracted traces contain duplicate selections."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);manifest=root/'source_manifest.json';one=dict(hex='abc123',snapshot=dict(path=str(root/'trace.json')))
            manifest.write_text(json.dumps(dict(direct_traces=[one])))
            self.assertEqual(chosen_trace(root,'abc123'),root/'trace.json')
            manifest.write_text(json.dumps(dict(extracted_traces=[one,dict(hex='abc123',selection_status='duplicate')])))
            self.assertIsNone(chosen_trace(root,'abc123'))


class SourceAndChronologyTests(unittest.TestCase):
    """Test route evolution, mission envelope timelines, split-archive reading, and CLI dispatch."""
    def routes(self,routes=('A..B',None,'A..C')):
        """Build a synthetic route-message DataFrame for UAL2390 at one-minute intervals."""
        return pd.DataFrame([dict(timestamp_utc=pd.Timestamp('2026-07-14T01:00Z')+pd.Timedelta(minutes=i),raw_line=i,callsign='UAL2390',category=1,route=r) for i,r in enumerate(routes)])

    def test_unavailable_newer_message_is_not_lost_from_snapshot(self):
        """Verify route_evolution and snapshot flag newer unavailable route messages and keep current_clearance_verified false."""
        f=route_evolution(self.routes(('A..B',None)),'UAL2390')
        result=snapshot(f,pd.Timestamp('2026-07-14T01:03Z'))
        self.assertTrue(result['newer_unavailable_route_message']);self.assertFalse(result['current_clearance_verified'])
        self.assertEqual(f.changed_nonempty_recorded_text.tolist(),[True,False])

    def test_tied_conflicting_routes_remain_unresolved(self):
        """Verify route_evolution and snapshot mark equal-timestamp conflicting routes as same_time_route_conflict with last_usable_route_key None."""
        f=self.routes(('A..B','A..C'));f['timestamp_utc']=pd.Timestamp('2026-07-14T01:00Z')
        result=route_evolution(f,'UAL2390')
        self.assertTrue(result.same_time_route_conflict.all());self.assertFalse(result.changed_nonempty_recorded_text.any())
        self.assertIsNone(snapshot(result,pd.Timestamp('2026-07-14T01:01Z'))['last_usable_route_key'])

    def test_primary_plan_and_component_times_remain_independent(self):
        """Verify published_bars retains primary and backup plan bars with independent component end times and raises ValueError on duplicate primary envelopes."""
        envelopes=pd.DataFrame([dict(attempt_basis='PRIMARY',start_utc='2026-07-14T01:16Z',end_utc='2026-07-14T02:59Z'),dict(attempt_basis='BACKUP',start_utc='2026-07-15T01:02Z',end_utc='2026-07-15T02:45Z')])
        blocks=[dict(properties=dict(area='A',start_utc='2026-07-14T01:16Z',end_utc='2026-07-14T02:38Z'))]
        blocks.append(dict(properties=dict(area='A',start_utc='2026-07-15T01:02Z',end_utc='2026-07-15T02:24Z')))
        bars=published_bars(envelopes,blocks)
        self.assertEqual(len(bars),2) # Next-day backup is retained in the ledger, outside this case chart.
        self.assertEqual((bars[0][2]-bars[1][2]).total_seconds(),21*60)
        envelopes.loc[1,'attempt_basis']='PRIMARY'
        with self.assertRaises(ValueError):published_bars(envelopes,blocks)

    def test_mission_backup_date_and_status_are_not_activation(self):
        """Verify mission_evidence extracts primary and backup envelopes with Pacific dates while leaving activation and release verification flags false."""
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'advisory_text').mkdir()
            rows=[dict(capture_id='plan',issued_utc='2026-07-13T23:31Z',raw_text_available=True,url='https://example.org/plan'),dict(capture_id='status',issued_utc='2026-07-14T01:32Z',raw_text_available=True,url='https://example.org/status')]
            pd.DataFrame(rows).to_csv(root/'advisory_capture_review.csv',index=False)
            (root/'advisory_text/plan.txt').write_text('STARLINK 15-14\nPRIMARY: 07/14/26 0116Z-0259Z\nBACKUP: 07/15/26 0102Z-0245Z\n')
            (root/'advisory_text/status.txt').write_text('STARLINK 15-14 HAS LAUNCHED\n')
            evidence,search,envelopes=mission_evidence(root)
            self.assertEqual(envelopes.iloc[1].start_utc,pd.Timestamp('2026-07-15T01:02Z'))
            self.assertEqual(envelopes.iloc[0].start_utc.tz_convert('America/Los_Angeles').date().isoformat(),'2026-07-13')
            self.assertTrue(evidence.actual_activation_or_release_verified.eq(False).all())
            self.assertTrue(search.actual_component_release_obtained.eq(False).all())

    def test_split_archive_reads_member_bytes_across_part_boundary(self):
        """Verify Joined reads and seeks seamlessly across split binary part files and raises ValueError on invalid whence."""
        with tempfile.TemporaryDirectory() as directory:
            paths=[Path(directory)/str(i) for i in range(2)]
            paths[0].write_bytes(b'abc');paths[1].write_bytes(b'defg');stream=Joined(paths)
            try:
                # Read 5 bytes spanning the 3-byte part 0 ('abc') and first 2 bytes of part 1 ('de').
                self.assertEqual(stream.read(5),b'abcde');self.assertEqual(stream.tell(),5)
                stream.seek(-4,2);self.assertEqual(stream.read(),b'defg');self.assertEqual(stream.read(2),b'')
                with self.assertRaises(ValueError):stream.seek(0,3)
            finally:stream.close()

    def test_unified_runner_dispatches_without_collection(self):
        """Verify pipeline.main dispatches two-flight-case-study to two_flight_case_study.run and returns zero."""
        with patch('two_flight_case_study.run') as run:
            self.assertEqual(pipeline.main(['two-flight-case-study','--out','/tmp/test_case_dispatch']),0)
            run.assert_called_once()


if __name__=='__main__':unittest.main()
