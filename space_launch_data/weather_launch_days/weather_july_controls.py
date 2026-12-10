#!/usr/bin/env python3
"""July 13 (Starlink 15-14) versus the fixed control Mondays July 6, 20 and 27: LAX and HNL weather.

Input: a collect.py weather run folder (weather_observations.csv; IEM ASOS), covering July 2026.
Output (this folder): july_controls_weather.csv.

Two views per airport and date (Pacific dates, UTC observation times converted to Pacific):
  daily  : the whole Pacific day.
  evening: LAX 17:00-21:00 PDT (departures near the launch window); HNL 20:00-01:00 PDT the next day
           (about 17:00-22:00 HST, arrival time for evening LAX-HNL flights).
The evening windows are approximations: exact flight times are not used here. Limits adapted from
COMPARISON_REVIEW.md (10 kt wind, 3 mi visibility, below-1,000-ft ceiling presence), applied to window
extremes rather than flight endpoints. Exploratory and descriptive only; not operational criteria.

Usage: python weather_july_controls.py PATH_TO_RUN_FOLDER
"""
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
PT = ZoneInfo("America/Los_Angeles")
TARGET = date(2026, 7, 13)
CONTROLS = [date(2026, 7, 6), date(2026, 7, 20), date(2026, 7, 27)]
WINDOWS = {"LAX": (17, 21), "HNL": (20, 25)}  # hours local Pacific on the date; 25 = 01:00 next day
WIND_KT, VIS_MI = 10.0, 3.0


def load(run):
    """Load ASOS weather observations from a run directory and derive ceiling, thunder, and Pacific time."""
    o = pd.read_csv(Path(run) / "weather_observations.csv", dtype=str, keep_default_na=False)
    num = lambda s: pd.to_numeric(s.replace({"M": np.nan, "": np.nan}), errors="coerce")
    o["wind"], o["gust"], o["vis"] = num(o.sknt), num(o.gust), num(o.vsby)
    # Lowest BKN/OVC/VV cloud layer defines the aviation ceiling across sky levels 1..4.
    ceil = np.full(len(o), np.inf)
    for i in "1234":
        cover, base = o["skyc" + i], num(o["skyl" + i])
        ceil = np.where(cover.isin(["BKN", "OVC", "VV"]) & base.notna(), np.minimum(ceil, base), ceil)
    o["ceil_lt_1000"] = ceil < 1000
    o["thunder"] = o.wxcodes.str.contains(r"TS", regex=True, na=False)
    o["station"] = o.requested_airport.where(o.requested_airport != "", o.station)
    o["t_pt"] = pd.to_datetime(o.observed_utc, utc=True).dt.tz_convert(PT)
    return o


def summarize(sub):
    """Compute observation count and wind, visibility, ceiling, and thunder extremes for a slice."""
    return dict(obs=len(sub), wind_max=sub.wind.max(), gust_max=sub.gust.max(), vis_min=sub.vis.min(),
                ceiling_lt_1000=bool(sub.ceil_lt_1000.any()), thunder=bool(sub.thunder.any()))


def main(run):
    """Compare July 13 vs control Mondays across daily and evening Pacific windows and write CSVs."""
    o = load(run)
    rows = []
    for st, (h0, h1) in WINDOWS.items():
        s = o[o.station == st]
        for d in [TARGET] + CONTROLS:
            day0 = datetime(d.year, d.month, d.day, tzinfo=PT)
            for view, a, b in (("daily", 0, 24), ("evening", h0, h1)):
                # Use half-open [lo, hi) Pacific-time intervals so midnight boundaries never double-count.
                lo, hi = day0 + timedelta(hours=a), day0 + timedelta(hours=b)
                sub = s[(s.t_pt >= lo) & (s.t_pt < hi)]
                rows.append(dict(station=st, date=d, role="launch" if d == TARGET else "control", view=view, **summarize(sub)))
    t = pd.DataFrame(rows)
    comp = []
    for (st, view), g in t.groupby(["station", "view"]):
        L, C = g[g.role == "launch"].iloc[0], g[g.role == "control"]
        wd, vd = L.wind_max - C.wind_max.mean(), L.vis_min - C.vis_min.mean()
        cshare = C.ceiling_lt_1000.mean()
        comp.append(dict(station=st, view=view, launch_wind_max=L.wind_max, control_wind_max_mean=round(C.wind_max.mean(), 1),
                         wind_diff=round(wd, 1), launch_vis_min=L.vis_min, control_vis_min_mean=round(C.vis_min.mean(), 1),
                         vis_diff=round(vd, 1), launch_ceiling_lt_1000=bool(L.ceiling_lt_1000), control_ceiling_share=round(cshare, 2),
                         thunder_any=bool(g.thunder.any()), flag_wind=abs(wd) > WIND_KT, flag_vis=abs(vd) > VIS_MI,
                         flag_ceiling=bool(L.ceiling_lt_1000) != (cshare >= 0.5)))
    c = pd.DataFrame(comp)
    t.to_csv(HERE / "july_controls_weather_by_date.csv", index=False)
    c.to_csv(HERE / "july_controls_weather.csv", index=False)
    pd.set_option("display.width", 250)
    print(t.to_string(index=False))
    print()
    print(c.to_string(index=False))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
