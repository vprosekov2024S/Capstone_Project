"""Validate source-coordinate/time parsing and prohibit false activation claims."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from restriction_catalog import parse_carf, build_catalog, restriction_windows, components_at, coordinate, archived_carf_text
from build_july_restrictions import mission_matches, combine_archived_copies
from plot_restriction_catalog import timeline_extent, map_groups, enclosing_bounds


def text(number="07/001",facility="ZLA",area="AREA A ",start="2607251400",end="2607251823"):
    """Build a synthetic stationary CARF NOTAM string with configurable notice ID, facility, area label, and UTC interval."""
    return f"!CARF {number} {facility} AIRSPACE SYNTHETIC TEST {area}STNR ALT RESERVATION WI AN AREA DEFINED AS 344000N1203300W TO 343800N1204000W TO 341200N1204900W TO POINT OF ORIGIN SFC-UNL {start}-{end}"


def catalog(notices):
    """Build a restriction catalog from synthetic notice strings for a synthetic event."""
    return build_catalog(notices,"SYNTHETIC_EVENT","SYNTHETIC TEST","https://example.invalid/fixture",{})


class RestrictionTests(unittest.TestCase):
    """Test CARF NOTAM parsing, multi-center deduplication, half-open window queries, and verification flags."""
    def test_visible_archive_text_is_recovered_without_executing_scripts(self):
        """Verify archived_carf_text extracts visible paragraph CARF text while ignoring embedded script tag strings."""
        raw=text()
        html='<html><p>'+raw+'</p><script>"!CARF MALICIOUS SCRIPT STRING"</script></html>'
        self.assertEqual(archived_carf_text(html),[raw])

    def test_corroboration_does_not_claim_primary_verification(self):
        """Verify combine_archived_copies marks matching archive copies with cross_archive_copies_agree true and primary_source_confirmed false."""
        a=dict(text=text(),source_url='https://one.invalid/notice',archive_identity={})
        b=dict(text=text()+' 2607251400-2607251823',source_url='https://two.invalid/notice',archive_identity={})
        notices,evidence=combine_archived_copies([a,b])
        self.assertEqual(len(notices),1)
        self.assertTrue(evidence['CARF 07/001 ZLA']['cross_archive_copies_agree'])
        self.assertFalse(evidence['CARF 07/001 ZLA']['primary_source_confirmed'])

    def test_conflicting_archive_copies_stop_import(self):
        """Verify combine_archived_copies raises ValueError when two archive copies for the same notice disagree."""
        a=dict(text=text(),source_url='https://one.invalid/notice',archive_identity={})
        b=dict(text=text(end='2607251900'),source_url='https://two.invalid/notice',archive_identity={})
        with self.assertRaisesRegex(ValueError,'Conflicting'):
            combine_archived_copies([a,b])

    def test_previous_pacific_date_is_not_clipped_from_timeline(self):
        """Verify timeline_extent extends below zero hours when a UTC notice window falls on the prior Pacific calendar date."""
        f=restriction_windows(catalog([text(start='2607070651',end='2607070812')]))['features']
        lo,hi=timeline_extent(f,'2026-07-07')
        self.assertLess(lo,0)
        self.assertGreaterEqual(hi,24)

    def test_remote_boundaries_are_represented_in_an_inset(self):
        """Verify map_groups separates remote Pacific polygons from local features and enclosing_bounds expands around remote bounds."""
        f=restriction_windows(catalog([text()]))['features']
        remote=dict(type='Feature',properties=dict(area='C'),geometry=dict(type='Polygon',coordinates=[[[-167,42],[-164,42],[-167,32],[-170,33],[-167,42]]]))
        local,far=map_groups(f+[remote])
        self.assertEqual(len(local),1)
        self.assertEqual(far,[remote])
        bounds=enclosing_bounds(far,(-172,30.5,-160,44.2))
        self.assertLess(bounds[0],-170)
        self.assertGreater(bounds[3],42)

    def test_dms_coordinate_order_and_sign(self):
        """Verify coordinate parses DMS strings into (lon, lat) decimal degrees with western negative sign and rejects invalid minutes."""
        # 344000N1203300W -> lat 34d40m N, lon -(120d33m) = -120.55; 60 minutes must raise ValueError.
        lon,lat=coordinate("344000N1203300W")
        self.assertAlmostEqual(lon,-120.55)
        self.assertAlmostEqual(lat,34+40/60)
        with self.assertRaises(ValueError): coordinate("346000N1203300W")

    def test_duplicate_printed_intervals_do_not_create_two_blocks(self):
        """Verify parse_carf deduplicates identical printed UTC interval tokens into one published block and counts removed duplicates."""
        p=parse_carf(text()+" 2607251400-2607251823")
        self.assertEqual(len(p["published_time_blocks"]),1)
        self.assertEqual(p["duplicate_interval_tokens_removed"],1)

    def test_cross_center_copies_are_one_boundary_block(self):
        """Verify build_catalog merges identical polygons and time blocks issued across centers into one component block recording both notice IDs."""
        c=catalog([text(),text("07/002","ZAK")])
        self.assertEqual(len(c["components"]),1)
        self.assertEqual(len(restriction_windows(c)["features"]),1)
        self.assertEqual(len(c["components"][0]["published_time_blocks"][0]["source_notice_ids"]),2)

    def test_separate_days_stay_separate_on_one_boundary(self):
        """Verify restriction_windows preserves separate-day intervals on the same boundary as distinct features with their notice IDs."""
        c=catalog([text(),text("07/003",start="2607261400",end="2607261823")])
        self.assertEqual(len(c["components"]),1)
        features=restriction_windows(c)["features"]
        self.assertEqual(len(features),2)
        self.assertEqual(features[0]["properties"]["source_notice_ids"],["CARF 07/001 ZLA"])
        self.assertEqual(features[1]["properties"]["source_notice_ids"],["CARF 07/003 ZLA"])

    def test_published_start_inclusive_end_exclusive(self):
        """Verify components_at evaluates published notice windows as half-open [start, end) intervals."""
        # Notice covers [14:00Z, 18:23Z): active at 14:00Z and 18:22:59Z, inactive at 18:23Z.
        c=catalog([text()])
        self.assertEqual(len(components_at(c,"2026-07-25T14:00Z")),1)
        self.assertEqual(len(components_at(c,"2026-07-25T18:22:59Z")),1)
        self.assertEqual(len(components_at(c,"2026-07-25T18:23Z")),0)

    def test_unknown_activation_never_becomes_unrestricted(self):
        """Verify components_at raises ValueError for actual_activation queries rather than treating unknown activation as unrestricted."""
        c=catalog([])
        with self.assertRaisesRegex(ValueError,"unknown"):
            components_at(c,"2026-07-25T20:00Z",basis="actual_activation")

    def test_archived_geometry_does_not_pass_source_verification(self):
        """Verify restriction_windows sets geometry_verified, times_verified, and actual_activation_verified false while retaining published_notam metadata."""
        # 14:00Z on 2026-07-25 corresponds to 07:00-07:00 PDT in America/Los_Angeles.
        p=restriction_windows(catalog([text()]))["features"][0]["properties"]
        self.assertFalse(p["geometry_verified"])
        self.assertFalse(p["times_verified"])
        self.assertFalse(p["actual_activation_verified"])
        self.assertEqual(p["time_basis"],"published_notam")
        self.assertTrue(p["all_altitudes"])
        self.assertEqual(p["start_pacific"],"2026-07-25T07:00:00-07:00")

    def test_unlabelled_polygon_keeps_absent_source_label(self):
        """Verify parse_carf assigns UNLABELLED and sets area_label_in_source false when a notice omits an area label."""
        p=parse_carf(text(area=""))
        self.assertEqual(p["area"],"UNLABELLED")
        self.assertFalse(p["area_label_in_source"])

    def test_arcs_are_not_approximated_as_straight_boundaries(self):
        """Verify parse_carf raises ValueError when boundary text contains arc instructions rather than straight polygon segments."""
        with self.assertRaises(ValueError):
            parse_carf(text().replace(" TO 343800N1204000W"," CLOCKWISE ARC TO 343800N1204000W"))

    def test_other_mission_attachment_is_rejected(self):
        """Verify mission_matches accepts matching Starlink group identifiers and rejects notices from different missions."""
        self.assertFalse(mission_matches("STARLINK G17-51 26-45", "Starlink Group 17-52"))
        self.assertTrue(mission_matches("STARLINK G17-52 26-46", "Starlink Group 17-52"))


if __name__=="__main__": unittest.main()
