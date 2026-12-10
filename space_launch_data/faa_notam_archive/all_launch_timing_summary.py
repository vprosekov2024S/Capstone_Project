#!/usr/bin/env python3
"""Combined timing summary of the primary FAA ZLA notices for all 23 Vandenberg launches, July-August 2026
plus June (8 + 15 launches).

Reads notams_2026-07_ZLA.csv and notams_2026-06_08_ZLA_partial.csv (this folder). A notice is "primary"
when its printed window contains the Launch Library scheduled liftoff (NET). Writes
all_launch_timing_summary.csv (one row per launch) and all_launch_timing.png.

Descriptive only. A cancel time is when the FAA cancelled the notice, NOT a verified release or reopening time.
NET is a scheduled liftoff time, not verified. Los Angeles region (ZLA) only.
"""
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
NAMES = {  # UTC date of the Launch Library NET -> launch
    "2026-06-03": "Starlink 17-47", "2026-06-07": "Starlink 17-43", "2026-06-11": "Starlink 17-44",
    "2026-06-15": "Starlink 17-54", "2026-06-19": "NROL-179", "2026-06-21": "Starlink 17-28",
    "2026-06-25": "Starlink 17-45", "2026-06-28": "Starlink 17-40", "2026-07-02": "Starlink 17-46",
    "2026-07-07": "Transporter 17", "2026-07-11": "Starlink 17-48", "2026-07-14": "Starlink 15-14",
    "2026-07-16": "SDA T1TL-E", "2026-07-21": "Starlink 17-39", "2026-07-25": "Starlink 17-51",
    "2026-08-01": "Starlink 17-52", "2026-08-04": "Starlink 17-53", "2026-08-08": "Starlink 17-38",
    "2026-08-12": "Starlink 17-49", "2026-08-16": "USSF-366", "2026-08-19": "Starlink 17-50",
    "2026-08-22": "Starlink 15-20", "2026-08-26": "Starlink 15-22",
}


def load():
    """Load July and partial June/August ZLA notices, filter to primary windows, and compute NET offsets."""
    j = pd.read_csv(HERE / "notams_2026-07_ZLA.csv", dtype=str, keep_default_na=False)
    a = pd.read_csv(HERE / "notams_2026-06_08_ZLA_partial.csv", dtype=str, keep_default_na=False)
    d = pd.concat([j[["notam_number", "ll2_net_utc", "area", "status", "start_utc", "cancel_utc", "end_utc"]],
                   a[["notam_number", "ll2_net_utc", "area", "status", "start_utc", "cancel_utc", "end_utc"]]],
                  ignore_index=True)
    for c in ("ll2_net_utc", "start_utc", "cancel_utc", "end_utc"):
        d[c] = pd.to_datetime(d[c].replace("", pd.NA))
    # Deduplicate rows that appear across both overlapping archive extracts for the same notice start.
    d = d.drop_duplicates(subset=["notam_number", "ll2_net_utc", "start_utc"])
    d = d[(d.start_utc <= d.ll2_net_utc) & (d.ll2_net_utc <= d.end_utc)].copy()  # primary notices
    d["launch"] = d.ll2_net_utc.dt.strftime("%Y-%m-%d").map(NAMES)
    assert d.launch.notna().all(), d[d.launch.isna()]
    # Express cancellation and printed end times in minutes relative to scheduled liftoff (NET).
    m = lambda x: (x - d.ll2_net_utc).dt.total_seconds() / 60
    d["cancel_min_after_net"] = m(d.cancel_utc)
    d["printed_end_min_after_net"] = m(d.end_utc)
    d["window_hours"] = (d.end_utc - d.start_utc).dt.total_seconds() / 3600
    return d


def main():
    """Aggregate primary notice timing by launch, write summary CSV, and save log-scale timing plot."""
    d = load()
    rows = []
    for (name, net), g in d.groupby(["launch", "ll2_net_utc"]):
        canc = g[g.status == "Cancelled"]
        rows.append(dict(launch=name, net_utc=net, primary_notices=len(g), cancelled=len(canc),
                         expired=int((g.status == "Expired").sum()),
                         outcome="cancelled early" if len(canc) > 0 else "expired (never cancelled)",
                         earliest_cancel_min=canc.cancel_min_after_net.min() if len(canc) else np.nan,
                         latest_cancel_min=canc.cancel_min_after_net.max() if len(canc) else np.nan,
                         printed_end_min=g.printed_end_min_after_net.max(),
                         published_window_hours=round(g.window_hours.max(), 1)))
    s = pd.DataFrame(rows).sort_values("net_utc").reset_index(drop=True)
    s["earliest_cancel_min"] = s.earliest_cancel_min.round(1)
    s["latest_cancel_min"] = s.latest_cancel_min.round(1)
    s["printed_end_min"] = s.printed_end_min.round(0)
    s["cancel_as_share_of_printed_end"] = (s.earliest_cancel_min / s.printed_end_min).round(3)
    s.to_csv(HERE / "all_launch_timing_summary.csv", index=False)

    c = s[s.outcome == "cancelled early"]
    print("launches:", len(s), "| cancelled early:", len(c), "| expired:", int((s.outcome != "cancelled early").sum()))
    print("cancel minutes after NET (earliest primary): median %.1f, min %.1f, max %.1f" %
          (c.earliest_cancel_min.median(), c.earliest_cancel_min.min(), c.earliest_cancel_min.max()))
    print("within 12 min:", int((c.earliest_cancel_min <= 12).sum()), "of", len(c))
    print("printed end, minutes after NET (all launches): median %.0f, min %.0f, max %.0f" %
          (s.printed_end_min.median(), s.printed_end_min.min(), s.printed_end_min.max()))
    print("cancel as share of printed end (cancelled launches): median %.3f" % c.cancel_as_share_of_printed_end.median())
    print(s[["launch", "outcome", "earliest_cancel_min", "printed_end_min"]].to_string(index=False))

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8, 8.5))
    # Plot log-scale elapsed minutes from NET so early cancellations and multi-hour printed ends fit together.
    y = np.arange(len(s))[::-1]
    for yi, r in zip(y, s.itertuples()):
        ax.plot([1, r.printed_end_min], [yi, yi], color="0.85", lw=3, zorder=1)
        ax.scatter(r.printed_end_min, yi, marker="s", s=28, facecolor="white", edgecolor="0.35", zorder=3)
        if r.outcome == "cancelled early":
            ax.scatter(r.earliest_cancel_min, yi, color="tab:red", s=34, zorder=4)
    ax.set_yticks(y)
    ax.set_yticklabels([f"{r.launch} ({r.net_utc:%b %d})" for r in s.itertuples()], fontsize=8)
    ax.set_xscale("log")
    ax.set_xlabel("Minutes after scheduled liftoff (log scale)")
    ax.set_title("Primary FAA notice timing, 23 Vandenberg launches (Los Angeles region)", fontsize=10)
    ax.scatter([], [], color="tab:red", s=34, label="Notice cancelled (earliest primary)")
    ax.scatter([], [], marker="s", s=28, facecolor="white", edgecolor="0.35", label="Printed end of notice")
    ax.legend(fontsize=8, loc="upper center", bbox_to_anchor=(0.5, -0.07), ncol=2, frameon=False)
    ax.grid(axis="x", alpha=0.3)
    fig.text(0.01, 0.005, "Launches with only a printed end were never cancelled. Cancel time is not verified release time.",
             fontsize=7)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(HERE / "all_launch_timing.png", dpi=150)
    print("wrote all_launch_timing_summary.csv and all_launch_timing.png")


if __name__ == "__main__":
    main()
