"""Export all flights crossing within 100 km of Vandenberg for a full month (matching July's filter).

Uses July's exact reference point (34.632, -120.6107) and 100.0 km radius from
filtered_sherlock_routes/2026-07/routes_100km_d2b8620ee0d5/route_filter_report.json.
For every flight that passes within 100 km of Vandenberg, exports its West Coast
track points (28N-42N, -128W to -114W) and flight header metadata to daily
Parquet files plus monthly selected_flights.csv, selected_routes.csv, and a
single downloadable ZIP archive.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
import math
from pathlib import Path
import subprocess
import zipfile

import pandas as pd

REPO = Path(__file__).resolve().parent.parent
SHERLOCK_ROOT = REPO / "space_launch_data" / "sherlock_months"
OUT_ROOT = REPO / "space_launch_data" / "filtered_sherlock_routes"

# Exact July filter parameters (from route_filter_report.json)
VSFB_LAT = 34.632
VSFB_LON = -120.6107
RADIUS_KM = 100.0

# Tight bounding box for 100 km radius check
NEAR_MIN_LAT, NEAR_MAX_LAT = 33.6, 35.6
NEAR_MIN_LON, NEAR_MAX_LON = -121.8, -119.4

# West Coast / coastal Pacific retention box for qualifying flights
WC_MIN_LAT, WC_MAX_LAT = 28.0, 42.0
WC_MIN_LON, WC_MAX_LON = -128.0, -114.0


def _haversine_km(lat1, lon1, lat2, lon2):
    """Return great-circle surface distance in kilometers between two latitude/longitude points."""
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def _process_day(task):
    """Low-memory two-pass per-day extractor (<50 MB RAM per worker)."""
    day_str, gz_path, daily_dir = task
    pt_out = daily_dir / f"{day_str}_track_points.parquet"
    hdr_out = daily_dir / f"{day_str}_flight_headers.parquet"
    if pt_out.is_file() and hdr_out.is_file():
        hdr_df = pd.read_parquet(hdr_out)
        n_pts = int(hdr_df["n_pts_west_coast"].sum()) if "n_pts_west_coast" in hdr_df.columns else 0
        return day_str, len(hdr_df), n_pts, hdr_df.to_dict("records")

    # Pass 1: find ONLY flight_ids that enter 100 km of Vandenberg + their headers (<5 MB RAM)
    headers = {}
    near_min_dist = {}
    near_counts = {}

    proc = subprocess.Popen(
        ["gzip", "-dc", str(gz_path)],
        stdout=subprocess.PIPE,
        text=True,
        errors="replace",
        bufsize=1 << 18,
    )
    try:
        for line in proc.stdout:
            if not line:
                continue
            c0 = line[0]
            if c0 == "2":
                parts = line.split(",", 13)
                if len(parts) >= 12:
                    fk = parts[2]
                    if fk and fk not in headers:
                        headers[fk] = (parts[7].strip(), parts[9].strip(), parts[10].strip(), parts[11].strip())
            elif c0 == "3":
                parts = line.split(",", 12)
                if len(parts) < 11:
                    continue
                try:
                    lat = float(parts[9])
                    lon = float(parts[10])
                except ValueError:
                    continue
                if NEAR_MIN_LAT <= lat <= NEAR_MAX_LAT and NEAR_MIN_LON <= lon <= NEAR_MAX_LON:
                    dist = _haversine_km(VSFB_LAT, VSFB_LON, lat, lon)
                    if dist <= RADIUS_KM:
                        fk = parts[2]
                        prev = near_min_dist.get(fk)
                        if prev is None or dist < prev:
                            near_min_dist[fk] = dist
                        near_counts[fk] = near_counts.get(fk, 0) + 1
    finally:
        proc.stdout.close()
        proc.wait()

    qualifying = set(near_min_dist.keys())
    if not qualifying:
        return day_str, 0, 0, []

    # Prune headers immediately to qualifying flights only
    headers = {fk: headers[fk] for fk in qualifying if fk in headers}

    # Pass 2: collect West Coast track points ONLY for qualifying flights (<40 MB RAM)
    pt_rows = []
    wc_counts = {}
    first_cs = {}
    proc2 = subprocess.Popen(
        ["gzip", "-dc", str(gz_path)],
        stdout=subprocess.PIPE,
        text=True,
        errors="replace",
        bufsize=1 << 18,
    )
    try:
        for line in proc2.stdout:
            if not line or line[0] != "3":
                continue
            parts = line.split(",", 18)
            if len(parts) < 18:
                continue
            fk = parts[2]
            if fk not in qualifying:
                continue
            try:
                lat = float(parts[9])
                lon = float(parts[10])
            except ValueError:
                continue
            if not (WC_MIN_LAT <= lat <= WC_MAX_LAT and WC_MIN_LON <= lon <= WC_MAX_LON):
                continue
            try:
                t = float(parts[1])
            except ValueError:
                continue
            cs = parts[7].strip()
            if fk not in first_cs and cs:
                first_cs[fk] = cs
            in_100 = (
                NEAR_MIN_LAT <= lat <= NEAR_MAX_LAT
                and NEAR_MIN_LON <= lon <= NEAR_MAX_LON
                and _haversine_km(VSFB_LAT, VSFB_LON, lat, lon) <= RADIUS_KM
            )
            pt_rows.append((t, fk, cs, lat, lon, parts[11].strip(), parts[16].strip(), parts[17].strip(), in_100))
            wc_counts[fk] = wc_counts.get(fk, 0) + 1
    finally:
        proc2.stdout.close()
        proc2.wait()

    hdr_rows = []
    for fk in sorted(qualifying):
        h = headers.get(fk, ("", "", "", ""))
        cs = h[0] or first_cs.get(fk, "")
        hdr_rows.append({
            "day": day_str,
            "flight_id": fk,
            "callsign": cs,
            "aircraft_type": h[1],
            "origin": h[2],
            "destination": h[3],
            "min_dist_vsfb_km": round(near_min_dist[fk], 2),
            "n_pts_within_100km": near_counts[fk],
            "n_pts_west_coast": wc_counts.get(fk, 0),
            "source_file": gz_path.name,
        })

    pt_df = pd.DataFrame(
        pt_rows,
        columns=["rec_time_epoch", "flight_id", "callsign", "latitude", "longitude", "altitude_fl", "ground_speed_kt", "heading_deg", "within_100km_vsfb"],
    )
    pt_df["timestamp_utc"] = pd.to_datetime(pt_df["rec_time_epoch"], unit="s", utc=True)
    pt_df = pt_df.drop(columns=["rec_time_epoch"])
    for col in ("altitude_fl", "ground_speed_kt", "heading_deg"):
        pt_df[col] = pd.to_numeric(pt_df[col], errors="coerce")

    hdr_df = pd.DataFrame(hdr_rows)
    pt_df.to_parquet(pt_out, index=False)
    hdr_df.to_parquet(hdr_out, index=False)
    return day_str, len(hdr_df), len(pt_df), hdr_rows


def export_month(month: str, workers: int) -> Path:
    """Extract 100 km Vandenberg-crossing flights and West Coast points for a month into Parquet and ZIP."""
    raw_root = SHERLOCK_ROOT / month / "raw"
    out_dir = OUT_ROOT / month / "routes_100km_vandenberg"
    daily_dir = out_dir / "daily"
    daily_dir.mkdir(parents=True, exist_ok=True)

    tasks = []
    for day_dir in sorted(raw_root.iterdir()):
        if not day_dir.is_dir():
            continue
        ext = day_dir / "IFF" / "extracted"
        if not ext.is_dir():
            continue
        gzs = sorted(ext.glob("*.csv.gz"))
        if gzs:
            tasks.append((day_dir.name, gzs[0], daily_dir))

    print(f"[{month}] Exporting 100 km Vandenberg tracks across {len(tasks)} raw IFF days ({workers} workers)...", flush=True)
    all_headers = []
    total_pts = 0
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_process_day, t) for t in tasks]
        for fut in as_completed(futs):
            day_str, n_flt, n_pts, hrows = fut.result()
            all_headers.extend(hrows)
            total_pts += n_pts
            print(f"  [{month}] {day_str}: {n_flt:,} flights, {n_pts:,} West Coast track points", flush=True)

    flights_df = pd.DataFrame(all_headers).sort_values(["day", "flight_id"]).reset_index(drop=True)
    flights_df.to_csv(out_dir / "selected_flights.csv", index=False)

    routes_df = (
        flights_df.groupby(["origin", "destination"], dropna=False)
        .agg(flights=("flight_id", "count"), days=("day", "nunique"))
        .reset_index()
        .sort_values("flights", ascending=False)
    )
    routes_df.to_csv(out_dir / "selected_routes.csv", index=False)

    report = {
        "month": month,
        "region": {"center_lat": VSFB_LAT, "center_lon": VSFB_LON, "radius_km": RADIUS_KM},
        "west_coast_retention_box": {"min_lat": WC_MIN_LAT, "max_lat": WC_MAX_LAT, "min_lon": WC_MIN_LON, "max_lon": WC_MAX_LON},
        "days_processed": len(tasks),
        "total_qualifying_flights": int(len(flights_df)),
        "total_west_coast_track_points": int(total_pts),
        "matches_july_spatial_filter": True,
    }
    (out_dir / "filter_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    # Package as a single clean ZIP archive for easy Drive sharing/download
    zip_path = OUT_ROOT / month / f"routes_100km_vandenberg_{month}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(out_dir.rglob("*")):
            if f.is_file():
                zf.write(f, arcname=str(f.relative_to(out_dir)))
    print(f"[{month}] DONE: {len(flights_df):,} flights, {total_pts:,} track points -> {zip_path} ({zip_path.stat().st_size / 1e6:.1f} MB)", flush=True)
    return zip_path


def main():
    """Parse CLI arguments and export 100 km Vandenberg monthly tracks for requested months."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--months", nargs="+", default=["2026-06", "2026-08"])
    parser.add_argument("--workers", type=int, default=12)
    args = parser.parse_args()
    for m in args.months:
        export_month(m, args.workers)


if __name__ == "__main__":
    main()
