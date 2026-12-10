#!/usr/bin/env python3
"""Import archived CARF polygon notices with separate published time blocks."""
import argparse
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re

import pandas as pd
from shapely.geometry import Polygon, mapping, shape

from memo_common import PACIFIC, fresh_output, identity, utc, write_json


def archived_carf_text(html):
    """Read JSON data from a saved public page; never execute page scripts."""
    notices = set()
    class VisibleText(HTMLParser):
        """Extract visible `!CARF ` lines while ignoring `<script>` and `<style>` blocks."""
        def __init__(self):
            """Initialize parser skip-depth tracking for script and style elements."""
            super().__init__(); self.skip = 0
        def handle_starttag(self, tag, attrs):
            """Increment skip depth when entering a `script` or `style` tag."""
            if tag in {"script", "style"}: self.skip += 1
        def handle_endtag(self, tag):
            """Decrement skip depth when exiting a `script` or `style` tag."""
            if tag in {"script", "style"}: self.skip = max(0, self.skip-1)
        def handle_data(self, data):
            """Collect visible `!CARF ` text blocks when outside script and style elements."""
            if not self.skip and data.strip().startswith("!CARF "):
                notices.add(" ".join(data.split()))
    visible = VisibleText()
    visible.feed(html)
    def visit(value):
        """Recursively traverse JSON payload values to collect `!CARF ` notice strings."""
        if isinstance(value, str) and value.startswith("!CARF "):
            notices.add(" ".join(value.split()))
        elif isinstance(value, list):
            for item in value:
                visit(item)
        elif isinstance(value, dict):
            for item in value.values():
                visit(item)
    for block in re.findall(r'self\.__next_f\.push\((\[.*?\])\)</script>', html, re.S):
        try:
            payload = json.loads(block)[1]
        except (ValueError, IndexError):
            continue
        if not isinstance(payload, str):
            continue
        for line in payload.splitlines():
            try:
                visit(json.loads(line.partition(":")[2]))
            except ValueError:
                continue
    if not notices:
        raise ValueError("No archived CARF texts were found; the page schema may have changed")
    return sorted(notices)


def notice_signature(text):
    """Compare substantive source data, allowing whitespace/repeated-time tokens."""
    parsed = parse_carf(text)
    return json.dumps({k:parsed[k] for k in ["notice_id", "area", "geometry", "published_time_blocks", "vertical_text"]}, sort_keys=True)


def coordinate(token):
    """Parse a DDMMSS[NS]DDDMMSS[EW] vertex token into validated `(longitude, latitude)` decimal degrees."""
    match = re.fullmatch(r'(\d{2})(\d{2})(\d{2})([NS])(\d{3})(\d{2})(\d{2})([EW])', token)
    if not match:
        raise ValueError("Expected DDMMSSNDDDMMSSW coordinate: " + token)
    ld, lm, ls, ns, od, om, oss, ew = match.groups()
    if any(int(v) >= 60 for v in [lm, ls, om, oss]):
        raise ValueError("Invalid DMS minute/second value")
    lat = (int(ld) + int(lm)/60 + int(ls)/3600) * (-1 if ns == "S" else 1)
    lon = (int(od) + int(om)/60 + int(oss)/3600) * (-1 if ew == "W" else 1)
    if abs(lat) > 90 or abs(lon) > 180:
        raise ValueError("Coordinate outside WGS84 range")
    return lon, lat


def compact_time(value):
    """Convert a 10-digit `YYMMDDHHMM` UTC notice timestamp string to an ISO-8601 UTC timestamp."""
    if not re.fullmatch(r'\d{10}', value):
        raise ValueError("Expected YYMMDDHHMM UTC time")
    # This study's supported century is explicit; do not use strptime's pivot year.
    return datetime.strptime("20" + value, "%Y%m%d%H%M").replace(tzinfo=timezone.utc).isoformat()


def parse_carf(text):
    """Parse a stationary SFC-UNL `!CARF` notice into metadata, a validated polygon mapping, and sorted UTC time blocks."""
    text = " ".join(text.split())
    header = re.match(r'!CARF (\d{2}/\d+) (Z[A-Z]{2}) AIRSPACE\b', text)
    area = re.search(r'\bAREA ([A-Z])\b', text)
    coords = re.search(r'AN AREA DEFINED AS (.*?) TO POINT OF ORIGIN', text)
    vertical = re.search(r'\bSFC-UNL\b', text)
    if not all([header, coords, vertical]) or "STNR ALT RESERVATION" not in text:
        raise ValueError("Unsupported CARF notice; polygon vertices, area, stationary reservation and SFC-UNL required")
    # Curves, radials, circles, exclusions and schedule prose need a dedicated
    # parser; silently joining their endpoints would invent a boundary.
    tokens = coords.group(1).split(" TO ")
    points = [coordinate(token) for token in tokens]
    if len(points) < 3:
        raise ValueError("At least three boundary vertices required")
    if points[0] != points[-1]:
        points.append(points[0])
    polygon = Polygon(points)
    if not polygon.is_valid or polygon.is_empty or polygon.area <= 0:
        raise ValueError("Source polygon is invalid; do not repair its shape automatically")
    ranges = re.findall(r'\b(\d{10})-(\d{10})\b', text)
    if not ranges:
        raise ValueError("No explicit published time block found")
    blocks = []
    for start, end in sorted(set(ranges)):
        a, b = compact_time(start), compact_time(end)
        if utc(b) <= utc(a):
            raise ValueError("Restriction time block must have positive duration")
        blocks.append(dict(start_utc=a, end_utc=b))
    for first, second in zip(blocks, blocks[1:]):
        if utc(first["end_utc"]) > utc(second["start_utc"]):
            raise ValueError("Overlapping distinct time blocks require source review")
    # Nontrivial scheduling text is never treated as continuous outer validity.
    tail = text[coords.end():]
    if re.search(r'\b(DAILY|D\)|EXC|SR|SS)\b', tail):
        raise ValueError("Unsupported schedule expression; explicit block expansion required")
    number, facility = header.groups()
    return dict(notice_id=f"CARF {number} {facility}", notice_number=number, facility=facility,
        area=area.group(1) if area else "UNLABELLED", area_label_in_source=bool(area),
        geometry=mapping(polygon), published_time_blocks=blocks,
        vertical_text="SFC-UNL", lower_limit_reference="surface", upper_limit_reference="unlimited",
        duplicate_interval_tokens_removed=len(ranges)-len(set(ranges)), raw_text=text)


def build_catalog(notices, event_id, launch_name, source_url, archive_identity):
    """Parse `notices` and group identical area/geometry/vertical components while preserving distinct notice IDs and time blocks."""
    parsed = [parse_carf(text) for text in notices]
    seen_ids = {}
    components = {}
    for item in parsed:
        nid = item["notice_id"]
        if nid in seen_ids and seen_ids[nid] != item["raw_text"]:
            raise ValueError("Conflicting versions of one notice ID require amendment review")
        seen_ids[nid] = item["raw_text"]
        signature = json.dumps({k:item[k] for k in ["area","geometry","vertical_text"]},sort_keys=True)
        if signature not in components:
            components[signature] = dict(component_id=f"{event_id}_area_{item['area']}_"+
                hashlib.sha256(signature.encode()).hexdigest()[:10], area=item["area"], geometry=item["geometry"],
                published_time_blocks=[], vertical_text=item["vertical_text"],
                source_notice_ids=[], facilities=[], actual_activation_blocks=[],
                actual_activation_verified=False, primary_source_confirmed=False,
                geometry_verified=False, times_verified=False, parsed_geometry_valid=True,
                parsed_times_valid=True, amendment_history_complete=False, cancellation_time_utc=None)
        component = components[signature]
        if nid not in component["source_notice_ids"]:
            component["source_notice_ids"].append(nid)
        if item["facility"] not in component["facilities"]:
            component["facilities"].append(item["facility"])
        for interval in item["published_time_blocks"]:
            matches=[b for b in component["published_time_blocks"] if all(b[k]==interval[k] for k in ["start_utc","end_utc"])]
            if not matches:
                block=dict(**interval,source_notice_ids=[],facilities=[])
                component["published_time_blocks"].append(block)
            else:
                block=matches[0]
            if nid not in block["source_notice_ids"]:
                block["source_notice_ids"].append(nid)
            if item["facility"] not in block["facilities"]:
                block["facilities"].append(item["facility"])
        component["published_time_blocks"].sort(key=lambda b:b["start_utc"])
    return dict(schema_version="1.0", event_id=event_id, launch_name=launch_name,
        source_url=source_url, source_class="archived_transcription_of_FAA_CARF_notices",
        archive_identity=archive_identity, source_notices=parsed,
        components=sorted(components.values(),key=lambda c:(c["area"],c["component_id"])),
        boundary_coverage_complete=False, actual_activation_history_complete=False,
        notes=["Coordinates and blocks are parsed from archived published notice text, not a guessed radius.",
            "Original FAA issue/amendment/cancellation records have not been independently obtained.",
            "Published reservations are not confirmation of actual activation or early reopening.",
            "Identical geometry/altitude/time blocks across ARTCC copies are one component with all notice IDs retained.",
            "This catalog does not assert that all restrictions or downrange/reentry areas were recovered.",
            "All intervals use inclusive start and exclusive end in UTC."])


def restriction_windows(catalog):
    """Expand catalog components and published time blocks into GeoJSON FeatureCollection features with UTC and Pacific timestamps."""
    features = []
    for component in catalog["components"]:
        for index, block in enumerate(component["published_time_blocks"]):
            properties = dict(window_id=component["component_id"]+f"_block_{index+1}",
                kind="restriction", parent_window_id="", event_id=catalog["event_id"],
                component_id=component["component_id"], area=component["area"],
                restriction_type="CARF_stationary_altitude_reservation",
                start_utc=block["start_utc"],end_utc=block["end_utc"],
                time_basis="published_notam", source=catalog["source_url"],
                source_class=catalog["source_class"], source_notice_ids=block["source_notice_ids"],
                geometry_verified=False, times_verified=False, primary_source_confirmed=False,
                actual_activation_verified=False, altitude_reference="unknown", lower_ft=None,
                upper_ft=None, all_altitudes=True, vertical_text="SFC-UNL",
                start_pacific=utc(block["start_utc"]).tz_convert(PACIFIC).isoformat(),
                end_pacific=utc(block["end_utc"]).tz_convert(PACIFIC).isoformat())
            features.append(dict(type="Feature",properties=properties,geometry=component["geometry"]))
    return dict(type="FeatureCollection",features=features)


def components_at(catalog, at, basis="published_notam"):
    """Return catalog components active at instant `at` under `published_notam` or verified `actual_activation` basis."""
    at = utc(at)
    if basis not in {"published_notam","actual_activation"}:
        raise ValueError("Choose published_notam or actual_activation")
    if basis == "actual_activation" and not catalog["actual_activation_history_complete"]:
        raise ValueError("Actual activation history is unknown; cannot interpret missing data as no restriction")
    key = "published_time_blocks" if basis == "published_notam" else "actual_activation_blocks"
    return [c for c in catalog["components"] if any(utc(b["start_utc"])<=at<utc(b["end_utc"]) for b in c[key])]


def import_archive(html_path, source_url, event_id, launch_name, out):
    """Import saved CARF HTML notices into `out` as catalog JSON, GeoJSON windows, CSV schedules, and provenance metadata."""
    html_path = Path(html_path)
    texts = archived_carf_text(html_path.read_text())
    catalog = build_catalog(texts,event_id,launch_name,source_url,identity(html_path))
    out = fresh_output(out,[html_path])
    (out/"source").mkdir()
    saved = out/"source"/"archive.html"
    saved.write_bytes(html_path.read_bytes())
    catalog["archive_identity"] = identity(saved)
    write_json(out/"catalog.json",catalog)
    write_json(out/"source"/"carf_notice_texts.json",texts)
    windows = restriction_windows(catalog)
    write_json(out/"restriction_windows.geojson",windows)
    rows=[]
    for feat in windows["features"]:
        p=feat["properties"]
        rows.append({k:p[k] for k in ["window_id","event_id","area","start_utc","end_utc","start_pacific",
            "end_pacific","vertical_text","time_basis","actual_activation_verified","primary_source_confirmed"]}|
            dict(source_notice_ids="; ".join(p["source_notice_ids"]),source_url=source_url))
    pd.DataFrame(rows).to_csv(out/"restriction_time_blocks.csv",index=False)
    endpoints=sorted({b[k] for c in catalog["components"] for b in c["published_time_blocks"] for k in ["start_utc","end_utc"]})
    phases=[]
    for start,end in zip(endpoints,endpoints[1:]):
        phases.append(dict(start_utc=start,end_utc=end,areas=";".join(c["area"] for c in components_at(catalog,start)),basis="published_notam"))
    pd.DataFrame(phases).to_csv(out/"published_schedule_phases.csv",index=False)
    write_json(out/"provenance.json",dict(retrieved_or_imported_utc=datetime.now(timezone.utc).isoformat(),
        source_url=source_url,archived_document=identity(saved),code=identity(Path(__file__)),
        raw_notices=len(texts),unique_components=len(catalog["components"]),published_blocks=len(rows)))
    return catalog


def main(argv=None):
    """Parse CLI arguments to import a saved CARF HTML notice archive or query an existing catalog at a UTC instant."""
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source-html",type=Path)
    p.add_argument("--source-url")
    p.add_argument("--event-id")
    p.add_argument("--launch-name")
    p.add_argument("--out",type=Path)
    p.add_argument("--catalog",type=Path,help="Query one catalog.json or monthly catalogs.json")
    p.add_argument("--at",help="Timezone-qualified instant to query")
    p.add_argument("--basis",choices=["published_notam","actual_activation"])
    a=p.parse_args(argv)
    if a.catalog or a.at:
        if not a.catalog or not a.at or not a.basis:
            p.error("A time query needs --catalog, --at and an explicit --basis")
        try:
            catalogs=json.loads(a.catalog.read_text())
            if isinstance(catalogs,dict):catalogs=[catalogs]
            matches=[dict(event_id=c["event_id"],launch_name=c["launch_name"],**component)
                for c in catalogs for component in components_at(c,a.at,a.basis)]
            print(json.dumps(dict(at_utc=utc(a.at).isoformat(),time_basis=a.basis,matches=matches,
                boundary_coverage_complete=all(c["boundary_coverage_complete"] for c in catalogs),
                note="Matches are recovered published notices only when published_notam is selected. An empty incomplete-catalog result does not establish unrestricted airspace."),indent=2))
        except (ValueError,OSError,KeyError) as exc:
            p.error(str(exc))
        return 0
    if any(getattr(a,k) is None for k in ["source_html","source_url","event_id","launch_name","out"]):
        p.error("Import needs --source-html, --source-url, --event-id, --launch-name and --out")
    c=import_archive(a.source_html,a.source_url,a.event_id,a.launch_name,a.out)
    print(json.dumps(dict(components=len(c["components"]),source_notices=len(c["source_notices"]),
        status="archived_published_boundaries_actual_activation_unverified"),indent=2))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
