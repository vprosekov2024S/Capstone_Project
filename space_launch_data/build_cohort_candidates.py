#!/usr/bin/env python3
"""Build auditable TM3 flight/scope and comparison candidates; approve no reviews."""
import argparse
import hashlib
import html
import json
from pathlib import Path
from zoneinfo import ZoneInfoNotFoundError

import duckdb
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from pyproj import Geod

from memo_common import PACIFIC, fresh_output, identity, manifest, utc, write_json
from memo_tracks import COHORT_COLUMNS, measure_selected
from launch_periods import WINDOW_COLUMNS, WINDOW_REVIEWS

GEOD = Geod(ellps="WGS84")
BTS_COLUMNS = ["flight_key", "Reporting_Airline", "Flight_Number_Reporting_Airline",
               "Origin", "Dest", "completed_nondiverted", "scheduled_departure_utc",
               "wheels_off_utc_derived", "wheels_on_utc_derived", "WheelsOff", "WheelsOn", "Tail_Number", "AirTime"]


def stamps(values):
    """Parse `values` into timezone-aware UTC timestamps, coercing invalid entries to `NaT`."""
    return pd.to_datetime(values, utc=True, format="mixed", errors="coerce")


def raw_clock_minutes(value):
    """Convert an HHMM raw clock value (mapping 2400 to 0) to minutes since midnight, or return None."""
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number) or not np.isfinite(number) or number != int(number): return None
    number = int(number)
    if number == 2400: return 0
    hour, minute = divmod(number,100)
    return hour*60+minute if 0 <= hour < 24 and 0 <= minute < 60 else None


def raw_clock_checks(match, airports):
    """Check raw WheelsOff/WheelsOn airport-local clocks against BTS-derived UTC timestamps within 1 minute."""
    checks = {}
    for side, field, timestamp in [("origin","WheelsOff","wheels_off_utc_derived"),
                                   ("destination","WheelsOn","wheels_on_utc_derived")]:
        clock = raw_clock_minutes(match.get(field))
        zone = airports.get(match["candidate_"+side],{}).get("tz")
        consistent = False
        if clock is not None and isinstance(zone,str) and zone and not pd.isna(match[timestamp]):
            try:
                local = utc(match[timestamp]).tz_convert(zone)
                delta = abs(clock-(local.hour*60+local.minute))
                consistent = min(delta,1440-delta) <= 1
            except (ValueError,ZoneInfoNotFoundError):
                pass
        checks[field.lower()+"_raw_clock_consistent"] = consistent
    checks["bts_time_consistent"] = all(checks.values())
    return checks


def associate(headers, diagnostics, blocks, bts, codes, airports=None):
    """Exact metadata keys plus strict time overlap; retain every ambiguous match."""
    if headers.flight_id.duplicated().any() or diagnostics.flight_id.duplicated().any():
        raise ValueError("Conflicting/duplicate scoped headers or diagnostic IDs need review")
    if set(headers.flight_id) != set(diagnostics.flight_id):
        raise ValueError("Headers and diagnostics must describe the same source scopes")
    if codes.icao.duplicated().any() or codes.iata.duplicated().any():
        raise ValueError("Carrier code map must be one to one")
    bts = bts.copy()
    # Duplicate physical record keys remain in the identity audit, never picked arbitrarily.
    bts["bts_key_unique"] = ~bts.flight_key.duplicated(keep=False)
    bts["flight_number"] = pd.to_numeric(bts.Flight_Number_Reporting_Airline, errors="coerce").astype("Int64")
    for c in ["wheels_off_utc_derived", "wheels_on_utc_derived", "scheduled_departure_utc"]:
        bts[c] = stamps(bts[c])
    bounds = blocks.copy()
    bounds["start_utc"], bounds["end_utc"] = stamps(bounds.start_utc), stamps(bounds.end_utc)
    bounds = bounds.groupby("flight_id").agg(observed_start_utc=("start_utc", "min"),
                                            observed_end_utc=("end_utc", "max")).reset_index()
    x = diagnostics.merge(headers, on="flight_id", validate="one_to_one").merge(
        bounds, on="flight_id", how="left", validate="one_to_one")
    for side in ["origin", "destination"]:
        listed, estimated = x[side+"_iata"], x["estimated_"+side+"_iata"]
        x["candidate_"+side] = listed.combine_first(estimated)
        x[side+"_evidence"] = np.where(listed.notna(), "listed", np.where(estimated.notna(), "estimated", "missing"))
        x[side+"_metadata_disagreement"] = listed.notna() & estimated.notna() & listed.ne(estimated)
    parts = x.callsign.str.strip().str.upper().str.extract(r"^([A-Z]{3})([0-9]+)$")
    x["icao_carrier"], x["flight_number"] = parts[0], pd.to_numeric(parts[1], errors="coerce").astype("Int64")
    x["iata_carrier"] = x.icao_carrier.map(codes.set_index("icao").iata)
    x["carrier_code_source"] = x.icao_carrier.map(codes.set_index("icao").source_url)
    ready = x.iata_carrier.notna() & x.flight_number.notna() & x.candidate_origin.notna() & x.candidate_destination.notna()
    pairs = x[ready].merge(bts, left_on=["iata_carrier", "flight_number", "candidate_origin", "candidate_destination"],
                          right_on=["Reporting_Airline", "flight_number", "Origin", "Dest"])
    overlap = ((pairs.observed_start_utc < pairs.wheels_on_utc_derived) &
               (pairs.observed_end_utc > pairs.wheels_off_utc_derived) &
               (pairs.wheels_on_utc_derived > pairs.wheels_off_utc_derived) & pairs.completed_nondiverted)
    pairs = pairs[overlap].copy()
    counts = pairs.groupby("flight_id").size()
    x["overlapping_bts_records"] = x.flight_id.map(counts).fillna(0).astype(int)
    x["identity_status"] = np.select(
        [x.iata_carrier.isna(), x.candidate_origin.isna() | x.candidate_destination.isna(),
         x.overlapping_bts_records.eq(0), x.overlapping_bts_records.gt(1)],
        ["unmapped_or_nonnumeric_callsign", "route_unresolved", "no_overlapping_bts_record", "ambiguous_bts_records"],
        default="unique_bts_association")
    matches = pairs[pairs.flight_id.isin(counts[counts.eq(1)].index)].copy()
    matches["bts_airborne_duration_min"] = (matches.wheels_on_utc_derived-matches.wheels_off_utc_derived).dt.total_seconds()/60
    # Existing UTC values were derived from departure + taxi + AirTime. Comparing
    # that duration back to AirTime would be tautological; check the raw clocks.
    checks = pd.DataFrame([raw_clock_checks(row,airports or {}) for row in matches.to_dict("records")],
        index=matches.index,columns=["wheelsoff_raw_clock_consistent","wheelson_raw_clock_consistent","bts_time_consistent"])
    matches = pd.concat([matches,checks],axis=1)
    return x, pairs, matches


def airport_lookup(airports):
    """Build a conflict-free IATA lookup mapping valid 3-character airport codes to coordinates and timezone."""
    a = airports.dropna(subset=["iata", "lon", "lat"]).copy()
    a = a[a.iata.str.fullmatch(r"[A-Z0-9]{3}") & a.lon.between(-180, 180) & a.lat.between(-90, 90)]
    conflicts = a.groupby("iata").agg(lon=("lon", "nunique"), lat=("lat", "nunique"))
    a = a[~a.iata.isin(conflicts[conflicts.gt(1).any(axis=1)].index)]
    return a.drop_duplicates("iata").set_index("iata")[["lon", "lat", "tz"]].to_dict("index")


def scope_evidence(frame, metrics, match, airports, boundary_tolerance_seconds=120, endpoint_km=10):
    """Check existing observed points; never interpolate takeoff/landing or bridge gaps."""
    result = dict(metrics)
    times = stamps(frame.timestamp_utc).dropna()
    first, last = (times.min(), times.max()) if len(times) else (pd.NaT, pd.NaT)
    result.update(airborne_observed_start_utc=first, airborne_observed_end_utc=last,
                  start_after_wheels_off_seconds=(first-match["wheels_off_utc_derived"]).total_seconds(),
                  end_before_wheels_on_seconds=(match["wheels_on_utc_derived"]-last).total_seconds())
    for label, airport in [("start", match["candidate_origin"]), ("end", match["candidate_destination"])]:
        target = airports.get(airport)
        lon, lat = metrics.get(label+"_longitude"), metrics.get(label+"_latitude")
        distance = np.nan
        if target and lon is not None and lat is not None:
            distance = GEOD.inv(lon, lat, target["lon"], target["lat"])[2]/1000
        result[label+"_airport_distance_km"] = distance
    result["airborne_scope_screen_pass"] = bool(
        metrics["track_quality_ok"] and match["bts_time_consistent"] and match["bts_key_unique"] and
        0 <= result["start_after_wheels_off_seconds"] <= boundary_tolerance_seconds and
        0 <= result["end_before_wheels_on_seconds"] <= boundary_tolerance_seconds and
        result["start_airport_distance_km"] <= endpoint_km and result["end_airport_distance_km"] <= endpoint_km and
        not match["origin_metadata_disagreement"] and not match["destination_metadata_disagreement"])
    return result


def choose_scopes(matches, metrics):
    """Choose at most one observed scope per BTS key; distance is never a selector."""
    x = matches.merge(metrics, on="flight_id", how="left", validate="one_to_one")
    x["airborne_scope_screen_pass"] = x.airborne_scope_screen_pass.fillna(False).astype(bool)
    x["matching_scopes_for_bts_key"] = x.groupby("flight_key").flight_id.transform("size")
    x["boundary_missing_seconds"] = x.start_after_wheels_off_seconds + x.end_before_wheels_on_seconds
    ranked = x.sort_values(["airborne_scope_screen_pass", "boundary_missing_seconds", "flight_id"],
                           ascending=[False, True, True], na_position="last")
    chosen = set(ranked.drop_duplicates("flight_key").flight_id)
    x["selected_scope_for_bts_key"] = x.flight_id.isin(chosen)
    x["candidate_scope_eligible"] = x.airborne_scope_screen_pass & x.selected_scope_for_bts_key & x.aircraft_type.notna()
    return x


def union_slices(features):
    """Temporal planning union only; independent component footprints/times are retained."""
    intervals = sorted([(utc(f["properties"]["start_utc"]), utc(f["properties"]["end_utc"]),
                         f["properties"]["window_id"]) for f in features])
    slices = []
    for start, end, identifier in intervals:
        if slices and start <= slices[-1][1]:
            slices[-1][1] = max(end, slices[-1][1]); slices[-1][2].append(identifier)
        else:
            slices.append([start, end, [identifier]])
    return slices


def source_spans(paths):
    """Read Parquet `timestamp_utc` row-group statistics across `paths` and return per-file bounds and row counts."""
    rows = []
    for path in paths:
        p = pq.ParquetFile(path)
        index = p.schema_arrow.names.index("timestamp_utc")
        stats = [p.metadata.row_group(i).column(index).statistics for i in range(p.num_row_groups)]
        if not stats or any(s is None or not s.has_min_max for s in stats):
            raise ValueError(f"Timestamp bounds unavailable: {path}")
        rows.append(dict(path=str(path), start_utc=min(utc(s.min) for s in stats),
                         end_utc=max(utc(s.max) for s in stats), rows=p.metadata.num_rows))
    return pd.DataFrame(rows)


def within_source_bounds(start, end, spans, sampling_slack_seconds=120):
    """Return True when `[start, end]` is continuously covered by observed source `spans` within `sampling_slack_seconds`."""
    cursor = start
    for row in spans.sort_values("start_utc").itertuples():
        if row.end_utc < cursor: continue
        if row.start_utc > cursor+pd.Timedelta(seconds=sampling_slack_seconds): return False
        cursor = max(cursor, row.end_utc)
        if cursor >= end: return True
    return False


def window_candidates(features, spans, weeks=8, guard_minutes=120):
    """Build unreviewed launch-slice windows and same-Pacific-weekday control proposals screened with a time guard."""
    if not 1 <= weeks <= 26 or not 0 <= guard_minutes <= 1440:
        raise ValueError("Use weeks in [1,26] and guard minutes in [0,1440]")
    by_event = {}
    for f in features:
        if f["properties"]["overlaps_catalog_launch_pacific_day"]:
            by_event.setdefault(f["properties"]["event_id"], []).append(f)
    known = [(utc(f["properties"]["start_utc"]), utc(f["properties"]["end_utc"]),
              f["properties"]["window_id"]) for f in features]
    guard = pd.Timedelta(minutes=guard_minutes)
    rows, proposals = [], []
    controls = {}
    for event, parts in by_event.items():
        for index, (start, end, component_ids) in enumerate(union_slices(parts), 1):
            wid = f"published_{event}_slice_{index}"
            base = dict(window_id=wid, event_id=event, kind="launch", start_utc=start, end_utc=end,
                        time_basis="published_notam", timing_source="; ".join(sorted({f['properties']['source'] for f in parts})),
                        review_source="Provisional temporal slice; no activation, intended-passage or population review", projection_reviewed=False,
                        source_component_window_ids=";".join(component_ids), event_slice_count=len(union_slices(parts)))
            base.update({c: False for c in WINDOW_REVIEWS})
            base["within_observed_source_bounds"] = within_source_bounds(start, end, spans)
            rows.append(base)
            for offset in range(-weeks, weeks+1):
                if not offset: continue
                a = (start.tz_convert(PACIFIC)+pd.DateOffset(weeks=offset)).tz_convert("UTC")
                b = a+(end-start)
                cid = "control_"+hashlib.sha256(f"{a.isoformat()}|{b.isoformat()}".encode()).hexdigest()[:16]
                conflicts = [w for x,y,w in known if max(a,x-guard) < min(b,y+guard)]
                covered = within_source_bounds(a,b,spans)
                if cid not in controls:
                    c = {**base, "window_id":cid, "event_id":"", "kind":"control", "start_utc":a, "end_utc":b,
                         "time_basis":"proposed_non_launch", "timing_source":"Same Pacific weekday/start clock; equal duration",
                         "source_component_window_ids":"", "event_slice_count":0, "within_observed_source_bounds":covered}
                    controls[cid] = c
                proposals.append(dict(launch_window_id=wid, control_window_id=cid, week_offset=offset,
                    start_utc=a, end_utc=b, comparison_reviewed=False, within_observed_source_bounds=covered,
                    known_restriction_conflicts=";".join(conflicts),
                    candidate_comparison_eligible=covered and not conflicts,
                    source="Planning proposal only; all known published/alternate CARF blocks screened with time guard; restriction catalog incomplete"))
    return pd.DataFrame(rows+list(controls.values())), pd.DataFrame(proposals)


def memberships(scopes, windows, proposals):
    """Assign eligible airborne scopes to overlapping launch and allowed control windows without requiring polygon entry."""
    usable = scopes[scopes.candidate_scope_eligible].copy()
    usable["airborne_observed_start_utc"] = stamps(usable.airborne_observed_start_utc)
    usable["airborne_observed_end_utc"] = stamps(usable.airborne_observed_end_utc)
    allowed_controls = set(proposals.loc[proposals.candidate_comparison_eligible, "control_window_id"])
    records = []
    for w in windows.itertuples():
        if w.kind == "control" and w.window_id not in allowed_controls: continue
        # Broad, consistent route population: no requirement to enter a restriction polygon.
        selected = usable[(usable.airborne_observed_start_utc < w.end_utc) & (usable.airborne_observed_end_utc > w.start_utc)]
        for f in selected.itertuples():
            reference = max(w.start_utc, f.airborne_observed_start_utc)
            records.append(dict(window_id=w.window_id, flight_id=f.flight_id, physical_flight_id=f.flight_key,
                origin=f.candidate_origin, destination=f.candidate_destination, aircraft_category=f.aircraft_type,
                measurement_scope="full_flight", scope_id=f"BTS_airborne_{f.candidate_origin}_{f.candidate_destination}",
                scope_reviewed=False, cohort_reviewed=False, timing_aligned=False, reference_time_utc=reference,
                source="Unique carrier/number/route/time BTS association; observed airborne overlap only. Expected restriction passage, commercial identity and cohort/scope require review.",
                direct_time_min="", direct_time_reviewed=False, window_kind=w.kind,
                reference_time_basis="first_observed_overlap_not_intended_passage", bts_airtime_min=f.AirTime,
                original_whole_scope_pass=f.recomputed_pass,
                track_quality_ok=f.track_quality_ok, distance_km=f.distance_km,
                start_longitude=f.start_longitude_y, start_latitude=f.start_latitude_y,
                end_longitude=f.end_longitude_y, end_latitude=f.end_latitude_y))
    return pd.DataFrame(records, columns=[*COHORT_COLUMNS, "window_kind", "reference_time_basis", "bts_airtime_min",
        "original_whole_scope_pass", "track_quality_ok", "distance_km", "start_longitude", "start_latitude", "end_longitude", "end_latitude"])


def support_table(cohort, windows, proposals, time_strata=False):
    """Count candidate launch flights and eligible control dates per route, aircraft, scope, and optional 2-hour strata."""
    keys = ["origin", "destination", "aircraft_category", "scope_id"]
    cohort = cohort.copy()
    if time_strata:
        local = stamps(cohort.reference_time_utc).dt.tz_convert(PACIFIC)
        cohort["weekday"],cohort["hour_block"] = local.dt.dayofweek,local.dt.hour//2
        keys += ["weekday","hour_block"]
    counts = cohort.groupby(["window_id", *keys]).physical_flight_id.nunique()
    lookup = windows.set_index("window_id")
    rows = []
    for w in windows[windows.kind.eq("launch")].itertuples():
        flights = cohort[cohort.window_id.eq(w.window_id)]
        links = proposals[proposals.launch_window_id.eq(w.window_id) & proposals.candidate_comparison_eligible]
        for group, f in flights.groupby(keys):
            dates, control_flights = set(), 0
            for c in links.itertuples():
                n = int(counts.get((c.control_window_id, *group), 0))
                if n:
                    dates.add(lookup.loc[c.control_window_id,"start_utc"].tz_convert(PACIFIC).date())
                    control_flights += n
            rows.append(dict(launch_window_id=w.window_id, event_id=w.event_id,
                **dict(zip(keys,group)), candidate_launch_flights=f.physical_flight_id.nunique(),
                candidate_control_dates=len(dates), candidate_control_flight_memberships=control_flights,
                minimum_three_candidate_dates=len(dates)>=3,
                launch_within_observed_source_bounds=getattr(w,"within_observed_source_bounds",False),
                planning_support_candidate=len(dates)>=3 and getattr(w,"within_observed_source_bounds",False),
                scientifically_eligible=False,
                reason="Planning upper bound before expected passage, weather, traffic, identity and activation review"+
                       ("; same Pacific weekday/two-hour reference block" if time_strata else "; within-window time strata not yet applied")))
    return pd.DataFrame(rows,columns=["launch_window_id","event_id",*keys,"candidate_launch_flights","candidate_control_dates",
        "candidate_control_flight_memberships","minimum_three_candidate_dates","launch_within_observed_source_bounds",
        "planning_support_candidate","scientifically_eligible","reason"])


def factor_inventory(cohort, windows, weather, traffic):
    """Inventory endpoint station weather observations and scheduled BTS departures per candidate window and route."""
    weather = weather.copy();traffic = traffic.copy()
    weather["observed_utc"] = stamps(weather.observed_utc)
    traffic["scheduled_departure_utc"] = stamps(traffic.scheduled_departure_utc)
    by_station = {s:f for s,f in weather.groupby("station")}
    by_route = {r:f for r,f in traffic.groupby(["Origin","Dest"])}
    periods = windows.set_index("window_id")
    rows=[]
    for r in cohort[["window_id","origin","destination"]].drop_duplicates().itertuples(index=False):
        w=periods.loc[r.window_id];a,b=w.start_utc,w.end_utc
        item=dict(window_id=r.window_id,origin=r.origin,destination=r.destination,
                  enroute_weather_available=False,weather_reviewed=False,traffic_reviewed=False,
                  other_restrictions_reviewed=False)
        for label,station in [("origin",r.origin),("destination",r.destination)]:
            s=by_station.get(station,weather.iloc[:0])
            f=s[s.observed_utc.ge(a)&s.observed_utc.lt(b)]
            item[label+"_station_in_local_sample"]=station in by_station
            item[label+"_weather_observations"]=len(f)
            item[label+"_wind_observations"]=int(f.sknt.notna().sum())
            item[label+"_wind_knots_max"]=f.sknt.max()
            item[label+"_visibility_miles_min"]=f.vsby.min()
            item[label+"_gust_knots_max"]=f.gust.max()
            item[label+"_weather_first_utc"]=f.observed_utc.min()
            item[label+"_weather_last_utc"]=f.observed_utc.max()
        t=by_route.get((r.origin,r.destination),traffic.iloc[:0])
        t=t[t.scheduled_departure_utc.ge(a)&t.scheduled_departure_utc.lt(b)]
        item["bts_scheduled_departures_in_local_sample"]=len(t)
        item["bts_cancelled_in_local_sample"]=int(t.Cancelled.sum())
        item["bts_diverted_in_local_sample"]=int(t.Diverted.sum())
        item["note"]="Inventory only: BTS scheduled departures are not route-entry traffic; station observations do not cover en-route weather or certify a clear period"
        rows.append(item)
    return pd.DataFrame(rows)


def plot_preparation(out, routes, fine, windows):
    """Plot candidate airborne scope counts by route and weekday/time comparison support by published launch slice."""
    import matplotlib.pyplot as plt
    plt.rcParams.update({"svg.fonttype":"none"})
    fig,(left,right)=plt.subplots(1,2,figsize=(14,7),facecolor="#fbfcfd")
    fig.subplots_adjust(left=.13,right=.96,bottom=.20,top=.78,wspace=.50)
    top=routes.head(10).iloc[::-1]
    labels=top.candidate_origin+" → "+top.candidate_destination
    recovered=top.originally_failed_whole_scope
    unchanged=top.candidate_airborne_scopes-recovered
    left.barh(labels,unchanged,color="#52798b",label="Also passed whole-scope QC")
    left.barh(labels,recovered,left=unchanged,color="#3f9c91",label="Passed after BTS airborne clipping")
    left.set_xlabel("Candidate observed airborne scopes")
    left.set_title("Routes with the most candidate scopes",loc="left",fontsize=12)
    left.legend(loc="lower right",fontsize=8)
    rows=[]
    for w in windows[windows.kind.eq("launch")].itertuples():
        f=fine[fine.launch_window_id.eq(w.window_id)]
        label=w.start_utc.tz_convert(PACIFIC).strftime("%b %d %H:%M PDT")
        rows.append((label,int(f.planning_support_candidate.sum()),bool(w.within_observed_source_bounds)))
    labels=[r[0]+(" *" if not r[2] else "") for r in rows]
    bars=right.barh(labels,[r[1] for r in rows],color=["#52798b" if r[2] else "#c25258" for r in rows])
    right.invert_yaxis();right.bar_label(bars,padding=4,fontsize=9)
    right.set_xlim(0,max([r[1] for r in rows]+[1])*1.25)
    right.set_title("Candidate comparison support by published slice",loc="left",fontsize=12)
    right.set_xlabel("Route / aircraft / weekday / time groups\nwith ≥3 candidate control dates")
    for ax in [left,right]:
        ax.spines[["top","right"]].set_visible(False)
        ax.grid(axis="x",alpha=.15);ax.set_axisbelow(True)
    fig.text(.06,.92,"TM3 · flight and comparison preparation",fontsize=23,fontweight="bold",color="#193c50")
    fig.text(.06,.86,"Observed airborne candidates; identity, intended passage, weather and actual restriction activation remain unreviewed.",fontsize=11,color="#9d444a")
    fig.text(.06,.10,"* Partial launch-window source coverage: missing July 11 / August 1 files. Counts do not establish complete traffic coverage.",fontsize=10,color="#526b79")
    fig.text(.06,.055,"No restriction polygon-entry requirement, gap interpolation, launch-impact estimate or forecast is used in these counts.",fontsize=10,color="#526b79")
    fig.savefig(out/"preparation_summary.png",dpi=160)
    fig.savefig(out/"preparation_summary.svg")
    plt.close(fig)


def report(out, summary, routes, support, proposals):
    """Write the HTML cohort-preparation review summarizing candidate scopes, comparison support, and evidence limits."""
    body = '<h1>TM3 flight and comparison preparation</h1><p class="note">Candidate evidence only. No launch effect or forecast estimated. All scientific review flags remain false.</p>'
    body += '<img src="preparation_summary.png" style="width:100%;max-width:1400px" alt="Candidate route coverage and comparison support">'
    body += '<h2>Results</h2>'+pd.DataFrame(list(summary.items()),columns=["Measure","Value"]).to_html(index=False)
    body += '<h2>Route priorities</h2><p>Sorted by supported observed airborne scopes, without selecting by detour size. Exact aircraft types stay separate in the support audit.</p>'+routes.head(25).to_html(index=False)
    body += '<h2>Launch/route comparison support</h2><p>Counts are an upper bound before time-of-day strata and required reviews. Zero support is not zero launch impact.</p>'+support.to_html(index=False)
    fine=pd.read_csv(out/"launch_route_time_support.csv")
    body += '<h2>Support after weekday and time screening</h2><p>Exact route, aircraft type, Pacific weekday and two-hour candidate reference block. Intended-passage timing remains unreviewed.</p>'+fine.to_html(index=False)
    body += '<h2>External-factor inventory</h2><p>Endpoint weather and BTS traffic availability are recorded for every candidate route/window. En-route weather and disruption review remain missing. The <a href="https://www.fly.faa.gov/adv/adv_otherdis?adv_date=07252026&amp;advn=4">FAA July 25 operations plan</a> lists a possible SFO ground delay program after 15:00 UTC, overlapping the published launch window. That plan is neither actual restriction activation nor proof the delay program operated.</p>'
    body += '<h2>Comparison proposals</h2><p>All recovered notice blocks, including backup/alternate dates, exclude known overlaps with a two-hour guard. Absence from this incomplete catalog does not certify unrestricted airspace.</p>'+proposals.to_html(index=False)
    body += '''<h2>Scope and identity rules</h2><p>Exact carrier/flight-number/airport-pair matching and observed/BTS airborne overlap produce associations, not certified identities. Estimated airport fields are disclosed. Duplicate scopes are not stitched and one scope per BTS key is selected by QC then boundary coverage, never distance.</p>
    <p>Tracks are clipped to BTS-derived UTC airborne bounds without interpolation. Those bounds use scheduled departure, departure delay, taxi-out and AirTime; they are checked against the separate raw WheelsOff/WheelsOn clocks in each airport's local timezone (one-minute clock tolerance). The unchanged 120-second gap/750-knot checks run again. A candidate scope also needs observed endpoints within 120 seconds of both BTS bounds, endpoints within 10 km of the corresponding airports and no conflicting listed/estimated airports. Original whole-scope failures remain in the audit. Observation gaps at the boundaries remain explicit.</p>
    <p>Window membership uses broad observed-airborne overlap; realized polygon entry is not required. The proposed reference is first observed overlap, not an independently supported intended passage. Flight plans, timing, identity, weather (including en-route conditions), traffic, unrelated restrictions and population selection still require review. Exact aircraft type is a conservative candidate stratum.</p>
    <p>Disjoint temporal slices and alternate attempts remain separate. These are not one analysis envelope and must not be added together. The impact model currently requires one reviewed interval per event; a multi-interval design and cross-event physical-flight deduplication remain necessary before promotion.</p>
    <p>File timestamp bounds with 120-second sampling slack measure observed source extent only, not surveillance completeness. This export was selected previously for a 100 km launch-region route screen; missing routes/detours and selection bias remain possible. Only July track data are available here.</p>'''
    links = ["flight_identity_audit.csv", "flight_scope_review.csv", "flight_cohort_candidates.csv", "flight_cohorts.csv", "window_candidates.csv",
             "comparison_candidates.csv", "route_priorities.csv", "launch_route_support.csv", "launch_route_time_support.csv",
             "window_factor_inventory.csv", "additional_data_requests.csv", "summary.json", "FINDINGS.md", "prepared/observations.csv"]
    body += '<h2>Files</h2>'+' '.join('<a href="'+f+'">'+html.escape(f)+'</a>' for f in links if (out/f).is_file())
    css='body{font:15px/1.6 system-ui;color:#193c50;margin:30px;max-width:1600px}table{border-collapse:collapse;display:block;overflow:auto;max-height:650px;font-size:12px}td,th{padding:7px;border-bottom:1px solid #ccd8df;text-align:left}.note{background:#fff0dc;padding:18px}a{margin-right:15px}'
    (out/"review.html").write_text('<!doctype html><meta charset="utf-8"><title>TM3 cohort preparation</title><style>'+css+'</style>'+body)


def build(args):
    """Associate observed tracks with BTS records, clip airborne points, screen candidates, and write review artifacts."""
    route_export, diagnosis = args.route_export.resolve(), args.diagnosis.resolve()
    headers = sorted((route_export/"data").glob("**/flight_headers.parquet"))
    tracks = sorted((route_export/"data").glob("**/track_points.parquet"))
    if not headers or not tracks: raise ValueError("Supply a route export with selected headers and observed tracks")
    inputs = [diagnosis/"flight_diagnostics.parquet", diagnosis/"contiguous_blocks.parquet", args.bts, args.airports,
              args.restrictions, args.carrier_codes, args.weather, *headers]
    out = fresh_output(args.out, [*inputs,*tracks])
    airports = airport_lookup(pd.read_parquet(args.airports))
    audit, pairs, matches = associate(pd.concat([pd.read_parquet(p) for p in headers],ignore_index=True),
        pd.read_parquet(inputs[0]), pd.read_parquet(inputs[1]), pd.read_parquet(args.bts, columns=BTS_COLUMNS), pd.read_csv(args.carrier_codes),airports)
    audit.to_csv(out/"flight_identity_audit.csv",index=False)
    pairs.to_parquet(out/"bts_association_evidence.parquet",index=False)
    if matches.empty:
        raise ValueError("No unambiguous time-overlapping BTS associations; see flight_identity_audit.csv")
    print(f"Unique BTS associations: {len(matches):,}; clipping observed airborne points",flush=True)
    db = duckdb.connect()
    try:
        db.execute("SET memory_limit='1GB'")
        db.register("needed", matches[["flight_id","wheels_off_utc_derived","wheels_on_utc_derived"]])
        db.sql("""SELECT t.flight_id,t.timestamp_utc,t.longitude,t.latitude,t.category
            FROM read_parquet(?,union_by_name=true) t JOIN needed n USING(flight_id)
            WHERE t.timestamp_utc>=n.wheels_off_utc_derived AND t.timestamp_utc<=n.wheels_on_utc_derived
            ORDER BY t.flight_id,t.timestamp_utc""", params=[[str(p) for p in tracks]]).write_parquet(
                str(out/"airborne_track_points.parquet"),compression="zstd")
    finally: db.close()
    lookup = matches.set_index("flight_id").to_dict("index")
    from memo_tracks import track_metrics
    def measured(fid,frame):
        """Compute track quality metrics and endpoint scope evidence for `fid` using `lookup` and `airports`."""
        return scope_evidence(frame,track_metrics(frame),lookup[fid],airports)
    metrics = measure_selected([out/"airborne_track_points.parquet"],None,out,120,750,on_track=measured)
    metrics.to_parquet(out/"airborne_scope_metrics.parquet",index=False)
    scopes = choose_scopes(matches,metrics)
    for field in ["scope_reviewed","physical_identity_reviewed","commercial_status_reviewed","cohort_reviewed"]: scopes[field]=False
    scopes.to_csv(out/"flight_scope_review.csv",index=False)
    features = json.loads(args.restrictions.read_text())["features"]
    spans = source_spans(tracks);spans.to_csv(out/"observed_source_spans.csv",index=False)
    windows, proposals = window_candidates(features,spans,args.weeks,args.guard_minutes)
    windows[[*WINDOW_COLUMNS,"source_component_window_ids","event_slice_count","within_observed_source_bounds"]].to_csv(out/"window_candidates.csv",index=False)
    proposals.to_csv(out/"comparison_candidates.csv",index=False)
    cohort = memberships(scopes,windows,proposals)
    cohort.to_csv(out/"flight_cohort_candidates.csv",index=False)
    cohort[COHORT_COLUMNS].to_csv(out/"flight_cohorts.csv",index=False)
    support = support_table(cohort,windows,proposals);support.to_csv(out/"launch_route_support.csv",index=False)
    fine_support = support_table(cohort,windows,proposals,time_strata=True)
    fine_support.to_csv(out/"launch_route_time_support.csv",index=False)
    factors = factor_inventory(cohort,windows,pd.read_parquet(args.weather),pd.read_parquet(args.bts,
        columns=["Origin","Dest","scheduled_departure_utc","Cancelled","Diverted"]))
    factors.to_csv(out/"window_factor_inventory.csv",index=False)
    selected = scopes[scopes.candidate_scope_eligible]
    routes = selected.groupby(["candidate_origin","candidate_destination"]).agg(
        candidate_airborne_scopes=("flight_id","size"), bts_dates=("flight_key",lambda s:s.str[:10].nunique()),
        originally_failed_whole_scope=("recomputed_pass",lambda s:int((~s).sum()))).reset_index().sort_values("candidate_airborne_scopes",ascending=False)
    routes.to_csv(out/"route_priorities.csv",index=False)
    requests = proposals[~proposals.within_observed_source_bounds].copy()
    requests["request_kind"]="comparison_source_span"
    missing_launches=windows[windows.kind.eq("launch") & ~windows.within_observed_source_bounds]
    target_requests=pd.DataFrame([dict(launch_window_id=r.window_id,control_window_id="",start_utc=r.start_utc,
        end_utc=r.end_utc,request_kind="launch_source_span",within_observed_source_bounds=False,
        candidate_comparison_eligible=False,comparison_reviewed=False) for r in missing_launches.itertuples()])
    requests=pd.concat([requests,target_requests],ignore_index=True)
    requests["request"]="Missing full observed source span; obtain explicit IFF headers/tracks and airline, weather, traffic, restriction history for this UTC interval"
    requests.to_csv(out/"additional_data_requests.csv",index=False)
    summary = dict(source_scoped_tracks=len(audit),unique_bts_associations=len(matches),
        ambiguous_bts_scopes=int(audit.identity_status.eq("ambiguous_bts_records").sum()),
        previously_unresolved_routes_with_bts_association=int(matches.route_origin.isna().sum()),
        scopes_with_airborne_points=len(metrics),airborne_qc_passing_scopes=int(metrics.track_quality_ok.sum()),
        bts_raw_clock_consistent_associations=int(matches.bts_time_consistent.sum()),
        airborne_scope_screen_passes=int(scopes.airborne_scope_screen_pass.sum()),
        deduplicated_candidate_flights=len(selected),
        candidates_originally_failing_whole_scope=int((~selected.recomputed_pass).sum()),
        candidate_routes=len(routes),published_launch_temporal_slices=int(windows.kind.eq("launch").sum()),
        launch_slices_missing_full_source_bounds=len(missing_launches),
        comparison_proposals=len(proposals),proposals_with_source_bounds_and_no_known_conflict=int(proposals.candidate_comparison_eligible.sum()),
        candidate_flight_window_memberships=len(cohort),launch_route_type_groups=len(support),
        groups_with_three_candidate_control_dates=int(support.minimum_three_candidate_dates.sum()),
        launch_route_type_time_groups=len(fine_support),
        time_groups_with_three_candidate_control_dates=int(fine_support.minimum_three_candidate_dates.sum()),
        time_groups_with_full_launch_source_bounds_and_three_controls=int(fine_support.planning_support_candidate.sum()),
        scientifically_eligible_events=0,launch_effect_estimated=False)
    write_json(out/"summary.json",summary)
    plot_preparation(out,routes,fine_support,windows)
    report(out,summary,routes,support,proposals)
    manifest(out,"cohort_candidates",inputs,dict(weeks=args.weeks,guard_minutes=args.guard_minutes,
        boundary_tolerance_seconds=120,endpoint_km=10,max_gap_seconds=120,max_speed_knots=750,
        raw_bts_clock_tolerance_minutes=1),
        track_inputs=[identity(p,content_hash=False) for p in tracks],candidate_implementation=identity(Path(__file__)),
        summary=summary,notes=["No review flags approved; published notice times are not actual activation.",
        "No complete population, exact affected-flight count, launch effect or forecast established."])
    print(json.dumps(summary,indent=2),flush=True)
    print(out/"review.html",flush=True)


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--route-export",type=Path,required=True)
    p.add_argument("--diagnosis",type=Path,required=True)
    p.add_argument("--bts",type=Path,required=True)
    p.add_argument("--airports",type=Path,required=True)
    p.add_argument("--weather",type=Path,default=Path(__file__).resolve().parent/"cleaned/2026-07/non_sherlock/weather_observations.parquet")
    p.add_argument("--restrictions",type=Path,required=True)
    p.add_argument("--carrier-codes",type=Path,default=Path(__file__).resolve().parent/"review_sources/carrier_codes.csv")
    p.add_argument("--weeks",type=int,default=8)
    p.add_argument("--guard-minutes",type=int,default=120)
    p.add_argument("--out",type=Path,required=True)
    build(p.parse_args())
