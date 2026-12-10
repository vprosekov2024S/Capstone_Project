#!/usr/bin/env python3
"""Build draft restriction-window inputs for filter_sherlock_windows.py from the July ZLA FAA archive notices.

Reads notams_2026-07_ZLA.csv, faa_notam_vertices.csv (this folder). Writes:
  window_inputs/restriction_windows_published.geojson
      one feature per notice: polygon + printed start/end (time_basis "published_notam").
  window_inputs/restriction_windows_cancelled_SENSITIVITY.geojson
      same polygons, end = FAA cancel time, only where the notice was cancelled after it started.
      time_basis is "cancelled_notam_sensitivity": NOT one of the categories the filter accepts today, and a
      cancel time is not a verified release time. Use only for a labelled sensitivity run once the team agrees
      on how the filter should treat it.

geometry_verified and times_verified are written as FALSE: only a reviewer can attest them (the filter needs
--allow-unverified-windows for provisional runs). No comparison windows are produced.
Vertical limits: every notice prints SFC-UNL, so all_altitudes is true. Los Angeles region (ZLA) only.
"""
import json
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "window_inputs"


def iso(s):
    """Format a timestamp string as explicit UTC ISO-8601 ('YYYY-MM-DDTHH:MM:SSZ')."""
    return pd.Timestamp(s).strftime("%Y-%m-%dT%H:%M:%SZ")


def main():
    """Build unverified GeoJSON window collections for published and cancel-truncated sensitivity notices."""
    n = pd.read_csv(HERE / "notams_2026-07_ZLA.csv", dtype=str, keep_default_na=False)
    v = pd.read_csv(HERE / "faa_notam_vertices.csv").sort_values(["notam_number", "order"])
    pub, canc = [], []
    for r in n.itertuples():
        pts = v[v.notam_number == r.notam_number]
        ring = [[round(x, 6), round(y, 6)] for x, y in zip(pts.lon, pts.lat)]
        # Ensure GeoJSON polygon rings are explicitly closed by repeating the first vertex.
        if ring[0] != ring[-1]:
            ring.append(ring[0])
        geom = {"type": "Polygon", "coordinates": [ring]}
        # Keep geometry_verified/times_verified False so downstream filtering requires explicit review or override.
        base = dict(kind="restriction", notam_number=r.notam_number, mission=r.mission, area=r.area,
                    attempt_role=r.attempt_role, status=r.status,
                    source=f"FAA NOTAM Search archive, {r.facility} {r.notam_number}, retrieved from {r.archive_search_date_utc} search",
                    geometry_verified=False, times_verified=False, altitude_reference="unknown",
                    lower_ft=None, upper_ft=None, all_altitudes=True)
        pub.append({"type": "Feature", "geometry": geom, "properties": dict(
            base, window_id=f"{r.notam_number}-published", start_utc=iso(r.start_utc), end_utc=iso(r.end_utc),
            time_basis="published_notam")})
        # Exclude notices cancelled before their printed start to avoid zero/negative-duration intervals.
        if r.cancel_utc and pd.Timestamp(r.cancel_utc) > pd.Timestamp(r.start_utc):
            canc.append({"type": "Feature", "geometry": geom, "properties": dict(
                base, window_id=f"{r.notam_number}-cancelled", start_utc=iso(r.start_utc), end_utc=iso(r.cancel_utc),
                time_basis="cancelled_notam_sensitivity")})
    OUT.mkdir(exist_ok=True)
    for name, feats in (("restriction_windows_published.geojson", pub),
                        ("restriction_windows_cancelled_SENSITIVITY.geojson", canc)):
        (OUT / name).write_text(json.dumps({"type": "FeatureCollection", "features": feats}, indent=1), encoding="utf-8")
    print("published windows:", len(pub), "| cancelled-truncated windows:", len(canc))
    h = lambda f: sum((pd.Timestamp(x["properties"]["end_utc"]) - pd.Timestamp(x["properties"]["start_utc"])).total_seconds() for x in f) / 3600
    print("total window hours: published %.1f, cancelled %.1f" % (h(pub), h(canc)))


if __name__ == "__main__":
    main()
