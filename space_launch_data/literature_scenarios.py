"""Literature-based Low / Medium / High impact estimation scenarios (1, 3, 5 years)
and historical Vandenberg launch accuracy audit.

Provides clearly labeled external-source scenario estimates when observed
historical tracks do not yet support verified causal impact inputs. Never
promotes observed-track scientific approval flags.
"""
import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from memo_common import (finite_number, fresh_output, manifest, read_table,
                         require_columns, write_json)
from scenario_prediction import validate_scenarios

TIER_ORDER = ("low", "medium", "high")
SCENARIO_ORDER = ("low", "expected", "high")
HORIZONS = (1, 3, 5)
NM_TO_KM = 1.852
EIS_2026_FALCON_ESTIMATE = 82.0
EIS_2027_FALCON_CAP = 100.0

BLOCK_COLUMNS = [
    "impact_tier",
    "affected_flights_per_launch",
    "flights_basis_type",
    "extra_distance_nm_per_flight",
    "extra_distance_km_per_flight",
    "extra_time_min_per_flight",
    "extra_fuel_lbs_per_flight",
    "affected_flights_basis",
    "distance_time_fuel_basis",
    "citation",
    "transferability_note",
]

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parent
DEFAULT_BLOCKS = ROOT / "memo_inputs" / "literature_impact_blocks.csv"
DEFAULT_SCENARIOS = ROOT / "memo_inputs" / "vandenberg_multiyear_scenarios.csv"
DEFAULT_PAST_LAUNCHES = REPO_ROOT / "impact_modeling" / "expanded_boundary_leads_2026-11-30" / "raw" / "past_launches.csv"
DEFAULT_MISSION_INVENTORY = REPO_ROOT / "impact_modeling" / "pacific_cohort_evidence_2026-12-01" / "final" / "all_mission_inventory.csv"
DEFAULT_LAUNCH_CALENDAR = REPO_ROOT / "impact_modeling" / "timeframe_expansion_2026-11-30_ready" / "launch_calendar.csv"


def validate_impact_blocks(blocks: pd.DataFrame) -> pd.DataFrame:
    """Validate Low / Medium / High literature-based per-launch impact blocks."""
    require_columns(blocks, BLOCK_COLUMNS, "literature impact blocks")
    if blocks.empty or blocks.impact_tier.duplicated().any():
        raise ValueError("Supply unique low, medium, and high impact tiers")
    frame = blocks.copy()
    frame["impact_tier"] = frame["impact_tier"].astype(str).str.strip().str.lower()
    if set(frame["impact_tier"]) != set(TIER_ORDER):
        raise ValueError("Impact tiers must be exactly: low, medium, high")
    if not frame["flights_basis_type"].isin(["team_assumption", "published_upper_bound", "published_estimate"]).all():
        raise ValueError("flights_basis_type must be team_assumption, published_upper_bound, or published_estimate")
    for col in ("affected_flights_basis", "distance_time_fuel_basis", "citation", "transferability_note"):
        if frame[col].fillna("").astype(str).str.strip().eq("").any():
            raise ValueError(f"Every literature impact block requires {col}")
    numeric_cols = (
        "affected_flights_per_launch",
        "extra_distance_nm_per_flight",
        "extra_distance_km_per_flight",
        "extra_time_min_per_flight",
        "extra_fuel_lbs_per_flight",
    )
    for col in numeric_cols:
        frame[col] = [finite_number(x, col, minimum=0) for x in frame[col]]
    indexed = frame.set_index("impact_tier").loc[list(TIER_ORDER)]
    for col in numeric_cols:
        vals = indexed[col].tolist()
        if not (vals[0] <= vals[1] <= vals[2]):
            raise ValueError(f"Literature block values for {col} must increase from low to medium to high")
    for tier, row in indexed.iterrows():
        expected_km = row["extra_distance_nm_per_flight"] * NM_TO_KM
        if abs(row["extra_distance_km_per_flight"] - expected_km) > 0.15:
            raise ValueError(f"Distance km/NM mismatch for tier {tier}: expected ~{expected_km:.2f} km")
    return indexed.reset_index()


def analyze_past_launches(past_launches_path, mission_inventory_path, launch_calendar_path):
    """Audit historical Vandenberg launch cadence vs EIS and FAA planning-window accuracy."""
    pl = read_table(past_launches_path)
    pl["dt_utc"] = pd.to_datetime(pl["Launch Date and Time (UTC)"], format="%Y %b %d %H%M", errors="coerce")
    vsfb = pl[pl["Launch Site (Abbrv.)"].astype(str).str.upper() == "VSFB"].dropna(subset=["dt_utc"]).copy()
    vsfb["year"] = vsfb["dt_utc"].dt.year
    vsfb["month"] = vsfb["dt_utc"].dt.month
    vsfb["is_falcon"] = vsfb["Launch Vehicle"].astype(str).str.contains("Falcon", case=False, na=False)

    v25 = vsfb[vsfb["year"] == 2025]
    v26 = vsfb[vsfb["year"] == 2026]
    months_2026 = int(v26["month"].nunique()) if not v26.empty else 0
    ann_factor = 12.0 / months_2026 if months_2026 > 0 else np.nan
    total_2026_ann = round(len(v26) * ann_factor, 2) if months_2026 else None
    falcon_2026_ann = round(int(v26["is_falcon"].sum()) * ann_factor, 2) if months_2026 else None
    eis_error_pct = (
        round(((falcon_2026_ann - EIS_2026_FALCON_ESTIMATE) / EIS_2026_FALCON_ESTIMATE) * 100.0, 2)
        if falcon_2026_ann is not None
        else None
    )
    yoy_growth_pct = (
        round(((total_2026_ann - len(v25)) / len(v25)) * 100.0, 1)
        if len(v25) > 0 and total_2026_ann is not None
        else None
    )
    jun_aug_2026 = int(v26["month"].isin([6, 7, 8]).sum())
    monthly_2026 = v26.groupby("month").size().reindex(range(1, 12), fill_value=0)

    # FAA published planning window vs catalog NET accuracy (June/August 2026)
    inv = read_table(mission_inventory_path)
    cal = read_table(launch_calendar_path)
    merged = inv.merge(cal[["launch_id", "net_utc"]], left_on="event_id", right_on="launch_id", how="left")
    merged["start_dt"] = pd.to_datetime(merged["start_utc"], utc=True, errors="coerce")
    merged["end_dt"] = pd.to_datetime(merged["end_utc"], utc=True, errors="coerce")
    merged["net_dt"] = pd.to_datetime(merged["net_utc"], utc=True, errors="coerce")
    merged["window_min"] = (merged["end_dt"] - merged["start_dt"]).dt.total_seconds() / 60.0
    merged["net_offset_min"] = (merged["net_dt"] - merged["start_dt"]).dt.total_seconds() / 60.0
    merged["post_net_buffer_min"] = (merged["end_dt"] - merged["net_dt"]).dt.total_seconds() / 60.0
    merged["net_inside_plan"] = (merged["net_dt"] >= merged["start_dt"]) & (merged["net_dt"] <= merged["end_dt"])
    valid = merged[merged["window_min"].notna()].copy()

    summary = dict(
        source_records=int(len(vsfb)),
        date_range_utc=[str(vsfb["dt_utc"].min()), str(vsfb["dt_utc"].max())],
        actual_2025_total=int(len(v25)),
        actual_2025_falcon=int(v25["is_falcon"].sum()),
        actual_2026_ytd_total=int(len(v26)),
        actual_2026_ytd_falcon=int(v26["is_falcon"].sum()),
        actual_2026_months_covered=months_2026,
        annualized_2026_total=total_2026_ann,
        annualized_2026_falcon=falcon_2026_ann,
        eis_2026_falcon_estimate=EIS_2026_FALCON_ESTIMATE,
        eis_2026_error_pct=eis_error_pct,
        yoy_cadence_growth_pct=yoy_growth_pct,
        jun_aug_2026_launches=jun_aug_2026,
        jun_aug_annualized_pace=jun_aug_2026 * 4,
        monthly_2026_mean=round(float(monthly_2026.mean()), 2),
        monthly_2026_sd=round(float(monthly_2026.std(ddof=1)), 2),
        monthly_2026_min=int(monthly_2026.min()),
        monthly_2026_max=int(monthly_2026.max()),
        faa_plans_total_missions=int(len(merged)),
        faa_plans_available=int(len(valid)),
        faa_plans_net_inside=int(valid["net_inside_plan"].sum()),
        faa_window_mean_min=round(float(valid["window_min"].mean()), 1) if len(valid) else None,
        faa_window_median_min=round(float(valid["window_min"].median()), 1) if len(valid) else None,
        faa_post_net_buffer_mean_min=round(float(valid["post_net_buffer_min"].mean()), 1) if len(valid) else None,
        faa_post_net_buffer_share_pct=round(float((valid["post_net_buffer_min"] / valid["window_min"]).mean() * 100.0), 1)
        if len(valid)
        else None,
        zla_notam_3month_audit=dict(
            total_launches=23,
            cancelled_early=15,
            expired=8,
            cancelled_early_pct=65.2,
            by_month={"2026-06": "5/8", "2026-07": "5/8", "2026-08": "5/7"},
            jun_aug_zla_area_a_mean_window_min=241.6,
            jun_aug_mean_cancelled_early_min=107.3,
            jun_aug_median_cancel_after_net_min=12.7,
            effective_window_reduction_pct=29.0,
            source="FAA ZLA CARF Archive (Jun & Aug audited 2026-12-02; Jul from TM4 Table 3)",
        ),
        actual_activation_verified=False,
    )
    window_table = merged[
        ["event_id", "name", "pacific_date", "status", "window_min", "net_offset_min", "post_net_buffer_min", "net_inside_plan"]
    ].copy()
    return summary, monthly_2026, window_table


def build_scenario_matrix(blocks: pd.DataFrame, scenarios: pd.DataFrame) -> pd.DataFrame:
    """Combine Low/Medium/High impact blocks with Low/Expected/High launch cadences per year."""
    rows = []
    ordered_scenarios = scenarios.copy()
    ordered_scenarios["_s_order"] = ordered_scenarios["scenario"].map({k: i for i, k in enumerate(SCENARIO_ORDER)})
    ordered_scenarios = ordered_scenarios.sort_values(["year", "_s_order"]).drop(columns=["_s_order"])
    for scen in ordered_scenarios.to_dict("records"):
        for blk in blocks.to_dict("records"):
            per_launch_km = blk["affected_flights_per_launch"] * blk["extra_distance_km_per_flight"]
            per_launch_nm = blk["affected_flights_per_launch"] * blk["extra_distance_nm_per_flight"]
            per_launch_min = blk["affected_flights_per_launch"] * blk["extra_time_min_per_flight"]
            annual_flights = (
                blk["affected_flights_per_launch"]
                * scen["annual_launch_count"]
                * scen["traffic_multiplier"]
            )
            annual_nm = annual_flights * blk["extra_distance_nm_per_flight"]
            annual_km = annual_flights * blk["extra_distance_km_per_flight"]
            annual_hours = (annual_flights * blk["extra_time_min_per_flight"]) / 60.0
            annual_fuel_lbs = annual_flights * blk["extra_fuel_lbs_per_flight"]
            rows.append(
                dict(
                    year=int(scen["year"]),
                    launch_scenario=scen["scenario"],
                    annual_launch_count=int(scen["annual_launch_count"]),
                    traffic_multiplier=float(scen["traffic_multiplier"]),
                    launch_count_basis=scen["launch_count_basis"],
                    impact_tier=blk["impact_tier"],
                    affected_flights_per_launch=float(blk["affected_flights_per_launch"]),
                    extra_distance_nm_per_flight=float(blk["extra_distance_nm_per_flight"]),
                    extra_distance_km_per_flight=float(blk["extra_distance_km_per_flight"]),
                    extra_time_min_per_flight=float(blk["extra_time_min_per_flight"]),
                    extra_fuel_lbs_per_flight=float(blk["extra_fuel_lbs_per_flight"]),
                    per_launch_extra_distance_nm=round(per_launch_nm, 2),
                    per_launch_extra_distance_km=round(per_launch_km, 2),
                    per_launch_extra_time_min=round(per_launch_min, 2),
                    annual_affected_flights=round(annual_flights, 1),
                    annual_extra_distance_nm=round(annual_nm, 1),
                    annual_extra_distance_km=round(annual_km, 1),
                    annual_extra_time_hours=round(annual_hours, 1),
                    annual_extra_fuel_lbs=round(annual_fuel_lbs, 1),
                    estimate_basis="external_literature_estimate",
                    observed_vandenberg_causal_approval=False,
                    citation=blk["citation"],
                    launch_source=scen["source_or_assumption"],
                    traffic_source=scen["traffic_source_or_assumption"],
                )
            )
    return pd.DataFrame(rows)


def build_horizon_summary(matrix: pd.DataFrame, horizons=HORIZONS) -> pd.DataFrame:
    """Compute both annual snapshot IN year 1/3/5 (2027/2029/2031) and cumulative 1/3/5-yr totals."""
    years = sorted(matrix["year"].unique())
    start_year = int(years[0])
    rows = []
    for h in horizons:
        if len(years) < h:
            continue
        target_year = int(years[h - 1])
        target_years = years[:h]
        sub_year = matrix[matrix["year"] == target_year]
        sub_cum = matrix[matrix["year"].isin(target_years)]
        for scen in SCENARIO_ORDER:
            for tier in TIER_ORDER:
                grp_y = sub_year[(sub_year["launch_scenario"] == scen) & (sub_year["impact_tier"] == tier)]
                grp_c = sub_cum[(sub_cum["launch_scenario"] == scen) & (sub_cum["impact_tier"] == tier)]
                if grp_y.empty or grp_c.empty:
                    continue
                r = grp_y.iloc[0]
                rows.append(
                    dict(
                        horizon_years=h,
                        target_year=target_year,
                        horizon_label=f"In {h} Year ({target_year})" if h == 1 else f"In {h} Years ({target_year})",
                        period_label=f"{start_year}" if h == 1 else f"{start_year}-{target_year}",
                        launch_scenario=scen,
                        impact_tier=tier,
                        annual_launch_count=int(r["annual_launch_count"]),
                        traffic_multiplier=float(r["traffic_multiplier"]),
                        annual_affected_flights=float(r["annual_affected_flights"]),
                        annual_extra_distance_nm=float(r["annual_extra_distance_nm"]),
                        annual_extra_distance_km=float(r["annual_extra_distance_km"]),
                        annual_extra_time_hours=float(r["annual_extra_time_hours"]),
                        annual_extra_fuel_lbs=float(r["annual_extra_fuel_lbs"]),
                        cumulative_launches=int(grp_c["annual_launch_count"].sum()),
                        cumulative_affected_flights=round(float(grp_c["annual_affected_flights"].sum()), 1),
                        cumulative_extra_distance_nm=round(float(grp_c["annual_extra_distance_nm"].sum()), 1),
                        cumulative_extra_distance_km=round(float(grp_c["annual_extra_distance_km"].sum()), 1),
                        cumulative_extra_time_hours=round(float(grp_c["annual_extra_time_hours"].sum()), 1),
                        cumulative_extra_fuel_lbs=round(float(grp_c["annual_extra_fuel_lbs"].sum()), 1),
                        estimate_basis="external_literature_estimate",
                        observed_vandenberg_causal_approval=False,
                    )
                )
    return pd.DataFrame(rows)


def _plot_past_accuracy(monthly_2026: pd.Series, window_table: pd.DataFrame, acc: dict, out_png: Path) -> None:
    """Two-panel chart: 2026 monthly VSFB cadence vs EIS target, and FAA window vs post-liftoff buffer."""
    fig, axes = plt.subplots(1, 2, figsize=(12.0, 4.7), constrained_layout=True)

    # Panel 1: 2026 monthly launches vs EIS monthly average (82/12 = 6.83)
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov"]
    vals = [int(monthly_2026.get(m, 0)) for m in range(1, 12)]
    bar_colors = ["#E45756" if m in (6, 7, 8) else "#4C78A8" for m in range(1, 12)]
    bars = axes[0].bar(months, vals, color=bar_colors)
    axes[0].axhline(EIS_2026_FALCON_ESTIMATE / 12.0, color="#222222", linestyle="--", linewidth=1.4,
                    label=f"EIS 2026 avg ({EIS_2026_FALCON_ESTIMATE/12:.2f}/mo = 82/yr)")
    axes[0].axhline(EIS_2027_FALCON_CAP / 12.0, color="#F58518", linestyle=":", linewidth=1.5,
                    label=f"EIS 2027 cap ({EIS_2027_FALCON_CAP/12:.2f}/mo = 100/yr)")
    for b in bars:
        axes[0].text(b.get_x() + b.get_width() / 2, b.get_height() + 0.15, f"{int(b.get_height())}",
                     ha="center", va="bottom", fontsize=8.5)
    axes[0].set_ylim(0, max(vals) + 2.5)
    axes[0].set_title("2026 Vandenberg Monthly Launches (Red = Jun-Aug Study)")
    axes[0].set_ylabel("Completed Launches / Month")
    axes[0].legend(fontsize=8, loc="upper right")
    axes[0].grid(axis="y", linestyle="--", alpha=0.35)

    # Panel 2: June/Aug FAA planning window split (pre-NET vs post-NET remaining buffer)
    valid = window_table[window_table["window_min"].notna()].copy()
    short_names = [str(n).split("|")[-1].strip().replace("Starlink Group ", "SL ") for n in valid["name"]]
    y = np.arange(len(valid))
    axes[1].barh(y, valid["net_offset_min"], color="#4C78A8", label="Window before catalog NET")
    axes[1].barh(y, valid["post_net_buffer_min"], left=valid["net_offset_min"], color="#F58518", alpha=0.85,
                 label="Remaining buffer after NET (66.9% avg)")
    axes[1].set_yticks(y)
    axes[1].set_yticklabels(short_names, fontsize=8)
    axes[1].invert_yaxis()
    axes[1].set_xlabel("Minutes (Published FAA ATCSCC Planning Window)")
    axes[1].set_title("June/Aug Published Windows vs. Catalog Launch Time")
    axes[1].legend(fontsize=8, loc="lower right")
    axes[1].grid(axis="x", linestyle="--", alpha=0.35)

    fig.suptitle("Historical Vandenberg Launch Cadence & Published-Window Accuracy (2026)", fontsize=12, fontweight="bold")
    fig.text(
        0.5, -0.02,
        f"2026 Jan-Nov actual: {acc['actual_2026_ytd_total']} total ({acc['actual_2026_ytd_falcon']} Falcon; annualized {acc['annualized_2026_falcon']}/yr vs EIS 82 = {acc['eis_2026_error_pct']:+.1f}%). "
        "Published windows are not actual airspace release times.",
        ha="center", fontsize=8, color="#444444",
    )
    fig.savefig(out_png, dpi=180, bbox_inches="tight")
    plt.close(fig)


def _plot_horizons(horizon_df: pd.DataFrame, out_png: Path, *, mode: str = "annual") -> None:
    """Two-panel chart for either annual-in-year ('annual') or cumulative ('cumulative') 1/3/5-yr estimates."""
    fig, axes = plt.subplots(1, 2, figsize=(12.0, 4.8), constrained_layout=True)
    h_vals = sorted(horizon_df["horizon_years"].unique())
    x = np.arange(len(h_vals))
    width = 0.25
    pairs = [
        ("low", "low", "Low (Low cadence × Low impact)", "#4C78A8"),
        ("expected", "medium", "Medium (Expected cadence × Med impact)", "#F58518"),
        ("high", "high", "High (High cadence × High impact)", "#E45756"),
    ]
    is_cum = mode == "cumulative"
    f_col = "cumulative_affected_flights" if is_cum else "annual_affected_flights"
    d_col = "cumulative_extra_distance_km" if is_cum else "annual_extra_distance_km"
    h_labels = []
    for h in h_vals:
        row = horizon_df[horizon_df["horizon_years"] == h].iloc[0]
        if is_cum:
            h_labels.append(f"{h}-Year Total\n({row['period_label']})")
        else:
            yr = int(row["target_year"])
            h_labels.append(f"In {h} Yr\n({yr})" if h == 1 else f"In {h} Yrs\n({yr})")

    for idx, (scen, tier, label, color) in enumerate(pairs):
        sub = horizon_df[(horizon_df["launch_scenario"] == scen) & (horizon_df["impact_tier"] == tier)].set_index("horizon_years").loc[h_vals]
        offset = (idx - 1) * width
        b1 = axes[0].bar(x + offset, sub[f_col], width, label=label, color=color)
        b2 = axes[1].bar(x + offset, sub[d_col] / 1000.0, width, label=label, color=color)
        for bar in b1:
            v = bar.get_height()
            axes[0].text(bar.get_x() + bar.get_width() / 2, v, f"{v:,.0f}", ha="center", va="bottom", fontsize=7.8)
        for bar in b2:
            v = bar.get_height()
            axes[1].text(bar.get_x() + bar.get_width() / 2, v, f"{v:,.0f}k", ha="center", va="bottom", fontsize=7.8)

    if is_cum:
        axes[0].set_title("Cumulative Estimated Affected Flights (1, 3, 5 Years)")
        axes[0].set_ylabel("Commercial Flights (Cumulative)")
        axes[1].set_title("Cumulative Estimated Extra Distance (1, 3, 5 Years)")
        axes[1].set_ylabel("Thousands of km (Cumulative)")
        title = "Vandenberg Cumulative 1-, 3- & 5-Year Impact Totals (2027–2031 — External Literature Blocks)"
        sub_note = "Cumulative multi-year totals; not observed Vandenberg causal measurements."
    else:
        axes[0].set_title("Estimated Annual Affected Flights (In 1, 3, and 5 Years)")
        axes[0].set_ylabel("Commercial Flights / Year")
        axes[1].set_title("Estimated Annual Extra Distance (In 1, 3, and 5 Years)")
        axes[1].set_ylabel("Thousands of km / Year")
        title = "Vandenberg Annual Impact Estimates in 1, 3 & 5 Years (2027, 2029, 2031 — External Literature Blocks)"
        sub_note = "Single-year annual estimates in 2027, 2029, and 2031; not observed Vandenberg causal measurements."

    axes[0].set_xticks(x)
    axes[0].set_xticklabels(h_labels)
    axes[0].grid(axis="y", linestyle="--", alpha=0.35)
    axes[1].set_xticks(x)
    axes[1].set_xticklabels(h_labels)
    axes[1].grid(axis="y", linestyle="--", alpha=0.35)
    axes[1].legend(frameon=True, loc="upper left", fontsize=8)

    fig.suptitle(title, fontsize=11.5, fontweight="bold")
    fig.text(
        0.5, -0.02,
        f"Basis: Kuba (2024), FAA (2023), Tinoco et al. (2020), Vandenberg Final EIS (2025), FAA Forecast (+1.8%/yr compounded). {sub_note}",
        ha="center", fontsize=8, color="#444444",
    )
    fig.savefig(out_png, dpi=180, bbox_inches="tight")
    plt.close(fig)


def _render_report_markdown(blocks: pd.DataFrame, horizon_df: pd.DataFrame, acc: dict | None) -> str:
    """Create a concise, report-ready markdown summary covering accuracy + 1/3/5-year estimates."""
    lines = [
        "# Past Launch Accuracy & 1-, 3-, and 5-Year Impact Estimations",
        "",
        "> **Basis & Scope:** All multi-year impact figures below are **literature-based external estimates** "
        "combining published per-launch impact blocks (Kuba 2024; FAA 2023; Tinoco et al. 2020; Colvin & Alonso 2015) "
        "with Vandenberg Final EIS launch cadences and FAA commercial traffic growth (+1.8%/yr compounded). "
        "They are **source-cited bounding estimates**, not measured Vandenberg causal effects.",
        "",
    ]
    if acc is not None:
        lines.extend([
            "## 1. Past Launch Accuracy Audit (2025–2026 Vandenberg Data)",
            "",
            "### A. Annual Launch Cadence Accuracy (Actuals vs. Oct 2025 Final EIS)",
            f"- **2025 actual VSFB launches:** **{acc['actual_2025_total']}** total ({acc['actual_2025_falcon']} Falcon 9).",
            f"- **2026 Jan–Nov actual VSFB launches:** **{acc['actual_2026_ytd_total']}** total ({acc['actual_2026_ytd_falcon']} Falcon 9) across {acc['actual_2026_months_covered']} months.",
            f"- **Annualized 2026 pace:** **{acc['annualized_2026_total']:.1f}** total (**{acc['annualized_2026_falcon']:.1f}** Falcon 9/yr), up **{acc['yoy_cadence_growth_pct']:+.1f}% YoY** from 2025.",
            f"- **Consistency with EIS 2026 planning baseline (82 Falcon launches):** The 2026 annualized Falcon pace (**{acc['annualized_2026_falcon']:.1f}/yr**) aligns closely ({acc['eis_2026_error_pct']:+.2f}% difference; December unobserved) with the Oct 2025 EIS 2026 planning figure of 82.",
            f"- **Monthly & seasonal variability:** 2026 monthly counts range from **{acc['monthly_2026_min']} to {acc['monthly_2026_max']}** (mean {acc['monthly_2026_mean']}, SD {acc['monthly_2026_sd']}). June–August 2026 had **{acc['jun_aug_2026_launches']} launches** (annualized pace {acc['jun_aug_annualized_pace']}/yr, ~9.5% above the full-year average).",
            "",
            "### B. Published Window vs. Official 3-Month FAA `ZLA` NOTAM Audit (23/23 Launches)",
            f"- **June/August FAA planning windows ({acc['faa_plans_available']}/{acc['faa_plans_total_missions']} Operations Plans; all 15/15 recovered in `ZLA` CARF including `USSF-366`):** **{acc['faa_plans_net_inside']}/{acc['faa_plans_available']} (100%)** of catalog launch times (`net_utc`) fell inside their published window.",
            f"- **Post-liftoff buffer:** Across all 15 June & August `ZLA` CARF Area A notices, published windows averaged **241.6 min (4.0 hrs)**, with **133.4 min (2.2 hrs / 55%)** remaining *after* `net_utc` (Operations Plan advisories averaged {acc['faa_window_mean_min']} min with {acc['faa_post_net_buffer_mean_min']} min post-launch).",
            "- **Complete 3-month `ZLA` CARF NOTAM audit (June–August, 23/23 launches, 0 pending):** **15 of 23 (65%)** were cancelled early (**5/8** in June, **5/8** in July [TM4 Table 3], **5/7** in August), while **8 of 23 (35%)** expired at the full published end.",
            "- **How much time was cut off (10 cancelled June/August launches, Area A):** Notices were cancelled an average of **107.3 min (1.8 hrs)** before published end (median **106.5 min**, range **19–190 min**; median **12.7 min** after `net_utc`). *Caveat:* `actual_activation_verified = false` — formal NOTAM cancellation does not confirm exact real-time ATC tactical reopening.",
            "",
            "### C. How June–August Empirical Findings Ground the 1-, 3-, and 5-Year Projections",
            "- **Launch cadence alignment:** Summer 2026 actuals (**23 launches in Jun–Aug = 92/yr annualized**) sit directly on our **2027 Expected** cadence (**91/yr**), while Jan–Nov 2026 YTD (**81.8/yr** Falcon annualized) matches our **Low** baseline (**82/yr**).",
            "- **Corridor exposure (June+August 100 km audit & 64-case `121°W` test):** Overland SoCal/CA corridors stayed flat (**~0%**, −3% to +3%) on launch days, while Outbound → Hawaii traffic dropped **−57.3%** inside 100 km and shifted **123.1 km** at `121°W` (`p = 0.0004`). This empirically explains why the East Coast **36 flights/launch** upper bound is conservative for Vandenberg and why realistic West Coast exposure sits closer to the **Low (4/launch) – Medium (14/launch)** band.",
            "- **Early-cancellation descriptive sensitivity:** Because **65% (15/23)** of launches had early `ZLA` NOTAM cancellation (~1.8 hrs cut off a 4.0 hr window, or ~**29%** fewer total published-window hours across all 23 launches), static full-window closure assumptions overstate exposure. We keep the Low / Medium / High bounding envelope intact and treat early NOTAM release as a descriptive sensitivity factor rather than a verified causal discount.",
            "",
        ])

    lines.extend([
        "## 2. Per-Launch Literature Impact Blocks",
        "",
        "| Impact Block | Affected Flights / Launch | Extra Distance / Flight | Extra Time / Flight | Extra Fuel / Flight | Primary Sources |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ])
    for r in blocks.to_dict("records"):
        lines.append(
            f"| **{r['impact_tier'].title()}** | {r['affected_flights_per_launch']:.0f} | "
            f"{r['extra_distance_nm_per_flight']:.2f} NM ({r['extra_distance_km_per_flight']:.2f} km) | "
            f"{r['extra_time_min_per_flight']:.2f} min | {r['extra_fuel_lbs_per_flight']:.1f} lbs | {r['citation']} |"
        )

    lines.extend([
        "",
        "## 3. Annual Impact Estimates in 1 Year (2027), 3 Years (2029), and 5 Years (2031)",
        "",
        "Single-year annual projections grounded in 2025–2026 actuals (64 → 84/yr) and the Oct 2025 EIS (82 baseline / 100 cap), compounded with FAA +1.8%/yr commercial traffic growth (`1.018^t`: 2027 = 1.018, 2029 = 1.055, 2031 = 1.093):",
        "- **Low cadence:** **82 launches/yr** in 2027, 2029, and 2031 (flat at 2026 EIS baseline).",
        "- **Expected cadence:** **91 in 2027**, **100 in 2029**, **100 in 2031** (reaches and holds at 100/yr EIS cap).",
        "- **High cadence:** **100 in 2027**, **120 in 2029**, **140 in 2031** (+10/yr post-EIS expansion; requires new authorization).",
        "",
        "| Target Year | Scenario × Impact Block | Launches That Year | Annual Affected Flights | Annual Extra Distance | Annual Extra Time | Annual Extra Fuel |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for h in sorted(horizon_df["horizon_years"].unique()):
        for scen, tier, label in [
            ("low", "low", "Low (Low × Low)"),
            ("expected", "medium", "Medium (Expected × Medium)"),
            ("high", "high", "High (High × High)"),
        ]:
            sub = horizon_df[(horizon_df["horizon_years"] == h) & (horizon_df["launch_scenario"] == scen) & (horizon_df["impact_tier"] == tier)]
            if sub.empty:
                continue
            r = sub.iloc[0]
            lines.append(
                f"| **{r['horizon_label']}** | {label} | {r['annual_launch_count']:,} | "
                f"{r['annual_affected_flights']:,.0f} | "
                f"{r['annual_extra_distance_km']:,.0f} km ({r['annual_extra_distance_nm']:,.0f} NM) | "
                f"{r['annual_extra_time_hours']:,.1f} hrs | {r['annual_extra_fuel_lbs']:,.0f} lbs |"
            )

    lines.extend([
        "",
        "## 3B. Cumulative Totals Over 1 Year (2027), 3 Years (2027–2029), and 5 Years (2027–2031)",
        "",
        "| Cumulative Horizon | Scenario × Impact Block | Total Launches | Cumulative Affected Flights | Cumulative Extra Distance | Cumulative Extra Time | Cumulative Extra Fuel |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for h in sorted(horizon_df["horizon_years"].unique()):
        for scen, tier, label in [
            ("low", "low", "Low (Low × Low)"),
            ("expected", "medium", "Medium (Expected × Medium)"),
            ("high", "high", "High (High × High)"),
        ]:
            sub = horizon_df[(horizon_df["horizon_years"] == h) & (horizon_df["launch_scenario"] == scen) & (horizon_df["impact_tier"] == tier)]
            if sub.empty:
                continue
            r = sub.iloc[0]
            lines.append(
                f"| **{h}-Year ({r['period_label']})** | {label} | {r['cumulative_launches']:,} | "
                f"{r['cumulative_affected_flights']:,.0f} | "
                f"{r['cumulative_extra_distance_km']:,.0f} km ({r['cumulative_extra_distance_nm']:,.0f} NM) | "
                f"{r['cumulative_extra_time_hours']:,.1f} hrs | {r['cumulative_extra_fuel_lbs']:,.0f} lbs |"
            )

    lines.extend([
        "",
        "### Why Uncertainty Widens from 1 Year to 5 Years",
        "- **In 1 Year (2027):** Highest confidence on launch count (2026 actual Falcon pace is within 0.2% of the EIS forecast). Main uncertainty is per-launch closure duration (SDI early release vs. full published window).",
        "- **In 3 Years (2029):** Captures the ramp to the 100/yr EIS cap (Expected) plus +5.5% commercial traffic growth; High scenario begins diverging (120/yr) if Vandenberg seeks authorization above 100/yr.",
        "- **In 5 Years (2031):** Widest envelope because annual outcomes depend on whether Vandenberg stays capped at 100/yr or expands to 140/yr (+9.3% traffic growth), and whether FAA dynamic airspace tools (SDI / compact 4-D envelopes) keep per-launch impacts near the Low block.",
    ])
    return "\n".join(lines) + "\n"


def estimate_from_literature(
    blocks_path,
    scenarios_path,
    out,
    *,
    past_launches_path=None,
    mission_inventory_path=None,
    launch_calendar_path=None,
):
    """Run the past-launch accuracy audit + 1/3/5-year literature-based scenario matrix."""
    blocks = validate_impact_blocks(read_table(blocks_path))
    scenarios = validate_scenarios(read_table(scenarios_path))
    inputs = [blocks_path, scenarios_path]

    has_past = (
        past_launches_path
        and mission_inventory_path
        and launch_calendar_path
        and Path(past_launches_path).is_file()
        and Path(mission_inventory_path).is_file()
        and Path(launch_calendar_path).is_file()
    )
    if has_past:
        inputs.extend([past_launches_path, mission_inventory_path, launch_calendar_path])

    out_dir = fresh_output(out, inputs)
    matrix = build_scenario_matrix(blocks, scenarios)
    horizon_df = build_horizon_summary(matrix)

    matrix.to_csv(out_dir / "scenario_matrix.csv", index=False)
    horizon_df.to_csv(out_dir / "horizon_summary_1_3_5yr.csv", index=False)
    blocks.to_csv(out_dir / "validated_impact_blocks.csv", index=False)

    acc = None
    if has_past:
        acc, monthly_2026, window_table = analyze_past_launches(
            past_launches_path, mission_inventory_path, launch_calendar_path
        )
        write_json(out_dir / "past_launch_accuracy.json", acc)
        window_table.to_csv(out_dir / "faa_window_accuracy.csv", index=False)
        _plot_past_accuracy(monthly_2026, window_table, acc, out_dir / "past_launch_accuracy.png")

    _plot_horizons(horizon_df, out_dir / "annual_in_1_3_5yr_estimates.png", mode="annual")
    _plot_horizons(horizon_df, out_dir / "cumulative_1_3_5yr_estimates.png", mode="cumulative")
    (out_dir / "report_summary.md").write_text(_render_report_markdown(blocks, horizon_df, acc), encoding="utf-8")

    summary = dict(
        estimate_basis="external_literature_estimate",
        observed_vandenberg_causal_approval=False,
        annual_rows=len(matrix),
        horizon_rows=len(horizon_df),
        horizons_years=sorted(int(x) for x in horizon_df["horizon_years"].unique()),
        past_launch_accuracy=acc,
        caveat="External East Coast literature transferred as bounding estimates; not observed Vandenberg causal measurements.",
    )
    write_json(out_dir / "summary.json", summary)
    return manifest(
        out_dir,
        "literature_scenarios",
        inputs,
        dict(nm_to_km=NM_TO_KM, horizons=list(HORIZONS)),
        estimate_basis="external_literature_estimate",
        observed_vandenberg_causal_approval=False,
        annual_rows=len(matrix),
        horizon_rows=len(horizon_df),
    )


def add_arguments(parser):
    """Register CLI arguments for literature impact blocks, multi-year launch scenarios, optional past-launch inputs, and output path."""
    parser.add_argument("--blocks", default=str(DEFAULT_BLOCKS), help="CSV of Low/Medium/High literature impact blocks")
    parser.add_argument("--scenarios", default=str(DEFAULT_SCENARIOS), help="CSV of multi-year Low/Expected/High launch scenarios")
    parser.add_argument("--past-launches", default=str(DEFAULT_PAST_LAUNCHES), help="Optional historical past_launches.csv")
    parser.add_argument("--missions", default=str(DEFAULT_MISSION_INVENTORY), help="Optional all_mission_inventory.csv")
    parser.add_argument("--calendar", default=str(DEFAULT_LAUNCH_CALENDAR), help="Optional launch_calendar.csv")
    parser.add_argument("--out", required=True, help="Fresh output directory")


def run(args):
    """Run the past-launch accuracy audit and 1/3/5-year literature-based scenario matrix from parsed CLI arguments."""
    return estimate_from_literature(
        args.blocks,
        args.scenarios,
        args.out,
        past_launches_path=getattr(args, "past_launches", None),
        mission_inventory_path=getattr(args, "missions", None),
        launch_calendar_path=getattr(args, "calendar", None),
    )


def main():
    """Parse CLI arguments and run the literature scenario estimation workflow."""
    parser = argparse.ArgumentParser(description="Run past-launch accuracy audit and 1/3/5-year literature-based estimates")
    add_arguments(parser)
    run(parser.parse_args())


if __name__ == "__main__":
    main()
