#!/usr/bin/env python3
"""Run the implementation of TM2/TM3: audit, tracks, periods, simulation and reports."""
import argparse
import html
import json
from pathlib import Path

import duckdb
import pandas as pd
import pyarrow.parquet as pq

from memo_common import PACIFIC, fresh_output, identity, read_table, require_columns, utc, write_json
from memo_tracks import COHORT_COLUMNS, prepare, measure
from launch_periods import COMPARISON_COLUMNS, WINDOW_COLUMNS, model
from scenario_prediction import COST_COLUMNS, SCENARIO_COLUMNS, predict


def initialize(out):
    """Create empty CSV review and scenario input templates in `out` without overwriting existing files."""
    out = Path(out)
    tables = {"windows.csv": WINDOW_COLUMNS, "comparisons.csv": COMPARISON_COLUMNS,
              "flight_cohorts.csv": COHORT_COLUMNS, "forecast_scenarios.csv": SCENARIO_COLUMNS,
              "cost_assumptions.csv": COST_COLUMNS}
    if any((out / name).exists() for name in tables):
        raise ValueError("Input templates already exist; existing review work will not be overwritten")
    out.mkdir(parents=True, exist_ok=True)
    for name, columns in tables.items():
        pd.DataFrame(columns=columns).to_csv(out / name, index=False)
    return dict(status="empty_templates_created", output=str(out.resolve()), files=list(tables))


def audit(project, out):
    """Inventory cleaned Parquet metadata, manual inputs, prior EDA gaps, and launch candidates without estimating impacts."""
    project = Path(project).resolve()
    if not (project / "collect.py").exists():
        raise ValueError("--project must name the space_launch_data folder")
    out = fresh_output(out)
    records = []
    for pattern, kind in [("cleaned/*/non_sherlock/*.parquet", "supporting_data"),
                          ("cleaned/*/sherlock/**/track_points.parquet", "cleaned_tracks"),
                          ("filtered_sherlock_routes/**/track_points.parquet", "route_selected_tracks")]:
        for path in sorted(project.glob(pattern)):
            try:
                metadata = pq.read_metadata(path)
                records.append(dict(kind=kind, **identity(path, content_hash=False),
                    rows=metadata.num_rows, columns=metadata.schema.names, status="metadata_read"))
            except (OSError, ValueError) as exc:
                records.append(dict(kind=kind, path=str(path), status="unreadable", error=str(exc)))
    manual = []
    for pattern in ["data/*/run_*/manual_inputs/*.csv", "memo_inputs/*.csv"]:
        for path in sorted(project.glob(pattern)):
            f = pd.read_csv(path, keep_default_na=False)
            manual.append(dict(path=str(path), rows=len(f), columns=list(f)))
    eda_reports = sorted(project.glob("eda/*/run_*/eda_summary.json"))
    prior_eda = json.loads(eda_reports[-1].read_text()) if eda_reports else {}
    candidates = []
    for path in sorted(project.glob("cleaned/*/non_sherlock/launches.parquet")):
        f = pd.read_parquet(path)
        keep = [c for c in ["launch_id", "name", "net_utc", "window_start_utc", "window_end_utc",
                           "actual_launch_utc_verified", "completed_attempt"] if c in f]
        part = f[keep].copy()
        part["source_file"] = str(path)
        part["restriction_status"] = "FAA active interval still required; NET is not closure timing"
        candidates.append(part)
    if candidates:
        pd.concat(candidates, ignore_index=True).to_csv(out / "launch_catalog_candidates.csv", index=False)
    totals = {}
    for kind in ["cleaned_tracks", "route_selected_tracks", "supporting_data"]:
        found = [r for r in records if r["kind"] == kind and r["status"] == "metadata_read"]
        totals[kind] = dict(files=len(found), rows=sum(r["rows"] for r in found),
                            bytes=sum(r["bytes"] for r in found))
    summary = dict(status="inventory_only_no_impact_estimate", project=str(project), totals=totals,
        files=records, manual_inputs=manual,
        prior_eda_source=str(eda_reports[-1]) if eda_reports else None,
        prior_eda_coverage_gaps=prior_eda.get("coverage_gaps", []),
        prior_eda_launches=prior_eda.get("launches", {}),
        requirements=[
            "Populate verified FAA active restriction intervals with timing sources; keep NET and liftoff separate.",
            "Review historical restriction catalog completeness, weather, traffic and unrelated disruptions.",
            "Select comparable commercial flight cohorts with physical identities and full flights or common gates.",
            "Obtain at least three independent equal-duration non-launch comparison windows for every retained route group.",
            "Review cohort representativeness before projecting event estimates.",
            "Supply sourced Vandenberg launch counts and commercial traffic assumptions for low/expected/high.",
            "Optional: document direct time or speed, fleet/phase fuel rates, nonfuel costs and fuel price."],
        notes=["Parquet footers were read; trajectory quality and research eligibility have not been inferred.",
               "Cleaned and route-selected exports overlap; their row totals must not be added together.",
               "The 100 km route-selection cohort may omit detours; use original cleaned data for final cohort design.",
               "Empty input templates represent missing evidence, not zero restrictions or zero impacts."])
    write_json(out / "readiness.json", summary)
    pd.DataFrame(records).to_csv(out / "file_inventory.csv", index=False)
    rows = []
    for key, value in totals.items():
        rows.append(dict(dataset=key, **value))
    body = "<h1>Technical memo implementation: data readiness</h1><p>Inventory only; no historical launch effect has been estimated.</p>"
    body += pd.DataFrame(rows).to_html(index=False, border=0)
    body += "<h2>Inputs needed for analysis</h2><ol>" + "".join("<li>" + html.escape(s) + "</li>" for s in summary["requirements"]) + "</ol>"
    body += "<h2>Coverage and interpretation</h2><ul>" + "".join("<li>" + html.escape(s) + "</li>" for s in summary["notes"]) + "</ul>"
    body += "<p>Existing EDA coverage gaps are recorded in readiness.json, including unavailable boundary data and empty source archives.</p>"
    write_html(out / "readiness.html", "Data readiness", body)
    return dict(output=str(out), status=summary["status"], totals=totals)


def suggest_controls(windows_path, out, weeks=8, guard_minutes=120):
    """Propose unreviewed same-Pacific-weekday comparison windows within `weeks` while excluding guarded launch overlaps."""
    if weeks < 2 or guard_minutes < 0:
        raise ValueError("Use at least two nearby weeks and a nonnegative guard")
    windows = read_table(windows_path)
    require_columns(windows, WINDOW_COLUMNS, "windows")
    launches = windows[windows.kind == "launch"].copy()
    if launches.empty or windows.window_id.duplicated().any():
        raise ValueError("Supply unique windows including at least one launch")
    launches["start"] = launches.start_utc.map(utc)
    launches["end"] = launches.end_utc.map(utc)
    if (launches.end <= launches.start).any():
        raise ValueError("Launch windows must have positive duration")
    out = fresh_output(out, [windows_path])
    controls, pairs, seen = [], [], set(windows.window_id)
    guard = pd.Timedelta(f"{guard_minutes}min")
    for w in launches.to_dict("records"):
        for k in [n for n in range(-weeks, weeks + 1) if n]:
            start = (w["start"].tz_convert(PACIFIC) + pd.DateOffset(weeks=k)).tz_convert("UTC")
            end = start + (w["end"] - w["start"])
            if any(start < r.end + guard and end > r.start - guard for r in launches.itertuples()):
                continue
            cid = f"candidate_{start.strftime('%Y%m%dT%H%M%S')}_{int((end-start).total_seconds())}s"
            if cid not in seen:
                controls.append(dict(window_id=cid, event_id="", kind="control", start_utc=start.isoformat(),
                    end_utc=end.isoformat(), time_basis="proposed_nonlaunch_comparison",
                    timing_source="Generated weekly proposal; confirm data coverage and restriction-free status",
                    **{c: False for c in ["timing_verified", "weather_reviewed", "traffic_reviewed",
                        "other_restrictions_reviewed", "restriction_catalog_reviewed", "projection_reviewed"]},
                    review_source=""))
                seen.add(cid)
            pairs.append(dict(launch_window_id=w["window_id"], control_window_id=cid,
                comparison_reviewed=False, source="Generated proposal; independent review still required"))
    pd.concat([windows, pd.DataFrame(controls, columns=WINDOW_COLUMNS)], ignore_index=True).to_csv(out / "windows.csv", index=False)
    pd.DataFrame(pairs, columns=COMPARISON_COLUMNS).to_csv(out / "comparisons.csv", index=False)
    write_json(out / "proposal.json", dict(status="unreviewed_proposals", weeks=weeks,
        guard_minutes=guard_minutes, source=identity(windows_path), proposed_pairs=len(pairs),
        notes=["Coverage, route support and weather have not been checked.",
               "Review all retained windows and comparisons before model will use them."]))
    return dict(output=str(out), proposed_pairs=len(pairs), status="unreviewed_proposals")


def sensitivity(windows_path, comparisons_path, observations_path, out, seed=2026, bootstrap_runs=2000):
    """Run `model` across four matching-horizon, hour-block, and guard-minute variants and tabulate retained support."""
    out = fresh_output(out, [windows_path, comparisons_path, observations_path])
    configurations = [dict(name="base", max_days=56, hour_block=2, guard_minutes=120),
                      dict(name="nearby_weeks", max_days=28, hour_block=2, guard_minutes=120),
                      dict(name="one_hour_blocks", max_days=56, hour_block=1, guard_minutes=120),
                      dict(name="longer_guard", max_days=56, hour_block=2, guard_minutes=240)]
    rows = []
    for config in configurations:
        settings = {k: v for k, v in config.items() if k != "name"}
        run = out / config["name"]
        report = model(windows_path, comparisons_path, observations_path, run, seed=seed,
                       bootstrap_runs=bootstrap_runs, **settings)
        events = pd.read_csv(run / "historical_event_impacts.csv")
        retained = events[events.status == "retained"]
        rows.append(dict(**config, retained_events=len(retained),
            distance_km=retained.additional_distance_km.sum(min_count=1)
            if "additional_distance_km" in retained else None,
            retained_groups=report["coverage"]["retained_groups"]))
    pd.DataFrame(rows).to_csv(out / "matching_sensitivity.csv", index=False)
    write_json(out / "sensitivity.json", dict(configurations=configurations,
        note="Compare event support as well as totals; different retained populations are not like-for-like effects"))
    return dict(output=str(out), configurations=len(configurations))


def write_html(path, title, body):
    """Wrap HTML `body` in a styled standalone document with escaped `title` and write it to `path`."""
    css = "body{font:16px/1.6 system-ui,sans-serif;max-width:1100px;margin:40px auto;padding:0 24px;color:#203343}h1{line-height:1.2}h2{margin-top:32px}table{border-collapse:collapse;font-size:13px;display:block;overflow-x:auto}td,th{padding:8px 12px;border-bottom:1px solid #dce5ec;text-align:right}th{background:#eaf1f6}li{margin:7px 0}"
    Path(path).write_text('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>' + html.escape(title) + '</title><style>' + css + '</style></head><body>' + body + '</body></html>')


def report(inputs, out):
    """Render an HTML analysis report and provenance index from completed stage directories in `inputs`."""
    inputs = [Path(p).resolve() for p in inputs]
    out = fresh_output(out, inputs)
    body = "<h1>Space launch impacts: reproducible analysis</h1><p>Launch-period associations and conditional future scenarios.</p>"
    sources = []
    for folder in inputs:
        meta_path = folder / "manifest.json"
        if not meta_path.exists():
            raise ValueError(f"Missing run manifest: {folder}")
        meta = json.loads(meta_path.read_text())
        sources.append(identity(meta_path))
        body += "<h2>" + html.escape(meta["stage"].capitalize()) + "</h2><p>Run: " + html.escape(str(folder)) + "</p>"
        for name in ["coverage.json", "prediction_validation.json", "measurement_summary.json"]:
            path = folder / name
            if path.exists():
                data = json.loads(path.read_text())
                body += "<pre>" + html.escape(json.dumps(data, indent=2)) + "</pre>"
        for name in ["historical_event_impacts.csv", "scenario_summary.csv", "secondary_impacts.csv"]:
            path = folder / name
            if path.exists():
                f = pd.read_csv(path)
                body += "<h3>" + html.escape(name.replace("_", " ").removesuffix(".csv")) + "</h3>"
                body += f.head(100).round(3).to_html(index=False, border=0)
                if len(f) > 100:
                    body += "<p>First 100 rows shown; the run CSV contains all rows.</p>"
        body += "<ul>" + "".join("<li>" + html.escape(note) + "</li>" for note in meta.get("notes", [])) + "</ul>"
    write_html(out / "analysis.html", "Space launch impacts", body)
    write_json(out / "report_sources.json", sources)
    return dict(output=str(out / "analysis.html"), status="report_created")


def main(argv=None):
    """Parse CLI subcommands for the TM2/TM3 memo pipeline, execute the requested stage, and print JSON output."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("init", help="Create empty review/scenario input templates")
    p.add_argument("--out", type=Path, default=Path("memo_inputs"))
    p = sub.add_parser("audit", help="Inventory real files using Parquet footers")
    p.add_argument("--project", type=Path, default=Path(__file__).resolve().parent)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("measure", help="Measure observed tracks without assigning launch exposure")
    p.add_argument("--tracks", nargs="+", type=Path, required=True)
    p.add_argument("--max-gap-seconds", type=float, default=120)
    p.add_argument("--max-speed-knots", type=float, default=750)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("suggest-controls", help="Propose weekly control periods; all remain unreviewed")
    p.add_argument("--windows", type=Path, required=True)
    p.add_argument("--weeks", type=int, default=8)
    p.add_argument("--guard-minutes", type=float, default=120)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("prepare", help="Measure selected canonical observed tracks")
    p.add_argument("--tracks", nargs="+", type=Path, required=True)
    p.add_argument("--cohort", type=Path, required=True)
    p.add_argument("--max-gap-seconds", type=float, default=120)
    p.add_argument("--max-speed-knots", type=float, default=750)
    p.add_argument("--out", type=Path, required=True)
    for name in ["model", "sensitivity"]:
        p = sub.add_parser(name)
        p.add_argument("--windows", type=Path, required=True)
        p.add_argument("--comparisons", type=Path, required=True)
        p.add_argument("--observations", type=Path, required=True)
        p.add_argument("--bootstrap-runs", type=int, default=2000)
        p.add_argument("--seed", type=int, default=2026)
        p.add_argument("--out", type=Path, required=True)
        if name == "model":
            p.add_argument("--min-controls", type=int, default=3)
            p.add_argument("--max-days", type=int, default=56)
            p.add_argument("--hour-block", type=int, default=2)
            p.add_argument("--guard-minutes", type=float, default=120)
            p.add_argument("--endpoint-tolerance-km", type=float, default=10)
    p = sub.add_parser("predict")
    p.add_argument("--events", type=Path, required=True)
    p.add_argument("--scenarios", type=Path, required=True)
    p.add_argument("--costs", type=Path)
    p.add_argument("--runs", type=int, default=10000)
    p.add_argument("--seed", type=int, default=2026)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("report")
    p.add_argument("--inputs", nargs="+", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = parser.parse_args(argv)
    try:
        if a.command == "init":
            result = initialize(a.out)
        elif a.command == "audit":
            result = audit(a.project, a.out)
        elif a.command == "measure":
            result = measure(a.tracks, a.out, a.max_gap_seconds, a.max_speed_knots)
        elif a.command == "suggest-controls":
            result = suggest_controls(a.windows, a.out, a.weeks, a.guard_minutes)
        elif a.command == "prepare":
            result = prepare(a.tracks, a.cohort, a.out, a.max_gap_seconds, a.max_speed_knots)
        elif a.command in ["model", "sensitivity"]:
            settings = {k: v for k, v in vars(a).items() if k not in
                        ["command", "windows", "comparisons", "observations", "out"]}
            result = (model if a.command == "model" else sensitivity)(a.windows, a.comparisons,
                        a.observations, a.out, **settings)
        elif a.command == "predict":
            result = predict(a.events, a.scenarios, a.out, costs_path=a.costs, runs=a.runs, seed=a.seed)
        else:
            result = report(a.inputs, a.out)
        print(json.dumps(result, indent=2, default=str))
        return 0
    except (OSError, ValueError, KeyError, duckdb.Error) as exc:
        print(f"Memo pipeline error: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
