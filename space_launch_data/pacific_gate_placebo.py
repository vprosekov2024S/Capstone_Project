"""121W offshore gate-crossing latitude shift and placebo/permutation tests.

Uses the canonical 223-record June/August LAX-Hawaii cohort (case_member_evidence.csv
and all_fixed_control_dates.csv) with zero geographic pre-selection bias.
Preserves all fixed control-date slots, equal control-date weighting, and all
scientific-approval flags (actual_activation_verified=False).

Tests across all complete fixed cases (target + all 3 fixed control dates measurable):
  1. Signed 121W crossing latitude shift (deg & km) vs equal-date-weighted controls
  2. Absolute 121W lateral deviation (km) vs leave-one-control-date-out placebos
  3. Stratified permutation distribution (randomly assigning which of the 4 matched
     dates is 'launch' within each mission) + mission-block bootstrap ranges
"""
import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from memo_common import fresh_output, is_true, manifest, read_table, require_columns, write_json

KM_PER_DEG_LAT = 111.32
REQUIRED_MEMBER_COLS = [
    "case_id", "event_id", "window_id", "role", "Origin", "Dest",
    "measurement_candidate_usable", "coastal_segment_measurable", "distance_km",
    "start_longitude", "start_latitude", "end_longitude", "end_latitude",
]
REQUIRED_SLOT_COLS = ["case_id", "control_window_id", "control_pacific_date"]


def extract_gate_latitudes(members: pd.DataFrame) -> pd.DataFrame:
    """Attach offshore_121w_lat and airport_75km_lat from canonical segment endpoints."""
    require_columns(members, REQUIRED_MEMBER_COLS, "case_member_evidence")
    df = members.copy()
    df["measurable"] = df["coastal_segment_measurable"].map(is_true) & df["measurement_candidate_usable"].map(is_true)
    for col in ("distance_km", "start_longitude", "start_latitude", "end_longitude", "end_latitude"):
        df[col] = pd.to_numeric(df[col], errors="coerce")

    is_outbound = df["Origin"].astype(str).str.upper().eq("LAX")
    is_inbound = df["Dest"].astype(str).str.upper().eq("LAX")
    if not (is_outbound | is_inbound).all():
        raise ValueError("Every LAX-Hawaii cohort member must have LAX as Origin or Dest")

    df["offshore_121w_lat"] = np.where(is_outbound, df["end_latitude"], df["start_latitude"])
    df["offshore_121w_lon"] = np.where(is_outbound, df["end_longitude"], df["start_longitude"])
    df["airport_gate_lat"] = np.where(is_outbound, df["start_latitude"], df["end_latitude"])
    df["direction"] = np.where(is_outbound, "outbound_LAX_to_HI", "inbound_HI_to_LAX")
    return df


def compute_case_gate_comparisons(members: pd.DataFrame, slots: pd.DataFrame,
                                  case_evidence: pd.DataFrame | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Compute equal-date-weighted 121W latitude shifts and non-launch control placebos.

    Never drops a missing fixed control-date slot: a case is complete ONLY if
    its canonical case status is endpoint_review_required or exploratory_segment_comparison
    (when case_evidence is supplied) AND the target plus ALL fixed control dates
    in `slots` have measurable coastal segments.
    """
    require_columns(slots, REQUIRED_SLOT_COLS, "all_fixed_control_dates")
    eligible_ids = None
    status_by_case = {}
    if case_evidence is not None:
        require_columns(case_evidence, ["case_id", "status"], "all_primary_case_evidence")
        status_by_case = dict(zip(case_evidence["case_id"], case_evidence["status"]))
        eligible_ids = {
            cid for cid, st in status_by_case.items()
            if st in ("endpoint_review_required", "exploratory_segment_comparison")
        }
    df = extract_gate_latitudes(members)

    case_rows = []
    placebo_rows = []

    slots_by_case = {cid: grp for cid, grp in slots.groupby("case_id", sort=False)}
    for cid, grp in df.groupby("case_id", sort=False):
        case_slots = slots_by_case.get(cid)
        if case_slots is None or case_slots.empty:
            continue
        req_window_ids = list(case_slots["control_window_id"].unique())
        n_req_dates = len(req_window_ids)
        if eligible_ids is not None and cid not in eligible_ids:
            case_rows.append(dict(
                case_id=cid,
                event_id=grp["event_id"].iloc[0],
                status=status_by_case.get(cid, "ineligible_case_status"),
                required_control_dates=n_req_dates,
                measurable_control_dates=0,
                complete=False,
            ))
            continue

        t_rows = grp[(grp["role"] == "target") & grp["measurable"] & df.loc[grp.index, "offshore_121w_lat"].notna()]
        c_rows = grp[(grp["role"] == "control") & grp["measurable"] & df.loc[grp.index, "offshore_121w_lat"].notna()]

        if t_rows.empty:
            case_rows.append(dict(case_id=cid, event_id=grp["event_id"].iloc[0], status="target_segment_missing",
                                  required_control_dates=n_req_dates, measurable_control_dates=0, complete=False))
            continue

        # Average within each control window_id first -> equal weight per control date!
        c_by_win = (
            c_rows[c_rows["window_id"].isin(req_window_ids)]
            .groupby("window_id")
            .agg(
                lat_121w=("offshore_121w_lat", "mean"),
                dist_km=("distance_km", "mean"),
                n_peers=("offshore_121w_lat", "count"),
            )
        )
        n_meas_dates = len(c_by_win)
        if n_meas_dates < n_req_dates:
            case_rows.append(dict(case_id=cid, event_id=grp["event_id"].iloc[0], status="missing_control_date_segment",
                                  required_control_dates=n_req_dates, measurable_control_dates=n_meas_dates, complete=False))
            continue

        t_lat = float(t_rows["offshore_121w_lat"].mean())
        t_dist = float(t_rows["distance_km"].mean())
        c_lat_mean = float(c_by_win["lat_121w"].mean())
        c_dist_mean = float(c_by_win["dist_km"].mean())
        signed_lat_deg = t_lat - c_lat_mean
        signed_lat_km = signed_lat_deg * KM_PER_DEG_LAT
        abs_lat_km = abs(signed_lat_km)
        # Descriptive raw distance diff (unscreened for 10km gate; labeled explicitly!)
        raw_dist_diff_km = t_dist - c_dist_mean

        case_rows.append(dict(
            case_id=cid,
            event_id=grp["event_id"].iloc[0],
            direction=t_rows["direction"].iloc[0],
            Origin=t_rows["Origin"].iloc[0],
            Dest=t_rows["Dest"].iloc[0],
            status="complete_fixed_dates",
            required_control_dates=n_req_dates,
            measurable_control_dates=n_meas_dates,
            complete=True,
            target_121w_lat=t_lat,
            control_equal_date_121w_lat=c_lat_mean,
            signed_121w_shift_deg=signed_lat_deg,
            signed_121w_shift_km=signed_lat_km,
            abs_121w_shift_km=abs_lat_km,
            target_coastal_dist_km=t_dist,
            control_equal_date_dist_km=c_dist_mean,
            unscreened_dist_diff_km=raw_dist_diff_km,
            actual_activation_verified=False,
            causal_effect_estimated=False,
        ))

        # Leave-one-control-date-out placebos (pure non-launch vs remaining non-launch dates!)
        win_list = list(c_by_win.index)
        if len(win_list) >= 2:
            for pseudo_w in win_list:
                rest = c_by_win.loc[[w for w in win_list if w != pseudo_w]]
                p_lat = float(c_by_win.loc[pseudo_w, "lat_121w"])
                r_lat = float(rest["lat_121w"].mean())
                p_dist = float(c_by_win.loc[pseudo_w, "dist_km"])
                r_dist = float(rest["dist_km"].mean())
                s_km = (p_lat - r_lat) * KM_PER_DEG_LAT
                placebo_rows.append(dict(
                    case_id=cid,
                    event_id=grp["event_id"].iloc[0],
                    pseudo_launch_window_id=pseudo_w,
                    remaining_control_dates=len(rest),
                    signed_121w_shift_km=s_km,
                    abs_121w_shift_km=abs(s_km),
                    unscreened_dist_diff_km=p_dist - r_dist,
                ))

    return pd.DataFrame(case_rows), pd.DataFrame(placebo_rows)


def stratified_mission_permutation(members: pd.DataFrame, slots: pd.DataFrame, complete_cases: pd.DataFrame,
                                   *, runs: int = 5000, seed: int = 2026) -> dict:
    """Mission-clustered permutation test: within each mission, randomly pick 1 of the 4
    date slots (launch date or one of the 3 control dates) as the 'pseudo-launch' date
    for all cases in that mission simultaneously (preserving within-day correlation!).
    """
    complete = complete_cases[complete_cases["complete"] == True].copy()
    if complete.empty:
        return dict(status="no_complete_cases")

    df = extract_gate_latitudes(members)
    slots_by_case = {cid: grp for cid, grp in slots.groupby("case_id", sort=False)}

    # Build per-case 4-element arrays: index 0 = target date, indices 1..K = ordered control dates
    mission_cases = {}  # event_id -> list of (lat_vec_len_4, dist_vec_len_4)
    for r in complete.to_dict("records"):
        cid = r["case_id"]
        ev = r["event_id"]
        grp = df[df["case_id"] == cid]
        req_wins = list(slots_by_case[cid]["control_window_id"].unique())
        t_rows = grp[(grp["role"] == "target") & grp["measurable"]]
        c_rows = grp[(grp["role"] == "control") & grp["measurable"]]
        c_by_win = c_rows.groupby("window_id").agg(lat=("offshore_121w_lat", "mean"), dist=("distance_km", "mean")).loc[req_wins]
        lats = np.array([float(t_rows["offshore_121w_lat"].mean()), *c_by_win["lat"].to_list()], dtype=float)
        dists = np.array([float(t_rows["distance_km"].mean()), *c_by_win["dist"].to_list()], dtype=float)
        mission_cases.setdefault(ev, []).append((lats, dists))

    def _stats_for_choice(choice_by_ev: dict) -> tuple[float, float, float]:
        """Compute mean signed 121W shift, absolute shift, and unscreened distance diff for one date choice."""
        signed_kms, abs_kms, dist_diffs = [], [], []
        for ev, items in mission_cases.items():
            idx = choice_by_ev[ev]
            for lats, dists in items:
                k = len(lats)
                idx_clamped = idx % k
                mask = np.ones(k, dtype=bool)
                mask[idx_clamped] = False
                s_km = (lats[idx_clamped] - float(np.mean(lats[mask]))) * KM_PER_DEG_LAT
                d_km = dists[idx_clamped] - float(np.mean(dists[mask]))
                signed_kms.append(s_km)
                abs_kms.append(abs(s_km))
                dist_diffs.append(d_km)
        return float(np.mean(signed_kms)), float(np.mean(abs_kms)), float(np.mean(dist_diffs))

    obs_signed, obs_abs, obs_dist = _stats_for_choice({ev: 0 for ev in mission_cases})

    rng = np.random.default_rng(seed)
    ev_list = sorted(mission_cases.keys())
    perm_signed = np.empty(runs)
    perm_abs = np.empty(runs)
    perm_dist = np.empty(runs)
    for b in range(runs):
        choices = {ev: int(rng.integers(0, len(mission_cases[ev][0][0]))) for ev in ev_list}
        perm_signed[b], perm_abs[b], perm_dist[b] = _stats_for_choice(choices)

    # Mission-cluster bootstrap 95% CI on observed complete cases
    by_ev_df = {ev: sub for ev, sub in complete.groupby("event_id")}
    boot_signed = np.empty(runs)
    boot_abs = np.empty(runs)
    for b in range(runs):
        sampled_evs = rng.choice(ev_list, size=len(ev_list), replace=True)
        vals_s = np.concatenate([by_ev_df[ev]["signed_121w_shift_km"].to_numpy() for ev in sampled_evs])
        vals_a = np.concatenate([by_ev_df[ev]["abs_121w_shift_km"].to_numpy() for ev in sampled_evs])
        boot_signed[b] = float(np.mean(vals_s))
        boot_abs[b] = float(np.mean(vals_a))

    p_two_sided_signed = float((np.sum(np.abs(perm_signed) >= abs(obs_signed)) + 1) / (runs + 1))
    p_one_sided_abs = float((np.sum(perm_abs >= obs_abs) + 1) / (runs + 1))
    p_two_sided_dist = float((np.sum(np.abs(perm_dist) >= abs(obs_dist)) + 1) / (runs + 1))

    return dict(
        status="completed",
        complete_cases=int(len(complete)),
        distinct_missions=int(len(ev_list)),
        permutation_runs=runs,
        observed_mean_signed_121w_shift_km=round(obs_signed, 3),
        bootstrap_ci95_signed_121w_shift_km=[round(float(np.quantile(boot_signed, 0.025)), 3),
                                              round(float(np.quantile(boot_signed, 0.975)), 3)],
        permutation_p_two_sided_signed_121w=round(p_two_sided_signed, 4),
        observed_mean_abs_121w_shift_km=round(obs_abs, 3),
        bootstrap_ci95_abs_121w_shift_km=[round(float(np.quantile(boot_abs, 0.025)), 3),
                                           round(float(np.quantile(boot_abs, 0.975)), 3)],
        permutation_null_p05_p95_abs_121w_km=[round(float(np.quantile(perm_abs, 0.05)), 3),
                                               round(float(np.quantile(perm_abs, 0.95)), 3)],
        permutation_p_greater_abs_121w=round(p_one_sided_abs, 4),
        observed_mean_unscreened_dist_diff_km=round(obs_dist, 3),
        permutation_p_two_sided_unscreened_dist=round(p_two_sided_dist, 4),
        perm_signed_array=perm_signed,
        perm_abs_array=perm_abs,
    )


def _plot_gate_and_placebo(complete: pd.DataFrame, placebos: pd.DataFrame, perm: dict, out_png: Path) -> None:
    """Plot launch-day versus non-launch placebo 121W shifts and the mission-clustered permutation null."""
    fig, axes = plt.subplots(1, 2, figsize=(12.0, 4.9), constrained_layout=True)

    # Panel A: Launch-day vs Non-launch Control-Placebo distribution of signed 121W latitude shifts
    axes[0].hist(placebos["signed_121w_shift_km"], bins=24, density=True, alpha=0.55, color="#8D99AE",
                 label=f"Non-launch placebo days (n={len(placebos)}, mean={placebos['signed_121w_shift_km'].mean():+.1f} km)")
    axes[0].hist(complete["signed_121w_shift_km"], bins=18, density=True, alpha=0.65, color="#2B7BBA",
                 label=f"Launch days (n={len(complete)}, mean={complete['signed_121w_shift_km'].mean():+.1f} km)")
    axes[0].axvline(0, color="#222222", linestyle="--", lw=1.2)
    axes[0].set_xlabel("Signed North/South Shift at 121°W Gate (km; + = North, − = South)", fontsize=9.5, fontweight="bold")
    axes[0].set_ylabel("Density", fontsize=9.5)
    axes[0].set_title("A. 121°W Crossing Position: Launch Days vs. Non-Launch Placebos", fontsize=11, fontweight="bold")
    axes[0].legend(fontsize=8.5, frameon=True)
    axes[0].spines["top"].set_visible(False)
    axes[0].spines["right"].set_visible(False)

    # Panel B: Mission-clustered permutation null distribution for mean signed shift
    perm_s = perm["perm_signed_array"]
    obs_s = perm["observed_mean_signed_121w_shift_km"]
    p_val = perm["permutation_p_two_sided_signed_121w"]
    axes[1].hist(perm_s, bins=30, color="#CBD5E1", edgecolor="white", label="Mission-clustered permutation null (5,000 draws)")
    axes[1].axvline(obs_s, color="#D1495B", lw=2.5,
                    label=f"Observed launch-day mean ({obs_s:+.2f} km, two-sided p = {p_val:.3f})")
    axes[1].set_xlabel(f"Mean Signed 121°W Shift Across All {len(complete)} Complete Cases (km)", fontsize=9.5, fontweight="bold")
    axes[1].set_ylabel("Permutation Draws", fontsize=9.5)
    axes[1].set_title("B. Mission-Clustered Permutation Test (Null Distribution)", fontsize=11, fontweight="bold")
    axes[1].legend(fontsize=8.5, frameon=True)
    axes[1].spines["top"].set_visible(False)
    axes[1].spines["right"].set_visible(False)

    fig.suptitle(f"Empirical Gate-Crossing & Placebo Test ({len(complete)} Complete Fixed LAX–Hawaii Cases, June & August 2026)",
                 fontsize=12, fontweight="bold")
    fig.text(0.5, -0.02,
             "Equal control-date weights preserved; mission-level date permutation preserves within-day correlation. "
             "Published-window comparison only (actual airspace activation/release unverified).",
             ha="center", fontsize=8, color="#444444")
    fig.savefig(out_png, dpi=200, bbox_inches="tight")
    plt.close(fig)


def run_gate_placebo(cohort_dir, out, *, runs: int = 5000, seed: int = 2026):
    """Run 121W gate-crossing comparisons, leave-one-control-out placebos, permutation tests, and outputs."""
    cohort_path = Path(cohort_dir)
    members_path = cohort_path / "case_member_evidence.csv"
    slots_path = cohort_path / "all_fixed_control_dates.csv"
    case_ev_path = cohort_path / "all_primary_case_evidence.csv"
    inputs = [members_path, slots_path]
    case_ev = None
    if case_ev_path.is_file():
        inputs.append(case_ev_path)
        case_ev = read_table(case_ev_path)
    members = read_table(members_path)
    slots = read_table(slots_path)
    out_dir = fresh_output(out, inputs)

    cases_df, placebos_df = compute_case_gate_comparisons(members, slots, case_ev)
    complete = cases_df[cases_df["complete"] == True].copy()
    perm = stratified_mission_permutation(members, slots, cases_df, runs=runs, seed=seed)

    cases_df.to_csv(out_dir / "gate_121w_case_comparisons.csv", index=False)
    placebos_df.to_csv(out_dir / "nonlaunch_control_placebos.csv", index=False)

    if not complete.empty and not placebos_df.empty and perm.get("status") == "completed":
        _plot_gate_and_placebo(complete, placebos_df, perm, out_dir / "gate_121w_placebo_test.png")

    perm_clean = {k: v for k, v in perm.items() if not k.endswith("_array")}
    summary = dict(
        total_cases_checked=int(len(cases_df)),
        complete_fixed_cases=int(len(complete)),
        nonlaunch_placebo_evaluations=int(len(placebos_df)),
        launch_day_median_signed_121w_km=round(float(complete["signed_121w_shift_km"].median()), 3) if not complete.empty else None,
        placebo_median_signed_121w_km=round(float(placebos_df["signed_121w_shift_km"].median()), 3) if not placebos_df.empty else None,
        launch_day_median_abs_121w_km=round(float(complete["abs_121w_shift_km"].median()), 3) if not complete.empty else None,
        placebo_median_abs_121w_km=round(float(placebos_df["abs_121w_shift_km"].median()), 3) if not placebos_df.empty else None,
        permutation_and_bootstrap=perm_clean,
        actual_activation_verified=False,
        causal_effect_estimated=False,
    )
    write_json(out_dir / "summary.json", summary)
    return manifest(
        out_dir,
        "pacific_gate_placebo",
        inputs,
        dict(runs=runs, seed=seed),
        complete_fixed_cases=int(len(complete)),
        actual_activation_verified=False,
    )


def add_arguments(parser):
    """Register CLI arguments for the 121W gate-crossing and placebo/permutation pipeline command."""
    parser.add_argument("--cohort", required=True, help="Directory containing case_member_evidence.csv and all_fixed_control_dates.csv")
    parser.add_argument("--out", required=True, help="Fresh output directory")
    parser.add_argument("--runs", type=int, default=5000, help="Permutation & bootstrap iterations")
    parser.add_argument("--seed", type=int, default=2026)


def run(args):
    """Invoke run_gate_placebo from parsed CLI arguments."""
    return run_gate_placebo(args.cohort, args.out, runs=args.runs, seed=args.seed)


def main():
    """Parse CLI arguments and run the 121W gate-crossing placebo/permutation workflow."""
    parser = argparse.ArgumentParser(description="Run 121W gate-crossing & placebo/permutation tests on LAX-Hawaii cohort")
    add_arguments(parser)
    run(parser.parse_args())


if __name__ == "__main__":
    main()
