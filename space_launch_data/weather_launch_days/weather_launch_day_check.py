#!/usr/bin/env python3
"""Daily-level weather screen: launch days vs same-weekday comparison days, LAX and HNL.

Input: a collect.py weather run folder (weather_observations.csv, from IEM ASOS), June-August 2026.
Output (this folder): weather_daily_LAX_HNL_2026-06_08.csv, launch_day_weather_screen.csv,
launch_day_weather_summary.csv, launch_day_weather.png.

Screen limits are adapted from the team's COMPARISON_REVIEW.md surface screen (10 kt wind, 3 mi
visibility, below-1,000-ft ceiling presence), but applied here to DAILY values, not flight endpoints.
They are exploratory screening limits, not operational aviation criteria, and say nothing about
whether a launch affected any flight. Pacific dates; launch date = Pacific date of the scheduled
(Launch Library NET) liftoff.

Usage: python weather_launch_day_check.py PATH_TO_RUN_FOLDER
"""
import sys
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
LAUNCHES = {  # Launch Library 2 NET (UTC), Vandenberg
    "Starlink 17-47": "2026-06-03 15:40:39", "Starlink 17-43": "2026-06-07 04:24:45",
    "Starlink 17-44": "2026-06-11 15:05:59", "Starlink 17-54": "2026-06-15 15:34:35",
    "NROL-179": "2026-06-19 08:50:45", "Starlink 17-28": "2026-06-21 16:39:06",
    "Starlink 17-45": "2026-06-25 03:30:38", "Starlink 17-40": "2026-06-28 16:09:18",
    "Starlink 17-46": "2026-07-02 02:58:19", "Transporter 17": "2026-07-07 07:12:00",
    "Starlink 17-48": "2026-07-11 03:01:57", "Starlink 15-14": "2026-07-14 01:28:17",
    "SDA T1TL-E": "2026-07-16 20:32:36", "Starlink 17-39": "2026-07-21 14:49:34",
    "Starlink 17-51": "2026-07-25 15:51:55", "Starlink 17-52": "2026-08-01 03:08:43",
    "Starlink 17-53": "2026-08-04 17:05:03", "Starlink 17-38": "2026-08-08 16:35:02",
    "Starlink 17-49": "2026-08-12 04:46:47", "USSF-366": "2026-08-16 01:50:45",
    "Starlink 17-50": "2026-08-19 04:01:07", "Starlink 15-20": "2026-08-22 07:25:16",
    "Starlink 15-22": "2026-08-26 09:35:11",
}
WIND_KT, VIS_MI = 10.0, 3.0


def load(run):
    """Aggregate ASOS weather observations to daily station summaries on Pacific dates."""
    o = pd.read_csv(Path(run) / "weather_observations.csv", dtype=str, keep_default_na=False)
    num = lambda s: pd.to_numeric(s.replace({"M": np.nan, "": np.nan}), errors="coerce")
    o["wind"], o["gust"], o["vis"] = num(o.sknt), num(o.gust), num(o.vsby)
    # Ceiling is the lowest broken, overcast, or vertical-visibility layer across sky columns 1..4.
    ceil = np.full(len(o), np.inf)
    for i in "1234":
        cover, base = o["skyc" + i], num(o["skyl" + i])
        is_ceiling = cover.isin(["BKN", "OVC", "VV"])
        ceil = np.where(is_ceiling & base.notna(), np.minimum(ceil, base), ceil)
    o["ceil_lt_1000"] = ceil < 1000
    o["thunder"] = o.wxcodes.str.contains(r"\bTS|\+TS|-TS|VCTS", regex=True, na=False)
    o["station"] = o.requested_airport.where(o.requested_airport != "", o.station)
    d = o.groupby(["station", "pacific_date"]).agg(
        obs=("wind", "size"), wind_max=("wind", "max"), gust_max=("gust", "max"),
        vis_min=("vis", "min"), ceiling_lt_1000=("ceil_lt_1000", "any"), thunder=("thunder", "any")).reset_index()
    d["pacific_date"] = pd.to_datetime(d.pacific_date)
    return d


def main(run):
    """Screen each launch Pacific date against non-launch same-weekday +/-3 week peers and plot trends."""
    d = load(run)
    d.to_csv(HERE / "weather_daily_LAX_HNL_2026-06_08.csv", index=False)
    launch_dates = {}
    for name, net in LAUNCHES.items():
        t = pd.Timestamp(net, tz="UTC").tz_convert(ZoneInfo("America/Los_Angeles"))
        launch_dates[name] = pd.Timestamp(t.date())
    ldays = set(launch_dates.values())
    lo, hi = d.pacific_date.min(), d.pacific_date.max()
    rows = []
    for name, ld in launch_dates.items():
        # Match same-weekday comparison dates +/-1..3 weeks away, excluding other launch Pacific dates.
        comp = [ld + timedelta(days=k * 7) for k in (-3, -2, -1, 1, 2, 3)]
        comp = [c for c in comp if lo <= c <= hi and c not in ldays]
        for st in ("LAX", "HNL"):
            s = d[d.station == st].set_index("pacific_date")
            if ld not in s.index:
                continue
            L, C = s.loc[ld], s.loc[[c for c in comp if c in s.index]]
            r = dict(launch=name, pacific_date=ld.date(), station=st, comparison_days=len(C),
                     wind_max=L.wind_max, wind_max_comp=round(C.wind_max.mean(), 1),
                     gust_max=L.gust_max, vis_min=L.vis_min, vis_min_comp=round(C.vis_min.mean(), 1),
                     ceiling_lt_1000=bool(L.ceiling_lt_1000), ceiling_share_comp=round(C.ceiling_lt_1000.mean(), 2),
                     thunder=bool(L.thunder))
            r["wind_diff"] = round(r["wind_max"] - r["wind_max_comp"], 1)
            r["vis_diff"] = round(r["vis_min"] - r["vis_min_comp"], 1)
            # Flag exploratory screen triggers using 10 kt wind, 3 mi visibility, and 50% ceiling share.
            r["flag_wind"] = abs(r["wind_diff"]) > WIND_KT
            r["flag_vis"] = abs(r["vis_diff"]) > VIS_MI
            r["flag_ceiling"] = r["ceiling_lt_1000"] != (r["ceiling_share_comp"] >= 0.5)
            r["any_flag"] = bool(r["flag_wind"] or r["flag_vis"] or r["flag_ceiling"] or r["thunder"])
            rows.append(r)
    out = pd.DataFrame(rows)
    out.to_csv(HERE / "launch_day_weather_screen.csv", index=False)
    summ = out.groupby("station").agg(launch_days=("launch", "size"), flag_wind=("flag_wind", "sum"),
        flag_vis=("flag_vis", "sum"), flag_ceiling=("flag_ceiling", "sum"), thunder=("thunder", "sum"),
        any_flag=("any_flag", "sum")).reset_index()
    base = d.assign(w=d.wind_max > 0).groupby("station").agg(days=("wind_max", "size"),
        low_vis_days=("vis_min", lambda x: int((x < 5).sum())), ceiling_days=("ceiling_lt_1000", "sum"),
        thunder_days=("thunder", "sum")).reset_index()
    summ = summ.merge(base, on="station")
    summ.to_csv(HERE / "launch_day_weather_summary.csv", index=False)
    print(summ.to_string(index=False))
    print(out[out.any_flag][["launch", "pacific_date", "station", "wind_diff", "vis_diff", "flag_ceiling", "thunder"]].to_string(index=False))

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(2, 2, figsize=(10, 6), sharex=True)
    for j, st in enumerate(("LAX", "HNL")):
        s = d[d.station == st]
        mark = s[s.pacific_date.isin(ldays)]
        for i, (col, lab) in enumerate((("wind_max", "Daily maximum wind (knots)"), ("vis_min", "Daily minimum visibility (miles)"))):
            a = ax[i][j]
            a.plot(s.pacific_date, s[col], color="0.55", lw=1)
            a.scatter(mark.pacific_date, mark[col], color="tab:red", s=22, zorder=3, label="Launch day (Pacific date)")
            a.set_ylabel(lab, fontsize=8)
            if i == 0:
                a.set_title(st + (" (Los Angeles)" if st == "LAX" else " (Honolulu)"), fontsize=10)
            a.tick_params(labelsize=8)
    fig.legend(*ax[0][0].get_legend_handles_labels(), fontsize=8, loc="lower center", ncol=1)
    fig.autofmt_xdate()
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(HERE / "launch_day_weather.png", dpi=150)
    print("wrote outputs")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
