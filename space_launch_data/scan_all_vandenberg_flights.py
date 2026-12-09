"""Fast parallel scanner for ALL flights near Vandenberg during June & August 2026 launch windows.

Streams raw national Sherlock IFF .csv.gz files (all routes: commercial, cargo,
international, private/GA) for every June & August mission with a published FAA
planning window, without filtering to LAX-Hawaii only.

Outputs (in fresh --out directory):
  - all_flights_near_vandenberg.csv (every distinct flight within 100 km of VSFB
    or inside a recovered published launch polygon during the published window)
  - corridor_summary.csv (breakdown by route category & mission)
  - summary.json (provenance & aggregate counts; actual_activation_verified=False)
"""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import timedelta
import json
import math
from pathlib import Path
import subprocess

import pandas as pd
from shapely.geometry import Point, shape

REPO = Path(__file__).resolve().parent.parent
SHERLOCK_ROOT = REPO / "space_launch_data" / "sherlock_months"
MISSION_INV = REPO / "impact_modeling" / "pacific_cohort_evidence_2026-12-01" / "final" / "all_mission_inventory.csv"
AUG_POLYS = REPO / "impact_modeling" / "pacific_five_case_validation_2026-11-30" / "restriction_recovery" / "parsed_daily" / "published_component_blocks.geojson"
DEFAULT_OUT = REPO / "impact_modeling" / "all_vandenberg_flights_jun_aug_2026-12-01"

VSFB_LAT, VSFB_LON = 34.7420, -120.5724
RADIUS_KM = 100.0
# Fast pre-filter bounding box covering 100 km around VSFB + offshore Area A/B coastal polygons
MIN_LAT, MAX_LAT = 31.0, 36.0
MIN_LON, MAX_LON = -122.5, -119.0

HAWAII_CODES = {"HNL", "OGG", "KOA", "LIH", "ITO", "PHNL", "PHOG", "PHKO", "PHLI", "PHTO"}
SOCAL_CODES = {"LAX", "KLAX", "SAN", "KSAN", "SNA", "KSNA", "BUR", "KBUR", "ONT", "KONT", "LGB", "KLGB", "PSP", "KPSP"}
NORCAL_CODES = {"SFO", "KSFO", "OAK", "KOAK", "SJC", "KSJC", "SMF", "KSMF", "MRY", "KMRY", "STS", "KSTS", "FAT", "KFAT", "SBA", "KSBA", "SBP", "KSBP", "SMX", "KSMX", "OXR", "KOXR"}
PNW_CODES = {"SEA", "KSEA", "PDX", "KPDX", "GEG", "KGEG", "EUG", "KEUG", "BOI", "KBOI", "YVR", "CYVR"}
INTL_PACIFIC = {"HKG", "VHHH", "HND", "RJTT", "NRT", "RJAA", "ICN", "RKSI", "TPE", "RCTP", "SYD", "YSSY", "MEL", "YMML", "AKL", "NZAA", "BNE", "YBBN", "PPT", "NTAA", "NAN", "NFFN", "KIX", "RJBB", "PVG", "ZSPD", "PEK", "ZBAA", "SIN", "WSSS", "MNL", "RPLL"}


def _haversine_km(lat1, lon1, lat2, lon2):
    """Return great-circle surface distance in kilometers between two latitude/longitude points."""
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def _find_iff_gz(day_str: str) -> Path | None:
    """Locate the extracted raw national IFF .csv.gz archive for a YYYYMMDD date string."""
    month = f"{day_str[:4]}-{day_str[4:6]}"
    base = SHERLOCK_ROOT / month / "raw" / day_str / "IFF" / "extracted"
    if not base.is_dir():
        return None
    matches = sorted(base.glob("*.csv.gz"))
    return matches[0] if matches else None


def _scan_one_file(task):
    """Stream one IFF .csv.gz file and collect flight matches within 100 km or recovered launch polygons."""
    gz_path, windows, poly_specs = task
    polys = [(ps["label"], ps["start_ep"], ps["end_ep"], shape(ps["geom"])) for ps in poly_specs]
    min_ep = min(w["start_ep"] for w in windows)
    max_ep = max(w["end_ep"] for w in windows)

    headers = {}  # fltKey -> (callsign, acType, orig, dest)
    # (event_id, fltKey) -> stats dict
    hits = {}

    proc = subprocess.Popen(["gzip", "-dc", str(gz_path)], stdout=subprocess.PIPE, text=True, errors="replace", bufsize=1 << 20)
    try:
        for line in proc.stdout:
            if not line:
                continue
            c0 = line[0]
            if c0 == "2":
                parts = line.split(",")
                if len(parts) >= 12:
                    fk = parts[2]
                    if fk and fk not in headers:
                        headers[fk] = (parts[7].strip(), parts[9].strip(), parts[10].strip(), parts[11].strip())
            elif c0 == "3":
                parts = line.split(",")
                if len(parts) < 12:
                    continue
                try:
                    t = float(parts[1])
                except ValueError:
                    continue
                if t < min_ep or t >= max_ep:
                    continue
                try:
                    lat = float(parts[9])
                    lon = float(parts[10])
                except ValueError:
                    continue
                if not (MIN_LAT <= lat <= MAX_LAT and MIN_LON <= lon <= MAX_LON):
                    continue
                dist_km = _haversine_km(VSFB_LAT, VSFB_LON, lat, lon)
                fk = parts[2]
                cs = parts[7].strip()
                in_100 = dist_km <= RADIUS_KM

                for w in windows:
                    if not (w["start_ep"] <= t < w["end_ep"]):
                        continue
                    poly_hit = False
                    poly_lbl = ""
                    for plbl, ps, pe, pgeom in polys:
                        if ps <= t < pe and pgeom.contains(Point(lon, lat)):
                            poly_hit = True
                            poly_lbl = plbl
                            break
                    if not (in_100 or poly_hit):
                        continue
                    key = (w["event_id"], fk)
                    rec = hits.get(key)
                    if rec is None:
                        hits[key] = {
                            "event_id": w["event_id"],
                            "mission": w["mission"],
                            "pacific_date": w["pacific_date"],
                            "month": w["pacific_date"][:7],
                            "flt_key": fk,
                            "callsign": cs,
                            "min_dist_vsfb_km": round(dist_km, 2),
                            "within_100km_vsfb": in_100,
                            "inside_recovered_polygon": poly_hit,
                            "polygon_label": poly_lbl,
                            "n_pts_near": 1,
                            "first_utc_ep": t,
                            "last_utc_ep": t,
                            "source_file": gz_path.name,
                        }
                    else:
                        rec["n_pts_near"] += 1
                        if dist_km < rec["min_dist_vsfb_km"]:
                            rec["min_dist_vsfb_km"] = round(dist_km, 2)
                        if in_100:
                            rec["within_100km_vsfb"] = True
                        if poly_hit:
                            rec["inside_recovered_polygon"] = True
                            if poly_lbl:
                                rec["polygon_label"] = poly_lbl
                        if t < rec["first_utc_ep"]:
                            rec["first_utc_ep"] = t
                        if t > rec["last_utc_ep"]:
                            rec["last_utc_ep"] = t
    finally:
        proc.stdout.close()
        proc.wait()

    rows = []
    for rec in hits.values():
        h = headers.get(rec["flt_key"])
        if h:
            cs, ac, orig, dest = h
            if cs and not rec["callsign"]:
                rec["callsign"] = cs
            rec["aircraft_type"] = ac
            rec["origin"] = orig
            rec["destination"] = dest
        else:
            rec["aircraft_type"] = ""
            rec["origin"] = ""
            rec["destination"] = ""
        rows.append(rec)
    return gz_path.name, rows


def _classify_flight(row) -> str:
    """Assign a broad geographic corridor label from a flight's origin and destination codes."""
    o = str(row.get("origin", "")).upper().strip()
    d = str(row.get("destination", "")).upper().strip()
    if o in HAWAII_CODES or d in HAWAII_CODES:
        if o in {"LAX", "KLAX"} or d in {"LAX", "KLAX"}:
            return "LAX-Hawaii"
        return "Other Mainland-Hawaii"
    if o in INTL_PACIFIC or d in INTL_PACIFIC:
        return "Trans-Pacific / Asia-Oceania"
    # Inbound oceanic waypoints (e.g. DINTY, VTU, 33.8/-125.2) going to LAX/ONT/LAS/PHX are Pacific/Hawaii arrivals
    if ("/" in o or o.startswith("DINTY") or o.startswith("FICKY") or o.startswith("BEART")) and d:
        return "Pacific Oceanic Arrival (unparsed origin)"
    if (o in SOCAL_CODES and d in NORCAL_CODES) or (o in NORCAL_CODES and d in SOCAL_CODES):
        return "California North-South"
    if o in PNW_CODES or d in PNW_CODES:
        return "Pacific Northwest"
    if not o or not d or o == "?" or d == "?":
        return "Unfiled / Local / GA"
    return "Other Domestic / Regional"


def main():
    """Scan June/August raw IFF archives across published launch planning windows and write corridor summaries."""
    parser = argparse.ArgumentParser(description="Scan ALL June/August flights near Vandenberg during launch windows.")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--workers", type=int, default=12)
    args = parser.parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    inv = pd.read_csv(MISSION_INV)
    inv = inv[inv["start_utc"].notna() & inv["end_utc"].notna()].copy()

    # Load recovered August coastal polygons if available
    poly_specs = []
    if AUG_POLYS.is_file():
        gj = json.loads(AUG_POLYS.read_text(encoding="utf-8"))
        for feat in gj.get("features", []):
            p = feat.get("properties", {})
            geom = feat.get("geometry")
            if not geom or not p.get("start_utc") or not p.get("end_utc"):
                continue
            g = shape(geom)
            if g.bounds[3] < 28.0:  # skip remote South Pacific component
                continue
            poly_specs.append({
                "label": f"{p.get('notice_id', '')} {p.get('area_label', '')}".strip(),
                "start_ep": pd.Timestamp(p["start_utc"]).timestamp(),
                "end_ep": pd.Timestamp(p["end_utc"]).timestamp(),
                "geom": geom,
            })

    # Map each needed IFF day file -> list of launch windows overlapping it
    file_tasks = {}
    for r in inv.to_dict("records"):
        s = pd.Timestamp(r["start_utc"])
        e = pd.Timestamp(r["end_utc"])
        w = {
            "event_id": r["event_id"],
            "mission": str(r["name"]).split("|")[-1].strip(),
            "pacific_date": str(r["pacific_date"]),
            "start_ep": s.timestamp(),
            "end_ep": e.timestamp(),
        }
        day_candidates = {
            s.strftime("%Y%m%d"),
            (s - timedelta(days=1)).strftime("%Y%m%d"),
            e.strftime("%Y%m%d"),
        }
        for d in sorted(day_candidates):
            gz = _find_iff_gz(d)
            if gz is not None:
                file_tasks.setdefault(gz, []).append(w)

    tasks = [(gz, ws, poly_specs) for gz, ws in sorted(file_tasks.items())]
    print(f"Scanning {len(tasks)} raw national IFF .csv.gz files across {len(inv)} June/August launch windows ({args.workers} workers)...")

    all_rows = []
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(_scan_one_file, t) for t in tasks]
        for fut in as_completed(futs):
            fname, rows = fut.result()
            all_rows.extend(rows)
            print(f"  done {fname}: {len(rows)} flight-window matches", flush=True)

    df = pd.DataFrame(all_rows)
    if not df.empty:
        # Deduplicate flights that appear across day boundary files
        df = (
            df.sort_values("min_dist_vsfb_km")
            .drop_duplicates(subset=["event_id", "flt_key", "callsign"])
            .reset_index(drop=True)
        )
        df["route"] = df["origin"].fillna("") + "-" + df["destination"].fillna("")
        df["corridor"] = df.apply(_classify_flight, axis=1)
        df["first_utc"] = pd.to_datetime(df["first_utc_ep"], unit="s", utc=True).astype(str)
        df["last_utc"] = pd.to_datetime(df["last_utc_ep"], unit="s", utc=True).astype(str)
        df = df.drop(columns=["first_utc_ep", "last_utc_ep"])

    df.to_csv(out_dir / "all_flights_near_vandenberg.csv", index=False)

    corr_summary = (
        df.groupby(["month", "corridor"])
        .agg(
            flight_window_records=("flt_key", "count"),
            within_100km=("within_100km_vsfb", "sum"),
            inside_recovered_aug_polygon=("inside_recovered_polygon", "sum"),
        )
        .reset_index()
        if not df.empty
        else pd.DataFrame()
    )
    corr_summary.to_csv(out_dir / "corridor_summary.csv", index=False)

    summary = {
        "missions_scanned": int(len(inv)),
        "raw_iff_files_scanned": int(len(tasks)),
        "total_flight_window_records": int(len(df)),
        "by_corridor": df["corridor"].value_counts().to_dict() if not df.empty else {},
        "by_month": df["month"].value_counts().to_dict() if not df.empty else {},
        "inside_recovered_aug_polygon_by_corridor": df[df["inside_recovered_polygon"]]["corridor"].value_counts().to_dict() if not df.empty else {},
        "actual_activation_verified": False,
        "note": "Published FAA planning-window screen across all U.S. flights in raw Sherlock IFF files; published validity does not establish actual airspace closure.",
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\n=== SUMMARY ===")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
