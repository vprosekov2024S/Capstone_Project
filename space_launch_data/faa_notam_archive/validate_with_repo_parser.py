#!/usr/bin/env python3
"""Run the repo's CARF parser on the original FAA archive notices.

Reads notams_2026-07_ZLA.csv, parses every notice with restriction_catalog.parse_carf,
checks that the parsed time block equals the catalog start/end, and writes:
  - faa_notam_polygons.csv   (one row per notice: area km2, vertex count, geometry id)
  - faa_notam_vertices.csv   (one row per polygon vertex)
  - faa_notam_polygons.png   (map of the distinct polygons)
Nothing here repairs or infers geometry: parser failures are reported, not fixed.
"""
import csv
import sys
from pathlib import Path

import pandas as pd
from pyproj import Geod

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from restriction_catalog import parse_carf  # noqa: E402

GEOD = Geod(ellps="WGS84")


def main():
    """Parse July ZLA notices with parse_carf, verify time blocks, and write polygon CSVs and map."""
    cat = pd.read_csv(HERE / "notams_2026-07_ZLA.csv", dtype=str, keep_default_na=False)
    rows, verts, failures = [], [], []
    geom_ids = {}
    for _, r in cat.iterrows():
        try:
            p = parse_carf(r.notice_text)
        except ValueError as exc:
            failures.append((r.notam_number, str(exc)))
            continue
        ring = p["geometry"]["coordinates"][0]
        # Canonicalize rounded coordinate ring to assign stable G01..Gnn geometry identifiers.
        key = tuple(round(x, 6) for pt in ring for x in pt)
        gid = geom_ids.setdefault(key, "G%02d" % (len(geom_ids) + 1))
        lons, lats = zip(*ring)
        # Convert WGS84 geodesic polygon area from square meters to square kilometers.
        area_km2 = abs(GEOD.polygon_area_perimeter(lons, lats)[0]) / 1e6
        blk = p["published_time_blocks"][-1]
        match = (blk["start_utc"][:16].replace("T", " ") == r.start_utc and
                 blk["end_utc"][:16].replace("T", " ") == r.end_utc)
        rows.append(dict(notam_number=r.notam_number, mission=r.mission, area=p["area"],
                         attempt_role=r.attempt_role, geometry_id=gid, vertices=len(ring) - 1,
                         area_km2=round(area_km2), parsed_block_matches_catalog=match,
                         duplicate_interval_tokens_removed=p["duplicate_interval_tokens_removed"]))
        # Exclude the repeated closing vertex when exporting ordered boundary vertices.
        for i, (lon, lat) in enumerate(ring[:-1]):
            verts.append(dict(notam_number=r.notam_number, geometry_id=gid, order=i, lon=lon, lat=lat))
    out = pd.DataFrame(rows)
    out.to_csv(HERE / "faa_notam_polygons.csv", index=False)
    pd.DataFrame(verts).to_csv(HERE / "faa_notam_vertices.csv", index=False)

    print("notices:", len(cat), "parsed:", len(out), "failed:", len(failures))
    for n, e in failures:
        print("  FAIL", n, e)
    print("time block == catalog start/end for all parsed:", bool(out.parsed_block_matches_catalog.all()))
    print("distinct polygons:", out.geometry_id.nunique())
    print(out.groupby(["geometry_id", "area"]).agg(notices=("notam_number", "count"),
          area_km2=("area_km2", "first"), vertices=("vertices", "first"),
          missions=("mission", lambda s: ", ".join(sorted(set(x.split()[1] for x in s))))).to_string())

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    vt = pd.DataFrame(verts)
    fig, ax = plt.subplots(figsize=(6, 8))
    colors = plt.get_cmap("tab10")
    for i, (gid, g) in enumerate(vt.groupby("geometry_id")):
        for _, gg in g.groupby("notam_number"):
            pts = gg.sort_values("order")
            break
        xs = list(pts.lon) + [pts.lon.iloc[0]]
        ys = list(pts.lat) + [pts.lat.iloc[0]]
        label = "%s (%s)" % (gid, ", ".join(sorted(set(out[out.geometry_id == gid].area))))
        ax.plot(xs, ys, color=colors(i % 10), lw=1.8, label=label)
        ax.fill(xs, ys, color=colors(i % 10), alpha=0.12)
    ax.plot([-120.61], [34.74], marker="*", color="k", ms=10, ls="")
    ax.annotate("Vandenberg SFB", (-120.61, 34.74), textcoords="offset points", xytext=(6, 4), fontsize=8)
    ax.set_xlabel("Longitude")
    ax.set_ylabel("Latitude")
    # Apply cos(lat) aspect correction near 33.9 deg N so map proportions are visually accurate.
    ax.set_aspect(1 / 0.83)
    ax.set_title("Distinct polygons in FAA ZLA launch notices, July 2026", fontsize=10)
    ax.legend(fontsize=8, loc="lower left")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(HERE / "faa_notam_polygons.png", dpi=150)
    print("wrote faa_notam_polygons.csv, faa_notam_vertices.csv, faa_notam_polygons.png")


if __name__ == "__main__":
    main()
