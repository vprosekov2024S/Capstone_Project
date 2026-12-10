"""Make scenario figures and paired traffic sensitivities from reviewed events."""

import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import StrMethodFormatter
import numpy as np
import pandas as pd

from memo_common import finite_number, fresh_output, identity, read_table, write_json
from scenario_prediction import PRIMARY_METRICS, historical_sample, joint_draws, summary_row, validate_scenarios

SCENARIO_ORDER = ("low", "expected", "high")
COLORS = ("#46a9a2", "#235b84", "#aa532f")
DISPLAY_METRICS = {
    "additional_distance_km": "Annual additional distance (km)",
    "potentially_affected_flights": "Annual potentially affected flights (model flags)",
}
DEFAULT_MULTIPLIERS = (1.016, 1.018, 1.021)


def synthetic_sample():
    """Return a small invented event sample for visibly labeled illustration-only runs."""
    return pd.DataFrame({
        "event_id": [f"synthetic-{i}" for i in range(1, 7)],
        "additional_distance_km": [-18, 30, 42, 79, 110, 140],
        "potentially_affected_flights": [1, 0, 3, 3, 5, 6],
        "excess_flagged_flights": [-1, -2, 0, 1, 2, 3],
    })


def traffic_summary(draws_unscaled, metrics, multipliers, **details):
    """Rescale identical unscaled Monte Carlo draws across each traffic multiplier."""
    return [summary_row(draws_unscaled[:, i] * multiplier, **details, metric=metric,
                        traffic_multiplier=multiplier)
            for multiplier in multipliers for i, metric in enumerate(metrics)]


def sample_sensitivity(events, metrics, launch_count, multiplier):
    """Annual expectations when one entire event is removed, including outliers."""
    if len(events) < 3:
        return []
    scaled = events[metrics].multiply(launch_count * multiplier)
    totals = scaled.sum()
    baseline = totals / len(events)
    return [dict(omitted_event_id=event_id, metric=metric,
                 all_events_expected=baseline[metric],
                 without_event_expected=(totals[metric] - scaled.iloc[i][metric]) / (len(events) - 1))
            for i, event_id in enumerate(events.event_id) for metric in metrics]


def save(figure, out, name):
    """Save a Matplotlib figure in both PNG and SVG formats and close it to free memory."""
    for extension in ("png", "svg"):
        figure.savefig(out / f"{name}.{extension}", dpi=180, facecolor=figure.get_facecolor())
    plt.close(figure)


def plot_year(frame, year, draws, metrics, out, synthetic):
    """Plot annual launch-count scenarios and 5th/95th-percentile distribution histograms for one year."""
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 11, "axes.spines.top": False,
                         "axes.spines.right": False, "text.color": "#172c41", "axes.labelcolor": "#172c41"})
    fig, ax = plt.subplots(figsize=(9, 4.6), layout="constrained", facecolor="#f7fafc")
    scenario_rows = frame.set_index("scenario").loc[list(SCENARIO_ORDER)]
    counts = scenario_rows.annual_launch_count
    bars = ax.barh(["Low", "Expected", "High"], counts, color=COLORS, height=.54)
    ax.bar_label(bars, padding=8, fontsize=13, fontweight="bold")
    ax.set(xlim=(0, max(1, counts.max() * 1.15)), xlabel="Annual Vandenberg launches")
    ax.set_title(f"{year} Vandenberg launch scenarios\nPlanning assumptions used by the team",
                 loc="left", fontweight="bold", pad=15)
    ax.invert_yaxis()
    ax.set_axisbelow(True)
    ax.grid(axis="x", alpha=.23)
    save(fig, out, f"launch_scenarios_{year}")

    fig, axes = plt.subplots(1, 2, figsize=(13.5, 5.7), layout="constrained", facecolor="#f7fafc")
    title = "Synthetic illustration only | Invented events" if synthetic else "Annual scenario distributions"
    fig.suptitle(f"{title}\n{year} scenarios • Dotted lines mark the 5th and 95th percentiles",
                 fontsize=17, fontweight="bold")
    for (metric, label), ax in zip(DISPLAY_METRICS.items(), axes):
        i = metrics.index(metric)
        # Share common histogram bin edges across scenarios so step curves are directly comparable.
        bins = np.histogram_bin_edges(np.concatenate([a[:, i] for a in draws.values()]), bins=35)
        for name, color in zip(SCENARIO_ORDER, COLORS):
            values = draws[name][:, i]
            row = scenario_rows.loc[name]
            caption = f"{name.capitalize()} · {row.annual_launch_count} launches · ×{row.traffic_multiplier:g}"
            # Weight each draw by 100/N so bar heights represent percentage of Monte Carlo runs.
            ax.hist(values, bins=bins, histtype="step", color=color, linewidth=2,
                    label=caption, weights=np.full(len(values), 100 / len(values)))
            for q in np.quantile(values, [.05, .95]):
                ax.axvline(q, color=color, linestyle=":", linewidth=1.5, alpha=.82)
        ax.set(xlabel=label, ylabel="Simulations per bin (%)")
        ax.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
        ax.grid(axis="y", alpha=.23)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="outside lower center", ncols=3, frameon=False, fontsize=10)
    save(fig, out, f"{'synthetic_' if synthetic else ''}scenario_distributions_{year}")


def plot_traffic(year, launches, baseline, multipliers, out):
    """Plot percentage change in annual traffic scaling factor relative to the baseline multiplier."""
    if baseline == 0:
        return
    values = np.asarray(multipliers)
    fig, ax = plt.subplots(figsize=(9, 4.6), layout="constrained", facecolor="#f7fafc")
    change = (values / baseline - 1) * 100
    ax.axhline(0, color="#6b7f8e", linewidth=1)
    ax.plot(values, change, marker="o", color=COLORS[1])
    ax.set(xlabel="Assumed traffic multiplier", ylabel="Change in annual scaling factor (%)")
    ax.xaxis.set_major_formatter(StrMethodFormatter("{x:.3f}"))
    ax.set_title(f"{year} traffic sensitivity with {launches:g} launches held fixed\n"
                 f"Relative to ×{baseline:g} using the same draws",
                 loc="left", fontweight="bold", pad=15)
    ax.grid(alpha=.23)
    save(fig, out, f"traffic_scaling_{year}")


def run(scenarios_path, out, *, events_path=None, synthetic=False, multipliers=DEFAULT_MULTIPLIERS,
        runs=10000, seed=2026):
    """Execute paired traffic and leave-one-event-out sensitivity runs, saving tables, figures, and manifest."""
    if synthetic == (events_path is not None):
        raise ValueError("Choose exactly one of reviewed historical events or the synthetic illustration")
    if runs < 100:
        raise ValueError("Use at least 100 simulation runs")
    scenarios = validate_scenarios(read_table(scenarios_path))
    events, metrics = ((synthetic_sample(), PRIMARY_METRICS) if synthetic
                       else historical_sample(read_table(events_path)))
    inputs = [scenarios_path, *([events_path] if events_path is not None else [])]
    multipliers = sorted({finite_number(x, "traffic multiplier", minimum=0) for x in multipliers})
    # Create fresh output directory only after input validation passes.
    out = fresh_output(out, inputs)
    basis = "synthetic illustration only" if synthetic else "reviewed historical events"
    rng = np.random.default_rng(seed)
    summaries, traffic, omission = [], [], []
    for year, frame in scenarios.groupby("year"):
        draws = {}
        for row in frame.sort_values("scenario").itertuples():
            details = dict(year=year, scenario=row.scenario, annual_launch_count=row.annual_launch_count,
                           evidence_basis=basis)
            # Draw once with multiplier=1 so paired traffic sensitivities rescale identical Monte Carlo paths.
            unscaled = joint_draws(events, metrics, row.annual_launch_count, 1, runs, rng)
            scaled = unscaled * row.traffic_multiplier
            draws[row.scenario] = scaled
            values = sorted({*multipliers, row.traffic_multiplier})
            paired = traffic_summary(unscaled, metrics, values, **details)
            traffic.extend(paired)
            summaries.extend(item for item in paired if item["traffic_multiplier"] == row.traffic_multiplier)
            omission.extend(dict(**details, traffic_multiplier=row.traffic_multiplier, **item) for item in
                            sample_sensitivity(events, metrics, row.annual_launch_count, row.traffic_multiplier))
        plot_year(frame, year, draws, metrics, out, synthetic)
        expected = frame.set_index("scenario").loc["expected"]
        plot_traffic(year, expected.annual_launch_count, expected.traffic_multiplier,
                     sorted({*multipliers, expected.traffic_multiplier}), out)
    prefix = "synthetic_" if synthetic else ""
    summary_name = "synthetic_scenario_summary.csv" if synthetic else "sensitivity_scenario_summary.csv"
    pd.DataFrame(summaries).to_csv(out / summary_name, index=False)
    pd.DataFrame(traffic).to_csv(out / f"{prefix}paired_traffic_sensitivity.csv", index=False)
    if omission:
        pd.DataFrame(omission).to_csv(out / f"{prefix}sample_sensitivity.csv", index=False)
    write_json(out / "figure_manifest.json", dict(evidence_basis=basis, runs=runs, seed=seed,
        sample_events=len(events), sample_sensitivity_available=bool(omission),
        source_files=[identity(p) for p in inputs],
        implementation=[identity(Path(__file__).with_name(name)) for name in
                        ("prediction_sensitivity.py", "scenario_prediction.py", "memo_common.py")],
        notes=["Traffic sensitivity rescales identical draws within each launch scenario and year.",
               "Sample sensitivity compares expectations when removing each entire event. It is not holdout validation.",
               "5th to 95th percentiles are conditional on the sample, scenario and simple traffic scaling."]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--events", type=Path, help="Historical model's historical_event_impacts.csv")
    source.add_argument("--synthetic", action="store_true", help="Use visibly labeled invented events")
    parser.add_argument("--scenarios", type=Path, default=Path(__file__).with_name("memo_inputs") / "forecast_scenarios.csv")
    parser.add_argument("--multiplier", type=float, action="append", help="Traffic sensitivity value, repeat as needed")
    parser.add_argument("--runs", type=int, default=10000)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    run(args.scenarios, args.out, events_path=args.events, synthetic=args.synthetic,
        multipliers=args.multiplier or DEFAULT_MULTIPLIERS, runs=args.runs, seed=args.seed)
