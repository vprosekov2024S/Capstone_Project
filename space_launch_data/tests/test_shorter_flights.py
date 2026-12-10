"""Individual differences must not inherit a route-average sign or pooled-date bias."""
from pathlib import Path
import sys
import unittest

import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from plot_shorter_flights import individual_differences


class ShorterFlightTests(unittest.TestCase):
    """Test individual flight distance differences, equal-date control weights, and strict validation errors."""
    def fixture(self):
        """Build a synthetic case fixture with two target flights and three unequal-count control dates averaging 100 km."""
        rows=[]
        for window,role,values in [("t","target",[80,140]),("c1","control",[90]),("c2","control",[100,100,100]),("c3","control",[110])]:
            for i,distance in enumerate(values):
                rows.append(dict(case_id="case",window_id=window,role=role,flight_key=window+str(i),flight_id=window+str(i),callsign="TST"+str(i),
                    origin="AAA",destination="BBB",aircraft_type="B738",pacific_hour=7,distance_km=distance,scheduled_departure_utc="2026-07-21T14:00Z"))
        cases=pd.DataFrame([dict(case_id="case",origin="AAA",destination="BBB",control_window_ids="c1;c2;c3",target_journeys=2,
            launch_window_id="t",event_id="event",published_start_pacific="2026-07-21T07:00:00-07:00")])
        return pd.DataFrame(rows),cases

    def test_individual_shorter_flight_survives_positive_route_average(self):
        """Verify individual_differences preserves negative descriptive flight differences despite a positive mean without claiming causal shortening."""
        # Target distances 80 and 140 vs 100 km equal-date baseline yield [-20, +40] (mean +10 km).
        result,peers=individual_differences(*self.fixture())
        self.assertGreater(result.signed_difference_km.mean(),0)
        self.assertEqual(result[result.signed_difference_km.lt(0)].flight_key.tolist(),["t0"])
        self.assertEqual(result.signed_difference_km.tolist(),[-20,40])
        self.assertFalse(result.launch_caused_shortening_verified.any())
        self.assertEqual(peers.target_id.nunique(),2)

    def test_control_date_weights_do_not_depend_on_flight_counts(self):
        """Verify adding an extra flight to one control date leaves the equal-date control baseline unchanged at 100 km."""
        # Equal date weight averages c1=90, c2=100, c3=110 -> 100 km regardless of extra flights in c1.
        m,c=self.fixture();extra=m[m.window_id.eq("c1")].copy()
        extra["flight_key"]="c1extra";extra["flight_id"]="c1extra"
        result,_=individual_differences(pd.concat([m,extra]),c)
        self.assertTrue(result.equal_date_baseline_km.eq(100).all())

    def test_duplicate_physical_journey_within_window_is_rejected(self):
        """Verify individual_differences raises ValueError when a physical journey appears twice in the same window."""
        m,c=self.fixture()
        with self.assertRaisesRegex(ValueError,"Duplicate physical"):
            individual_differences(pd.concat([m,m.iloc[[0]]]),c)

    def test_missing_control_is_not_silently_dropped(self):
        """Verify individual_differences raises ValueError when any listed fixed control window is absent."""
        # Dropping control window c3 must fail explicitly rather than reweighting remaining dates.
        m,c=self.fixture()
        with self.assertRaisesRegex(ValueError,"Missing fixed"):
            individual_differences(m[m.window_id.ne("c3")],c)

    def test_mixed_routes_and_duplicate_dates_are_rejected(self):
        """Verify individual_differences raises ValueError for mixed origin-destination routes or duplicate control window IDs."""
        m,c=self.fixture();bad=m.copy();bad.loc[bad.window_id.eq("c1"),"destination"]="CCC"
        with self.assertRaisesRegex(ValueError,"Mixed directed"):
            individual_differences(bad,c)
        c["control_window_ids"]="c1;c1;c2"
        with self.assertRaisesRegex(ValueError,"distinct"):
            individual_differences(m,c)


if __name__=="__main__":unittest.main()
