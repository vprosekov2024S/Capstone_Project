#!/usr/bin/env python3
"""Offshore (KZAK, Oakland Oceanic) launch notices for the Vandenberg June-August 2026 launches.

Reads kzak_offshore_raw_extract.csv (notices read from the FAA NOTAM Search archive on 2026-12-04; times are
MMDDHHMM UTC, year 2026) and the ZLA catalogs in this folder (for the Launch Library scheduled liftoff, NET).
Writes:
  notams_2026-06_08_KZAK_offshore.csv   one row per notice
  offshore_vs_zla_timing.csv            per launch: offshore vs Los Angeles primary cancel time (minutes after NET)

A "primary" notice is one whose printed window contains the NET. Cancel time = when the FAA cancelled the notice, not
a verified release time; NET is a scheduled liftoff, not verified. Only the KZAK search of each launch date was run
(no ZOA or other offshore facility except Transporter 17, see notams_2026-07-07_ZAK_transporter17.csv), and the
notice text and geometry were not retained here: look each notice up by number and date in the FAA archive.
"""
import re
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent


def t(s):
    """Parse an 'MMDDHHMM' 2026 UTC timestamp string into a Timestamp, or NaT when empty."""
    return pd.to_datetime("2026" + s, format="%Y%m%d%H%M") if isinstance(s, str) and s else pd.NaT


def key(mission):
    """Extract the canonical 'NN-NN' mission serial key from a CARF or catalog mission label."""
    m = re.search(r"G?(\d+-\d+)", mission)
    return m.group(1) if m else mission


def main():
    """Build the KZAK offshore notice catalog and compare offshore vs ZLA primary cancel timings."""
    raw = pd.read_csv(HERE / "kzak_offshore_raw_extract.csv", dtype=str, keep_default_na=False)
    z = pd.concat([pd.read_csv(HERE / "notams_2026-07_ZLA.csv", dtype=str, keep_default_na=False),
                   pd.read_csv(HERE / "notams_2026-06_08_ZLA_partial.csv", dtype=str, keep_default_na=False)])
    z["k"] = z.mission.map(key)
    net = pd.to_datetime(z.drop_duplicates("k").set_index("k").ll2_net_utc)

    d = raw.copy()
    d["facility"] = "ZAK"
    d["k"] = d.mission.map(key)
    d["ll2_net_utc"] = d.k.map(net)
    for c in ("issue", "start", "cancel", "end"):
        d[c] = d[c].map(t)
    d = d.rename(columns={"issue": "issue_utc", "start": "start_utc", "cancel": "cancel_utc", "end": "end_utc"})
    # Classify as primary only when scheduled NET falls inside the notice's [start_utc, end_utc] window.
    prim = (d.start_utc <= d.ll2_net_utc) & (d.ll2_net_utc <= d.end_utc)
    d["role"] = np.where(prim, "primary (window contains NET)", "other day / backup")
    d["cancel_minus_ll2_net_min"] = ((d.cancel_utc - d.ll2_net_utc).dt.total_seconds() / 60).round(1).where(prim)
    # Remove duplicate notice numbers returned across consecutive archive search dates.
    d = d.drop_duplicates("notam_number")
    out = d.copy()
    for c in ("issue_utc", "start_utc", "cancel_utc", "end_utc", "ll2_net_utc"):
        out[c] = out[c].dt.strftime("%Y-%m-%d %H:%M:%S")
    cols = ["notam_number", "facility", "mission", "ll2_net_utc", "area", "role", "status", "issue_utc", "start_utc",
            "cancel_utc", "end_utc", "cancel_minus_ll2_net_min", "archive_search_date_utc"]
    out.sort_values(["start_utc", "notam_number"])[cols].to_csv(HERE / "notams_2026-06_08_KZAK_offshore.csv", index=False)

    # Offshore vs Los Angeles primary cancel time, per launch.
    zz = z.copy()
    for c in ("ll2_net_utc", "start_utc", "cancel_utc", "end_utc"):
        zz[c] = pd.to_datetime(zz[c].replace("", pd.NA))
    zz = zz[(zz.start_utc <= zz.ll2_net_utc) & (zz.ll2_net_utc <= zz.end_utc)].drop_duplicates("notam_number")
    zz["m"] = (zz.cancel_utc - zz.ll2_net_utc).dt.total_seconds() / 60
    la = zz.groupby("k").m.min().round(1)
    la_out = zz.groupby("k").status.apply(lambda s: "cancelled" if (s == "Cancelled").any() else "expired")
    p = d[prim]
    rows = []
    for k, g in p.groupby("k"):
        c = g[g.status == "Cancelled"]
        rows.append(dict(launch_key=k, mission=g.mission.iloc[0], net_utc=g.ll2_net_utc.iloc[0],
                         offshore_primary_notices=len(g), offshore_areas="".join(sorted(set(g.area))),
                         offshore_cancelled=len(c), offshore_expired=int((g.status == "Expired").sum()),
                         offshore_earliest_cancel_min=round(c.cancel_minus_ll2_net_min.min(), 1) if len(c) else np.nan,
                         zla_outcome=la_out.get(k, ""), zla_earliest_cancel_min=la.get(k, np.nan) if la_out.get(k) == "cancelled" else np.nan))
    s = pd.DataFrame(rows).sort_values("net_utc")
    s["offshore_minus_zla_min"] = (s.offshore_earliest_cancel_min - s.zla_earliest_cancel_min).round(1)
    s.to_csv(HERE / "offshore_vs_zla_timing.csv", index=False)

    print("notices", len(out), "| primary", int(prim.sum()), "| launches with offshore primary:", s.launch_key.nunique())
    print("searched launch dates with no offshore notice: see faa_search_log.csv")
    print(s[["mission", "offshore_areas", "offshore_cancelled", "offshore_expired", "offshore_earliest_cancel_min",
             "zla_outcome", "zla_earliest_cancel_min", "offshore_minus_zla_min"]].to_string(index=False))


if __name__ == "__main__":
    main()
