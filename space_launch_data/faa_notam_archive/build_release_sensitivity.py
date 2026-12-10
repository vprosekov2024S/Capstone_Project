#!/usr/bin/env python3
"""Sensitivity of restriction exposure to the assumed release time.

Same notices, areas and defaults as build_exposure_table.load(). For each launch, exposure is recomputed with every
notice ending at min(printed end, scheduled liftoff NET + k minutes) for k in 0, 30, 60, 120, and compared with the
printed window and with the FAA cancel time. NET is the Launch Library scheduled liftoff, not a verified liftoff, and
neither k nor the cancel time is a verified release: this shows how much the conclusion depends on the assumption.
Writes release_sensitivity_by_launch.csv and release_sensitivity_summary.csv.
"""
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from build_exposure_table import load  # noqa: E402

OFFSETS = (0, 30, 60, 120)


def compute(d):
    """Recompute per-launch km^2-hour exposure truncated at NET + k minutes for each k in OFFSETS."""
    d = d.copy()
    for k in OFFSETS:
        # Cap each notice at min(printed end, NET + k min); clamp negative durations if start > limit.
        lim = d.ll2_net_utc + pd.Timedelta(minutes=k)
        end = d.end_utc.where(d.end_utc < lim, lim)
        d[f"h_{k}"] = ((end - d.start_utc).dt.total_seconds() / 3600).clip(lower=0)
        d[f"km2h_{k}"] = d.area_km2 * d[f"h_{k}"]
    cols = ["printed_km2h", "cancelled_km2h"] + [f"km2h_{k}" for k in OFFSETS]
    s = d.groupby(["launch", "ll2_net_utc"])[cols].sum().reset_index().sort_values("ll2_net_utc")
    # Express each assumed-release exposure as a share of the printed-window baseline.
    for c in cols[1:]:
        s[c.replace("km2h", "share") if c != "cancelled_km2h" else "share_cancelled"] = s[c] / s.printed_km2h
    return s


def main():
    """Run release-time sensitivity over loaded exposure notices and write launch/summary CSVs."""
    s = compute(load())
    shares = ["share_cancelled"] + [f"share_{k}" for k in OFFSETS]
    out = s.copy()
    for c in out.columns[2:]:
        out[c] = out[c].round(3 if c.startswith("share") else 0)
    out.to_csv(HERE / "release_sensitivity_by_launch.csv", index=False)
    label = {"share_cancelled": "to FAA cancel time", **{f"share_{k}": f"to NET + {k} min" for k in OFFSETS}}
    summ = pd.DataFrame([dict(end_assumption=label[c], median_share_of_printed=s[c].median(), min=s[c].min(), max=s[c].max())
                         for c in shares]).round(3)
    summ.to_csv(HERE / "release_sensitivity_summary.csv", index=False)
    print(summ.to_string(index=False))
    print("launches:", len(s))


if __name__ == "__main__":
    main()
