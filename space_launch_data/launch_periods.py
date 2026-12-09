"""TM3 launch-period comparisons, with reviewed windows and route-mix adjustment."""
import numpy as np
import pandas as pd
from pyproj import Geod

from memo_common import (PACIFIC, finite_number, fresh_output, is_true, manifest,
                         read_table, require_columns, utc, write_json)
from memo_tracks import COHORT_COLUMNS, validate_cohort

WINDOW_REVIEWS = ["timing_verified", "weather_reviewed", "traffic_reviewed",
                  "other_restrictions_reviewed", "restriction_catalog_reviewed"]
WINDOW_COLUMNS = ["window_id", "event_id", "kind", "start_utc", "end_utc", "time_basis",
                  "timing_source", *WINDOW_REVIEWS, "review_source", "projection_reviewed"]
COMPARISON_COLUMNS = ["launch_window_id", "control_window_id", "comparison_reviewed", "source"]
GROUP_COLUMNS = ["origin", "destination", "aircraft_category", "measurement_scope", "scope_id",
                 "weekday", "hour_block"]
MEASUREMENT_COLUMNS = ["track_quality_ok", "distance_km", "start_longitude", "start_latitude",
                       "end_longitude", "end_latitude"]
METRICS = ["additional_distance_km", "potentially_affected_flights", "excess_flagged_flights",
           "additional_time_min"]


def validate_inputs(windows, comparisons, observations):
    """Validate window, comparison, and observation tables, physical-flight isolation, and field/reference-time usability."""
    require_columns(windows, WINDOW_COLUMNS, "windows")
    require_columns(comparisons, COMPARISON_COLUMNS, "comparisons")
    require_columns(observations, COHORT_COLUMNS + MEASUREMENT_COLUMNS, "observations")
    if windows.empty or comparisons.empty:
        raise ValueError("Populate the window catalog and reviewed comparisons first")
    for col in ["window_id", "kind", "start_utc", "end_utc", "timing_source", "time_basis"]:
        if windows[col].fillna("").astype(str).str.strip().eq("").any():
            raise ValueError(f"windows: nonempty {col} required")
    if windows.window_id.duplicated().any() or not windows.kind.isin(["launch", "control"]).all():
        raise ValueError("Windows need unique IDs and kind launch/control")
    windows = windows.copy()
    windows["start"] = windows.start_utc.map(utc)
    windows["end"] = windows.end_utc.map(utc)
    if (windows.end <= windows.start).any():
        raise ValueError("Every window must have positive duration")
    if windows.duplicated(["kind", "start", "end"]).any():
        raise ValueError("Duplicate intervals cannot count as independent windows")
    launches = windows[windows.kind == "launch"]
    if launches.empty or launches.event_id.fillna("").eq("").any() or launches.event_id.duplicated().any():
        raise ValueError("Supply one launch analysis interval per unique event_id")
    lookup = windows.set_index("window_id").to_dict("index")
    if comparisons.duplicated(["launch_window_id", "control_window_id"]).any():
        raise ValueError("Duplicate comparison window pair")
    for r in comparisons.itertuples(index=False):
        if r.launch_window_id not in lookup or lookup[r.launch_window_id]["kind"] != "launch":
            raise ValueError("Comparison names an unknown launch window")
        if r.control_window_id not in lookup or lookup[r.control_window_id]["kind"] != "control":
            raise ValueError("Comparison names an unknown control window")
        if not str(r.source).strip():
            raise ValueError("Comparison requires a review source")
    validate_cohort(observations)
    if not set(observations.window_id) <= set(lookup):
        raise ValueError("Observations name unknown windows")
    launch_obs = observations[observations.window_id.isin(launches.window_id)]
    if launch_obs.physical_flight_id.duplicated().any():
        raise ValueError("A physical launch-period flight cannot be counted in multiple events")
    # Prevent a scoped identity from appearing as a target and as a control elsewhere.
    control_obs = observations[~observations.window_id.isin(launches.window_id)]
    if set(launch_obs.physical_flight_id) & set(control_obs.physical_flight_id):
        raise ValueError("Launch-period physical flights cannot also be untreated controls")
    if control_obs.groupby("physical_flight_id").window_id.nunique().gt(1).any():
        raise ValueError("A physical control flight cannot be copied into different control windows")
    obs = observations.copy()
    reference = pd.to_datetime(obs.reference_time_utc.map(utc), utc=True)
    local = reference.dt.tz_convert(PACIFIC)
    obs["weekday"] = local.dt.dayofweek
    for c in ["distance_km", "direct_time_min", "start_longitude", "start_latitude",
              "end_longitude", "end_latitude"]:
        obs[c] = pd.to_numeric(obs[c], errors="coerce")
    complete = pd.Series(True, index=obs.index)
    for c in COHORT_COLUMNS[:8] + ["reference_time_utc", "source"]:
        complete &= obs[c].notna() & obs[c].astype(str).str.strip().ne("")
    complete &= np.isfinite(obs.distance_km) & obs.distance_km.ge(0)
    for c in ["start_longitude", "end_longitude"]:
        complete &= obs[c].between(-180, 180)
    for c in ["start_latitude", "end_latitude"]:
        complete &= obs[c].between(-90, 90)
    obs["required_fields_complete"] = complete
    usable = complete & obs.track_quality_ok.map(is_true)
    for c in ["scope_reviewed", "cohort_reviewed", "timing_aligned"]:
        usable &= obs[c].map(is_true)
    for idx, row in obs.iterrows():
        w = lookup[row.window_id]
        # Reference time is the reviewed intended passage/selection time; early reroutes
        # remain eligible even if their first observed deviation precedes the closure.
        usable.loc[idx] &= w["start"] <= reference.loc[idx] < w["end"]
    obs["usable"] = usable
    return windows, lookup, obs, local


def window_reviewed(window):
    """Return True when all required review flags on `window` are true and a nonempty `review_source` is present."""
    return all(is_true(window[c]) for c in WINDOW_REVIEWS) and bool(str(window["review_source"]).strip())


def comparison_reason(launch, control, all_launches, max_days, guard_minutes):
    """Evaluate a launch/control window pair for review, duration, Pacific weekday/clock alignment, horizon, and guarded overlaps."""
    if not window_reviewed(control):
        return "control_review_incomplete"
    if (control["end"] - control["start"]) != (launch["end"] - launch["start"]):
        return "unequal_duration"
    ls, cs = launch["start"].tz_convert(PACIFIC), control["start"].tz_convert(PACIFIC)
    if ls.dayofweek != cs.dayofweek or (ls.hour, ls.minute, ls.second) != (cs.hour, cs.minute, cs.second):
        return "weekday_or_local_start_mismatch"
    if abs((ls.date() - cs.date()).days) > max_days:
        return "outside_matching_horizon"
    guard = pd.Timedelta(f"{guard_minutes}min")
    if any(control["start"] < w.end + guard and control["end"] > w.start - guard
           for w in all_launches.itertuples()):
        return "overlaps_cataloged_restriction_or_guard"
    return "usable"


def endpoints_comparable(target, controls, tolerance_km):
    """Return True when all target and control start/end coordinates fall within `tolerance_km` of the target anchor endpoints."""
    geod = Geod(ellps="WGS84")
    union = pd.concat([target, controls])
    for prefix in ["start", "end"]:
        anchor = target.iloc[0]
        _, _, meters = geod.inv(np.full(len(union), anchor[prefix + "_longitude"]),
                               np.full(len(union), anchor[prefix + "_latitude"]),
                               union[prefix + "_longitude"].to_numpy(),
                               union[prefix + "_latitude"].to_numpy())
        if not np.isfinite(meters).all() or (meters > tolerance_km * 1000).any():
            return False
    return True


def group_result(target, controls, ids):
    """Use equal-window baseline weights; retain launch-period route mix and signs."""
    blocks = [controls[controls.window_id == wid] for wid in ids]
    baseline = float(np.mean([g.distance_km.mean() for g in blocks]))
    threshold = float(pd.concat(blocks).distance_km.quantile(.95))
    n = len(target)
    flagged = int((target.distance_km > threshold).sum())
    normal_share = float(np.mean([(g.distance_km > threshold).mean() for g in blocks]))
    direct = all((g.direct_time_reviewed.map(is_true) & np.isfinite(g.direct_time_min) &
                  g.direct_time_min.ge(0)).all() for g in [target, *blocks])
    result = dict(mean_launch_distance_km=float(target.distance_km.mean()),
                  mean_baseline_distance_km=baseline,
                  mean_additional_distance_km=float(target.distance_km.mean()) - baseline,
                  additional_distance_km=n * (float(target.distance_km.mean()) - baseline),
                  baseline_p95_distance_km=threshold, potentially_affected_flights=flagged,
                  launch_flagged_share=flagged / n, baseline_flagged_share=normal_share,
                  excess_flagged_flights=flagged - n * normal_share,
                  additional_time_min=(n * (float(target.direct_time_min.mean()) -
                      np.mean([g.direct_time_min.mean() for g in blocks]))) if direct else None)
    return result


def model(windows_path, comparisons_path, observations_path, out, *, seed=2026,
          bootstrap_runs=2000, min_controls=3, max_days=56, hour_block=2,
          guard_minutes=120, endpoint_tolerance_km=10):
    """Run equal-window-weighted launch-period comparisons with stratification, window-cluster bootstraps, and leave-one-out placebos."""
    if min_controls < 3 or bootstrap_runs < 100 or max_days < 7 or hour_block not in [1, 2, 3, 4, 6]:
        raise ValueError("Require >=3 controls, >=100 bootstrap draws, >=7 matching days and a valid hour block")
    finite_number(guard_minutes, "guard_minutes", minimum=0)
    finite_number(endpoint_tolerance_km, "endpoint_tolerance_km", minimum=0)
    windows, lookup, obs, local = validate_inputs(read_table(windows_path),
        read_table(comparisons_path), read_table(observations_path))
    obs["hour_block"] = local.dt.hour // hour_block
    comparisons = read_table(comparisons_path)
    out = fresh_output(out, [windows_path, comparisons_path, observations_path])
    rng = np.random.default_rng(seed)
    groups, events, audits, placebos, flags = [], [], [], [], []
    launches = windows[windows.kind == "launch"]
    for launch in launches.to_dict("records"):
        wid = launch["window_id"]
        all_targets = obs[obs.window_id == wid]
        targets = all_targets[all_targets.usable]
        event = dict(event_id=launch["event_id"], window_id=wid,
            candidate_flights=len(all_targets), usable_flights=len(targets), retained_flights=0,
            candidate_groups=all_targets.groupby(GROUP_COLUMNS).ngroups,
            retained_groups=0, projection_eligible=False, status="insufficient_support")
        valid_windows = []
        launch_ok = window_reviewed(launch) and launch["time_basis"] == "actual_activation"
        for pair in comparisons[comparisons.launch_window_id == wid].to_dict("records"):
            control = lookup[pair["control_window_id"]]
            reason = "comparison_not_reviewed" if not is_true(pair["comparison_reviewed"]) else comparison_reason(
                launch, control, launches, max_days, guard_minutes)
            if not launch_ok:
                reason = "launch_timing_or_review_incomplete"
            audits.append(dict(launch_window_id=wid, control_window_id=pair["control_window_id"],
                               status=reason, source=pair["source"]))
            if reason == "usable":
                valid_windows.append(pair["control_window_id"])
        controls = obs[obs.window_id.isin(valid_windows) & obs.usable]
        packs = []
        for key, candidate in all_targets.groupby(GROUP_COLUMNS, sort=True):
            target = candidate[candidate.usable]
            control = controls
            for col, value in zip(GROUP_COLUMNS, key):
                control = control[control[col] == value]
            ids = []
            for cid, block in control.groupby("window_id"):
                if len(target) and endpoints_comparable(target, block, endpoint_tolerance_km):
                    ids.append(cid)
            row = dict(window_id=wid, event_id=launch["event_id"], **dict(zip(GROUP_COLUMNS, key)),
                candidate_flights=len(candidate), retained_flights=len(target),
                usable_comparison_windows=len(ids), status="insufficient_comparison_windows")
            if len(target) and len(ids) >= min_controls:
                packs.append((row, target, control, set(ids)))
            else:
                groups.append(row)
        # The same sampled windows must apply to every route stratum, preserving
        # within-window dependence during resampling and equal weighting of periods.
        common = sorted(set.intersection(*(p[3] for p in packs))) if packs else []
        days = {lookup[c]["start"].tz_convert(PACIFIC).date() for c in common}
        if len(common) < min_controls or len(days) < min_controls:
            for row, _, _, _ in packs:
                row["status"] = "insufficient_common_independent_control_days"
                groups.append(row)
            event["common_control_windows"] = len(common)
            events.append(event)
            continue
        result = {m: 0.0 for m in METRICS}
        distance_draws = np.zeros(bootstrap_runs)
        draw_indices = rng.integers(0, len(common), size=(bootstrap_runs, len(common)))
        for row, target, control, _ in packs:
            measured = group_result(target, control, common)
            row.update(measured, status="retained", usable_comparison_windows=len(common),
                       usable_comparison_days=len(days))
            groups.append(row)
            for m in METRICS:
                result[m] = None if measured[m] is None or result[m] is None else result[m] + measured[m]
            means = np.array([control.loc[control.window_id == c, "distance_km"].mean() for c in common])
            distance_draws += len(target) * (target.distance_km.mean() - means[draw_indices].mean(axis=1))
            for r in target.to_dict("records"):
                flags.append(dict(window_id=wid, event_id=launch["event_id"], flight_id=r["flight_id"],
                    physical_flight_id=r["physical_flight_id"], distance_km=r["distance_km"],
                    baseline_p95_distance_km=measured["baseline_p95_distance_km"],
                    potentially_affected=r["distance_km"] > measured["baseline_p95_distance_km"],
                    interpretation="unusual routing associated with a reviewed launch period"))
            for cid in common:
                remaining = [c for c in common if c != cid]
                if len(remaining) >= min_controls:
                    placebo = group_result(control[control.window_id == cid], control, remaining)
                    placebos.append(dict(event_id=launch["event_id"], control_window_id=cid,
                        **{c: row[c] for c in GROUP_COLUMNS}, **placebo, status="evaluated"))
        low, high = np.quantile(distance_draws, [.025, .975])
        complete = (len(packs) == event["candidate_groups"] and
                    len(targets) == len(all_targets) and len(targets) > 0)
        event.update(result, retained_groups=len(packs), retained_flights=sum(len(p[1]) for p in packs),
            common_control_windows=len(common),
            status="retained" if complete else "partial_cohort_estimate",
            projection_eligible=complete and is_true(launch["projection_reviewed"]),
            distance_baseline_ci95_low_km=float(low), distance_baseline_ci95_high_km=float(high))
        events.append(event)
    group_frame, event_frame = pd.DataFrame(groups), pd.DataFrame(events)
    for col in METRICS:
        if col not in event_frame:
            event_frame[col] = np.nan
    group_frame.to_csv(out / "route_group_impacts.csv", index=False)
    event_frame.to_csv(out / "historical_event_impacts.csv", index=False)
    pd.DataFrame(audits, columns=["launch_window_id", "control_window_id", "status", "source"]).to_csv(
        out / "comparison_audit.csv", index=False)
    pd.DataFrame(flags, columns=["window_id", "event_id", "flight_id", "physical_flight_id", "distance_km",
        "baseline_p95_distance_km", "potentially_affected", "interpretation"]).to_csv(out / "flight_flags.csv", index=False)
    pd.DataFrame(placebos, columns=["event_id", "control_window_id", *GROUP_COLUMNS, *group_result_columns(), "status"]).to_csv(
        out / "placebo_impacts.csv", index=False)
    obs.to_csv(out / "observation_audit.csv", index=False)
    complete_events = event_frame[event_frame.status == "retained"]
    pooled = None
    if len(complete_events) >= 3:
        # Resample entire events; this interval includes between-event variation.
        values = complete_events.additional_distance_km.to_numpy(dtype=float)
        draws = values[rng.integers(0, len(values), size=(bootstrap_runs, len(values)))].mean(axis=1)
        lo, hi = np.quantile(draws, [.025, .975])
        pooled = dict(events=len(values), mean_distance_per_event_km=float(values.mean()),
                      mean_ci95_low_km=float(lo), mean_ci95_high_km=float(hi))
    coverage = dict(candidate_events=len(launches), retained_complete_events=len(complete_events),
        projection_eligible_events=int(event_frame.projection_eligible.sum()),
        candidate_flight_window_records=len(obs), usable_flight_window_records=int(obs.usable.sum()),
        required_field_complete_records=int(obs.required_fields_complete.sum()),
        required_field_completeness=float(obs.required_fields_complete.mean()),
        retained_groups=int(group_frame.status.eq("retained").sum()) if len(group_frame) else 0,
        eligible_launch_flights=int(obs.window_id.isin(launches.window_id).sum()),
        retained_launch_flights=int(event_frame.loc[event_frame.status.isin(["retained", "partial_cohort_estimate"]),
                                                    "retained_flights"].sum()),
        evaluated_placebo_groups=len(placebos), pooled_event_bootstrap=pooled)
    write_json(out / "coverage.json", coverage)
    return manifest(out, "model", [windows_path, comparisons_path, observations_path],
        dict(seed=seed, bootstrap_runs=bootstrap_runs, min_controls=min_controls, max_days=max_days,
             hour_block=hour_block, guard_minutes=guard_minutes, endpoint_tolerance_km=endpoint_tolerance_km),
        coverage=coverage, notes=[
            "All primary differences retain their sign; flight count is the launch-period route mix.",
            "Baseline means weight each common comparison window equally; p95 pools control flights.",
            "Potentially affected flights are unusual-distance flags, not proven launch-caused reroutes.",
            "Excess flags subtract the equal-window baseline flagged share and may be negative.",
            "Event distance intervals resample whole comparison windows, conditional on the observed launch window.",
            "Pooled intervals resample whole events; shared control periods can induce residual dependence.",
            "Placebos hold out one entire control window and require three remaining windows; four are needed.",
            "Projection eligibility requires complete cohort support plus an explicit representativeness review.",
            "Direct time is optional and must be reviewed for every contributing flight; surveillance span is not substituted.",
            "Controls are screened against the supplied catalog only; completeness relies on review."])


def group_result_columns():
    """Return the ordered list of metric column names returned by `group_result`."""
    return ["mean_launch_distance_km", "mean_baseline_distance_km", "mean_additional_distance_km",
            "additional_distance_km", "baseline_p95_distance_km", "potentially_affected_flights",
            "launch_flagged_share", "baseline_flagged_share", "excess_flagged_flights", "additional_time_min"]
