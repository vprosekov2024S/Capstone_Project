#!/usr/bin/env python3
"""Restriction exposure per launch: printed window vs FAA cancel time (descriptive, not a flight-impact measure).

Exposure of a notice = polygon area (km2) x hours in force. For each launch's same-day notices (the notice window contains
the Launch Library scheduled liftoff NET, or starts within 6 hours after it, which covers Transporter 17 Area C) it is computed two ways:
  printed   = printed start -> printed end
  cancelled = printed start -> FAA cancel time (printed end if never cancelled; zero if cancelled before it started)
Notice sources (this folder): notams_2026-07_ZLA.csv, notams_2026-06_08_ZLA_partial.csv (Los Angeles region, polygons parsed
with the repo's restriction_catalog.parse_carf), notams_2026-07-07_ZAK_transporter17.csv (parsed) and
notams_2026-06_08_KZAK_offshore.csv (Starlink offshore Areas B and C; the notice text was not kept, so areas come from the
three recurring polygon shapes below, assigned by area letter and date).

Defaults: next-day backup notices are excluded; duplicate notices with identical geometry and printed window are counted
once (the later cancel time is kept, i.e. the larger exposure); overlapping polygons are NOT de-overlapped; every notice prints
SFC-UNL so no vertical weighting. A cancel time is when the FAA cancelled the notice, not a verified release time; NET is a
scheduled liftoff. Starlink 15-20's notices from foreign FIRs (NTTT, MMFR) and any KZAK notice missed by the sweep are absent.

Writes exposure_by_notice.csv, exposure_by_launch.csv and exposure_by_launch.png.
"""
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Geod

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from restriction_catalog import parse_carf  # noqa: E402

GEOD = Geod(ellps="WGS84")
NAMES = {  # UTC date of the Launch Library NET -> launch (same as all_launch_timing_summary.py)
    "2026-06-03": "Starlink 17-47", "2026-06-07": "Starlink 17-43", "2026-06-11": "Starlink 17-44",
    "2026-06-15": "Starlink 17-54", "2026-06-19": "NROL-179", "2026-06-21": "Starlink 17-28",
    "2026-06-25": "Starlink 17-45", "2026-06-28": "Starlink 17-40", "2026-07-02": "Starlink 17-46",
    "2026-07-07": "Transporter 17", "2026-07-11": "Starlink 17-48", "2026-07-14": "Starlink 15-14",
    "2026-07-16": "SDA T1TL-E", "2026-07-21": "Starlink 17-39", "2026-07-25": "Starlink 17-51",
    "2026-08-01": "Starlink 17-52", "2026-08-04": "Starlink 17-53", "2026-08-08": "Starlink 17-38",
    "2026-08-12": "Starlink 17-49", "2026-08-16": "USSF-366", "2026-08-19": "Starlink 17-50",
    "2026-08-22": "Starlink 15-20", "2026-08-26": "Starlink 15-22"}

# Offshore Starlink polygons as printed in the FAA notices (read on the FAA site; B changed shape from 2026-06-28).
OFFSHORE = {
    "B_early": "281300N1215100W 283900N1221900W 295000N1214500W 294900N1213500W 283900N1212500W",
    "B_late": "311500N1211200W 310900N1212700W 294800N1214500W 291300N1220100W 291300N1213700W",
    "C": "291300N1213100W 291300N1220300W 284900N1221400W 274000N1220600W 284200N1212500W"}


def dms(tok):
    """Parse a CARF DMS coordinate token (DDMMSS[NS]DDDMMSS[EW]) into (lon, lat) decimal degrees."""
    m = re.fullmatch(r"(\d{2})(\d{2})(\d{2})([NS])(\d{3})(\d{2})(\d{2})([EW])", tok)
    la = int(m[1]) + int(m[2]) / 60 + int(m[3]) / 3600
    lo = int(m[5]) + int(m[6]) / 60 + int(m[7]) / 3600
    return (-lo if m[8] == "W" else lo), (-la if m[4] == "S" else la)


def area_of(coords):
    """Compute geodesic polygon area in km^2 on WGS84 from an ordered (lon, lat) sequence."""
    lons, lats = zip(*coords)
    # pyproj returns signed area in m^2 depending on ring winding; divide by 1e6 for km^2.
    return abs(GEOD.polygon_area_perimeter(lons, lats)[0]) / 1e6


OFF_AREA = {k: area_of([dms(t) for t in v.split()]) for k, v in OFFSHORE.items()}


def load():
    """Load ZLA and offshore notices, retain same-day windows, deduplicate geometry/windows, and compute km^2-hours."""
    frames = []
    for f, fac in (("notams_2026-07_ZLA.csv", "ZLA"), ("notams_2026-06_08_ZLA_partial.csv", "ZLA"),
                   ("notams_2026-07-07_ZAK_transporter17.csv", "ZAK")):
        d = pd.read_csv(HERE / f, dtype=str, keep_default_na=False)
        d["area_km2"] = [area_of(parse_carf(t)["geometry"]["coordinates"][0]) for t in d.notice_text]
        d["geom"] = [tuple(round(x, 5) for pt in parse_carf(t)["geometry"]["coordinates"][0] for x in pt) for t in d.notice_text]
        d["region"] = "Los Angeles (ZLA)" if fac == "ZLA" else "offshore (ZAK)"
        frames.append(d[["notam_number", "region", "area", "ll2_net_utc", "status", "start_utc", "cancel_utc", "end_utc",
                         "area_km2", "geom"]])
    o = pd.read_csv(HERE / "notams_2026-06_08_KZAK_offshore.csv", dtype=str, keep_default_na=False)
    o = o[o.mission != ""]
    # Offshore Area B changed shape starting 2026-06-28; Area C retained a single shape.
    key = np.where(o.area == "C", "C", np.where(pd.to_datetime(o.start_utc, format="mixed") < pd.Timestamp("2026-06-28"), "B_early", "B_late"))
    o["area_km2"] = [OFF_AREA[k] for k in key]
    o["geom"] = list(key)
    o["region"] = "offshore (ZAK)"
    frames.append(o[["notam_number", "region", "area", "ll2_net_utc", "status", "start_utc", "cancel_utc", "end_utc",
                     "area_km2", "geom"]])
    d = pd.concat(frames, ignore_index=True)
    for c in ("ll2_net_utc", "start_utc", "cancel_utc", "end_utc"):
        d[c] = pd.to_datetime(d[c].replace("", pd.NA), format="mixed")
    d["area_km2"] = d.area_km2.astype(float)
    d["launch"] = d.ll2_net_utc.dt.strftime("%Y-%m-%d").map(NAMES)
    assert d.launch.notna().all(), d[d.launch.isna()]
    # Include primary notices spanning NET plus downrange windows starting within 6 h after NET.
    lead_h = (d.start_utc - d.ll2_net_utc).dt.total_seconds() / 3600
    same_day = ((d.start_utc <= d.ll2_net_utc) & (d.ll2_net_utc <= d.end_utc)) | ((lead_h > 0) & (lead_h <= 6))
    d = d[same_day].copy()
    d["printed_h"] = (d.end_utc - d.start_utc).dt.total_seconds() / 3600
    # Clamp negative cancelled durations to zero when a notice was cancelled prior to its start_utc.
    eff_end = d.end_utc.where(d.cancel_utc.isna(), np.minimum(d.cancel_utc, d.end_utc))
    d["cancelled_h"] = ((eff_end - d.start_utc).dt.total_seconds() / 3600).clip(lower=0)
    # Duplicates: same launch, polygon and printed window -> one notice (keep the later cancel time).
    d = d.sort_values("cancelled_h", ascending=False)
    d = d.drop_duplicates(subset=["launch", "region", "geom", "start_utc", "end_utc"], keep="first")
    d["printed_km2h"] = d.area_km2 * d.printed_h
    d["cancelled_km2h"] = d.area_km2 * d.cancelled_h
    return d.sort_values(["ll2_net_utc", "region", "area"]).reset_index(drop=True)


def main():
    """Write notice-level and launch-level exposure CSVs and plot printed vs cancelled exposure."""
    d = load()
    cols = ["launch", "ll2_net_utc", "region", "area", "notam_number", "status", "start_utc", "cancel_utc", "end_utc",
            "area_km2", "printed_h", "cancelled_h", "printed_km2h", "cancelled_km2h"]
    out = d[cols].copy()
    for c in ("area_km2", "printed_km2h", "cancelled_km2h"):
        out[c] = out[c].round(0)
    out["printed_h"] = out.printed_h.round(2)
    out["cancelled_h"] = out.cancelled_h.round(2)
    out.to_csv(HERE / "exposure_by_notice.csv", index=False)

    rows = []
    for (launch, net), g in d.groupby(["launch", "ll2_net_utc"]):
        la, of = g[g.region.str.startswith("Los")], g[g.region.str.startswith("off")]
        r = dict(launch=launch, net_utc=net, notices=len(g), offshore_notices=len(of),
                 la_printed=la.printed_km2h.sum(), la_cancelled=la.cancelled_km2h.sum(),
                 off_printed=of.printed_km2h.sum(), off_cancelled=of.cancelled_km2h.sum())
        r["total_printed"] = r["la_printed"] + r["off_printed"]
        r["total_cancelled"] = r["la_cancelled"] + r["off_cancelled"]
        r["cancelled_share_total"] = r["total_cancelled"] / r["total_printed"]
        r["cancelled_share_la_only"] = r["la_cancelled"] / r["la_printed"] if r["la_printed"] else np.nan
        rows.append(r)
    s = pd.DataFrame(rows).sort_values("net_utc").reset_index(drop=True)
    num = [c for c in s.columns if c.startswith(("la_", "off_", "total_"))]
    s[num] = s[num].round(0)
    s["cancelled_share_total"] = s.cancelled_share_total.round(3)
    s["cancelled_share_la_only"] = s.cancelled_share_la_only.round(3)
    s.to_csv(HERE / "exposure_by_launch.csv", index=False)

    can = s[s.total_cancelled < s.total_printed]
    print("launches:", len(s), "| with an offshore notice:", int((s.offshore_notices > 0).sum()),
          "| with any cancelled-early notice:", len(can))
    print("polygon areas km2:", {k: round(v) for k, v in OFF_AREA.items()})
    print("cancelled exposure as share of printed (all 23): median %.3f, min %.3f, max %.3f" %
          (s.cancelled_share_total.median(), s.cancelled_share_total.min(), s.cancelled_share_total.max()))
    print("  launches cancelled early only: median %.3f" % can.cancelled_share_total.median())
    print("  Los Angeles only (cancelled early): median %.3f" % can.cancelled_share_la_only.median())
    tot = s[["la_printed", "la_cancelled", "off_printed", "off_cancelled"]].sum()
    print("totals km2*h:", {k: int(v) for k, v in tot.items()})
    print("offshore share of printed exposure (launches with offshore): %.2f" %
          (s.off_printed.sum() / (s.la_printed.sum() + s.off_printed.sum())))
    print(s[["launch", "notices", "offshore_notices", "total_printed", "total_cancelled", "cancelled_share_total"]].to_string(index=False))

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8, 8.5))
    y = np.arange(len(s))[::-1]
    for yi, r in zip(y, s.itertuples()):
        ax.plot([r.total_cancelled, r.total_printed], [yi, yi], color="0.8", lw=3, zorder=1)
        ax.scatter(r.total_printed, yi, marker="s", s=28, facecolor="white", edgecolor="0.35", zorder=3)
        ax.scatter(max(r.total_cancelled, 1), yi, color="tab:red", s=34, zorder=4)
    ax.set_yticks(y)
    ax.set_yticklabels([f"{r.launch} ({r.net_utc:%b %d})" for r in s.itertuples()], fontsize=8)
    ax.set_xscale("log")
    ax.set_xlabel("Restriction exposure, km$^2$ x hours (log scale)")
    ax.set_title("Same-day FAA restriction exposure: printed window vs cancel time, 23 launches", fontsize=10)
    ax.scatter([], [], marker="s", s=28, facecolor="white", edgecolor="0.35", label="Printed window")
    ax.scatter([], [], color="tab:red", s=34, label="To FAA cancel time (printed end if never cancelled)")
    ax.legend(fontsize=8, loc="upper center", bbox_to_anchor=(0.5, -0.07), ncol=2, frameon=False)
    ax.grid(axis="x", alpha=0.3)
    fig.text(0.01, 0.005, "Area x time in force; not a flight count. Cancel time is not a verified release time. Overlap not removed.",
             fontsize=7)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(HERE / "exposure_by_launch.png", dpi=150)
    print("wrote exposure_by_notice.csv, exposure_by_launch.csv, exposure_by_launch.png")


if __name__ == "__main__":
    main()
