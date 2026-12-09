"""Generate 9 verified, plain-English story figures for a general audience.

Fixes every scientific-integrity and accuracy issue identified in the Dec 1 review:
  - Fig 01: Uses verified 2025-2026 counts from past_launches.csv (64; ~84 annualized)
            and consistent orbital counts (2024 = 47 orbital); describes EIS 82 as
            a planning baseline rather than a '0.2% forecast error'.
  - Fig 02: Labels polygons accurately as 'Published Rocket Hazard Area (reservation,
            not confirmed active closure)'.
  - Fig 04: Shows all 5 exact cohort audit categories (87, 68, 59, 5, 4 = 223) with
            no lumping or 'completely different paths' overstatement.
  - Fig 05: Uses 'catalog launch time (net_utc)' and 'cancelled early' (no unverified
            liftoff or operational reopening claim).
  - Fig 06: Plots 1,298 REAL observed Parquet points for Delta 427 (Case 05) and its
            3 matched control days — zero synthetic lines, zero reopening inference.
  - Fig 07: NEW empirical test slide showing the 121°W gate-crossing shift test
            (123 km mean shift vs. [78, 109] km permutation null, p=0.0004) alongside
            the verified multi-corridor 100 km presence check.
  - Fig 08: 1-, 3-, and 5-year estimates explicitly labeling 4 & 14 flights/launch
            as team assumptions and 36 as a published upper bound.
  - Fig 09: Reframes the 5-year bar chart honestly as 'Scenario Sensitivity Across
            Assumed Per-Launch Impact Blocks' (no circular '89% SDI reduction' claim).
"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
LAND_GEOJSON = REPO / "output" / "figures" / "west_coast_routes" / "source" / "ne_50m_land.geojson"
CASE05_COMP = REPO / "impact_modeling" / "pacific_case_studies_2026-12-01" / "final" / "case_05" / "components.geojson"
CASE05_MEMBERS = REPO / "impact_modeling" / "pacific_case_studies_2026-12-01" / "final" / "case_05" / "case_members.csv"
AUG_OBS_PTS = REPO / "impact_modeling" / "pacific_expanded_review_2026-11-30" / "2026-08" / "observed_segment_points.parquet"
LIT_DIR = REPO / "impact_modeling" / "literature_scenarios_verified_2026-12-02"
GATE_DIR = REPO / "impact_modeling" / "pacific_gate_placebo_final_2026-12-01"
MULTI_DIR = REPO / "impact_modeling" / "other_routes_impact_verified_2026-12-01"
OUT_DIR = REPO / "impact_modeling" / "simple_story_figures_verified_2026-12-01"

NAVY = "#16324F"
BLUE = "#2B7BBA"
AMBER = "#E8871E"
RED = "#D1495B"
GREEN = "#2A8C55"
GRAY = "#7A869A"
OCEAN = "#EBF4FB"
LAND = "#EAE6DC"

plt.rcParams.update({
    "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
    "axes.edgecolor": "#DDDDDD",
    "axes.linewidth": 0.8,
})


def _clean(ax):
    """Hide top/right/left spines and gridlines on a figure axis."""
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_visible(False)
    ax.grid(False)


def _draw_land(ax):
    """Draw Natural Earth coastline polygons onto the map axis."""
    data = json.loads(LAND_GEOJSON.read_text(encoding="utf-8"))
    for feat in data.get("features", []):
        geom = feat.get("geometry") or {}
        coords = geom.get("coordinates", [])
        polys = [coords] if geom.get("type") == "Polygon" else (coords if geom.get("type") == "MultiPolygon" else [])
        for poly in polys:
            if poly:
                ring = np.asarray(poly[0], dtype=float)
                ax.fill(ring[:, 0], ring[:, 1], facecolor=LAND, edgecolor="#A6A195", linewidth=0.7, zorder=1)


def _draw_coastal_zones(ax):
    """Overlay published coastal hazard-area polygons (north of 28N) onto the map axis."""
    data = json.loads(CASE05_COMP.read_text(encoding="utf-8"))
    for feat in data.get("features", []):
        geom = feat.get("geometry") or {}
        coords = geom.get("coordinates", [])
        polys = [coords] if geom.get("type") == "Polygon" else (coords if geom.get("type") == "MultiPolygon" else [])
        for poly in polys:
            ring = np.asarray(poly[0], dtype=float)
            if ring[:, 1].max() < 28:
                continue
            ax.fill(ring[:, 0], ring[:, 1], facecolor=RED, edgecolor="#9B1B30", alpha=0.32, linewidth=1.5, zorder=3)


def fig01_rocket_surge(out: Path):
    """Plot historical Vandenberg orbital launch counts alongside future EIS scenarios."""
    years_past = [2021, 2022, 2023, 2024, 2025, 2026]
    vals_past = [6, 16, 30, 47, 64, 84]  # Orbital launches (2025=64, 2026=~84 annualized from 77 Jan-Nov in past_launches.csv)

    years_fut = [2026, 2027, 2029, 2031]
    low_f = [84, 82, 82, 82]
    med_f = [84, 91, 100, 100]
    high_f = [84, 100, 120, 140]

    fig, ax = plt.subplots(figsize=(10.6, 5.2), constrained_layout=True)
    _clean(ax)
    ax.set_yticks([])

    ax.bar(years_past, vals_past, width=0.58, color=[BLUE]*5 + [NAVY], zorder=3)
    for y, v in zip(years_past, vals_past):
        ax.text(y, v + 3, f"~{v}*" if y == 2026 else str(v), ha="center", va="bottom",
                fontsize=11, fontweight="bold", color=NAVY)

    ax.axvline(2026.5, color="#BBBBBB", linestyle="--", linewidth=1.3)
    ax.text(2023.5, 132, "HISTORICAL ORBITAL", ha="center", fontsize=10, fontweight="bold", color=GRAY)
    ax.text(2029.0, 132, "FUTURE SCENARIOS", ha="center", fontsize=10, fontweight="bold", color=GRAY)

    ax.fill_between(years_fut, low_f, high_f, color=AMBER, alpha=0.10, zorder=1)
    ax.plot(years_fut, high_f, "-o", color=RED, lw=2.8, ms=7)
    ax.plot(years_fut, med_f, "-o", color=AMBER, lw=3.0, ms=7)
    ax.plot(years_fut, low_f, "--o", color=GREEN, lw=2.4, ms=6)

    ax.text(2031.18, 140, "140 / yr  (High assumption)", va="center", fontsize=10.5, fontweight="bold", color=RED)
    ax.text(2031.18, 100, "100 / yr  (EIS authorized cap)", va="center", fontsize=10.5, fontweight="bold", color="#C46D00")
    ax.text(2031.18, 82, "82 / yr   (2026 EIS baseline)", va="center", fontsize=10.5, fontweight="bold", color=GREEN)

    ax.set_xlim(2020.3, 2033.9)
    ax.set_ylim(0, 152)
    ax.set_xticks([2021, 2022, 2023, 2024, 2025, 2026, 2027, 2029, 2031])
    ax.tick_params(axis="x", labelsize=10.5)

    fig.suptitle("1. Rockets From California Are Launching ~14× More Often", fontsize=15.5, fontweight="bold", color=NAVY, x=0.02, ha="left")
    ax.set_title("Vandenberg launches rose from 6 (2021) to ~84 annualized in 2026 — consistent with the 82/yr EIS planning baseline.",
                 fontsize=10.5, color="#444444", loc="left", pad=12)
    fig.text(0.02, -0.02, "*2025 (64) and Jan–Nov 2026 (77 actual -> ~84/yr annualized; Dec unobserved) verified from past_launches.csv; 2021–2024 public orbital totals; caps from Oct 2025 EIS.",
             fontsize=8.2, color="#666666")
    fig.savefig(out / "01_rockets_are_surging.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def fig02_where_they_meet(out: Path):
    """Plot the LAX-Hawaii corridor crossing published coastal rocket hazard zones."""
    fig, ax = plt.subplots(figsize=(10.5, 5.8), constrained_layout=True)
    ax.set_facecolor(OCEAN)
    _draw_land(ax)
    _draw_coastal_zones(ax)

    lax_lat, lax_lon = 33.94, -118.41
    vsfb_lat, vsfb_lon = 34.74, -120.57

    ax.annotate("", xy=(-123.3, 32.1), xytext=(-118.55, 33.88),
                arrowprops=dict(arrowstyle="->,head_width=0.55,head_length=0.7", color=BLUE, lw=4.0, alpha=0.9), zorder=5)
    ax.scatter([vsfb_lon], [vsfb_lat], marker="*", s=340, color="#B22222", edgecolor="white", lw=1.2, zorder=7)
    ax.scatter([lax_lon], [lax_lat], marker="o", s=140, color=NAVY, edgecolor="white", lw=1.2, zorder=7)

    ax.text(-119.5, 35.45, "Vandenberg Base\n(Where rockets launch)", fontsize=11, fontweight="bold", color="#9B1B30",
            ha="center", bbox=dict(boxstyle="round,pad=0.4", fc="white", ec=RED, lw=1.4), zorder=8)
    ax.annotate("", xy=(vsfb_lon + 0.08, vsfb_lat + 0.06), xytext=(-119.8, 35.18),
                arrowprops=dict(arrowstyle="->", color=RED, lw=1.8), zorder=7)

    ax.text(-117.65, 34.55, "Los Angeles\n(LAX Airport)", fontsize=11, fontweight="bold", color=NAVY,
            ha="center", bbox=dict(boxstyle="round,pad=0.4", fc="white", ec=NAVY, lw=1.4), zorder=8)
    ax.annotate("", xy=(lax_lon + 0.06, lax_lat + 0.05), xytext=(-117.75, 34.28),
                arrowprops=dict(arrowstyle="->", color=NAVY, lw=1.8), zorder=7)

    ax.text(-122.4, 33.15, "LAX ↔ Hawaii Corridor\ncrosses this offshore area", fontsize=11, fontweight="bold", color=NAVY,
            ha="center", bbox=dict(boxstyle="round,pad=0.4", fc="white", ec=BLUE, lw=1.4), zorder=8)

    ax.text(-119.55, 31.80, "Published Rocket Hazard Area\n(Planned reservation, not confirmed closure)", fontsize=10, fontweight="bold", color="#9B1B30",
            ha="center", bbox=dict(boxstyle="round,pad=0.4", fc="#FFF5F6", ec=RED, lw=1.4), zorder=8)
    ax.annotate("", xy=(-120.95, 32.35), xytext=(-120.3, 32.05),
                arrowprops=dict(arrowstyle="->", color=RED, lw=1.8), zorder=7)

    ax.set_xlim(-123.8, -116.8)
    ax.set_ylim(31.0, 36.1)
    ax.set_xticks([])
    ax.set_yticks([])

    fig.suptitle("2. Why Airlines Care: Published Hazard Zones Cross the Hawaii Corridor", fontsize=15, fontweight="bold", color=NAVY, x=0.02, ha="left")
    ax.set_title("Polar launches head south over the Pacific, overlapping ocean airspace used by flights between Southern California and Hawaii.",
                 fontsize=10.5, color="#444444", loc="left", pad=10)
    fig.text(0.02, -0.02, "Natural Earth 1:50m coastline and recovered August 2026 CARF Area-A polygon (published reservation; actual activation/release times unconfirmed).",
             fontsize=8.2, color="#666666")
    fig.savefig(out / "02_where_rockets_meet_planes.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def fig03_how_we_test(out: Path):
    """Render a three-step diagram of the matched launch-period and placebo methodology."""
    fig, ax = plt.subplots(figsize=(11.0, 4.4), constrained_layout=True)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 42)
    ax.axis("off")

    cards = [
        (2, "1. Pick a Launch-Window Flight", "Select an LAX ↔ Hawaii flight\nscheduled during a published\nFAA launch planning window.", RED, "#FFF5F6"),
        (36, "2. Match 3 Control Dates", "Compare to the same airline,\nroute, aircraft, & hour on\n3 non-launch same weekdays.", BLUE, "#F0F7FC"),
        (70, "3. Check Gates, QC & Placebos", "Verify clean tracking (≤120s,\n≤750 kt), equal date weights,\nweather, & placebo tests.", GREEN, "#F1F9F4"),
    ]
    for x, title, body, color, bg in cards:
        ax.add_patch(FancyBboxPatch((x, 6), 28, 28, boxstyle="round,pad=0.8,rounding_size=2.0", fc=bg, ec=color, lw=2.0))
        ax.add_patch(FancyBboxPatch((x, 27), 28, 7, boxstyle="round,pad=0.8,rounding_size=2.0", fc=color, ec=color, lw=1.0))
        ax.text(x + 14, 30.5, title, ha="center", va="center", fontsize=10.8, fontweight="bold", color="white")
        ax.text(x + 14, 16.5, body, ha="center", va="center", fontsize=10.2, color="#222222", linespacing=1.45)

    ax.annotate("", xy=(35.0, 20), xytext=(31.0, 20), arrowprops=dict(arrowstyle="->,head_width=0.5", lw=2.8, color=NAVY))
    ax.annotate("", xy=(69.0, 20), xytext=(65.0, 20), arrowprops=dict(arrowstyle="->,head_width=0.5", lw=2.8, color=NAVY))

    fig.suptitle("3. How We Study It: Matched Launch-Period Comparisons & Placebo Checks", fontsize=15.5, fontweight="bold", color=NAVY, x=0.02, ha="left")
    ax.set_title("Every control date gets equal weight, and non-launch placebo rotations test whether differences exceed normal day-to-day noise.",
                 fontsize=10.5, color="#444444", loc="left", pad=4)
    fig.savefig(out / "03_how_we_compare_flights.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def fig04_what_we_found_in_data(out: Path):
    """Plot the exact status breakdown of all 223 June-August primary target records."""
    cats = [
        "Missing/stopped coastal segment\n(>120s gap or >750 kt jump)",
        "Missing matched control flight\non at least 1 of 3 control dates",
        "Gate crossing >10 km apart\n(distance not apples-to-apples)",
        "Passed distance & 10 km screens\n(−0.03 to −0.29 km descriptive diff)",
        "Unresolved flight identity,\nschedule clock, or metadata",
    ]
    vals = [87, 68, 59, 5, 4]
    colors = [RED, AMBER, BLUE, GREEN, GRAY]

    fig, ax = plt.subplots(figsize=(10.8, 5.2), constrained_layout=True)
    _clean(ax)
    ax.set_xticks([])

    y = np.arange(len(cats))
    bars = ax.barh(y, vals, color=colors, height=0.58)
    ax.invert_yaxis()
    for b, v in zip(bars, vals):
        pct = v / 223.0 * 100.0
        ax.text(v + 2, b.get_y() + b.get_height()/2, f"{v} records  ({pct:.1f}%)",
                va="center", fontsize=10.8, fontweight="bold", color="#222222")

    ax.set_yticks(y)
    ax.set_yticklabels(cats, fontsize=10.2, fontweight="bold", color="#222222")
    ax.set_xlim(0, 118)

    fig.suptitle("4. Auditing All 223 June–August Target Records: Exact Status Breakdown", fontsize=15, fontweight="bold", color=NAVY, x=0.02, ha="left")
    ax.set_title("Only 5 records passed the strict 10 km endpoint screen — while 59 had measurable tracks that crossed >10 km apart.",
                 fontsize=10.5, color="#444444", loc="left", pad=12)
    fig.text(0.02, -0.02, "Exact ordered counts from COHORT_EVIDENCE_AUDIT.md across 223 primary June/August LAX–Hawaii records and 669 fixed control-date slots.",
             fontsize=8.2, color="#666666")
    fig.savefig(out / "04_what_we_found_in_223_flights.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def fig05_timing_gap(out: Path):
    """Plot published ZLA CARF window composition and early-cancellation vs. expiry counts."""
    fig, axes = plt.subplots(1, 2, figsize=(11.6, 4.6), constrained_layout=True)

    _clean(axes[0])
    axes[0].set_yticks([])
    axes[0].set_xticks([0, 60, 120, 180, 240])
    axes[0].set_xticklabels(["0 hr", "1 hr", "2 hrs", "3 hrs", "4 hrs"], fontsize=10)
    axes[0].barh([0], [108.2], color=BLUE, height=0.45)
    axes[0].barh([0], [133.4], left=[108.2], color=AMBER, height=0.45)
    axes[0].text(54.1, 0, "108 min\nBefore catalog\nlaunch time", ha="center", va="center", color="white", fontsize=10.2, fontweight="bold")
    axes[0].text(174.9, 0, "133 min (55% of avg window)\nAfter catalog launch time\n(net_utc; release unconfirmed)", ha="center", va="center", color="#222222", fontsize=10.2, fontweight="bold")
    axes[0].set_ylim(-0.6, 0.6)
    axes[0].set_xlim(0, 255)
    axes[0].set_title("Avg Jun/Aug ZLA CARF Window (15 Launches, 4.0 hrs)", fontsize=11.0, fontweight="bold", color=NAVY)

    _clean(axes[1])
    axes[1].set_yticks([])
    b = axes[1].bar(["Notice Cancelled Early\n(Jun 5/8, Jul 5/8, Aug 5/7)", "Notice Expired at\nPublished End"], [15, 8], color=[GREEN, RED], width=0.5)
    for bar, v in zip(b, [15, 8]):
        axes[1].text(bar.get_x() + bar.get_width()/2, v + 0.4, f"{v} of 23\n({v/23*100:.0f}%)", ha="center", va="bottom",
                     fontsize=11, fontweight="bold", color="#222222")
    axes[1].set_ylim(0, 19.0)
    axes[1].tick_params(axis="x", labelsize=10)
    axes[1].set_title("Full Jun–Aug ZLA FAA NOTAM Archive Audit", fontsize=11.2, fontweight="bold", color=NAVY)

    fig.suptitle("5. The Timing Gap: Published Validity ≠ Confirmed Active Closure", fontsize=15, fontweight="bold", color=NAVY, x=0.01, ha="left")
    fig.text(0.01, -0.02, "Catalog launch times (net_utc) are not verified liftoff times, and NOTAM cancellation times do not confirm exact operational airspace release.",
             fontsize=8.2, color="#666666")
    fig.savefig(out / "05_published_warning_vs_reality.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def fig06_real_flight_example(out: Path):
    """Plot 1,298 REAL observed Parquet points for Case 05 (Delta 427) + its 3 matched controls."""
    cm = pd.read_csv(CASE05_MEMBERS)
    pts = pd.read_parquet(AUG_OBS_PTS)
    sub = pts[pts["association_id"].isin(cm["association_id"])].copy()

    fig, ax = plt.subplots(figsize=(10.6, 5.5), constrained_layout=True)
    ax.set_facecolor(OCEAN)
    _draw_land(ax)
    _draw_coastal_zones(ax)

    # Plot 3 real control tracks first, then real target track on top
    used_ctrl_lbl = False
    for r in cm.to_dict("records"):
        aid = r["association_id"]
        t_pts = sub[sub["association_id"] == aid].sort_values("position")
        if t_pts.empty:
            continue
        if r["role"] == "control":
            ax.plot(t_pts["longitude"], t_pts["latitude"], color="#475569", lw=1.8, linestyle="--", alpha=0.85,
                    zorder=5, label="3 Matched Control Days (real radar tracks)" if not used_ctrl_lbl else None)
            used_ctrl_lbl = True
        else:
            ax.plot(t_pts["longitude"], t_pts["latitude"], color=BLUE, lw=3.4, zorder=6,
                    label="Launch-Window Target: DL 427 (Aug 11/12, real track)")

    ax.scatter([-120.57], [34.74], marker="*", s=280, color="#B22222", edgecolor="white", lw=1.0, zorder=7)
    ax.scatter([-118.41], [33.94], marker="o", s=120, color=NAVY, edgecolor="white", lw=1.0, zorder=7)
    ax.text(-120.57, 34.93, "Vandenberg", ha="center", fontsize=10.5, fontweight="bold", color="#9B1B30")
    ax.text(-118.35, 34.12, "LAX", ha="center", fontsize=10.5, fontweight="bold", color=NAVY)

    ax.text(-120.15, 32.55,
            "Observed Facts (Case 05 — Delta 427 HNL→LAX):\n"
            "• Target coastal segment: 169.18 km vs. 169.40 km control mean (−0.22 km)\n"
            "• Real observed track crosses published CARF 08/114 Area A\n"
            "• Without official FAA activation/release logs, we CANNOT infer\n"
            "  whether Area A had already released, was inactive, or cleared at altitude.",
            fontsize=9.5, color="#222222", ha="left",
            bbox=dict(boxstyle="round,pad=0.45", fc="#FFFDF7", ec=AMBER, lw=1.4), zorder=8)

    ax.set_xlim(-121.55, -118.0)
    ax.set_ylim(32.15, 35.25)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.legend(loc="upper right", frameon=True, facecolor="white", fontsize=9.2)

    fig.suptitle("6. Real Track Example (Delta 427): Why Activation/Release Logs Are Essential", fontsize=15, fontweight="bold", color=NAVY, x=0.02, ha="left")
    ax.set_title("Plotted directly from 1,298 observed Sherlock IFF track points (passing 120s/750kt QC) for Case 05 and its 3 matched control days.",
                 fontsize=10.2, color="#444444", loc="left", pad=10)
    fig.text(0.02, -0.02, "No synthetic lines or gap bridging. Crossing a published polygon does not establish active closure, early release, or a violation.",
             fontsize=8.2, color="#666666")
    fig.savefig(out / "06_real_flight_example.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def fig07_gate_and_multiroute_tests(out: Path):
    """New empirical test figure: 121W permutation test (64 cases) + verified multi-corridor placebo check."""
    gate_sum = json.loads((GATE_DIR / "summary.json").read_text(encoding="utf-8"))
    perm = gate_sum["permutation_and_bootstrap"]
    multi_df = pd.read_csv(MULTI_DIR / "corridor_verified_summary.csv")
    multi_plot = multi_df[multi_df["mean_control_flights_100km"] >= 2.0].copy()

    fig, axes = plt.subplots(1, 2, figsize=(12.4, 5.2), constrained_layout=True)

    # Left: 64-case 121W Lateral Shift vs Permutation Null
    _clean(axes[0])
    axes[0].set_yticks([])
    null_low, null_high = perm["permutation_null_p05_p95_abs_121w_km"]
    null_mid = 0.5 * (null_low + null_high)
    obs_abs = perm["observed_mean_abs_121w_shift_km"]
    b_bars = axes[0].bar(
        ["Non-Launch Permutation Null\n(5,000 mission-clustered draws)", "Observed Launch Windows\n(64 complete LAX–Hawaii cases)"],
        [null_mid, obs_abs],
        color=[GRAY, BLUE], width=0.48,
    )
    axes[0].plot([0, 0], [null_low, null_high], color=NAVY, lw=3.0)
    axes[0].text(0, null_high + 4, f"Null 5th–95th:\n{null_low:.0f}–{null_high:.0f} km", ha="center", va="bottom", fontsize=9.5, fontweight="bold", color=NAVY)
    axes[0].text(1, obs_abs + 4, f"{obs_abs:.1f} km\n(p = {perm['permutation_p_greater_abs_121w']:.4f})\nMedian: {gate_sum['launch_day_median_signed_121w_km']:.0f} km (South)",
                 ha="center", va="bottom", fontsize=9.5, fontweight="bold", color=NAVY)
    axes[0].set_ylim(0, 175)
    axes[0].set_title("A. LAX–Hawaii 121°W Crossing Shift (National Cohort)", fontsize=11.5, fontweight="bold", color=NAVY)

    # Right: Multi-corridor 100km presence vs non-launch weekday placebo range
    axes[1].spines["top"].set_visible(False)
    axes[1].spines["right"].set_visible(False)
    y = np.arange(len(multi_plot))
    for i, r in enumerate(multi_plot.to_dict("records")):
        axes[1].plot([r["placebo_p05_signed_diff"], r["placebo_p95_signed_diff"]], [i, i],
                     color="#CBD5E1", lw=9, solid_capstyle="round",
                     label="Non-launch weekday range (5th–95th)" if i == 0 else None, zorder=2)
    axes[1].scatter(multi_plot["mean_signed_flight_diff"], y, s=85, color=RED, zorder=4, label="Launch-window mean diff")
    axes[1].axvline(0, color="#333333", linestyle="--", lw=1.0)
    axes[1].invert_yaxis()
    axes[1].set_yticks(y)
    axes[1].set_yticklabels(multi_plot["corridor"], fontsize=9, fontweight="bold")
    axes[1].set_xlabel("Flight Count Diff Inside 100 km Circle (Launch vs. Clean Controls)", fontsize=9.2, fontweight="bold")
    axes[1].set_title("B. Other Corridors vs. Non-Launch Weekday Noise", fontsize=11.5, fontweight="bold", color=NAVY)
    axes[1].legend(loc="lower right", fontsize=8.2, frameon=True)

    fig.suptitle("7. Statistical Placebo Tests: Strong LAX–Hawaii Shift at 121°W, Minimal Overland Signal",
                 fontsize=14.5, fontweight="bold", color=NAVY, x=0.01, ha="left")
    fig.text(0.01, -0.02,
             "Left: 64 complete fixed LAX–Hawaii cases show larger 121°W lateral shifts on launch days (p=0.0004), explaining the 59 endpoint-screen failures; "
             "Pacific wind/track selection remains a confounder. Right: Single-window 100 km counts sit within normal weekday variance.",
             fontsize=8, color="#555555")
    fig.savefig(out / "07_placebo_and_other_routes_tests.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def fig08_future_flights_in_1_3_5_years(out: Path):
    """Plot 1-, 3-, and 5-year literature-and-assumption estimates of affected flights and miles."""
    df = pd.read_csv(LIT_DIR / "horizon_summary_1_3_5yr.csv")
    h_vals = [1, 3, 5]
    x = np.arange(len(h_vals))
    w = 0.25

    fig, axes = plt.subplots(1, 2, figsize=(12.0, 5.6))
    fig.subplots_adjust(top=0.76, bottom=0.15, left=0.03, right=0.98, wspace=0.08)
    pairs = [
        ("low", "low", "Low Block (4 flts/launch — team assumption)", GREEN),
        ("expected", "medium", "Medium Block (14 flts/launch — team assumption)", AMBER),
        ("high", "high", "High Block (36 flts/launch — FAA upper bound)", RED),
    ]
    x_lbls = ["In 1 Year\n(2027)", "In 3 Years\n(2029)", "In 5 Years\n(2031)"]

    for idx, (scen, tier, lbl, col) in enumerate(pairs):
        sub = df[(df["launch_scenario"] == scen) & (df["impact_tier"] == tier)].set_index("horizon_years").loc[h_vals]
        flights = sub["annual_affected_flights"].to_numpy()
        miles = sub["annual_extra_distance_nm"].to_numpy() * 1.15078 / 1000.0

        b1 = axes[0].bar(x + (idx - 1)*w, flights, w, color=col, label=lbl)
        b2 = axes[1].bar(x + (idx - 1)*w, miles, w, color=col, label=lbl)
        for b, v in zip(b1, flights):
            axes[0].text(b.get_x() + b.get_width()/2, v + 90, f"{v:,.0f}", ha="center", va="bottom", fontsize=9.5, fontweight="bold")
        for b, v in zip(b2, miles):
            axes[1].text(b.get_x() + b.get_width()/2, v + 5, f"{v:,.0f}k", ha="center", va="bottom", fontsize=9.5, fontweight="bold")

    for ax in axes:
        _clean(ax)
        ax.set_yticks([])
        ax.set_xticks(x)
        ax.set_xticklabels(x_lbls, fontsize=11, fontweight="bold")

    axes[0].set_ylim(0, 6400)
    axes[0].set_title("Estimated Affected Flights per Year", fontsize=12.2, fontweight="bold", color=NAVY, pad=10)
    axes[1].set_ylim(0, 355)
    axes[1].set_title("Estimated Extra Statute Miles per Year (Thousands)", fontsize=12.2, fontweight="bold", color=NAVY, pad=10)
    axes[1].legend(loc="upper left", frameon=True, facecolor="white", fontsize=8.8)

    fig.suptitle("8. Scenario Projections in 1, 3, and 5 Years (External Literature + Team Assumptions)", fontsize=15, fontweight="bold", color=NAVY, x=0.02, y=0.97, ha="left")
    fig.text(0.02, 0.885, "Combines EIS launch scenarios (82/100/140) and FAA +1.8%/yr traffic growth with East Coast reroute benchmarks (Kuba 2024; FAA 2023).",
             fontsize=10.2, color="#444444")
    fig.text(0.02, 0.015, "Single-year annual estimates (not cumulative). 4 & 14 flts/launch are team assumptions; 36 is an East Coast upper bound ('up to 36'); not measured VSFB causal effects.",
             fontsize=8.2, color="#666666")
    fig.savefig(out / "08_future_impacts_in_1_3_5_years.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def fig09_scenario_sensitivity(out: Path):
    """Honest closing slide: Scenario sensitivity across assumed per-launch impact blocks (no circular SDI claim)."""
    df = pd.read_csv(LIT_DIR / "horizon_summary_1_3_5yr.csv")
    exp5 = df[(df["horizon_years"] == 5) & (df["launch_scenario"] == "expected")].set_index("impact_tier")

    vals = [
        float(exp5.loc["high", "cumulative_affected_flights"]),
        float(exp5.loc["medium", "cumulative_affected_flights"]),
        float(exp5.loc["low", "cumulative_affected_flights"]),
    ]
    hrs = [
        float(exp5.loc["high", "cumulative_extra_time_hours"]),
        float(exp5.loc["medium", "cumulative_extra_time_hours"]),
        float(exp5.loc["low", "cumulative_extra_time_hours"]),
    ]
    labels = [
        "High Assumption Block\n(36 flts/launch — FAA upper bound)",
        "Medium Assumption Block\n(14 flts/launch — team assumption)",
        "Low Assumption Block\n(4 flts/launch — team assumption)",
    ]
    colors = [RED, AMBER, GREEN]

    fig, ax = plt.subplots(figsize=(10.6, 5.2), constrained_layout=True)
    _clean(ax)
    ax.set_yticks([])

    bars = ax.bar(labels, vals, color=colors, width=0.50)
    for b, v, h in zip(bars, vals, hrs):
        ax.text(b.get_x() + b.get_width()/2, v + 450, f"{v:,.0f} flights\n({h:,.0f} extra hours)",
                ha="center", va="bottom", fontsize=10.8, fontweight="bold", color="#222222")

    ax.annotate(
        "9× scenario spread across\nper-launch impact assumptions\n→ Measuring actual FAA release\ntimes is the #1 data priority",
        xy=(2, vals[2] + 2500), xytext=(1.32, 13600),
        arrowprops=dict(arrowstyle="->,head_width=0.45", color=NAVY, lw=2.2),
        fontsize=10.5, fontweight="bold", color=NAVY, ha="center",
        bbox=dict(boxstyle="round,pad=0.5", fc="#F4F6F9", ec=NAVY, lw=1.4),
    )

    ax.set_ylim(0, 22500)
    ax.tick_params(axis="x", labelsize=10.5)
    fig.suptitle("9. Why Actual Closure Records Matter Most: 5-Year Scenario Sensitivity (491 Launches)", fontsize=14.8, fontweight="bold", color=NAVY, x=0.02, ha="left")
    ax.set_title("Holding 2027–2031 launches fixed at 491 (Expected EIS path), cumulative totals vary 9× between our Low (4) and High (36) blocks.",
                 fontsize=10.2, color="#444444", loc="left", pad=12)
    fig.text(0.02, -0.02, "Illustrates sensitivity to assumed flights/launch (4 vs. 14 vs. 36), not a measured causal effect of FAA SDI at Vandenberg.",
             fontsize=8.2, color="#666666")
    fig.savefig(out / "09_scenario_assumptions_sensitivity.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def main():
    """Generate all nine plain-English story figures into OUT_DIR."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    fig01_rocket_surge(OUT_DIR)
    fig02_where_rockets_meet_planes = fig02_where_they_meet
    fig02_where_rockets_meet_planes(OUT_DIR)
    fig03_how_we_test(OUT_DIR)
    fig04_what_we_found_in_data(OUT_DIR)
    fig05_timing_gap(OUT_DIR)
    fig06_real_flight_example(OUT_DIR)
    fig07_gate_and_multiroute_tests(OUT_DIR)
    fig08_future_flights_in_1_3_5_years(OUT_DIR)
    fig09_scenario_sensitivity(OUT_DIR)
    print(f"Generated 9 verified story figures in {OUT_DIR}")


if __name__ == "__main__":
    main()
