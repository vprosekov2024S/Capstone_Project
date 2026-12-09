"""Joint historical-event resampling for sourced Vandenberg launch scenarios."""
import numpy as np
import pandas as pd

from memo_common import (finite_number, fresh_output, is_true, manifest,
                         read_table, require_columns, write_json)

PRIMARY_METRICS = ["additional_distance_km", "potentially_affected_flights", "excess_flagged_flights"]
SCENARIO_COLUMNS = ["scenario", "year", "annual_launch_count", "traffic_multiplier",
                    "launch_count_basis", "source_or_assumption", "traffic_basis",
                    "traffic_source_or_assumption"]
COST_COLUMNS = ["assumption_id", "speed_km_per_min", "fuel_us_gallons_per_minute",
                "nonfuel_usd_per_minute", "fuel_price_usd_per_gallon",
                "nonfuel_rate_excludes_fuel", "source_or_assumption"]


def historical_sample(events):
    """Validate `events` and filter to `projection_eligible` rows with complete finite primary impact vectors."""
    require_columns(events, ["event_id", "projection_eligible", *PRIMARY_METRICS], "historical impacts")
    if events.event_id.fillna("").astype(str).str.strip().eq("").any() or events.event_id.duplicated().any():
        raise ValueError("Historical event IDs must be unique and nonempty")
    retained = events[events.projection_eligible.map(is_true)].copy()
    if len(retained) < 2:
        raise ValueError("Prediction needs at least two complete, projection-reviewed events")
    for c in [*PRIMARY_METRICS, "additional_time_min"]:
        if c in retained:
            retained[c] = pd.to_numeric(retained[c], errors="coerce")
    if not np.isfinite(retained[PRIMARY_METRICS].to_numpy()).all():
        raise ValueError("Every retained event needs the complete joint primary-impact vector")
    if (retained.potentially_affected_flights < 0).any():
        raise ValueError("Potentially affected flight counts cannot be negative")
    metrics = list(PRIMARY_METRICS)
    if "additional_time_min" in retained and np.isfinite(retained.additional_time_min).all():
        metrics.append("additional_time_min")
    return retained, metrics


def validate_scenarios(scenarios):
    """Validate sourced `low`, `expected`, and `high` launch counts and traffic multipliers for every modeled year."""
    require_columns(scenarios, SCENARIO_COLUMNS, "scenarios")
    if scenarios.empty or scenarios.duplicated(["scenario", "year"]).any():
        raise ValueError("Supply unique scenario/year rows")
    f = scenarios.copy()
    for c in ["source_or_assumption", "traffic_source_or_assumption"]:
        if f[c].fillna("").astype(str).str.strip().eq("").any():
            raise ValueError(f"Every scenario needs {c}")
    if not f.launch_count_basis.isin(["published_vandenberg", "team_assumption"]).all():
        raise ValueError("Launch counts need published_vandenberg or team_assumption basis; national forecasts are not site forecasts")
    if not f.traffic_basis.isin(["published_forecast", "team_assumption"]).all():
        raise ValueError("Traffic basis must be published_forecast or team_assumption")
    f["year"] = [finite_number(x, "year", minimum=2000, integer=True) for x in f.year]
    f["annual_launch_count"] = [finite_number(x, "annual_launch_count", minimum=0, integer=True)
                                 for x in f.annual_launch_count]
    f["traffic_multiplier"] = [finite_number(x, "traffic_multiplier", minimum=0)
                                for x in f.traffic_multiplier]
    if not f.scenario.isin(["low", "expected", "high"]).all():
        raise ValueError("Scenario names must be low, expected, high")
    for _, g in f.groupby("year"):
        if set(g.scenario) != {"low", "expected", "high"}:
            raise ValueError("Every modeled year needs low, expected, and high scenarios")
        counts = g.set_index("scenario").annual_launch_count
        if not counts["low"] <= counts["expected"] <= counts["high"]:
            raise ValueError("Launch counts must increase from low to expected to high")
    return f


def joint_draws(events, metrics, launch_count, traffic_multiplier, runs, rng):
    """A multinomial count vector samples whole events and preserves metric dependence."""
    values = events[metrics].to_numpy(dtype=float)
    result = np.empty((runs, len(metrics)))
    # Bound temporary count-matrix size even for a large historical catalog.
    batch_size = max(1, min(1000, 1000000 // len(events)))
    for first in range(0, runs, batch_size):
        count = min(batch_size, runs - first)
        weights = rng.multinomial(launch_count, np.full(len(events), 1 / len(events)), size=count)
        result[first:first + count] = traffic_multiplier * (weights @ values)
    return result


def holdout(events, metrics, minimum_events=8):
    """Leave entire events out; the empirical simulation expectation is the sample mean."""
    if len(events) < minimum_events:
        return dict(status="insufficient_events", events=len(events), minimum_events=minimum_events,
                    note="No claim of validated prediction accuracy"), pd.DataFrame()
    rows = []
    for i in range(len(events)):
        train = events.drop(events.index[i])
        for metric in metrics:
            predicted = float(train[metric].mean())
            observed = float(events.iloc[i][metric])
            rows.append(dict(event_id=events.iloc[i].event_id, metric=metric,
                observed=observed, simulation_expected=predicted, historical_average=predicted,
                absolute_error=abs(predicted - observed)))
    frame = pd.DataFrame(rows)
    mae = frame.groupby("metric").absolute_error.mean().to_dict()
    return dict(status="leave_one_event_out", events=len(events), simulation_expected_mae=mae,
        historical_average_mae=mae, outperforms_historical_average=False,
        note="Unstratified empirical resampling and the historical average have identical expectations; no accuracy improvement is claimed"), frame


def validate_costs(costs):
    """Validate distinct cost assumption IDs, non-fuel exclusivity, documented sources, finite rates, and positive speeds."""
    require_columns(costs, COST_COLUMNS, "cost assumptions")
    if costs.empty or costs.assumption_id.fillna("").eq("").any() or costs.assumption_id.duplicated().any():
        raise ValueError("Cost assumptions need distinct nonempty IDs")
    f = costs.copy()
    if not f.nonfuel_rate_excludes_fuel.map(is_true).all():
        raise ValueError("The nonfuel rate must exclude fuel to prevent double counting")
    if f.source_or_assumption.fillna("").astype(str).str.strip().eq("").any():
        raise ValueError("Every cost assumption needs documented rate/price/speed sources or assumptions")
    for c in ["fuel_us_gallons_per_minute", "nonfuel_usd_per_minute", "fuel_price_usd_per_gallon"]:
        f[c] = [finite_number(x, c, minimum=0) for x in f[c]]
    for value in f.speed_km_per_min:
        if str(value).strip():
            if finite_number(value, "speed_km_per_min", minimum=0) == 0:
                raise ValueError("Speed must be positive when provided")
    return f


def secondary_draws(draws, metrics, assumption):
    """Convert simulated distance or reviewed direct time draws into secondary time, fuel gallon, and dollar cost arrays."""
    if "additional_time_min" in metrics:
        minutes = draws[:, metrics.index("additional_time_min")]
        basis = "reviewed_direct_time"
    else:
        speed = finite_number(assumption["speed_km_per_min"], "speed required without direct time", minimum=0)
        if speed == 0:
            raise ValueError("Distance-based time requires positive speed")
        minutes = draws[:, metrics.index("additional_distance_km")] / speed
        basis = "distance_over_assumed_ground_speed"
    gallons = minutes * assumption["fuel_us_gallons_per_minute"]
    dollars = gallons * assumption["fuel_price_usd_per_gallon"] + minutes * assumption["nonfuel_usd_per_minute"]
    return {"secondary_time_min": minutes, "additional_fuel_us_gallons": gallons,
            "additional_cost_usd": dollars}, basis


def summary_row(values, **details):
    """Compute mean, median, 5th percentile, and 95th percentile statistics for `values` merged with `details`."""
    low, median, high = np.quantile(values, [.05, .5, .95])
    return dict(**details, mean=float(np.mean(values)), median=float(median),
                p05=float(low), p95=float(high))


def predict(events_path, scenarios_path, out, *, costs_path=None, runs=10000, seed=2026):
    """Run multinomial joint-event resampling across validated scenarios and optional cost assumptions, writing summaries and diagnostics."""
    if runs < 100:
        raise ValueError("Use at least 100 simulation runs")
    all_events = read_table(events_path)
    events, metrics = historical_sample(all_events)
    scenarios = validate_scenarios(read_table(scenarios_path))
    costs = validate_costs(read_table(costs_path)) if costs_path else None
    inputs = [events_path, scenarios_path, *([costs_path] if costs_path else [])]
    # Validate cost feasibility before creating a run directory.
    if costs is not None and "additional_time_min" not in metrics:
        for value in costs.speed_km_per_min:
            if finite_number(value, "speed required without direct time", minimum=0) == 0:
                raise ValueError("Distance-based time requires positive speed")
    out = fresh_output(out, inputs)
    rng = np.random.default_rng(seed)
    summaries, simulations, secondary = [], [], []
    for scenario in scenarios.sort_values(["year", "scenario"]).to_dict("records"):
        draws = joint_draws(events, metrics, scenario["annual_launch_count"], scenario["traffic_multiplier"], runs, rng)
        frame = pd.DataFrame(draws, columns=metrics)
        frame.insert(0, "run", np.arange(runs))
        frame["scenario"], frame["year"] = scenario["scenario"], scenario["year"]
        simulations.append(frame)
        for i, metric in enumerate(metrics):
            summaries.append(summary_row(draws[:, i], **scenario, metric=metric))
        if costs is not None:
            for assumption in costs.to_dict("records"):
                extra, basis = secondary_draws(draws, metrics, assumption)
                for metric, values in extra.items():
                    secondary.append(summary_row(values, scenario=scenario["scenario"], year=scenario["year"],
                        assumption_id=assumption["assumption_id"], metric=metric, time_basis=basis,
                        source_or_assumption=assumption["source_or_assumption"]))
    pd.DataFrame(summaries).to_csv(out / "scenario_summary.csv", index=False)
    pd.concat(simulations, ignore_index=True).to_parquet(out / "scenario_runs.parquet", index=False)
    pd.DataFrame(secondary, columns=["scenario", "year", "assumption_id", "metric", "time_basis",
        "source_or_assumption", "mean", "median", "p05", "p95"]).to_csv(out / "secondary_impacts.csv", index=False)
    validation, predictions = holdout(events, metrics)
    write_json(out / "prediction_validation.json", validation)
    predictions.reindex(columns=["event_id", "metric", "observed", "simulation_expected", "historical_average",
                                "absolute_error"]).to_csv(out / "held_out_events.csv", index=False)
    return manifest(out, "predict", inputs, dict(seed=seed, runs=runs),
        historical_candidate_events=len(all_events), historical_retained_events=len(events),
        event_ids=events.event_id.tolist(), metrics=metrics,
        direct_time_omitted="additional_time_min" not in metrics, validation=validation,
        notes=["Each draw keeps historical event metrics together; no per-metric event selection.",
               "Traffic multipliers scale impact independently of annual Vandenberg launch counts.",
               "Potentially affected flights are projected routing flags, not confirmed causal flight counts.",
               "5th-95th percentiles are conditional scenario ranges, not guaranteed forecasts or confidence intervals.",
               "Empirical event resampling does not include unobserved event types or all estimation uncertainty.",
               "Overall historical distribution used; no unsupported timing/closure strata.",
               "Secondary assumptions are fleet/phase aggregate rates and preserve signed changes.",
               "Use multiple cost assumption rows and scenario traffic/launch values for sensitivity analysis."])
