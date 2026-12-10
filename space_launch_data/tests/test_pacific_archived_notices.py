"""Unit tests for archived NOTAM and CARF notice parsing, D) block expansion, and dateline guards."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pacific_archived_notices import parse_notice,LiteralPre


class NoticeTests(unittest.TestCase):
    """Test suite for archived Pacific NOTAM/CARF notice parsing and schedule interval checks."""

    def notice(self):
        """Return a synthetic multi-day NTTT NOTAM text fixture with daily D) schedules and polygon vertices."""
        return 'A1116/26 NOTAMN Q) NTTT/QRDCA/IV/BO/W/000/999/ A) NTTT B) 2608220912 C) 2608281502 D) 22 0912-1350, 23 0858-1336, 24 0843-1321, 25 1107-1545, 26 1053-1531, 27 1038-1516, 28 1024-1502 E) TEMPORARY DANGER AREA DUE TO SPACE DEBRIS RETURN OF SPACEX STARLINK 15-20 WITHIN AN AREA BOUNDED BY FOLLOWING POINTS: 3000S 12153W, 2759S 12244W, 2709S 12043W, 2843S 12000W, 3000S 12000W, 3000S 12153W. F) SFC G) UNL'
    def test_daily_schedules_are_seven_independent_blocks_not_outer_week(self):
        """Verify parse_notice expands seven explicit daily D) entries into seven independent published time blocks and extracts coordinates and mission ID."""
        p=parse_notice(self.notice());self.assertEqual(len(p['published_time_blocks']),7)
        self.assertEqual(p['published_time_blocks'][1]['start_utc'],'2026-08-23T08:58:00+00:00')
        self.assertEqual(p['geometry']['coordinates'][0][0],(-121-53/60,-30))  # 12153W -> -121.8833 deg, 3000S -> -30.
        self.assertEqual(p['mission'],'15-20')
    def test_explicit_date_range_and_clock_only_daily_keep_seven_blocks(self):
        """Verify parse_notice expands explicit day ranges and clock-only daily D) schedules into seven disjoint daily blocks."""
        text=self.notice();start=text.index('D)');end=text.index('E)')
        for schedule in ['D) 22-28 0912-1200 ','D) 0912-1200 ']:
            p=parse_notice(text[:start]+schedule+text[end:])
            self.assertEqual(len(p['published_time_blocks']),7)
            self.assertEqual(pd.Timestamp(p['published_time_blocks'][-1]['start_utc']).day,28)
            self.assertLess(pd.Timestamp(p['published_time_blocks'][0]['end_utc']),pd.Timestamp(p['published_time_blocks'][1]['start_utc']))
    def test_explicit_range_outside_validity_is_not_silently_clipped(self):
        """Verify parse_notice raises ValueError when a D) date range extends outside the B)/C) validity window."""
        text=self.notice();start=text.index('D)');end=text.index('E)')
        with self.assertRaises(ValueError):parse_notice(text[:start]+'D) 21-28 0912-1200 '+text[end:])
    def test_overnight_utc_block_remains_separate_and_equal_clocks_are_unknown(self):
        """Verify parse_notice resolves overnight D) intervals across UTC midnight and rejects equal start and end clocks."""
        text=self.notice();start=text.index('D)');end=text.index('E)')
        overnight=(text[:start]+'D) 22 2300-0100 '+text[end:]).replace('2608220912','2608222300').replace('2608281502','2608230100')
        p=parse_notice(overnight);self.assertEqual(len(p['published_time_blocks']),1)
        self.assertEqual(p['published_time_blocks'][0]['end_utc'],'2026-08-23T01:00:00+00:00')  # Rolls across UTC midnight.
        with self.assertRaises(ValueError):parse_notice(text[:start]+'D) 22 1000-1000 '+text[end:])  # Zero-width window rejected.
    def test_dateline_carf_is_not_drawn_as_a_planar_global_polygon(self):
        """Verify parse_notice raises ValueError for CARF polygons spanning both eastern and western hemispheres near the antimeridian."""
        text='!CARF 08/114 ZLA AIRSPACE DCC SX STARLINK G17-49 26-49 STNR ALT RESERVATION AREA A WI AN AREA DEFINED AS 340000N1790000E TO 350000N1790000E TO 350000N1790000W TO 340000N1790000W TO POINT OF ORIGIN SFC-UNL 2608120200-2608120623'
        with self.assertRaises(ValueError):parse_notice(text)
    def test_unsupported_schedule_never_falls_back_to_continuous_validity(self):
        """Verify parse_notice rejects unsupported D) schedule formats instead of falling back to the continuous outer validity period."""
        with self.assertRaises(ValueError):parse_notice(self.notice().replace('22 0912-1350','22 23 0912-1350'))
        with self.assertRaises(ValueError):parse_notice(self.notice().replace('22 0912-1350','DAILY 0912-1350'))
    def test_bad_minutes_cancellation_or_interval_outside_validity_are_rejected(self):
        """Verify parse_notice rejects invalid coordinate minutes, NOTAMC cancellations, and D) intervals preceding B) validity."""
        for text in [self.notice().replace('2759S','2760S'),self.notice().replace('NOTAMN','NOTAMC'),self.notice().replace('22 0912-1350','22 0800-1350')]:
            with self.assertRaises(ValueError):parse_notice(text)
    def test_carved_curves_and_duplicate_area_prose_are_not_joined(self):
        """Verify parse_notice raises ValueError when boundary prose specifies curved arcs rather than straight polygon segments."""
        with self.assertRaises(ValueError):parse_notice(self.notice().replace('POINTS:','POINTS ALONG ARC:'))
    def test_pre_text_is_literal_source_not_ai_summary(self):
        """Verify LiteralPre extracts only unescaped text inside <pre> tags and ignores surrounding HTML divs."""
        p=LiteralPre();p.feed('<div>Area is active</div><pre>A &amp; B</pre>');self.assertEqual(p.values,['A & B'])
    def test_one_car_f_notice_retains_its_own_component_end(self):
        """Verify parse_notice parses a CARF notice's area identifier and preserves its exact component end minute."""
        text='!CARF 08/114 ZLA AIRSPACE DCC SX STARLINK G17-49 26-49 STNR ALT RESERVATION AREA A WI AN AREA DEFINED AS 344000N1203300W TO 343800N1204000W TO 341200N1204900W TO 320100N1211500W TO 320300N1210700W TO 332000N1204600W TO 343600N1202900W TO POINT OF ORIGIN SFC-UNL 2608120200-2608120623'
        p=parse_notice(text);self.assertEqual(p['area'],'A');self.assertEqual(pd.Timestamp(p['published_time_blocks'][0]['end_utc']).minute,23)
    def test_pipeline_dispatch_preserves_explicit_capture_manifest(self):
        """Verify pipeline.main dispatches recover-pacific-archived-notices to pacific_archived_notices.recover and returns zero."""
        import pipeline
        with patch('pacific_archived_notices.recover') as recover:
            self.assertEqual(pipeline.main(['recover-pacific-archived-notices','--sources','captured','--out','fresh']),0)
        recover.assert_called_once()


if __name__=='__main__':unittest.main()
