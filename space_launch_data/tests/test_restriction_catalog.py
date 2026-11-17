"""Validate source-coordinate/time parsing and prohibit false activation claims."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from restriction_catalog import parse_carf, build_catalog, restriction_windows, components_at, coordinate, archived_carf_text
from build_july_restrictions import mission_matches, combine_archived_copies
from plot_restriction_catalog import timeline_extent, map_groups, enclosing_bounds


def text(number="07/001",facility="ZLA",area="AREA A ",start="2607251400",end="2607251823"):
    return f"!CARF {number} {facility} AIRSPACE SYNTHETIC TEST {area}STNR ALT RESERVATION WI AN AREA DEFINED AS 344000N1203300W TO 343800N1204000W TO 341200N1204900W TO POINT OF ORIGIN SFC-UNL {start}-{end}"


def catalog(notices):
    return build_catalog(notices,"SYNTHETIC_EVENT","SYNTHETIC TEST","https://example.invalid/fixture",{})


class RestrictionTests(unittest.TestCase):
    def test_visible_archive_text_is_recovered_without_executing_scripts(self):
        raw=text()
        html='<html><p>'+raw+'</p><script>"!CARF MALICIOUS SCRIPT STRING"</script></html>'
        self.assertEqual(archived_carf_text(html),[raw])

    def test_corroboration_does_not_claim_primary_verification(self):
        a=dict(text=text(),source_url='https://one.invalid/notice',archive_identity={})
        b=dict(text=text()+' 2607251400-2607251823',source_url='https://two.invalid/notice',archive_identity={})
        notices,evidence=combine_archived_copies([a,b])
        self.assertEqual(len(notices),1)
        self.assertTrue(evidence['CARF 07/001 ZLA']['cross_archive_copies_agree'])
        self.assertFalse(evidence['CARF 07/001 ZLA']['primary_source_confirmed'])

    def test_conflicting_archive_copies_stop_import(self):
        a=dict(text=text(),source_url='https://one.invalid/notice',archive_identity={})
        b=dict(text=text(end='2607251900'),source_url='https://two.invalid/notice',archive_identity={})
        with self.assertRaisesRegex(ValueError,'Conflicting'):
            combine_archived_copies([a,b])

    def test_previous_pacific_date_is_not_clipped_from_timeline(self):
        f=restriction_windows(catalog([text(start='2607070651',end='2607070812')]))['features']
        lo,hi=timeline_extent(f,'2026-07-07')
        self.assertLess(lo,0)
        self.assertGreaterEqual(hi,24)

    def test_remote_boundaries_are_represented_in_an_inset(self):
        f=restriction_windows(catalog([text()]))['features']
        remote=dict(type='Feature',properties=dict(area='C'),geometry=dict(type='Polygon',coordinates=[[[-167,42],[-164,42],[-167,32],[-170,33],[-167,42]]]))
        local,far=map_groups(f+[remote])
        self.assertEqual(len(local),1)
        self.assertEqual(far,[remote])
        bounds=enclosing_bounds(far,(-172,30.5,-160,44.2))
        self.assertLess(bounds[0],-170)
        self.assertGreater(bounds[3],42)

    def test_dms_coordinate_order_and_sign(self):
        lon,lat=coordinate("344000N1203300W")
        self.assertAlmostEqual(lon,-120.55)
        self.assertAlmostEqual(lat,34+40/60)
        with self.assertRaises(ValueError): coordinate("346000N1203300W")

    def test_duplicate_printed_intervals_do_not_create_two_blocks(self):
        p=parse_carf(text()+" 2607251400-2607251823")
        self.assertEqual(len(p["published_time_blocks"]),1)
        self.assertEqual(p["duplicate_interval_tokens_removed"],1)

    def test_cross_center_copies_are_one_boundary_block(self):
        c=catalog([text(),text("07/002","ZAK")])
        self.assertEqual(len(c["components"]),1)
        self.assertEqual(len(restriction_windows(c)["features"]),1)
        self.assertEqual(len(c["components"][0]["published_time_blocks"][0]["source_notice_ids"]),2)

    def test_separate_days_stay_separate_on_one_boundary(self):
        c=catalog([text(),text("07/003",start="2607261400",end="2607261823")])
        self.assertEqual(len(c["components"]),1)
        features=restriction_windows(c)["features"]
        self.assertEqual(len(features),2)
        self.assertEqual(features[0]["properties"]["source_notice_ids"],["CARF 07/001 ZLA"])
        self.assertEqual(features[1]["properties"]["source_notice_ids"],["CARF 07/003 ZLA"])

    def test_published_start_inclusive_end_exclusive(self):
        c=catalog([text()])
        self.assertEqual(len(components_at(c,"2026-07-25T14:00Z")),1)
        self.assertEqual(len(components_at(c,"2026-07-25T18:22:59Z")),1)
        self.assertEqual(len(components_at(c,"2026-07-25T18:23Z")),0)

    def test_unknown_activation_never_becomes_unrestricted(self):
        c=catalog([])
        with self.assertRaisesRegex(ValueError,"unknown"):
            components_at(c,"2026-07-25T20:00Z",basis="actual_activation")

    def test_archived_geometry_does_not_pass_source_verification(self):
        p=restriction_windows(catalog([text()]))["features"][0]["properties"]
        self.assertFalse(p["geometry_verified"])
        self.assertFalse(p["times_verified"])
        self.assertFalse(p["actual_activation_verified"])
        self.assertEqual(p["time_basis"],"published_notam")
        self.assertTrue(p["all_altitudes"])
        self.assertEqual(p["start_pacific"],"2026-07-25T07:00:00-07:00")

    def test_unlabelled_polygon_keeps_absent_source_label(self):
        p=parse_carf(text(area=""))
        self.assertEqual(p["area"],"UNLABELLED")
        self.assertFalse(p["area_label_in_source"])

    def test_arcs_are_not_approximated_as_straight_boundaries(self):
        with self.assertRaises(ValueError):
            parse_carf(text().replace(" TO 343800N1204000W"," CLOCKWISE ARC TO 343800N1204000W"))

    def test_other_mission_attachment_is_rejected(self):
        self.assertFalse(mission_matches("STARLINK G17-51 26-45", "Starlink Group 17-52"))
        self.assertTrue(mission_matches("STARLINK G17-52 26-46", "Starlink Group 17-52"))


if __name__=="__main__": unittest.main()
