#!/usr/bin/env python3
"""Audit a BTS route population against national surveillance, without a spatial screen.

This produces unapproved research candidates, never verified launch effects.
"""
import argparse
import hashlib
import html
import json
from pathlib import Path

import duckdb
import pandas as pd

from build_cohort_candidates import (airport_lookup, raw_clock_checks, scope_evidence,
                                     source_spans, stamps, window_candidates)
from memo_common import PACIFIC, fresh_output, identity, is_true, manifest, write_json
from memo_tracks import measure_selected, track_metrics


def header_pairs(headers, population, codes, start, end):
    """Candidate identity keys only: no proximity or observed-route selection."""
    if codes.icao.duplicated().any() or codes.iata.duplicated().any():
        raise ValueError("Carrier mapping must be one to one")
    if headers.flight_id.duplicated().any():
        raise ValueError("Duplicate source header IDs require review")
    h, b = headers.copy(), population.copy()
    parts = h.callsign.str.strip().str.upper().str.extract(r"^([A-Z]{3})([0-9]+)$")
    h["icao"], h["flight_number"] = parts[0], pd.to_numeric(parts[1], errors="coerce").astype("Int64")
    b["icao"] = b.Reporting_Airline.map(codes.set_index("iata").icao)
    b["flight_number"] = pd.to_numeric(b.Flight_Number_Reporting_Airline, errors="coerce").astype("Int64")
    # Missing keys must not match other missing keys in pandas.merge.
    h = h[h.icao.notna() & h.flight_number.notna()]
    b = b[b.icao.notna() & b.flight_number.notna() & b.completed_nondiverted]
    b = b[b.wheels_off_utc_derived.lt(end) & b.wheels_on_utc_derived.gt(start)]
    return h.merge(b, on=["icao", "flight_number"], suffixes=("_header", "_bts"))


def annotate_identity(pairs, metrics):
    """A source scope supporting multiple BTS journeys is unresolved, never stitched."""
    x = pairs.merge(metrics, on="association_id", how="left", validate="one_to_one")
    x["points"] = x.points.fillna(0).astype(int)
    supported = x[x.points.ge(3)].groupby("flight_id").flight_key.nunique()
    x["source_journey_count"] = x.flight_id.map(supported).fillna(0).astype(int)
    x["identity_unambiguous"] = x.source_journey_count.eq(1) & x.bts_key_unique
    x["airborne_scope_screen_pass"] = x.airborne_scope_screen_pass.eq(True)
    x["candidate_eligible"] = (x.identity_unambiguous & x.airborne_scope_screen_pass &
                               x.aircraft_type.notna())
    x["boundary_missing_seconds"] = x.start_after_wheels_off_seconds + x.end_before_wheels_on_seconds
    ranked = x.sort_values(["candidate_eligible", "boundary_missing_seconds", "association_id"],
                          ascending=[False, True, True], na_position="last")
    chosen = set(ranked.drop_duplicates("flight_key").association_id)
    x["selected_scope"] = x.association_id.isin(chosen)
    x["candidate_eligible"] &= x.selected_scope
    for field in ["physical_identity_reviewed", "scope_reviewed", "cohort_reviewed", "timing_aligned"]:
        x[field] = False
    return x


def scheduled_memberships(population, scopes, windows):
    """Predeclare scheduled departure as the anchor; actual delay cannot assign membership."""
    eligible = scopes[scopes.candidate_eligible].copy()
    rows = []
    for w in windows.to_dict("records"):
        members = eligible[eligible.scheduled_departure_utc.ge(w["start_utc"]) &
                           eligible.scheduled_departure_utc.lt(w["end_utc"])]
        for row in members.to_dict("records"):
            t = row["scheduled_departure_utc"].tz_convert(PACIFIC)
            rows.append(dict(window_id=w["window_id"], event_id=w["event_id"], kind=w["kind"],
                flight_key=row["flight_key"], association_id=row["association_id"],
                source_flight_id=row["flight_id"], aircraft_type=row["aircraft_type"],
                reference_time_utc=row["scheduled_departure_utc"], pacific_weekday=t.dayofweek,
                pacific_hour=t.hour, anchor="BTS scheduled departure", timing_aligned=False,
                cohort_reviewed=False, scope_reviewed=False))
    cols = ["window_id", "event_id", "kind", "flight_key", "association_id", "source_flight_id",
            "aircraft_type", "reference_time_utc", "pacific_weekday", "pacific_hour", "anchor",
            "timing_aligned", "cohort_reviewed", "scope_reviewed"]
    return pd.DataFrame(rows, columns=cols)


def comparison_support(members, windows, proposals):
    """Count launch journeys and distinct candidate control windows per aircraft type and Pacific hour stratum."""
    proposals = proposals[proposals.candidate_comparison_eligible.map(is_true)]
    rows = []
    if members.empty:
        return pd.DataFrame(columns=["launch_window_id", "aircraft_type", "pacific_hour", "launch_flights",
                                     "control_windows", "control_window_ids", "three_candidate_controls"])
    for w in windows[windows.kind.eq("launch")].itertuples():
        launch = members[members.window_id.eq(w.window_id)]
        ids = set(proposals.loc[proposals.launch_window_id.eq(w.window_id), "control_window_id"])
        controls = members[members.window_id.isin(ids)]
        for (aircraft, weekday, hour), group in launch.groupby(["aircraft_type", "pacific_weekday", "pacific_hour"]):
            same = controls[controls.aircraft_type.eq(aircraft) & controls.pacific_weekday.eq(weekday) &
                            controls.pacific_hour.eq(hour)]
            distinct = sorted(set(same.window_id))
            rows.append(dict(launch_window_id=w.window_id, aircraft_type=aircraft, pacific_hour=hour,
                launch_flights=group.flight_key.nunique(), control_windows=len(distinct),
                control_window_ids=";".join(distinct), three_candidate_controls=len(distinct) >= 3))
    return pd.DataFrame(rows)


def run(args):
    """Audit a directed BTS route against national surveillance headers/tracks and summarize candidate support."""
    state_path = args.run.resolve()/"pipeline_state.json"
    state = json.loads(state_path.read_text())
    artifact = lambda key: Path(state["stages"][key]["artifact"])
    clean_report = artifact("clean")/"cleaning_report.json"
    report = json.loads(clean_report.read_text())
    records = list(report["files"].values())
    table = lambda kind: next(Path(r["output"]) for r in records if r.get("kind") == kind)
    headers = [Path(r["output"]) for r in records if r.get("kind") == "flight_headers" and
               r.get("status", "").startswith("complete")]
    if not headers: raise ValueError("No national source headers in the cleaning manifest")
    tracks = [p.parent/"track_points.parquet" for p in headers]
    out = fresh_output(args.out, [state_path, clean_report, *headers, *tracks])
    bts = pd.read_parquet(table("flights"))
    bts = bts[bts.Origin.eq(args.origin) & bts.Dest.eq(args.destination)].copy()
    if bts.empty: raise ValueError("No BTS records for this directed route")
    bts["bts_key_unique"] = ~bts.flight_key.duplicated(keep=False)
    for c in ["scheduled_departure_utc", "wheels_off_utc_derived", "wheels_on_utc_derived"]:
        bts[c] = stamps(bts[c])
    codes = pd.read_csv(args.carrier_codes)
    airports = airport_lookup(pd.read_parquet(table("airports")))
    spans = source_spans(tracks)
    spans.to_csv(out/"national_source_spans.csv", index=False)
    pairs = []
    for h, t, span in zip(headers, tracks, spans.to_dict("records")):
        matched = header_pairs(pd.read_parquet(h), bts, codes, span["start_utc"], span["end_utc"])
        matched["track_path"], matched["header_path"] = str(t), str(h)
        pairs.append(matched)
    pairs = pd.concat(pairs, ignore_index=True)
    if pairs.duplicated(["flight_id", "flight_key"]).any():
        raise ValueError("Source IDs appear in multiple files or duplicate BTS keys; review before extracting")
    pairs["association_id"] = ["pilot_"+hashlib.sha256(f"{a}|{b}".encode()).hexdigest()[:24]
                               for a,b in zip(pairs.flight_id, pairs.flight_key)]
    for side, field in [("origin", "Origin"), ("destination", "Dest")]:
        pairs["candidate_"+side] = pairs[field]
        # Listed and estimated metadata are checks, not population-selection keys.
        listed = pairs[side+"_iata"] if side+"_iata" in pairs else pairs[side+"_iata_header"]
        estimated = pairs["estimated_"+side+"_iata"]
        pairs[side+"_metadata_disagreement"] = ((listed.notna() & listed.ne(pairs[field])) |
                                                (estimated.notna() & estimated.ne(pairs[field])))
    checks = pd.DataFrame([raw_clock_checks(r, airports) for r in pairs.to_dict("records")], index=pairs.index)
    pairs = pd.concat([pairs, checks], axis=1)
    pairs.to_parquet(out/"header_associations.parquet", index=False)
    print(f"{len(bts):,} reporting records; {len(pairs):,} national header/BTS candidates", flush=True)
    point_paths = []
    for i, (path, needed) in enumerate(pairs.groupby("track_path", sort=True), 1):
        target = out/"points"/f"source_{i:02d}.parquet"
        target.parent.mkdir(exist_ok=True)
        db = duckdb.connect()
        try:
            db.execute("SET memory_limit='1GB'")
            db.execute("SET threads=4")
            db.register("needed", needed[["flight_id", "association_id", "wheels_off_utc_derived", "wheels_on_utc_derived"]])
            db.sql("""SELECT n.association_id AS flight_id,t.timestamp_utc,t.longitude,t.latitude,t.category
                FROM read_parquet(?) t JOIN needed n USING(flight_id)
                WHERE t.timestamp_utc>=n.wheels_off_utc_derived AND t.timestamp_utc<=n.wheels_on_utc_derived
                ORDER BY n.association_id,t.timestamp_utc""", params=[path]).write_parquet(str(target), compression="zstd")
        finally: db.close()
        point_paths.append(target)
        print(f"Extracted national source {i}/{pairs.track_path.nunique()}", flush=True)
    lookup = pairs.set_index("association_id").to_dict("index")
    def measured(aid, frame):
        """Evaluate track QC and airport/offshore scope evidence for one candidate association."""
        return scope_evidence(frame, track_metrics(frame), lookup[aid], airports)
    metrics = measure_selected(point_paths, None, out, 120, 750, on_track=measured).rename(columns={"flight_id":"association_id"})
    metrics.to_parquet(out/"scope_metrics.parquet", index=False)
    scopes = annotate_identity(pairs, metrics)
    scopes.to_csv(out/"scope_review.csv", index=False)
    selected = scopes[scopes.candidate_eligible].copy()
    population = bts.copy()
    population["header_candidate"] = population.flight_key.isin(pairs.flight_key)
    population["candidate_scope_eligible"] = population.flight_key.isin(selected.flight_key)
    population["identity_supported"] = population.flight_key.isin(scopes.loc[scopes.identity_unambiguous & scopes.points.ge(3), "flight_key"])
    population["status"] = "no_header_candidate"
    population.loc[population.header_candidate, "status"] = "observed_scope_or_identity_needs_review"
    population.loc[population.candidate_scope_eligible, "status"] = "candidate_airborne_scope"
    population.loc[~population.completed_nondiverted, "status"] = "cancelled_or_diverted_outside_completed_flight_estimand"
    population.to_csv(out/"population_audit.csv", index=False)
    features = json.loads((artifact("restrictions")/"restriction_windows.geojson").read_text())["features"]
    windows, proposals = window_candidates(features, spans)
    windows.to_csv(out/"window_candidates.csv", index=False)
    proposals.to_csv(out/"comparison_candidates.csv", index=False)
    members = scheduled_memberships(population, scopes, windows)
    members.to_csv(out/"scheduled_memberships.csv", index=False)
    support = comparison_support(members, windows, proposals)
    support.to_csv(out/"comparison_support.csv", index=False)
    old = pd.read_csv(artifact("cohort_candidates")/"flight_scope_review.csv", usecols=["flight_id"])
    summary = dict(route=f"{args.origin} → {args.destination}", reporting_records=len(bts),
        completed_nondiverted=int(bts.completed_nondiverted.sum()), header_candidate_journeys=pairs.flight_key.nunique(),
        national_source_scopes=pairs.flight_id.nunique(), observed_associations=len(metrics),
        candidate_airborne_journeys=selected.flight_key.nunique(),
        candidate_scopes_absent_from_geographic_export=int((~selected.flight_id.isin(old.flight_id)).sum()),
        candidate_launch_memberships=int(members.kind.eq("launch").sum()),
        strata_with_three_candidate_controls=int(support.three_candidate_controls.sum()) if len(support) else 0,
        actual_activation_verified=False, scientific_review_approved=False, impact_estimated=False,
        status="completed_with_research_gaps")
    write_json(out/"summary.json", summary)
    request = Path(__file__).parent/"review_sources"/"actual_closure_request.md"
    if request.exists(): (out/"actual_closure_request.md").write_text(request.read_text())
    write_report(out, summary, population, support)
    manifest(out, "pilot_route_review", [state_path, clean_report, args.carrier_codes, table("flights"), table("airports"),
        artifact("restrictions")/"restriction_windows.geojson"],
        dict(origin=args.origin, destination=args.destination, anchor="BTS scheduled departure [start,end)",
             max_gap_seconds=120, max_speed_knots=750, boundary_tolerance_seconds=120, endpoint_km=10),
        national_inputs=[identity(p, content_hash=False) for p in [*headers,*tracks]],
        pilot_implementation=identity(Path(__file__)), summary=summary,
        limitations=["BTS reporting-carrier completed journeys only; cancelled/diverted records retained in audit.",
            "Scheduled departure is a pilot selection anchor, not proof of intended passage or individual exposure.",
            "No observed sources were stitched; source/header identity and population completeness need review.",
            "Published reservation windows are unverified activation proxies; controls and weather need review."])
    print(json.dumps(summary, indent=2), flush=True)
    return summary


def write_report(out, summary, population, support):
    """Plot population audit status counts and render the HTML national-route pilot report."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    counts = population.groupby("status").size()
    fig, ax = plt.subplots(figsize=(10,4.2))
    labels = {"candidate_airborne_scope":"Candidate observed airborne scope", "no_header_candidate":"No national header candidate",
              "observed_scope_or_identity_needs_review":"Track coverage / identity needs review",
              "cancelled_or_diverted_outside_completed_flight_estimand":"Cancelled / diverted"}
    ax.barh([labels.get(c,c) for c in counts.index], counts.values, color="#286c93")
    for i,n in enumerate(counts.values): ax.text(n+3,i,str(n),va="center")
    ax.set_xlim(0,max(counts)*1.16); ax.set_xlabel("BTS reporting records")
    ax.set_title(f"{summary['route']}: national-track population audit\nCandidate preparation; no launch effect estimated", loc="left")
    fig.tight_layout(); fig.savefig(out/"population_coverage.png",dpi=160); plt.close(fig)
    (out/"index.html").write_text("<!doctype html><meta charset='utf-8'><title>National route pilot</title>"
        "<style>body{max-width:1100px;margin:40px auto;font:16px system-ui;line-height:1.5}table{border-collapse:collapse}"
        "td,th{border:1px solid #ccd;padding:7px}img{max-width:100%}pre{white-space:pre-wrap}</style>"
        f"<h1>{html.escape(summary['route'])}: national-track pilot</h1>"
        "<p>Population selected from BTS reporting records and national headers, without a launch-region proximity filter. "
        "Distance is never used to choose scopes. No tracks are stitched or gaps filled.</p>"
        "<p><b>Historical effect remains unestimated.</b> Actual FAA activation/reopening, physical identity, intended passage, "
        "common controls, en-route weather, traffic/advisory and population review remain required.</p>"
        "<img src='population_coverage.png' alt='Route population coverage'>"
        f"<pre>{html.escape(json.dumps(summary, indent=2))}</pre>"
        "<h2>Scheduled-departure comparison candidates</h2><p>Exact aircraft type, Pacific weekday/hour and equal-duration "
        "weekly windows. Counts establish candidate support only; they do not approve comparability. Control sets must "
        "also be common across retained event strata. Published notice windows are not verified activation.</p>"
        + support.to_html(index=False,escape=True)+
        "<p><a href='population_audit.csv'>Population audit</a> · <a href='scope_review.csv'>Scope and identity evidence</a> · "
        "<a href='scheduled_memberships.csv'>Memberships</a> · <a href='comparison_support.csv'>Comparison support</a> · "
        "<a href='actual_closure_request.md'>FAA data request draft (not sent)</a> · <a href='manifest.json'>Provenance</a></p>")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True, help="Existing unified pipeline output")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--origin", default="LAX")
    parser.add_argument("--destination", default="SFO")
    parser.add_argument("--carrier-codes", type=Path, default=Path(__file__).parent/"review_sources/carrier_codes.csv")
    run(parser.parse_args())
