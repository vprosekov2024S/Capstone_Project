"""Summarize notice and model evidence without changing reviewed inputs."""

import argparse
from datetime import datetime
from pathlib import Path
import re

import pandas as pd

from build_july_restrictions import mission_matches
from memo_common import PACIFIC, finite_number, fresh_output, identity, is_true, read_table, require_columns, write_json
from restriction_catalog import parse_carf
from scenario_prediction import PRIMARY_METRICS

ARCHIVE_SOURCE = "https://notams.aim.faa.gov/notamSearch/nsapp.html#/"
DEFAULT_NOTES = Path(__file__).with_name("review_sources") / "prediction_evidence_notes.csv"


def indexed(frame, key, label):
    """Index a DataFrame by a required unique, nonempty key column and return a row dictionary."""
    if frame[key].isna().any() or frame[key].str.strip().eq("").any() or frame[key].duplicated().any():
        raise ValueError(f"{label} requires unique nonempty {key} values")
    return frame.set_index(key).to_dict("index")


def mission_key(name):
    """Normalize a launch or CARF mission name into an alphanumeric token tuple for crosswalk matching."""
    name = name.rsplit("|", 1)[-1].casefold()
    # Normalize "Starlink Group 15-14" and "STARLINK G15-14" to the same token sequence.
    name = re.sub(r"\bstarlink\s+(?:group\s+|g(?=\d))", "starlink ", name)
    return tuple(re.findall(r"[a-z]+|[0-9]+", name))


def parse_notice(row, event_key):
    """Parse one archive CARF notice row, cross-check mission/bounds, and emit interval records."""
    parsed = parse_carf(row.notice_text)
    start = pd.Timestamp(row.start_utc).tz_localize("UTC")
    end = pd.Timestamp(row.end_utc).tz_localize("UTC")
    if (parsed["notice_number"], parsed["facility"]) != (row.notam_number, row.facility):
        raise ValueError(f"Notice label and text disagree: {row.notam_number}")
    mission = re.search(r"\bDCC SX (.+?) (?:AREA [A-Z] )?STNR ALT RESERVATION\b", parsed["raw_text"])
    if not mission or mission_key(mission[1]) != mission_key(row.mission):
        raise ValueError(f"Notice mission or serial disagrees with archive row: {row.notam_number}")
    # Verify the archive start/end matches at least one parsed published block verbatim.
    if not any((pd.Timestamp(block["start_utc"]), pd.Timestamp(block["end_utc"])) == (start, end)
               for block in parsed["published_time_blocks"]):
        raise ValueError(f"Archive bounds do not match a published interval: {row.notam_number}")
    cancel = pd.Timestamp(row.cancel_utc).tz_localize("UTC") if row.cancel_utc else None
    return [dict(tracker_event_id=event_key, notice_id=parsed["notice_id"], area=parsed["area"],
                 archive_area_label=row.area, attempt_role=row.attempt_role, archive_status=row.status,
                 issue_utc=pd.Timestamp(row.issue_utc).tz_localize("UTC").isoformat(),
                 published_start_utc=block["start_utc"], published_end_utc=block["end_utc"],
                 published_start_pacific=pd.Timestamp(block["start_utc"]).tz_convert(PACIFIC).isoformat(),
                 published_end_pacific=pd.Timestamp(block["end_utc"]).tz_convert(PACIFIC).isoformat(),
                 notice_cancel_utc=cancel.isoformat() if cancel is not None else "",
                 notice_cancel_pacific=cancel.tz_convert(PACIFIC).isoformat() if cancel is not None else "",
                 vertical_limits=parsed["vertical_text"], geometry=parsed["geometry"],
                 archive_search_date_utc=row.archive_search_date_utc, archive_source=ARCHIVE_SOURCE)
            for block in parsed["published_time_blocks"]]


def build_tracker(notices_path, timelines_path, out, *, notes_path=DEFAULT_NOTES,
                  coverage_path=None, events_path=None):
    """Build historical event eligibility and interval GeoJSON/CSV outputs without altering reviewed inputs."""
    notices = read_table(notices_path)
    require_columns(notices, ["mission", "ll2_net_utc", "facility", "notam_number", "issue_utc",
                             "start_utc", "end_utc", "cancel_utc", "area", "attempt_role", "status",
                             "notice_text", "archive_search_date_utc"], "archive notices")
    if notices.empty or notices.duplicated(["facility", "notam_number", "start_utc"]).any():
        raise ValueError("Supply nonempty archive data, keyed by facility, number and published start")
    timelines = read_table(timelines_path)
    require_columns(timelines, ["ll2_net_utc", "mission", "vehicle", "landing_type", "landing_site",
                                "ll2_status", "source_note"], "launch timelines")
    timeline = indexed(timelines, "ll2_net_utc", "launch timelines")
    notes = read_table(notes_path)
    require_columns(notes, ["tracker_event_id", "flight_tracking", "measurement", "comparison_dates_pacific",
                            "weather_and_traffic", "next_action", "evidence_reference"], "supplemental notes")
    context = indexed(notes, "tracker_event_id", "supplemental notes")
    coverage = {}
    if coverage_path:
        catalog = read_table(coverage_path)
        require_columns(catalog, ["launch_id", "launch_name", "launch_pacific_date",
                                  "unique_component_blocks", "source_url"], "restriction coverage")
        coverage = indexed(catalog, "launch_id", "restriction coverage")
    impacts = {}
    if events_path:
        if not coverage_path:
            raise ValueError("Historical impacts require the native restriction coverage crosswalk")
        events = read_table(events_path)
        require_columns(events, ["event_id", "status", "projection_eligible", *PRIMARY_METRICS], "historical impacts")
        impacts = indexed(events, "event_id", "historical impacts")

    rows, blocks, matched_ids = [], [], set()
    archive_event_ids = set()
    for mission, group in notices.groupby("mission", sort=False):
        # CARF mission serial is an archive key. Exact mission and Pacific date link to native IDs.
        match = re.search(r"\b(\d{2}-\d+)\s*$", mission)
        if not match or group.ll2_net_utc.nunique() != 1 or group.ll2_net_utc.iloc[0] not in timeline:
            raise ValueError(f"Missing or ambiguous launch timeline for {mission}")
        key = match[1]
        if key in archive_event_ids:
            raise ValueError(f"Repeated archive mission serial: {key}")
        archive_event_ids.add(key)
        net_value = group.ll2_net_utc.iloc[0]
        net = pd.Timestamp(datetime.fromisoformat(net_value)).tz_localize("UTC")
        day = net.tz_convert(PACIFIC).date().isoformat()
        launch = timeline[net_value]
        if mission_key(mission[:match.start()]) != mission_key(launch["mission"]):
            raise ValueError(f"Launch timeline mission disagrees with the notices: {mission}")
        event_blocks = [block for row in group.itertuples(index=False) for block in parse_notice(row, key)]
        blocks.extend(event_blocks)
        candidates = [i for i, candidate in coverage.items() if candidate["launch_pacific_date"] == day
                      and (mission_key(candidate["launch_name"]) == mission_key(launch["mission"])
                           or all(mission_matches(t, candidate["launch_name"]) for t in group.notice_text))]
        if len(candidates) > 1 or set(candidates) & matched_ids:
            raise ValueError(f"Ambiguous native event crosswalk for {mission} on {day}")
        native_id = candidates[0] if candidates else ""
        matched_ids.update(candidates)
        impact = impacts.get(native_id)
        # Eligibility can only be inherited from a retained model row with finite primary metrics.
        eligible = bool(impact and is_true(impact["projection_eligible"]))
        if eligible:
            if impact["status"] != "retained":
                raise ValueError(f"Inconsistent eligible model row: {native_id}")
            for metric in PRIMARY_METRICS:
                finite_number(impact[metric], metric,
                              minimum=0 if metric == "potentially_affected_flights" else None)
        note = context.get(key, {})
        catalog_record = coverage.get(native_id, {})
        # Keep operational activation/reopening blank because NOTAM cancellation does not verify release.
        rows.append(dict(tracker_event_id=key, event_id=native_id, launch_pacific_date=day,
                         mission=launch["mission"], vehicle=launch["vehicle"], landing_type=launch["landing_type"],
                         landing_site=launch["landing_site"], ll2_net_utc=net.isoformat(),
                         ll2_status=launch["ll2_status"], ll2_source=launch["source_note"],
                         archive_notice_count=len(group), archive_published_block_count=len(event_blocks),
                         notice_ids=" | ".join(dict.fromkeys(b["notice_id"] for b in event_blocks)),
                         cancelled_notice_count=int(group.cancel_utc.ne("").sum()),
                         native_published_component_blocks=catalog_record.get("unique_component_blocks", ""),
                         native_catalog_source=catalog_record.get("source_url", ""),
                         component_activation_utc="", component_reopening_utc="",
                         component_timing_status="awaiting explicit component activation and handback records",
                         flight_tracking=note.get("flight_tracking", "unknown"),
                         measurement=note.get("measurement", "unknown"),
                         candidate_comparison_dates_pacific=note.get("comparison_dates_pacific", ""),
                         model_common_control_windows=impact.get("common_control_windows", "") if impact else "",
                         weather_and_traffic=note.get("weather_and_traffic", "unknown"),
                         representativeness="requires event-level review of vehicle, pad, recovery, corridor and season",
                         historical_model_status=impact["status"] if impact else "no matched reviewed model row supplied",
                         projection_eligible=eligible, next_action=note.get("next_action", "review timing and comparison evidence"),
                         evidence_reference=note.get("evidence_reference", "")))

    inputs = [notices_path, timelines_path, notes_path, *filter(None, [coverage_path, events_path])]
    out = fresh_output(out, inputs)
    report = pd.DataFrame(rows).sort_values(["launch_pacific_date", "tracker_event_id"])
    report.to_csv(out / "historical_event_eligibility.csv", index=False, encoding="utf-8")
    properties = [{k: v for k, v in block.items() if k != "geometry"} for block in blocks]
    features = [{"type": "Feature", "geometry": block["geometry"], "properties": row}
                for block, row in zip(blocks, properties)]
    pd.DataFrame(properties).to_csv(out / "archive_notice_intervals.csv", index=False, encoding="utf-8")
    write_json(out / "archive_notice_intervals.geojson", {"type": "FeatureCollection", "features": features})
    write_json(out / "tracker_manifest.json", dict(candidate_events=len(rows), archive_notices=len(notices),
        archive_published_blocks=len(blocks), projection_eligible_events=int(report.projection_eligible.sum()),
        archive_events_with_model_row=int(report.event_id.isin(impacts).sum()),
        unmatched_model_event_ids=sorted(set(impacts) - matched_ids),
        inputs=[identity(p) for p in inputs],
        implementation=[identity(Path(__file__).with_name(name)) for name in
                        ("prediction_eligibility.py", "restriction_catalog.py", "build_july_restrictions.py",
                         "scenario_prediction.py", "memo_common.py")],
        scope="Archive extract only. Use the native restriction catalog for coverage outside the extract.",
        eligibility="Only inherited from matched historical model output with a retained status and complete primary metrics.",
        component_timing="Notice validity, expiry and cancellation do not establish operational activation or handback."))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--notices", type=Path, required=True)
    parser.add_argument("--timelines", type=Path, required=True)
    parser.add_argument("--notes", type=Path, default=DEFAULT_NOTES)
    parser.add_argument("--coverage", type=Path, help="Optional native launch_boundary_coverage.csv")
    parser.add_argument("--events", type=Path, help="Optional historical_event_impacts.csv")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build_tracker(args.notices, args.timelines, args.out, notes_path=args.notes,
                  coverage_path=args.coverage, events_path=args.events)
