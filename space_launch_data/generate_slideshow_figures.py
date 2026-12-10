"""Generate 8 pure, minimal-text 16:9 widescreen slideshow visuals.

Zero small footer text, zero verbose subtitles, zero text paragraphs:
just one crisp headline + a large, self-explanatory visual with big labels (>=14pt).
Put detailed citations and methodological caveats in your speaker notes / report captions.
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
OUT_DIR = REPO / "impact_modeling" / "slideshow_figures_2026-12-01"

BG = "#FFFFFF"
NAVY = "#122940"
BLUE = "#247BA0"
AMBER = "#F28F3B"
RED = "#D1495B"
GREEN = "#2A9D6F"
GRAY = "#94A3B8"
OCEAN = "#EBF5FB"
LAND = "#ECE8DF"

SLIDE_SIZE = (13.33, 7.5)

plt.rcParams.update({
    "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
    "figure.facecolor": BG,
    "axes.facecolor": BG,
    "axes.edgecolor": "#E2E8F0",
})


def _new_slide(title: str):
    """Create a blank 16:9 widescreen figure with a top-left slide headline."""
    fig = plt.figure(figsize=SLIDE_SIZE, facecolor=BG)
    fig.text(0.05, 0.93, title, fontsize=27, fontweight="bold", color=NAVY, ha="left", va="top")
    return fig


def _clean_ax(ax):
    """Hide top/right/left spines, style the bottom axis line, and disable gridlines."""
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color("#CBD5E1")
    ax.spines["bottom"].set_linewidth(1.4)
    ax.grid(False)


def _draw_land(ax):
    """Draw Natural Earth coastline polygons onto the slide map axis."""
    data = json.loads(LAND_GEOJSON.read_text(encoding="utf-8"))
    for feat in data.get("features", []):
        geom = feat.get("geometry") or {}
        coords = geom.get("coordinates", [])
        polys = [coords] if geom.get("type") == "Polygon" else (coords if geom.get("type") == "MultiPolygon" else [])
        for poly in polys:
            if poly:
                ring = np.asarray(poly[0], dtype=float)
                ax.fill(ring[:, 0], ring[:, 1], facecolor=LAND, edgecolor="#B0AA9E", linewidth=0.8, zorder=1)


def _draw_zones(ax):
    """Overlay published coastal hazard-area polygons (north of 28N) onto the slide map."""
    data = json.loads(CASE05_COMP.read_text(encoding="utf-8"))
    for feat in data.get("features", []):
        geom = feat.get("geometry") or {}
        coords = geom.get("coordinates", [])
        polys = [coords] if geom.get("type") == "Polygon" else (coords if geom.get("type") == "MultiPolygon" else [])
        for poly in polys:
            ring = np.asarray(poly[0], dtype=float)
            # Skip downrange Pacific hazard polygons south of 28N so the coastal map stays focused on Area A/B.
            if ring[:, 1].max() < 28:
                continue
            ax.fill(ring[:, 0], ring[:, 1], facecolor=RED, edgecolor="#9B1B30", alpha=0.36, linewidth=2.0, zorder=3)


def slide01_launch_surge(out: Path):
    """Render slide 1 showing historical Vandenberg launch counts and future EIS scenarios."""
    fig = _new_slide("Vandenberg Rocket Launches Jumped 14×")
    ax = fig.add_axes([0.05, 0.10, 0.77, 0.76])
    _clean_ax(ax)
    ax.set_yticks([])

    past_y = [2021, 2022, 2023, 2024, 2025, 2026]
    past_v = [6, 16, 30, 47, 64, 84]
    ax.bar(past_y, past_v, width=0.60, color=[BLUE]*5 + [NAVY], zorder=3)
    for y, v in zip(past_y, past_v):
        ax.text(y, v + 3.5, f"~{v}" if y == 2026 else str(v), ha="center", va="bottom",
                fontsize=17, fontweight="bold", color=NAVY)

    ax.axvline(2026.5, color="#CBD5E1", linestyle="--", lw=2.0)
    ax.text(2023.4, 142, "ACTUAL", ha="center", fontsize=14, fontweight="bold", color=GRAY)
    ax.text(2029.0, 142, "SCENARIOS", ha="center", fontsize=14, fontweight="bold", color=GRAY)

    fut_y = [2026, 2027, 2029, 2031]
    ax.fill_between(fut_y, [84, 82, 82, 82], [84, 100, 120, 140], color=AMBER, alpha=0.10, zorder=1)
    ax.plot(fut_y, [84, 100, 120, 140], "-o", color=RED, lw=4.2, ms=10)
    ax.plot(fut_y, [84, 91, 100, 100], "-o", color=AMBER, lw=4.4, ms=10)
    ax.plot(fut_y, [84, 82, 82, 82], "--o", color=GREEN, lw=3.6, ms=9)

    ax.text(2031.25, 140, "140 / yr  High", va="center", fontsize=16, fontweight="bold", color=RED)
    ax.text(2031.25, 100, "100 / yr  Cap", va="center", fontsize=16, fontweight="bold", color="#C46D00")
    ax.text(2031.25, 82, "82 / yr   Low", va="center", fontsize=16, fontweight="bold", color=GREEN)

    ax.set_xlim(2020.3, 2031.3)
    ax.set_ylim(0, 158)
    ax.set_xticks([2021, 2022, 2023, 2024, 2025, 2026, 2027, 2029, 2031])
    ax.tick_params(axis="x", labelsize=14.5, length=0, pad=10)
    fig.savefig(out / "slide01_launch_surge.png", dpi=200)
    plt.close(fig)


def slide02_the_overlap(out: Path):
    """Render slide 2 mapping the LAX-Hawaii corridor across published coastal hazard areas."""
    fig = _new_slide("Rocket Zones Cross the Hawaii Flight Path")
    ax = fig.add_axes([0.04, 0.05, 0.92, 0.80])
    ax.set_facecolor(OCEAN)
    _draw_land(ax)
    _draw_zones(ax)

    lax_lat, lax_lon = 33.94, -118.41
    vsfb_lat, vsfb_lon = 34.74, -120.57

    ax.annotate("", xy=(-123.35, 32.12), xytext=(-118.58, 33.88),
                arrowprops=dict(arrowstyle="->,head_width=0.75,head_length=0.9", color=BLUE, lw=6.0), zorder=5)
    ax.scatter([vsfb_lon], [vsfb_lat], marker="*", s=560, color="#B22222", edgecolor="white", lw=1.6, zorder=7)
    ax.scatter([lax_lon], [lax_lat], marker="o", s=240, color=NAVY, edgecolor="white", lw=1.6, zorder=7)

    pill = lambda ec, fc="white": dict(boxstyle="round,pad=0.45", fc=fc, ec=ec, lw=2.0)
    ax.text(-119.55, 35.42, "Vandenberg", fontsize=16, fontweight="bold", color="#9B1B30", ha="center", bbox=pill(RED), zorder=8)
    ax.annotate("", xy=(vsfb_lon + 0.08, vsfb_lat + 0.08), xytext=(-119.8, 35.18), arrowprops=dict(arrowstyle="->", color=RED, lw=2.4), zorder=7)

    ax.text(-117.55, 34.58, "LAX", fontsize=16, fontweight="bold", color=NAVY, ha="center", bbox=pill(NAVY), zorder=8)
    ax.annotate("", xy=(lax_lon + 0.06, lax_lat + 0.06), xytext=(-117.7, 34.34), arrowprops=dict(arrowstyle="->", color=NAVY, lw=2.4), zorder=7)

    ax.text(-122.35, 33.15, "LAX ↔ Hawaii", fontsize=16, fontweight="bold", color=NAVY, ha="center", bbox=pill(BLUE), zorder=8)
    ax.text(-119.65, 31.85, "Hazard Zone", fontsize=16, fontweight="bold", color="#9B1B30", ha="center", bbox=pill(RED, "#FFF5F6"), zorder=8)
    ax.annotate("", xy=(-120.95, 32.35), xytext=(-120.25, 32.02), arrowprops=dict(arrowstyle="->", color=RED, lw=2.4), zorder=7)

    ax.set_xlim(-123.7, -116.8)
    ax.set_ylim(31.1, 36.05)
    ax.set_xticks([])
    ax.set_yticks([])
    fig.savefig(out / "slide02_the_overlap.png", dpi=200)
    plt.close(fig)


def slide03_how_we_tested(out: Path):
    """Render slide 3 illustrating the three-step matched comparison and placebo design."""
    fig = _new_slide("How We Tested: Launch Day vs. 3 Normal Days")
    ax = fig.add_axes([0.04, 0.10, 0.92, 0.74])
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 50)
    ax.axis("off")

    cards = [
        (2, "1", "Launch Day", "Flight during\nlaunch window", RED, "#FFF5F6"),
        (36, "2", "3 Normal Days", "Exact same flight\n& weekday", BLUE, "#F0F8FC"),
        (70, "3", "Compare", "Route shift,\nmiles & placebos", GREEN, "#F0FAF5"),
    ]
    for x, step, big, sub, col, bg in cards:
        ax.add_patch(FancyBboxPatch((x, 5), 28, 40, boxstyle="round,pad=1.0,rounding_size=2.6", fc=bg, ec=col, lw=2.8))
        ax.text(x + 14, 38.5, step, ha="center", va="center", fontsize=18, fontweight="bold", color="white",
                bbox=dict(boxstyle="circle,pad=0.35", fc=col, ec=col))
        ax.text(x + 14, 27.5, big, ha="center", va="center", fontsize=22, fontweight="bold", color=NAVY)
        ax.text(x + 14, 14.5, sub, ha="center", va="center", fontsize=16, color="#334155", linespacing=1.45)

    ax.annotate("", xy=(35.0, 25), xytext=(31.0, 25), arrowprops=dict(arrowstyle="->,head_width=0.7,head_length=0.65", lw=4.0, color=NAVY))
    ax.annotate("", xy=(69.0, 25), xytext=(65.0, 25), arrowprops=dict(arrowstyle="->,head_width=0.7,head_length=0.65", lw=4.0, color=NAVY))
    fig.savefig(out / "slide03_how_we_tested.png", dpi=200)
    plt.close(fig)


def slide04_audit_223(out: Path):
    """Render slide 4 charting the exact audit outcome breakdown for all 223 target records."""
    fig = _new_slide("June & August Audit: Only 5 of 223 Passed Every Screen")
    ax = fig.add_axes([0.34, 0.08, 0.60, 0.76])
    _clean_ax(ax)
    ax.set_xticks([])
    ax.spines["bottom"].set_visible(False)

    labels = [
        "Tracking jumps",
        "Missing normal day",
        "Crossed >10 km apart",
        "Passed every screen",
        "Unresolved metadata",
    ]
    vals = [87, 68, 59, 5, 4]
    cols = [RED, AMBER, BLUE, GREEN, GRAY]
    y = np.arange(len(labels))
    bars = ax.barh(y, vals, color=cols, height=0.60)
    ax.invert_yaxis()
    for b, v in zip(bars, vals):
        ax.text(v + 2.2, b.get_y() + b.get_height()/2, f"{v}  ({v/223*100:.0f}%)",
                va="center", fontsize=17.5, fontweight="bold", color=NAVY)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=17, fontweight="bold", color=NAVY)
    ax.tick_params(axis="y", length=0, pad=14)
    ax.set_xlim(0, 114)
    fig.savefig(out / "slide04_223_flights_audit.png", dpi=200)
    plt.close(fig)


def slide05_warning_vs_reality(out: Path):
    """Render slide 5 contrasting published ZLA window timing with NOTAM cancellation counts."""
    fig = _new_slide("Published Warnings vs. Official FAA Records (Jun–Aug)")
    ax1 = fig.add_axes([0.05, 0.14, 0.42, 0.66])
    _clean_ax(ax1)
    ax1.set_yticks([])
    ax1.barh([0], [108.2], color=BLUE, height=0.46)
    ax1.barh([0], [133.4], left=[108.2], color=AMBER, height=0.46)
    ax1.text(54.1, 0, "1.8 hrs\nBefore", ha="center", va="center", color="white", fontsize=16.5, fontweight="bold")
    ax1.text(174.9, 0, "2.2 hrs (55%)\nAfter Launch", ha="center", va="center", color=NAVY, fontsize=16.5, fontweight="bold")
    ax1.set_xlim(0, 255)
    ax1.set_ylim(-0.6, 0.6)
    ax1.set_xticks([0, 60, 120, 180, 240])
    ax1.set_xticklabels(["0h", "1h", "2h", "3h", "4h"], fontsize=14.5)
    ax1.set_title("Published ZLA Window (Avg. 4.0 hrs)", fontsize=16.5, fontweight="bold", color=NAVY, pad=12)

    ax2 = fig.add_axes([0.55, 0.14, 0.40, 0.66])
    _clean_ax(ax2)
    ax2.set_yticks([])
    months = ["June\n(8)", "July\n(8)", "August\n(7)", "Total\n(23)"]
    cancelled = [5, 5, 5, 15]
    expired = [3, 3, 2, 8]
    x = np.arange(len(months))
    w = 0.36
    b1 = ax2.bar(x - w/2, cancelled, width=w, color=GREEN, label="Cancelled Early (65%)")
    b2 = ax2.bar(x + w/2, expired, width=w, color=RED, label="Expired (35%)")
    for bar, v in zip(b1, cancelled):
        ax2.text(bar.get_x() + bar.get_width()/2, v + 0.35, f"{v}", ha="center", va="bottom",
                 fontsize=17, fontweight="bold", color=NAVY)
    for bar, v in zip(b2, expired):
        ax2.text(bar.get_x() + bar.get_width()/2, v + 0.35, f"{v}", ha="center", va="bottom",
                 fontsize=17, fontweight="bold", color=NAVY)
    ax2.set_ylim(0, 19.5)
    ax2.set_xticks(x)
    ax2.set_xticklabels(months, fontsize=14.5, fontweight="bold", color=NAVY)
    ax2.tick_params(axis="x", length=0, pad=10)
    ax2.legend(loc="upper left", frameon=False, fontsize=14.5)
    ax2.set_title("FAA ZLA Audit: All 23 Launches", fontsize=16.5, fontweight="bold", color=NAVY, pad=12)
    fig.savefig(out / "slide05_warning_vs_reality.png", dpi=200)
    plt.close(fig)


def slide06_real_track(out: Path):
    """Render slide 6 mapping observed Delta 427 and matched control tracks through Area A."""
    cm = pd.read_csv(CASE05_MEMBERS)
    pts = pd.read_parquet(AUG_OBS_PTS)
    sub = pts[pts["association_id"].isin(cm["association_id"])].copy()

    fig = _new_slide("Real Track: Delta 427 Flew Through the Red Zone")
    ax = fig.add_axes([0.04, 0.05, 0.92, 0.80])
    ax.set_facecolor(OCEAN)
    _draw_land(ax)
    _draw_zones(ax)

    target_pts = None
    for r in cm.to_dict("records"):
        if r["role"] == "target":
            target_pts = sub[sub["association_id"] == r["association_id"]].sort_values("position")
            ax.plot(target_pts["longitude"], target_pts["latitude"], color=BLUE, lw=6.0, alpha=0.88, zorder=5,
                    label="Launch Day (Delta 427)")
    used_c = False
    for r in cm.to_dict("records"):
        if r["role"] == "control":
            t_pts = sub[sub["association_id"] == r["association_id"]].sort_values("position")
            if not t_pts.empty:
                ax.plot(t_pts["longitude"], t_pts["latitude"], color="#1E293B", lw=1.8, ls="--", alpha=0.88,
                        zorder=6, label="3 Normal Days" if not used_c else None)
                used_c = True

    if target_pts is not None and len(target_pts) > 10:
        x_end, y_end = float(target_pts["longitude"].iloc[-1]), float(target_pts["latitude"].iloc[-1])
        x_prev, y_prev = float(target_pts["longitude"].iloc[-10]), float(target_pts["latitude"].iloc[-10])
        ax.annotate("", xy=(x_end + 0.09, y_end), xytext=(x_prev, y_prev),
                    arrowprops=dict(arrowstyle="->,head_width=0.6,head_length=0.7", color=BLUE, lw=4.0), zorder=7)
        ax.text(-121.40, 34.26, "Hawaii →", fontsize=15.5, fontweight="bold", color=BLUE, ha="left", zorder=8)

    ax.scatter([-120.57], [34.74], marker="*", s=460, color="#B22222", edgecolor="white", lw=1.4, zorder=7)
    ax.scatter([-118.41], [33.94], marker="o", s=200, color=NAVY, edgecolor="white", lw=1.4, zorder=7)
    ax.text(-120.57, 34.93, "Vandenberg", ha="center", fontsize=15, fontweight="bold", color="#9B1B30")
    ax.text(-118.35, 34.13, "LAX", ha="center", fontsize=15, fontweight="bold", color=NAVY)

    ax.annotate(
        "Same path (−0.2 km)\nRelease time unknown",
        xy=(-120.72, 34.04), xytext=(-119.55, 32.78),
        arrowprops=dict(arrowstyle="->,head_width=0.5", color=AMBER, lw=2.8),
        fontsize=15.5, fontweight="bold", color=NAVY, ha="center",
        bbox=dict(boxstyle="round,pad=0.55", fc="white", ec=AMBER, lw=2.2), zorder=8,
    )

    ax.set_xlim(-121.55, -118.0)
    ax.set_ylim(32.15, 35.25)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.legend(loc="upper right", frameon=True, facecolor="white", fontsize=14.5)
    fig.savefig(out / "slide06_real_flight_map.png", dpi=200)
    plt.close(fig)


def slide07_what_tests_found(out: Path):
    """Render slide 7 comparing the 121W offshore shift test and 100 km corridor traffic diffs."""
    gate_sum = json.loads((GATE_DIR / "summary.json").read_text(encoding="utf-8"))
    perm = gate_sum["permutation_and_bootstrap"]
    multi_df = pd.read_csv(MULTI_DIR / "corridor_verified_summary.csv").set_index("corridor")

    fig = _new_slide("Our Tests: Hawaii Shifted South, Overland Stayed Flat")

    ax1 = fig.add_axes([0.05, 0.12, 0.34, 0.69])
    _clean_ax(ax1)
    ax1.set_yticks([])
    # Display the 5th-95th percentile mission-clustered permutation null range alongside the observed shift.
    null_lo, null_hi = perm["permutation_null_p05_p95_abs_121w_km"]
    obs = perm["observed_mean_abs_121w_shift_km"]
    ax1.bar(["Normal\nDays", "Launch\nDays"], [(null_lo + null_hi)/2, obs], color=[GRAY, BLUE], width=0.52)
    ax1.plot([0, 0], [null_lo, null_hi], color=NAVY, lw=4.0)
    ax1.text(0, null_hi + 4, f"{null_lo:.0f}–{null_hi:.0f} km", ha="center", va="bottom", fontsize=15.5, fontweight="bold", color=NAVY)
    ax1.text(1, obs + 4, f"{obs:.0f} km\np = 0.0004", ha="center", va="bottom", fontsize=16, fontweight="bold", color=NAVY)
    ax1.set_ylim(0, 165)
    ax1.tick_params(axis="x", labelsize=15, length=0, pad=10)
    ax1.set_title("Hawaii Offshore Shift", fontsize=17, fontweight="bold", color=NAVY, pad=12)

    ax2 = fig.add_axes([0.62, 0.12, 0.33, 0.69])
    _clean_ax(ax2)
    ax2.set_xticks([])
    ax2.spines["bottom"].set_visible(False)
    picks = [
        ("Outbound → Hawaii", float(multi_df.loc["Outbound -> Hawaii (All Departures)", "aggregate_pct_diff"]), RED),
        ("Pacific → LAX", float(multi_df.loc["Pacific/Hawaii Arrival -> LAX", "aggregate_pct_diff"]), AMBER),
        ("Other Domestic", float(multi_df.loc["Other Domestic", "aggregate_pct_diff"]), GRAY),
        ("CA North–South", float(multi_df.loc["California North-South / Coastal", "aggregate_pct_diff"]), BLUE),
        ("Asia / Pacific", float(multi_df.loc["Trans-Pacific / Asia-Oceania", "aggregate_pct_diff"]), GREEN),
        ("Overland → SoCal", float(multi_df.loc["California / Domestic -> SoCal", "aggregate_pct_diff"]), BLUE),
    ]
    y = np.arange(len(picks))
    ax2.barh(y, [p[1] for p in picks], color=[p[2] for p in picks], height=0.58)
    ax2.axvline(0, color=NAVY, lw=1.6)
    ax2.invert_yaxis()
    ax2.set_yticks(y)
    ax2.set_yticklabels([p[0] for p in picks], fontsize=15, fontweight="bold", color=NAVY)
    ax2.tick_params(axis="y", length=0, pad=12)
    for i, (_, v, _) in enumerate(picks):
        lbl = "0%" if abs(v) < 0.5 else f"{v:+.0f}%"
        if v < -10:
            ax2.text(v - 3.0, i, lbl, va="center", ha="right", fontsize=15.5, fontweight="bold", color=NAVY)
        else:
            ax2.text(max(0, v) + 2.8, i, lbl, va="center", ha="left", fontsize=15.5, fontweight="bold", color=NAVY)
    ax2.set_xlim(-82, 24)
    ax2.set_title("100 km Traffic Change", fontsize=17, fontweight="bold", color=NAVY, pad=12)
    fig.savefig(out / "slide07_what_our_tests_found.png", dpi=200)
    plt.close(fig)


def slide08_future_estimates(out: Path):
    """Render slide 8 showing external-literature scenario estimates at 1, 3, and 5 years."""
    df = pd.read_csv(LIT_DIR / "horizon_summary_1_3_5yr.csv")
    h_vals = [1, 3, 5]
    x = np.arange(len(h_vals))
    w = 0.25

    # External-literature scenario bars (not observed Vandenberg causal effects).
    fig = _new_slide("Estimated Flights Rerouted: 1, 3 & 5 Years")

    ax1 = fig.add_axes([0.05, 0.12, 0.50, 0.69])
    _clean_ax(ax1)
    ax1.set_yticks([])
    pairs = [
        ("low", "low", "Low (4 / launch)", GREEN),
        ("expected", "medium", "Medium (14 / launch)", AMBER),
        ("high", "high", "High (36 / launch)", RED),
    ]
    for idx, (scen, tier, lbl, col) in enumerate(pairs):
        sub = df[(df["launch_scenario"] == scen) & (df["impact_tier"] == tier)].set_index("horizon_years").loc[h_vals]
        vals = sub["annual_affected_flights"].to_numpy()
        bars = ax1.bar(x + (idx - 1)*w, vals, w, color=col, label=lbl)
        for b, v in zip(bars, vals):
            ax1.text(b.get_x() + b.get_width()/2, v + 120, f"{v:,.0f}", ha="center", va="bottom",
                     fontsize=13, fontweight="bold", color=NAVY)
    ax1.set_xticks(x)
    ax1.set_xticklabels(["2027", "2029", "2031"], fontsize=16, fontweight="bold")
    ax1.tick_params(axis="x", length=0, pad=10)
    ax1.set_ylim(0, 6400)
    ax1.legend(loc="upper left", frameon=True, facecolor="white", fontsize=13.5)
    ax1.set_title("Per Year", fontsize=17, fontweight="bold", color=NAVY, pad=12)

    ax2 = fig.add_axes([0.62, 0.12, 0.34, 0.69])
    _clean_ax(ax2)
    ax2.set_yticks([])
    exp5 = df[(df["horizon_years"] == 5) & (df["launch_scenario"] == "expected")].set_index("impact_tier")
    s_vals = [float(exp5.loc["high", "cumulative_affected_flights"]),
              float(exp5.loc["medium", "cumulative_affected_flights"]),
              float(exp5.loc["low", "cumulative_affected_flights"])]
    b2 = ax2.bar(["High\n(36 / launch)", "Med\n(14 / launch)", "Low\n(4 / launch)"], s_vals, color=[RED, AMBER, GREEN], width=0.55)
    for b, v in zip(b2, s_vals):
        ax2.text(b.get_x() + b.get_width()/2, v + 500, f"{v:,.0f}", ha="center", va="bottom",
                 fontsize=15.5, fontweight="bold", color=NAVY)
    ax2.set_ylim(0, 22200)
    ax2.tick_params(axis="x", labelsize=14, length=0, pad=10)
    ax2.set_title("5-Year Total (491 Launches)", fontsize=17, fontweight="bold", color=NAVY, pad=12)
    fig.savefig(out / "slide08_future_estimates.png", dpi=200)
    plt.close(fig)


def main():
    """Regenerate all eight 16:9 widescreen slideshow figures into OUT_DIR."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    slide01_launch_surge(OUT_DIR)
    slide02_the_overlap(OUT_DIR)
    slide03_how_we_tested(OUT_DIR)
    slide04_audit_223(OUT_DIR)
    slide05_warning_vs_reality(OUT_DIR)
    slide06_real_track(OUT_DIR)
    slide07_what_tests_found(OUT_DIR)
    slide08_future_estimates(OUT_DIR)
    print(f"Regenerated 8 clean minimal-text 16:9 slides in {OUT_DIR}")


if __name__ == "__main__":
    main()
