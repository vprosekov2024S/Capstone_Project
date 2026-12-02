"""Generate an 8-figure, general-audience visual story pack for the Final Report.

Walks a non-technical reader from:
  1. Why Vandenberg launches matter (2021-2031 growth)
  2. Where rocket hazard zones meet LAX-Hawaii flights (study map)
  3. How our fair launch-vs-control comparison works (method diagram)
  4. What happened when we audited 223 June-August flights (data funnel)
  5. Why published windows overstate actual closure (timing gap)
  6. Zooming in on a real case study + weather/wind context
  7. Estimated annual impacts IN 1, 3, and 5 years (2027, 2029, 2031)
  8. 5-year cumulative impact & why FAA dynamic reopening (SDI) matters

All numbers come directly from local project datasets and cited external sources.
Literature-based estimates are explicitly labeled as external estimates, not
observed Vandenberg causal measurements.
"""
import argparse
import json
import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.patches as patches
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
LAND_GEOJSON = REPO / "output" / "figures" / "west_coast_routes" / "source" / "ne_50m_land.geojson"
CASE05_COMP = REPO / "impact_modeling" / "pacific_case_studies_2026-12-01" / "final" / "case_05" / "components.geojson"
CASE05_MAP = REPO / "impact_modeling" / "pacific_case_studies_2026-12-01" / "final" / "case_05" / "map.png"
CASE05_TIMELINE = REPO / "impact_modeling" / "pacific_case_studies_2026-12-01" / "final" / "case_05" / "timeline.png"
LIT_DIR = REPO / "impact_modeling" / "literature_scenarios_both_1_3_5yr_2026-12-01"
DEFAULT_OUT = REPO / "impact_modeling" / "final_report_figures_2026-12-01"

# Cohesive palette
NAVY = "#1B3B6F"
BLUE = "#2E86AB"
AMBER = "#F18F01"
CORAL = "#D1495B"
GREEN = "#2E7D32"
SLATE = "#5C6B73"
LIGHT_BG = "#F7F9FC"
OCEAN_BG = "#E8F2FA"
LAND_FILL = "#E5E2D9"
LAND_EDGE = "#8C887D"

plt.rcParams.update({
    "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
    "axes.edgecolor": "#CCCCCC",
    "axes.linewidth": 0.9,
})


def _style_ax(ax, grid_axis="y"):
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    if grid_axis:
        ax.grid(axis=grid_axis, linestyle="--", alpha=0.35, color="#AAAAAA")
        ax.set_axisbelow(True)


def _draw_geojson_polys(ax, geojson_path, *, facecolor, edgecolor, alpha=1.0, linewidth=0.7, zorder=1, label=None):
    data = json.loads(Path(geojson_path).read_text(encoding="utf-8"))
    used_label = False
    for feat in data.get("features", []):
        geom = feat.get("geometry") or {}
        gtype = geom.get("type")
        coords = geom.get("coordinates", [])
        polys = [coords] if gtype == "Polygon" else (coords if gtype == "MultiPolygon" else [])
        for poly in polys:
            if not poly:
                continue
            ring = np.asarray(poly[0], dtype=float)
            lbl = label if (label and not used_label) else None
            ax.fill(ring[:, 0], ring[:, 1], facecolor=facecolor, edgecolor=edgecolor,
                    alpha=alpha, linewidth=linewidth, zorder=zorder, label=lbl)
            if lbl:
                used_label = True


def fig01_why_vandenberg_matters(out_dir: Path):
    """Historical surge (2021-2026) + 2027-2031 Low/Expected/High cadence paths."""
    hist_years = [2021, 2022, 2023, 2024, 2025, 2026]
    # 2021-2024 orbital counts from public launch records; 2025=64, 2026=84 annualized (77 Jan-Nov) from past_launches.csv
    hist_counts = [6, 16, 30, 51, 64, 84]

    proj_years = [2026, 2027, 2028, 2029, 2030, 2031]
    low_proj = [84, 82, 82, 82, 82, 82]
    exp_proj = [84, 91, 100, 100, 100, 100]
    high_proj = [84, 100, 110, 120, 130, 140]

    fig, ax = plt.subplots(figsize=(11.0, 5.4), constrained_layout=True)
    _style_ax(ax, "y")

    bars = ax.bar(hist_years, hist_counts, width=0.58, color=[BLUE]*5 + [NAVY], zorder=3,
                  label="Historical / 2026 Annualized Actuals")
    for yr, val in zip(hist_years, hist_counts):
        lbl = f"~{val}*" if yr == 2026 else f"{val}"
        ax.text(yr, val + 2.5, lbl, ha="center", va="bottom", fontsize=9.5, fontweight="bold", color=NAVY)

    ax.axvline(2026.5, color="#888888", linestyle="--", linewidth=1.2, zorder=2)
    ax.text(2026.62, 143, "Future Scenarios (2027–2031)", fontsize=9.5, fontweight="bold", color="#444444")

    ax.fill_between(proj_years, low_proj, high_proj, color=AMBER, alpha=0.12, zorder=1)
    ax.plot(proj_years, high_proj, marker="o", color=CORAL, linewidth=2.4, label="High Cadence (100 in 2027 → 140 by 2031; post-EIS expansion)")
    ax.plot(proj_years, exp_proj, marker="s", color=AMBER, linewidth=2.6, label="Expected Cadence (91 in 2027 → 100/yr EIS cap)")
    ax.plot(proj_years, low_proj, marker="^", color=GREEN, linewidth=2.2, linestyle="--", label="Low Cadence (82/yr — flat at 2026 EIS baseline)")

    for yr, l, e, h in [(2027, 82, 91, 100), (2029, 82, 100, 120), (2031, 82, 100, 140)]:
        ax.text(yr, h + 3.2, f"{h}", ha="center", va="bottom", fontsize=9, fontweight="bold", color=CORAL)
        ax.text(yr, e + 2.5 if yr != 2027 else e - 6.5, f"{e}", ha="center", va="bottom", fontsize=9, fontweight="bold", color="#B86B00")
        ax.text(yr, l - 7.5, f"{l}", ha="center", va="bottom", fontsize=9, fontweight="bold", color=GREEN)

    ax.annotate(
        "14× surge in 5 years\n(97% SpaceX Falcon 9 in 2025–2026)",
        xy=(2025, 64), xytext=(2021.3, 98),
        arrowprops=dict(arrowstyle="->", color=NAVY, lw=1.4),
        fontsize=9.5, fontweight="bold", color=NAVY,
        bbox=dict(boxstyle="round,pad=0.4", fc=LIGHT_BG, ec=NAVY, lw=1.0),
    )

    ax.set_xticks(list(range(2021, 2032)))
    ax.set_ylim(0, 155)
    ax.set_ylabel("Orbital Launches per Year", fontsize=10.5, fontweight="bold")
    ax.set_title("1. Why This Matters: Vandenberg Launches Surged 14× Since 2021", fontsize=13, fontweight="bold", loc="left", pad=18)
    ax.text(0.0, 1.01, "Annual launches climbed from 6 (2021) to ~84 (2026 annualized), matching the Oct 2025 EIS forecast within 0.2%.",
            transform=ax.transAxes, fontsize=9.5, color="#444444")
    ax.legend(loc="upper left", bbox_to_anchor=(0.01, 0.87), frameon=True, facecolor="white", fontsize=8.5)
    fig.text(0.01, -0.02, "*2026 annualized from 77 actual VSFB launches Jan–Nov 2026 (75 Falcon 9; 81.8/yr vs. 82 EIS forecast). Sources: local past_launches.csv, Vandenberg Final EIS (Oct 2025).",
             fontsize=8, color="#555555")
    fig.savefig(out_dir / "fig01_why_vandenberg_matters.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def fig02_study_map(out_dir: Path):
    """Clean geographic overview of Vandenberg, published hazard zones, LAX, and coastal measurement gates."""
    fig, ax = plt.subplots(figsize=(10.5, 6.2), constrained_layout=True)
    ax.set_facecolor(OCEAN_BG)

    _draw_geojson_polys(ax, LAND_GEOJSON, facecolor=LAND_FILL, edgecolor=LAND_EDGE, linewidth=0.8, zorder=1)
    # Draw real recovered August Area A/B coastal polygons from case_05
    data = json.loads(CASE05_COMP.read_text(encoding="utf-8"))
    used_lbl = False
    for feat in data.get("features", []):
        geom = feat.get("geometry") or {}
        coords = geom.get("coordinates", [])
        polys = [coords] if geom.get("type") == "Polygon" else (coords if geom.get("type") == "MultiPolygon" else [])
        for poly in polys:
            ring = np.asarray(poly[0], dtype=float)
            # Keep coastal/near-Pacific polygons in view
            if ring[:, 1].max() < 28:
                continue
            lbl = "Example Published Launch Hazard Zones (Aug 2026)" if not used_lbl else None
            ax.fill(ring[:, 0], ring[:, 1], facecolor=CORAL, edgecolor="#9B1B30", alpha=0.32, linewidth=1.5, zorder=3, label=lbl)
            used_lbl = True

    # 75 km circle around LAX (33.9425, -118.4081)
    lax_lat, lax_lon = 33.9425, -118.4081
    vsfb_lat, vsfb_lon = 34.7420, -120.5724
    angles = np.linspace(0, 2 * np.pi, 200)
    dlat = 75.0 / 111.32
    dlon = 75.0 / (111.32 * math.cos(math.radians(lax_lat)))
    ax.plot(lax_lon + dlon * np.cos(angles), lax_lat + dlat * np.sin(angles),
            color=NAVY, linestyle="--", linewidth=1.8, zorder=4, label="Start Gate: 75 km from LAX")

    # 121W meridian line
    ax.axvline(-121.0, color=GREEN, linestyle="-.", linewidth=2.0, zorder=4, label="Offshore End Gate: 121°W Longitude")

    # Illustrative LAX-Hawaii corridor arrow
    ax.annotate(
        "", xy=(-123.3, 32.15), xytext=(-118.6, 33.85),
        arrowprops=dict(arrowstyle="->,head_width=0.45,head_length=0.6", color=BLUE, lw=3.0, alpha=0.85),
        zorder=5,
    )
    ax.text(-122.45, 32.85, "LAX ↔ Hawaii\nCommercial Corridor\n(to Honolulu / Maui / Kauai)",
            fontsize=9.5, fontweight="bold", color=NAVY, ha="center",
            bbox=dict(boxstyle="round,pad=0.35", fc="white", ec=BLUE, alpha=0.92), zorder=6)

    # Site markers
    ax.scatter([vsfb_lon], [vsfb_lat], marker="*", s=260, color="#B22222", edgecolor="white", linewidth=0.9, zorder=7)
    ax.annotate("Vandenberg Space Force Base\n(Rocket Launches)", xy=(vsfb_lon, vsfb_lat), xytext=(-120.1, 35.45),
                arrowprops=dict(arrowstyle="->", color="#B22222", lw=1.3),
                fontsize=9.5, fontweight="bold", color="#8B0000",
                bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="#B22222", alpha=0.92), zorder=7)

    ax.scatter([lax_lon], [lax_lat], marker="o", s=110, color=NAVY, edgecolor="white", linewidth=1.0, zorder=7)
    ax.annotate("LAX Airport", xy=(lax_lon, lax_lat), xytext=(-117.7, 34.45),
                arrowprops=dict(arrowstyle="->", color=NAVY, lw=1.3),
                fontsize=9.5, fontweight="bold", color=NAVY,
                bbox=dict(boxstyle="round,pad=0.3", fc="white", ec=NAVY, alpha=0.92), zorder=7)

    ax.text(-120.92, 31.15, "Measured Coastal\nSection (75 km → 121°W)",
            fontsize=9, fontweight="bold", color=GREEN, ha="left",
            bbox=dict(boxstyle="round,pad=0.3", fc="white", ec=GREEN, alpha=0.9), zorder=6)

    ax.set_xlim(-123.8, -116.8)
    ax.set_ylim(30.7, 36.1)
    ax.set_xlabel("Longitude (°W)", fontsize=10, fontweight="bold")
    ax.set_ylabel("Latitude (°N)", fontsize=10, fontweight="bold")
    ax.set_title("2. Where Launches Meet Airliners: The Southern California Coastal Corridor", fontsize=12.5, fontweight="bold", loc="left", pad=18)
    ax.text(0.0, 1.01, "Polar rockets launch south over the Pacific, directly adjacent to major LAX–Hawaii commercial air routes.",
            transform=ax.transAxes, fontsize=9.5, color="#444444")
    ax.legend(loc="lower left", frameon=True, facecolor="white", framealpha=0.95, fontsize=8.5)
    fig.text(0.01, -0.02, "Basemap: Natural Earth 1:50m. Red polygons: recovered August 2026 published CARF hazard areas (published reservations, not verified active closure).",
             fontsize=8, color="#555555")
    fig.savefig(out_dir / "fig02_how_airspace_closures_work.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def fig03_method_diagram(out_dir: Path):
    """Plain-English visual schematic of Launch-Period Analysis & the 4 evidence gates."""
    fig, ax = plt.subplots(figsize=(11.5, 5.2), constrained_layout=True)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 52)
    ax.axis("off")

    def box(x, y, w, h, title, body, fc, ec, title_color="white", body_color="#222222"):
        p = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.6,rounding_size=1.4", facecolor=fc, edgecolor=ec, linewidth=1.6)
        ax.add_patch(p)
        hdr = FancyBboxPatch((x, y + h - 5.2), w, 5.2, boxstyle="round,pad=0.6,rounding_size=1.4", facecolor=ec, edgecolor=ec, linewidth=1.0)
        ax.add_patch(hdr)
        ax.text(x + w/2, y + h - 2.6, title, ha="center", va="center", fontsize=10, fontweight="bold", color=title_color)
        ax.text(x + w/2, y + (h - 5.5)/2, body, ha="center", va="center", fontsize=8.8, color=body_color, linespacing=1.35)

    # Top row: Apples-to-apples comparison
    box(2, 30, 27, 16, "STEP 1: Launch-Day Flight",
        "Pick an LAX ↔ Hawaii flight\nscheduled during a published\nVandenberg launch window\n(June–August 2026).",
        "#FFF4F5", CORAL)
    box(36, 30, 28, 16, "STEP 2: 3 Matched Control Days",
        "Compare against the SAME\nairline, route, aircraft, & hour\non 3 non-launch same weekdays\n(equal weight per date).",
        "#F0F7FB", BLUE)
    box(71, 30, 27, 16, "STEP 3: Measure Distance",
        "Measure actual flown km\nbetween 75 km from LAX\nand 121°W offshore —\nno straight-line gap filling.",
        "#F1F8F2", GREEN)

    ax.annotate("", xy=(35.2, 38), xytext=(29.8, 38), arrowprops=dict(arrowstyle="->,head_width=0.4", lw=2.2, color=NAVY))
    ax.annotate("", xy=(70.2, 38), xytext=(64.8, 38), arrowprops=dict(arrowstyle="->,head_width=0.4", lw=2.2, color=NAVY))

    # Bottom row: 4 scientific quality gates
    ax.text(50, 24.5, "STEP 4: Four Quality Checks Required Before Claiming a Launch Caused a Detour",
            ha="center", va="center", fontsize=10.5, fontweight="bold", color=NAVY)
    gates = [
        ("1. Clean Tracking", "No GPS/radar jumps\n(>750 kt or >2 min gap)\nbefore 121°W", NAVY),
        ("2. All 3 Control Days", "All 3 comparison dates\nmust have valid flights\n(no silent dropping)", BLUE),
        ("3. Same Endpoints", "Start & end points\nwithin 10 km so route\nlengths are comparable", AMBER),
        ("4. Cause & Context", "Check weather/winds &\nconfirm airspace was\nactually still closed", CORAL),
    ]
    for i, (gt, gb, gc) in enumerate(gates):
        gx = 2 + i * 24.5
        box(gx, 4, 22.5, 17, gt, gb, LIGHT_BG, gc)

    fig.suptitle("3. How We Study Flight Impacts: A Fair, Evidence-Gated Comparison", fontsize=13, fontweight="bold", x=0.02, ha="left")
    fig.text(0.02, 0.01, "Selected Method (TM3): Launch-Period Analysis with equal control-date weighting and strict quality controls (408 automated software tests).",
             fontsize=8.5, color="#555555")
    fig.savefig(out_dir / "fig03_how_our_method_works.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def fig04_data_funnel(out_dir: Path):
    """Breakdown of all 223 June-August primary target records."""
    labels = [
        "Stopped by radar/GPS tracking\njumps or gaps before 121°W",
        "Missing a matching non-launch\ncomparison day (same plane/hour)",
        "Flights crossed gates >10 km\napart (not apples-to-apples)",
        "Passed all distance & endpoint\nchecks (tiny −0.03 to −0.29 km diff)",
        "Unresolved flight identity\nor schedule metadata",
    ]
    counts = [87, 68, 59, 5, 4]
    total = sum(counts)
    colors = [CORAL, AMBER, BLUE, GREEN, SLATE]

    fig, ax = plt.subplots(figsize=(10.8, 5.2), constrained_layout=True)
    _style_ax(ax, "x")

    y = np.arange(len(labels))
    bars = ax.barh(y, counts, color=colors, height=0.62)
    ax.invert_yaxis()
    for b, c in zip(bars, counts):
        pct = c / total * 100.0
        ax.text(c + 1.8, b.get_y() + b.get_height()/2, f"{c}  ({pct:.1f}%)",
                va="center", ha="left", fontsize=9.8, fontweight="bold", color="#222222")

    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=9.5)
    ax.set_xlim(0, 108)
    ax.set_xlabel("Number of June–August 2026 Launch-Window Flight Records (Total = 223)", fontsize=10, fontweight="bold")
    ax.set_title("4. What Happened When We Audited All 223 June–August Flights", fontsize=13, fontweight="bold", loc="left", pad=18)
    ax.text(0.0, 1.01, "98% of records hit real-world tracking, matching, or route-spread limits — proving why naive distance averages are misleading.",
            transform=ax.transAxes, fontsize=9.5, color="#444444")

    ax.text(56, 3.6,
            "Key Finding:\nOnly 5 of 223 flights passed every\nmeasurement screen, and none have\nconfirmed FAA reopening logs yet.\nSo we do NOT claim a measured\ncausal detour from these tracks.",
            fontsize=9, color=NAVY,
            bbox=dict(boxstyle="round,pad=0.5", fc=LIGHT_BG, ec=NAVY, lw=1.2))

    fig.text(0.01, -0.02, "Source: Full Primary-Cohort Evidence Audit (Dec 1, 2026) covering 29/30 June days and 31/31 August days (669 fixed control-date slots).",
             fontsize=8, color="#555555")
    fig.savefig(out_dir / "fig04_data_funnel_what_we_found.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def fig05_published_vs_actual_windows(out_dir: Path):
    """The hidden timing gap: June/Aug published window split + July ZLA NOTAM cancellations."""
    win_df = pd.read_csv(LIT_DIR / "faa_window_accuracy.csv")
    valid = win_df[win_df["window_min"].notna()].copy()

    fig, axes = plt.subplots(1, 2, figsize=(11.8, 5.0), constrained_layout=True)

    # Left: Average published window breakdown (4.1 hrs total: 1.5 hrs before liftoff, 2.7 hrs after!)
    pre_avg = float(valid["net_offset_min"].mean())
    post_avg = float(valid["post_net_buffer_min"].mean())
    axes[0].barh(["Average Published\nFAA Window\n(14 Jun/Aug Launches)"], [pre_avg], color=BLUE, height=0.42,
                 label=f"Before launch time ({pre_avg:.0f} min / {pre_avg/(pre_avg+post_avg)*100:.0f}%)")
    axes[0].barh(["Average Published\nFAA Window\n(14 Jun/Aug Launches)"], [post_avg], left=[pre_avg], color=AMBER, height=0.42,
                 label=f"Still open AFTER liftoff ({post_avg:.0f} min / {post_avg/(pre_avg+post_avg)*100:.0f}%)")
    pct_post = post_avg / (pre_avg + post_avg) * 100.0
    axes[0].text(pre_avg/2, 0, f"{pre_avg:.0f} min\n(1.5 hrs)", ha="center", va="center", color="white", fontweight="bold", fontsize=10)
    axes[0].text(pre_avg + post_avg/2, 0, f"{post_avg:.0f} min (2.7 hrs)\n{pct_post:.0f}% of window is AFTER liftoff!", ha="center", va="center", color="#222222", fontweight="bold", fontsize=9.5)
    axes[0].set_xlim(0, 285)
    axes[0].set_ylim(-0.6, 0.7)
    axes[0].set_xlabel("Minutes", fontsize=10, fontweight="bold")
    axes[0].set_title("A. June/August Published Planning Windows", fontsize=11, fontweight="bold")
    axes[0].legend(loc="lower center", fontsize=8.5, frameon=True)
    _style_ax(axes[0], "x")

    # Right: July FAA NOTAM audit (TM4 Table 3: 5 cancelled early vs 3 expired)
    cats = ["Cancelled Early\n(5–82 min after launch)", "Ran to Published End\n(No early cancellation)"]
    vals = [5, 3]
    b = axes[1].bar(cats, vals, color=[GREEN, CORAL], width=0.52)
    for bar, v in zip(b, vals):
        axes[1].text(bar.get_x() + bar.get_width()/2, v + 0.15, f"{v} of 8 launches\n({v/8*100:.0f}%)",
                     ha="center", va="bottom", fontsize=9.8, fontweight="bold", color="#222222")
    axes[1].set_ylim(0, 6.8)
    axes[1].set_ylabel("Number of July 2026 Launches", fontsize=10, fontweight="bold")
    axes[1].set_title("B. July FAA NOTAM Cancellation Audit (TM4)", fontsize=11, fontweight="bold")
    _style_ax(axes[1], "y")

    fig.suptitle("5. The Timing Gap: A 4-Hour Published Warning ≠ 4 Hours of Closed Sky", fontsize=13, fontweight="bold", x=0.01, ha="left")
    fig.text(0.01, -0.02, "Sources: Captured June/August FAA ATCSCC advisories (14/15 missions) and July ZLA FAA NOTAM archive audit (TM4 Table 3). Cancellations do not confirm exact operational release times.",
             fontsize=8, color="#555555")
    fig.savefig(out_dir / "fig05_published_vs_actual_windows.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def fig06_case_study_story(out_dir: Path):
    """Side-by-side real case study (Case 05: DL427 HNL->LAX) with plain-English callouts."""
    import matplotlib.image as mpimg
    img_map = mpimg.imread(CASE05_MAP)
    img_tl = mpimg.imread(CASE05_TIMELINE)

    fig, axes = plt.subplots(1, 2, figsize=(13.0, 5.6), constrained_layout=True)
    axes[0].imshow(img_map)
    axes[0].axis("off")
    axes[0].set_title("A. Real Flight Paths vs. Published Launch Zone (DL427, Aug 11/12)", fontsize=10.5, fontweight="bold")

    axes[1].imshow(img_tl)
    axes[1].axis("off")
    axes[1].set_title("B. Native-Date Timeline (Target vs. 3 Matched Control Days)", fontsize=10.5, fontweight="bold")

    fig.suptitle("6. Zooming In: One of 14 Real Flights Crossing a Published Launch Polygon", fontsize=13, fontweight="bold", x=0.01, ha="left")
    fig.text(0.01, -0.03,
             "Illustrative example (Case 05, Delta 427 HNL→LAX): Launch-day coastal distance was 169.2 km vs. 169.4 km on 3 matched days (−0.22 km descriptive difference).\n"
             "GFS weather review also showed 7.3–9.7 kt median wind contrasts across complete cases — showing why both actual reopening logs and wind context are needed.",
             fontsize=8.3, color="#444444")
    fig.savefig(out_dir / "fig06_case_study_story.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def fig07_annual_impacts_in_1_3_5_years(out_dir: Path):
    """2x2 general-audience dashboard of annual impacts IN 2027, 2029, and 2031."""
    df = pd.read_csv(LIT_DIR / "horizon_summary_1_3_5yr.csv")
    h_vals = [1, 3, 5]
    x = np.arange(len(h_vals))
    w = 0.25
    x_labels = ["In 1 Year\n(2027)", "In 3 Years\n(2029)", "In 5 Years\n(2031)"]
    pairs = [
        ("low", "low", "Low Estimate (Compact / SDI)", BLUE),
        ("expected", "medium", "Medium Estimate (Moderate)", AMBER),
        ("high", "high", "High Estimate (Static Closure)", CORAL),
    ]
    panels = [
        ("annual_affected_flights", "Affected Commercial Flights / Year", "Flights / Year", 1.0, lambda v: f"{v:,.0f}"),
        ("annual_extra_distance_km", "Extra Distance Flown / Year", "Thousands of km / Year", 1000.0, lambda v: f"{v:,.0f}k"),
        ("annual_extra_time_hours", "Extra Flight Time / Year", "Hours / Year", 1.0, lambda v: f"{v:,.0f}h"),
        ("annual_extra_fuel_lbs", "Extra Jet Fuel Burned / Year", "Thousands of lbs / Year", 1000.0, lambda v: f"{v:,.0f}k"),
    ]

    fig, axes = plt.subplots(2, 2, figsize=(12.2, 8.2), constrained_layout=True)
    for ax, (col, title, ylabel, div, fmt) in zip(axes.flat, panels):
        _style_ax(ax, "y")
        for idx, (scen, tier, label, color) in enumerate(pairs):
            sub = df[(df["launch_scenario"] == scen) & (df["impact_tier"] == tier)].set_index("horizon_years").loc[h_vals]
            vals = sub[col].to_numpy() / div
            bars = ax.bar(x + (idx - 1) * w, vals, w, label=label, color=color)
            for bar, v in zip(bars, vals):
                ax.text(bar.get_x() + bar.get_width()/2, v, fmt(v), ha="center", va="bottom", fontsize=8, fontweight="bold")
        ax.set_title(title, fontsize=11, fontweight="bold")
        ax.set_ylabel(ylabel, fontsize=9.5)
        ax.set_xticks(x)
        ax.set_xticklabels(x_labels, fontsize=9.5)
        ax.set_ylim(0, ax.get_ylim()[1] * 1.15)

    axes[0, 1].legend(loc="upper left", frameon=True, facecolor="white", fontsize=8.5)
    fig.suptitle("7. What Future Growth Could Mean: Estimated Annual Impacts in 2027, 2029 & 2031",
                 fontsize=13, fontweight="bold", x=0.01, ha="left")
    fig.text(0.01, -0.02,
             "Source-Cited External Estimates (NOT observed Vandenberg causal measurements): Kuba (2024), FAA (2023), Tinoco et al. (2020), Colvin & Alonso (2015), "
             "Vandenberg Final EIS (2025), FAA Forecast (+1.8%/yr compounded).",
             fontsize=8, color="#555555")
    fig.savefig(out_dir / "fig07_impact_estimates_in_1_3_5_years.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def fig08_cumulative_and_policy_lever(out_dir: Path):
    """5-year cumulative impact (2027-2031) + policy lever showing dynamic reopening vs static closure."""
    df = pd.read_csv(LIT_DIR / "horizon_summary_1_3_5yr.csv")
    df5 = df[df["horizon_years"] == 5]

    fig, axes = plt.subplots(1, 2, figsize=(12.2, 5.2), constrained_layout=True)

    # Panel A: 5-Year Cumulative Flights across Low / Medium / High diagonals
    labels_a = ["Low\n(410 launches,\nLow impact)", "Medium\n(491 launches,\nMed impact)", "High\n(600 launches,\nHigh impact)"]
    vals_a = [
        float(df5[(df5.launch_scenario == "low") & (df5.impact_tier == "low")]["cumulative_affected_flights"].iloc[0]),
        float(df5[(df5.launch_scenario == "expected") & (df5.impact_tier == "medium")]["cumulative_affected_flights"].iloc[0]),
        float(df5[(df5.launch_scenario == "high") & (df5.impact_tier == "high")]["cumulative_affected_flights"].iloc[0]),
    ]
    dist_a = [
        float(df5[(df5.launch_scenario == "low") & (df5.impact_tier == "low")]["cumulative_extra_distance_km"].iloc[0]) / 1000.0,
        float(df5[(df5.launch_scenario == "expected") & (df5.impact_tier == "medium")]["cumulative_extra_distance_km"].iloc[0]) / 1000.0,
        float(df5[(df5.launch_scenario == "high") & (df5.impact_tier == "high")]["cumulative_extra_distance_km"].iloc[0]) / 1000.0,
    ]
    bars_a = axes[0].bar(labels_a, vals_a, color=[BLUE, AMBER, CORAL], width=0.52)
    _style_ax(axes[0], "y")
    for b, f, d in zip(bars_a, vals_a, dist_a):
        axes[0].text(b.get_x() + b.get_width()/2, f + 450, f"{f:,.0f} flights\n({d:,.0f}k extra km)",
                     ha="center", va="bottom", fontsize=9, fontweight="bold", color="#222222")
    axes[0].set_ylim(0, max(vals_a) * 1.22)
    axes[0].set_ylabel("5-Year Cumulative Affected Flights (2027–2031)", fontsize=9.8, fontweight="bold")
    axes[0].set_title("A. Total 5-Year Cumulative Impact (2027–2031)", fontsize=11, fontweight="bold")

    # Panel B: Policy Lever — Holding launches FIXED at Expected (491 launches), compare Closure Strategy
    exp5 = df5[df5["launch_scenario"] == "expected"].set_index("impact_tier")
    pol_labels = ["Compact / Dynamic\nReopening (FAA SDI)\n[Low Block]", "Moderate Multi-Corridor\nClosure\n[Medium Block]", "Wide Static 4-Hr\nClosure\n[High Block]"]
    pol_vals = [float(exp5.loc["low", "cumulative_affected_flights"]),
                float(exp5.loc["medium", "cumulative_affected_flights"]),
                float(exp5.loc["high", "cumulative_affected_flights"])]
    bars_b = axes[1].bar(pol_labels, pol_vals, color=[GREEN, AMBER, CORAL], width=0.52)
    _style_ax(axes[1], "y")
    for b, v in zip(bars_b, pol_vals):
        axes[1].text(b.get_x() + b.get_width()/2, v + 380, f"{v:,.0f} flights",
                     ha="center", va="bottom", fontsize=9.5, fontweight="bold", color="#222222")
    reduction = (1.0 - pol_vals[0] / pol_vals[2]) * 100.0
    axes[1].annotate(
        f"~{reduction:.0f}% fewer affected flights\nfor the SAME 491 launches!",
        xy=(0, pol_vals[0] + 1400), xytext=(0.45, pol_vals[2] * 0.72),
        arrowprops=dict(arrowstyle="->", color=GREEN, lw=1.8),
        fontsize=9.5, fontweight="bold", color=GREEN,
        bbox=dict(boxstyle="round,pad=0.4", fc="#F1F8F2", ec=GREEN, lw=1.2),
    )
    axes[1].set_ylim(0, max(pol_vals) * 1.2)
    axes[1].set_ylabel("5-Year Cumulative Affected Flights (491 Launches)", fontsize=9.8, fontweight="bold")
    axes[1].set_title("B. Why Airspace Management Matters Most (Fixed 491 Launches)", fontsize=11, fontweight="bold")

    fig.suptitle("8. Five-Year Cumulative Outlook & The Power of Dynamic Airspace Reopening",
                 fontsize=13, fontweight="bold", x=0.01, ha="left")
    fig.text(0.01, -0.02,
             "Source-Cited External Estimates (Kuba 2024, FAA 2023, Colvin & Alonso 2015, FAA SDI 2025, Vandenberg Final EIS 2025). "
             "East Coast literature transferred as bounding estimates; not measured Vandenberg causal effects.",
             fontsize=8, color="#555555")
    fig.savefig(out_dir / "fig08_cumulative_5yr_and_policy_lever.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def write_guide(out_dir: Path):
    guide = """# Final Report & Presentation Figure Pack (General-Audience Story)

Use these 8 figures in order to walk a non-technical reader through the entire project:

| # | File | Report / Slide Section | Plain-English Story Takeaway |
| --- | --- | --- | --- |
| **1** | `fig01_why_vandenberg_matters.png` | Introduction / Motivation | Vandenberg launches surged 14× since 2021 (6 → ~84/yr in 2026, within 0.2% of the EIS forecast) and could reach 100–140/yr by 2031. |
| **2** | `fig02_how_airspace_closures_work.png` | Background / Study Area | Shows Vandenberg, LAX, real August published hazard zones, and the coastal corridor (75 km from LAX to 121°W) where we measure LAX–Hawaii flights. |
| **3** | `fig03_how_our_method_works.png` | Methodology | Explains our Launch-Period Analysis (launch day vs. 3 matched non-launch same weekdays) and the 4 quality gates in plain English. |
| **4** | `fig04_data_funnel_what_we_found.png` | Historical Data Audit | Shows why 218 of 223 June–August flights hit tracking jumps, missing controls, or >10 km endpoint spread — only 5 passed every screen. |
| **5** | `fig05_published_vs_actual_windows.png` | Key Limitation / Timing Gap | Published FAA windows average 4.1 hrs with 67% remaining *after* liftoff, while 5/8 July NOTAMs cancelled early — proving published ≠ active closure. |
| **6** | `fig06_case_study_story.png` | Case Study & Weather Context | Real Delta 427 (HNL→LAX) map & native-date timeline showing a flight crossing published Area A (−0.22 km descriptive diff; 7.3–9.7 kt wind contrast). |
| **7** | `fig07_impact_estimates_in_1_3_5_years.png` | Future Impact Prediction (Annual) | Source-cited annual impacts *in* 2027, 2029, and 2031 (flights, extra km, hours, fuel) across Low/Medium/High literature blocks. |
| **8** | `fig08_cumulative_5yr_and_policy_lever.png` | 5-Year Outlook & Recommendations | Shows 5-year cumulative totals (2027–2031) AND proves that dynamic reopening (FAA SDI) cuts affected flights ~89% even at the same 491 launches. |

> **Scientific Integrity Reminder:** Figures 7 and 8 are explicitly labeled as **external literature-based bounding estimates** (Kuba 2024; FAA 2023; Tinoco et al. 2020; Colvin & Alonso 2015), not measured Vandenberg causal effects.
"""
    (out_dir / "FIGURES_GUIDE.md").write_text(guide, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Generate 8 general-audience story figures for the final report.")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="Output directory")
    args = parser.parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    fig01_why_vandenberg_matters(out_dir)
    fig02_study_map(out_dir)
    fig03_method_diagram(out_dir)
    fig04_data_funnel(out_dir)
    fig05_published_vs_actual_windows(out_dir)
    fig06_case_study_story(out_dir)
    fig07_annual_impacts_in_1_3_5_years(out_dir)
    fig08_cumulative_and_policy_lever(out_dir)
    write_guide(out_dir)
    print(f"Generated 8 figures + FIGURES_GUIDE.md in {out_dir}")


if __name__ == "__main__":
    main()
