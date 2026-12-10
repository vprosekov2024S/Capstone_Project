#!/usr/bin/env python3
"""Compare FAA notice cancel times with scheduled liftoff and booster-landing timing.

Inputs (same folder):
  notams_2026-07_ZLA.csv            FAA archive notices (cancel_utc is when the FAA cancelled the NOTAM)
  ll2_launch_timelines_2026-07.csv  Launch Library 2 NET, landing type, and landing/MECO offsets

Output: release_estimate_comparison.csv (primary notices that were cancelled).

Reference ranges come from the sponsor's email (an estimate, not a source): the first hazard area is
released about 3-10 min after liftoff and the second about 10-20 min after (booster recovery launches).
Cancel time is NOT a verified release time, and LL2 NET is not a verified liftoff time.
"""
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
FIRST = (3, 10)    # minutes after liftoff, first hazard area (sponsor estimate)
SECOND = (10, 20)  # minutes after liftoff, second hazard area (sponsor estimate)


def main():
    """Compare July ZLA primary notice cancel times against LL2 landing offsets and sponsor estimate ranges."""
    n = pd.read_csv(HERE / "notams_2026-07_ZLA.csv", dtype=str, keep_default_na=False)
    t = pd.read_csv(HERE / "ll2_launch_timelines_2026-07.csv", dtype=str)
    t["net"] = pd.to_datetime(t.ll2_net_utc)
    for c in ("meco_s", "fairing_sep_s", "stage1_landing_s"):
        t[c] = t[c].astype(float)
    t["mission_key"] = t.mission
    # Match catalog mission labels (e.g. "STARLINK G17-46 26-39") to timeline names (e.g. "Starlink 17-46")
    def key(label):
        """Map an FAA NOTAM mission label to the canonical mission name in the LL2 timeline table."""
        l = label.upper()
        for m in t.mission:
            tail = m.upper().replace("STARLINK ", "G").replace("TRANSPORTER ", "TRANSPORTER ")
            if m.upper().startswith("STARLINK") and ("G" + m.split()[1]) in l:
                return m
            if m.upper().startswith("TRANSPORTER") and "TRANSPORTER 17" in l:
                return m
            if m.upper().startswith("SDA") and "SDA-T1TL-E" in l:
                return m
        return None
    n["mission_key"] = n.mission.map(key)
    assert n.mission_key.notna().all(), n[n.mission_key.isna()][["notam_number", "mission"]]
    chk = n.merge(t[["mission_key", "ll2_net_utc"]], on="mission_key", suffixes=("", "_tl"))
    assert (chk.ll2_net_utc == chk.ll2_net_utc_tl).all(), "catalog and timeline disagree on scheduled liftoff"
    d = n.merge(t.drop(columns=["ll2_net_utc", "mission"]), on="mission_key", how="left")
    # Restrict comparison to primary notices that were actually cancelled early.
    d = d[(d.attempt_role.str.startswith("primary")) & (d.cancel_utc != "")].copy()
    d["cancel"] = pd.to_datetime(d.cancel_utc)
    d["start"] = pd.to_datetime(d.start_utc)
    d["cancel_minus_net_min"] = ((d.cancel - d.net).dt.total_seconds() / 60).round(1)
    d["landing_min"] = (d.stage1_landing_s / 60).round(1)
    d["cancel_minus_landing_min"] = (d.cancel_minus_net_min - d.landing_min).round(1)
    d["end"] = pd.to_datetime(d.end_utc)
    d["minutes_before_published_end"] = ((d.end - d.cancel).dt.total_seconds() / 60).round(0)
    def within(row):
        """Check whether cancel_minus_net_min falls inside the sponsor's Area A (3-10m) or B (10-20m) estimate."""
        area = row.area
        if area == "A":
            lo, hi, which = FIRST[0], FIRST[1], "first-area range 3-10"
        elif area == "B":
            lo, hi, which = SECOND[0], SECOND[1], "second-area range 10-20"
        else:
            return "no area label"
        return "within " + which if lo <= row.cancel_minus_net_min <= hi else "outside " + which
    d["vs_sponsor_estimate"] = d.apply(within, axis=1)
    cols = ["mission_key", "notam_number", "area", "ll2_net_utc", "landing_type", "meco_s",
            "landing_min", "cancel_utc", "cancel_minus_net_min", "cancel_minus_landing_min",
            "minutes_before_published_end", "vs_sponsor_estimate"]
    out = d[cols].rename(columns={"mission_key": "launch", "meco_s": "meco_s_after_net",
                                  "landing_min": "booster_landing_min_after_net"})
    out.to_csv(HERE / "release_estimate_comparison.csv", index=False)
    print(out.to_string(index=False))
    print()
    print("Area A notices:", (out.area == "A").sum(), "| cancelled", out[out.area == "A"].cancel_minus_net_min.min(),
          "to", out[out.area == "A"].cancel_minus_net_min.max(), "min after NET")
    print("Area B notices:", (out.area == "B").sum(), "| cancelled", out[out.area == "B"].cancel_minus_net_min.min(),
          "to", out[out.area == "B"].cancel_minus_net_min.max(), "min after NET")
    print("Booster landing (all ASDS):", out.booster_landing_min_after_net.min(), "to",
          out.booster_landing_min_after_net.max(), "min after NET")
    print(out.vs_sponsor_estimate.value_counts().to_string())


if __name__ == "__main__":
    main()
