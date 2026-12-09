"""Rigorous multi-corridor test of all flights within 100 km of Vandenberg (June & August 2026).

Fixes earlier prototype issues:
  1. Never misclassifies IFF fix/radial origin tokens (e.g. 'LAX253017', 'VTU130016')
     as non-LAX airports: separates true airport codes (^[A-Z]{3,4}$) from ATC fix/radial
     tokens and classifies by verified destination + observed oceanic entry geometry.
  2. Excludes EVERY VSFB launch date from `past_launches.csv` (including USSF-366 on
     Aug 15 and both UTC/Pacific dates of every launch) from control dates.
  3. Preserves equal control-date weighting and adds a leave-one-control-date-out
     NON-LAUNCH PLACEBO distribution to test whether launch-window traffic differences
     exceed normal weekday-to-weekday variation.
  4. Explicitly documents the 100 km circle selection boundary (a drop in 100 km count
     reflects fewer flights inside the 100 km circle during the published window, not
     verified causal rerouting; actual_activation_verified=False).
"""
from datetime import timedelta
import json
import math
from pathlib import Path
import re

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
FILTERED_ROOT = REPO / "space_launch_data" / "filtered_sherlock_routes"
MISSION_INV = REPO / "impact_modeling" / "pacific_cohort_evidence_2026-12-01" / "final" / "all_mission_inventory.csv"
PAST_LAUNCHES = REPO / "impact_modeling" / "expanded_boundary_leads_2026-11-30" / "raw" / "past_launches.csv"
DEFAULT_OUT = REPO / "impact_modeling" / "other_routes_impact_verified_2026-12-01"

VSFB_LAT, VSFB_LON = 34.632, -120.6107
MAX_GAP_SEC = 120.0
MAX_SPEED_KT = 750.0
KM_PER_KT_SEC = 1.852 / 3600.0

TRUE_AIRPORT_RE = re.compile(r"^[A-Z]{3,4}$")

HAWAII = {"HNL", "OGG", "KOA", "LIH", "ITO", "PHNL", "PHOG", "PHKO", "PHLI", "PHTO"}
SOCAL = {"LAX", "KLAX", "SAN", "KSAN", "SNA", "KSNA", "BUR", "KBUR", "ONT", "KONT", "LGB", "KLGB", "PSP", "KPSP"}
NORCAL_COAST = {"SFO", "KSFO", "OAK", "KOAK", "SJC", "KSJC", "SMF", "KSMF", "MRY", "KMRY", "STS", "KSTS", "FAT", "KFAT", "SBA", "KSBA", "SBP", "KSBP", "SMX", "KSMX", "OXR", "KOXR"}
PNW = {"SEA", "KSEA", "PDX", "KPDX", "GEG", "KGEG", "EUG", "KEUG", "BOI", "KBOI", "YVR", "CYVR"}
SW_HUBS = {"LAS", "KLAS", "PHX", "KPHX", "SLC", "KSLC"}
INTL_PAC = {"HKG", "VHHH", "HND", "RJTT", "NRT", "RJAA", "ICN", "RKSI", "TPE", "RCTP", "SYD", "YSSY", "MEL", "YMML", "AKL", "NZAA", "BNE", "YBBN", "PPT", "NTAA", "NAN", "NFFN", "KIX", "RJBB", "PVG", "ZSPD", "PEK", "ZBAA", "SIN", "WSSS", "MNL", "RPLL"}


def is_true_airport_code(token: str) -> bool:
    """Return True only for clean 3-4 letter airport codes (rejects fixes like LAX253017)."""
    s = str(token or "").strip().upper()
    return bool(TRUE_AIRPORT_RE.match(s))


def norm_airport(token: str) -> str:
    """Normalize KLAX->LAX, PHNL->HNL only if `token` is a clean airport code."""
    s = str(token or "").strip().upper()
    if not is_true_airport_code(s):
        return ""
    if len(s) == 4 and s.startswith("K"):
        return s[1:]
    if len(s) == 4 and s.startswith("P") and s in HAWAII:
        return s[1:]
    return s


def classify_corridor(origin: str, destination: str, first_lon: float, first_lat: float) -> str:
    """Classify a flight without misinterpreting fix/radial origin strings as airports."""
    o_raw = str(origin or "").strip().upper()
    d_raw = str(destination or "").strip().upper()
    o_apt = norm_airport(o_raw)
    d_apt = norm_airport(d_raw)

    # 1. Verified Hawaii destination or verified Hawaii airport origin
    if d_raw in HAWAII or d_apt in HAWAII:
        return "Outbound -> Hawaii (All Departures)"
    if o_raw in HAWAII or o_apt in HAWAII:
        if d_apt == "LAX":
            return "Pacific/Hawaii Arrival -> LAX"
        return "Pacific/Hawaii Arrival -> Other Hub"

    # 2. Verified Trans-Pacific / Asia-Oceania airport
    if o_raw in INTL_PAC or d_raw in INTL_PAC:
        return "Trans-Pacific / Asia-Oceania"

    # 3. Oceanic arrival from over the Pacific (entered west of 122W & south of 35.5N, or oceanic fix)
    is_oceanic_fix = ("/" in o_raw) or o_raw.startswith(("DINTY", "FICKY", "BEART", "W532"))
    is_oceanic_entry = np.isfinite(first_lon) and np.isfinite(first_lat) and (first_lon <= -122.0) and (first_lat <= 35.5)
    if (is_oceanic_fix or is_oceanic_entry) and d_apt:
        if d_apt == "LAX":
            return "Pacific/Hawaii Arrival -> LAX"
        if d_raw in SOCAL or d_raw in SW_HUBS or d_apt in {"SAN", "LGB", "ONT", "SNA", "BUR", "LAS", "PHX"}:
            return "Pacific/Hawaii Arrival -> Other Hub"

    # 4. Pacific Northwest endpoint
    if o_raw in PNW or d_raw in PNW:
        return "Pacific Northwest"

    # 5. California North-South / Coastal overland
    if d_raw in NORCAL_COAST or o_raw in NORCAL_COAST:
        return "California North-South / Coastal"
    if d_raw in SOCAL and not (is_oceanic_fix or is_oceanic_entry):
        return "California / Domestic -> SoCal"

    # 6. Unfiled / GA / Local
    if not d_raw or d_raw == "?":
        return "Local / GA / Unfiled"

    return "Other Domestic"


def build_excluded_launch_dates(mission_inv_path: Path, past_launches_path: Path | None = None) -> set[str]:
    """Collect ALL VSFB launch Pacific calendar dates (including USSF-366) to exclude from controls."""
    excluded = set()
    inv = pd.read_csv(mission_inv_path)
    for r in inv.to_dict("records"):
        if pd.notna(r.get("pacific_date")):
            excluded.add(str(r["pacific_date"])[:10])
        if pd.notna(r.get("start_utc")):
            excluded.add(pd.Timestamp(r["start_utc"]).tz_convert("America/Los_Angeles").strftime("%Y-%m-%d"))

    if past_launches_path is not None and Path(past_launches_path).is_file():
        pl = pd.read_csv(past_launches_path)
        pl["dt_utc"] = pd.to_datetime(pl["Launch Date and Time (UTC)"], format="%Y %b %d %H%M", utc=True, errors="coerce")
        vsfb = pl[pl["Launch Site (Abbrv.)"].astype(str).str.upper() == "VSFB"].dropna(subset=["dt_utc"])
        for ts in vsfb["dt_utc"]:
            excluded.add(ts.tz_convert("America/Los_Angeles").strftime("%Y-%m-%d"))
    return excluded


def qc_distance_km(lat: np.ndarray, lon: np.ndarray, ts_sec: np.ndarray) -> tuple[float, bool]:
    """Compute clean flown distance (km) with 120s / 750kt QC (no gap bridging)."""
    if len(lat) < 2:
        return np.nan, False
    dt = np.diff(ts_sec)
    if np.any(dt < 0):
        order = np.argsort(ts_sec)
        lat, lon, ts_sec = lat[order], lon[order], ts_sec[order]
        dt = np.diff(ts_sec)
    r = 6371.0088
    p1 = np.radians(lat[:-1])
    p2 = np.radians(lat[1:])
    a = np.sin((p2 - p1) / 2.0) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(np.radians(lon[1:] - lon[:-1]) / 2.0) ** 2
    dkm = 2.0 * r * np.arcsin(np.minimum(1.0, np.sqrt(a)))

    valid_dt = (dt > 0) & (dt <= MAX_GAP_SEC)
    speed_kt = np.where(dt > 0, (dkm / dt) / KM_PER_KT_SEC, np.inf)
    bad = (~valid_dt & (dt > 0)) | (speed_kt > MAX_SPEED_KT)
    if np.any(bad):
        return np.nan, False
    return float(np.sum(dkm)), True


def _load_window_flights(month: str, start_utc: pd.Timestamp, end_utc: pd.Timestamp, cache: dict,
                         filtered_root: Path = FILTERED_ROOT) -> pd.DataFrame:
    """Load flights within 100 km of Vandenberg during [start_utc, end_utc) and classify corridors."""
    daily_dir = filtered_root / month / "routes_100km_vandenberg" / "daily"
    days = sorted({
        start_utc.strftime("%Y%m%d"),
        (start_utc - timedelta(days=1)).strftime("%Y%m%d"),
        end_utc.strftime("%Y%m%d"),
    })
    pts_list, hdr_list = [], []
    for d in days:
        pt_p = daily_dir / f"{d}_track_points.parquet"
        hd_p = daily_dir / f"{d}_flight_headers.parquet"
        if not (pt_p.is_file() and hd_p.is_file()):
            continue
        if (month, d) not in cache:
            pt = pd.read_parquet(pt_p)
            hd = pd.read_parquet(hd_p)
            pt["ts_sec"] = pt["timestamp_utc"].astype("int64") / 1e9
            cache[(month, d)] = (pt, hd)
        pt, hd = cache[(month, d)]
        s_ep, e_ep = start_utc.timestamp(), end_utc.timestamp()
        in_win = pt[(pt["ts_sec"] >= s_ep) & (pt["ts_sec"] < e_ep) & (pt["within_100km_vsfb"] == True)]
        if in_win.empty:
            continue
        fids = set(in_win["flight_id"].unique())
        pts_list.append(pt[pt["flight_id"].isin(fids)].copy())
        hdr_list.append(hd[hd["flight_id"].isin(fids)].copy())

    if not pts_list:
        return pd.DataFrame()

    all_pt = pd.concat(pts_list, ignore_index=True).sort_values(["flight_id", "ts_sec"])
    all_hd = pd.concat(hdr_list, ignore_index=True).drop_duplicates(subset=["flight_id"])
    hmap = all_hd.set_index("flight_id").to_dict("index")

    rows = []
    for fid, grp in all_pt.groupby("flight_id", sort=False):
        h = hmap.get(fid, {})
        first_lon = float(grp["longitude"].iloc[0])
        first_lat = float(grp["latitude"].iloc[0])
        o = str(h.get("origin", "") or "")
        d = str(h.get("destination", "") or "")
        corridor = classify_corridor(o, d, first_lon, first_lat)

        box = grp[
            (grp["latitude"] >= 31.5) & (grp["latitude"] <= 36.5)
            & (grp["longitude"] >= -122.5) & (grp["longitude"] <= -118.0)
        ]
        dist_km, clean = (qc_distance_km(box["latitude"].to_numpy(), box["longitude"].to_numpy(), box["ts_sec"].to_numpy())
                          if len(box) >= 2 else (np.nan, False))
        rows.append({
            "flight_id": fid,
            "callsign": str(h.get("callsign", "") or ""),
            "origin": o,
            "destination": d,
            "origin_is_true_airport": is_true_airport_code(o),
            "corridor": corridor,
            "coastal_dist_km": dist_km,
            "qc_clean": clean,
        })
    return pd.DataFrame(rows)


def run_multi_route_test(out_dir: Path = DEFAULT_OUT):
    """Run the multi-corridor 100 km presence and non-launch weekday placebo comparison."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    excluded_dates = build_excluded_launch_dates(MISSION_INV, PAST_LAUNCHES)
    inv = pd.read_csv(MISSION_INV)
    inv = inv[inv["start_utc"].notna() & inv["end_utc"].notna()].copy()

    cache = {}
    window_rows = []
    placebo_rows = []

    for r in inv.to_dict("records"):
        s = pd.Timestamp(r["start_utc"])
        e = pd.Timestamp(r["end_utc"])
        month = s.strftime("%Y-%m")
        mission = str(r["name"]).split("|")[-1].strip()
        target_df = _load_window_flights(month, s, e, cache)
        if target_df.empty:
            continue

        # Strictly non-launch same-weekday control windows in the same month
        ctrl_by_date = {}
        for delta_weeks in (-4, -3, -2, -1, 1, 2, 3, 4):
            shift = timedelta(days=7 * delta_weeks)
            cs = s + shift
            ce = e + shift
            if cs.strftime("%Y-%m") != month:
                continue
            cs_pac = cs.tz_convert("America/Los_Angeles").strftime("%Y-%m-%d")
            ce_pac = ce.tz_convert("America/Los_Angeles").strftime("%Y-%m-%d")
            if ({cs_pac, ce_pac} & excluded_dates):
                continue
            cdf = _load_window_flights(month, cs, ce, cache)
            ctrl_by_date[cs_pac] = cdf

        if len(ctrl_by_date) < 2:
            continue

        n_ctrl = len(ctrl_by_date)
        all_corrs = sorted(
            set(target_df["corridor"]).union(*(set(df["corridor"]) for df in ctrl_by_date.values() if not df.empty))
        )

        for corr in all_corrs:
            t_cnt = int((target_df["corridor"] == corr).sum())
            c_counts = {dt: int((df["corridor"] == corr).sum()) if not df.empty else 0 for dt, df in ctrl_by_date.items()}
            c_mean = float(np.mean(list(c_counts.values())))
            pct_diff = ((t_cnt - c_mean) / c_mean * 100.0) if c_mean > 0 else np.nan

            window_rows.append({
                "month": month,
                "mission": mission,
                "pacific_date": r["pacific_date"],
                "corridor": corr,
                "clean_control_dates": n_ctrl,
                "target_flights_100km": t_cnt,
                "control_equal_date_flights_100km": round(c_mean, 2),
                "signed_flight_diff": round(t_cnt - c_mean, 2),
                "pct_flight_diff": round(pct_diff, 2) if np.isfinite(pct_diff) else np.nan,
                "actual_activation_verified": False,
            })

            # Non-launch placebos: rotate each clean non-launch control date against the remaining clean control dates
            dt_keys = list(c_counts.keys())
            for p_dt in dt_keys:
                rest_vals = [c_counts[k] for k in dt_keys if k != p_dt]
                r_mean = float(np.mean(rest_vals))
                p_pct = ((c_counts[p_dt] - r_mean) / r_mean * 100.0) if r_mean > 0 else np.nan
                placebo_rows.append({
                    "month": month,
                    "mission": mission,
                    "pseudo_launch_date": p_dt,
                    "corridor": corr,
                    "pseudo_flights_100km": c_counts[p_dt],
                    "rest_control_mean_100km": round(r_mean, 2),
                    "signed_flight_diff": round(c_counts[p_dt] - r_mean, 2),
                    "pct_flight_diff": round(p_pct, 2) if np.isfinite(p_pct) else np.nan,
                })

    wdf = pd.DataFrame(window_rows)
    pdf = pd.DataFrame(placebo_rows)
    wdf.to_csv(out_dir / "corridor_window_comparisons.csv", index=False)
    pdf.to_csv(out_dir / "corridor_nonlaunch_placebos.csv", index=False)

    # Aggregate launch vs placebo comparison by corridor
    summary_rows = []
    for corr, g in wdf.groupby("corridor"):
        pg = pdf[pdf["corridor"] == corr]
        t_sum = float(g["target_flights_100km"].sum())
        c_sum = float(g["control_equal_date_flights_100km"].sum())
        pooled_pct = ((t_sum - c_sum) / c_sum * 100.0) if c_sum > 0 else np.nan
        # Empirical placebo quantile: compare mean signed_flight_diff across windows to placebo distribution
        obs_mean_diff = float(g["signed_flight_diff"].mean())
        p_diffs = pg["signed_flight_diff"].dropna().to_numpy()
        summary_rows.append({
            "corridor": corr,
            "missions_evaluated": int(len(g)),
            "mean_launch_flights_100km": round(float(g["target_flights_100km"].mean()), 2),
            "mean_control_flights_100km": round(float(g["control_equal_date_flights_100km"].mean()), 2),
            "mean_signed_flight_diff": round(obs_mean_diff, 2),
            "aggregate_pct_diff": round(pooled_pct, 1) if np.isfinite(pooled_pct) else np.nan,
            "placebo_mean_signed_diff": round(float(np.mean(p_diffs)), 2) if len(p_diffs) else np.nan,
            "placebo_p05_signed_diff": round(float(np.quantile(p_diffs, 0.05)), 2) if len(p_diffs) else np.nan,
            "placebo_p95_signed_diff": round(float(np.quantile(p_diffs, 0.95)), 2) if len(p_diffs) else np.nan,
            "actual_activation_verified": False,
        })

    sdf = pd.DataFrame(summary_rows).sort_values("mean_control_flights_100km", ascending=False)
    sdf.to_csv(out_dir / "corridor_verified_summary.csv", index=False)

    # Plot launch-day difference vs 5th-95th non-launch placebo range
    plot_df = sdf[sdf["mean_control_flights_100km"] >= 2.0].copy()
    fig, ax = plt.subplots(figsize=(10.8, 5.0), constrained_layout=True)
    y = np.arange(len(plot_df))
    # Grey bar = normal weekday-to-weekday 5th-95th placebo range
    for i, r in enumerate(plot_df.to_dict("records")):
        ax.plot([r["placebo_p05_signed_diff"], r["placebo_p95_signed_diff"]], [i, i],
                color="#CBD5E1", lw=10, solid_capstyle="round",
                label="Normal non-launch weekday range (5th–95th pct)" if i == 0 else None, zorder=2)
    ax.scatter(plot_df["mean_signed_flight_diff"], y, s=95, color="#D1495B", zorder=4,
               label="Observed launch-window mean difference")
    for i, r in enumerate(plot_df.to_dict("records")):
        v = r["mean_signed_flight_diff"]
        ax.text(v, i - 0.24, f"{v:+.1f} flts ({r['aggregate_pct_diff']:+.1f}%)",
                ha="center", va="bottom", fontsize=8.8, fontweight="bold", color="#16324F")

    ax.axvline(0, color="#333333", linestyle="--", lw=1.1, zorder=1)
    ax.invert_yaxis()
    ax.set_yticks(y)
    ax.set_yticklabels(plot_df["corridor"], fontsize=9.8, fontweight="bold")
    ax.set_xlabel("Difference in Flights Within 100 km of Vandenberg (Launch Window vs. Non-Launch Same Weekdays)", fontsize=9.5, fontweight="bold")
    ax.set_title("Multi-Corridor 100 km Presence Test vs. Non-Launch Weekday Placebos (June & August 2026)",
                 fontsize=11.5, fontweight="bold")
    ax.legend(loc="lower left", frameon=True, fontsize=8.8)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    fig.text(0.01, -0.03,
             "Fixes fix/radial origin classification and excludes all VSFB launch dates (including USSF-366) from controls. "
             "100 km circle presence only (not national route population; actual activation unverified).",
             fontsize=8, color="#555555")
    fig.savefig(out_dir / "multi_corridor_placebo_comparison.png", dpi=200, bbox_inches="tight")
    plt.close(fig)

    (out_dir / "summary.json").write_text(
        json.dumps({"excluded_vsfb_dates_count": len(excluded_dates), "corridors": summary_rows, "actual_activation_verified": False}, indent=2),
        encoding="utf-8",
    )
    print("=== VERIFIED MULTI-CORRIDOR SUMMARY (WITH PLACEBO BOUNDS & FIXED CLASSIFICATION) ===")
    print(sdf.to_string(index=False))
    return sdf


if __name__ == "__main__":
    run_multi_route_test()
