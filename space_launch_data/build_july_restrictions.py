#!/usr/bin/env python3
"""Build an explicitly incomplete July catalog from saved archived notice pages."""
import argparse
import json
from pathlib import Path
import re
from urllib.parse import urlparse

import pandas as pd

from memo_common import PACIFIC, identity, utc, write_json
from restriction_catalog import archived_carf_text, build_catalog, parse_carf, restriction_windows, notice_signature


def secondary_records(root):
    """Read saved notice pages only; never fetch or bypass an origin permission gate."""
    records=[]
    for path in sorted((root/"source_secondary").glob("notam-*.html")):
        try:texts=archived_carf_text(path.read_text())
        except ValueError:continue
        for text in texts:
            records.append(dict(text=text,source_url="https://space-notices.com/notice/"+path.stem,
                archive_identity=identity(path)))
    return records


def combine_archived_copies(records):
    """Preserve per-notice sources and fail on conflicting substantive copies."""
    unique={};evidence={}
    for record in records:
        parsed=parse_carf(record["text"]);nid=parsed["notice_id"]
        signature=notice_signature(record["text"])
        if nid in unique and signature!=unique[nid]["signature"]:
            raise ValueError("Conflicting archived geometry/timing copies for "+nid)
        unique.setdefault(nid,dict(signature=signature,text=record["text"]))
        entry=evidence.setdefault(nid,dict(notice_id=nid,geometry_and_times_match_archived_text=True,
            primary_source_confirmed=False,sources=[]))
        if record["source_url"] not in [s["source_url"] for s in entry["sources"]]:
            entry["sources"].append(dict(source_url=record["source_url"],archive_identity=record["archive_identity"]))
    for entry in evidence.values():
        entry["cross_archive_copies_agree"]=len({urlparse(s["source_url"]).hostname for s in entry["sources"]})>=2
    return [r["text"] for r in unique.values()],evidence


def mission_matches(text, launch_name):
    """Do not trust an aggregator's attachment when the notice names another mission."""
    group=re.search(r'Starlink Group (\d+-\d+)',launch_name,re.I)
    if group:
        return bool(re.search(r'\bSTARLINK G'+re.escape(group.group(1))+r'\b',text))
    if "SDA Tranche 1 Transport Layer E" in launch_name:
        return bool(re.search(r'\bSDA-T1TL-E\b',text))
    if "Transporter 17" in launch_name:
        return bool(re.search(r'\bTRANSPORTER[ -]?17\b',text))
    return False


def build(root):
    """Build an explicitly incomplete July 2026 restriction catalog, GeoJSON windows, and provenance artifacts from saved notice archives."""
    root=Path(root)
    inventory=json.loads((root/"source_inventory.json").read_text())
    extra=secondary_records(root)
    features,coverage,catalogs,rejected=[],[],[],[]
    crosschecks=[]
    for event in inventory:
        path=Path(event.get("source_html",""))
        raw=[]
        if path.is_file():
            try:raw=archived_carf_text(path.read_text())
            except ValueError:pass
        candidates=[dict(text=t,source_url=event["source_url"],archive_identity=identity(path)) for t in raw]
        candidates.extend(r for r in extra if mission_matches(r["text"],event["name"]))
        accepted_records=[]
        for record in candidates:
            text=record["text"]
            if not mission_matches(text,event["name"]):
                rejected.append(dict(launch_id=event["launch_id"],reason="notice_names_different_mission",raw_text=text))
                continue
            try:
                parse_carf(text)
                accepted_records.append(record)
            except ValueError as exc:
                rejected.append(dict(launch_id=event["launch_id"],reason=str(exc),raw_text=text))
        accepted,evidence=combine_archived_copies(accepted_records)
        c=build_catalog(accepted,event["launch_id"],event["name"],event["source_url"],
            identity(path) if path.is_file() else None)
        c["launch_pacific_date"]=event["pacific_date"]
        c["catalog_net_utc"]=event["net_utc"]
        c["launch_time_verified"]=False
        c["notice_source_evidence"]=evidence
        c["source_class"]="archived_transcriptions_of_FAA_CARF_notices"
        crosschecks.extend(dict(event_id=event["launch_id"],**e) for e in evidence.values() if e["cross_archive_copies_agree"])
        c["association_method"]="Exact mission token in archived CARF text; source-page attachment alone is insufficient"
        folder=root/"events"/event["launch_id"]
        folder.mkdir(parents=True,exist_ok=True)
        write_json(folder/"catalog.json",c)
        windows=restriction_windows(c)
        net=utc(event["net_utc"])
        on_date=at_net=0
        for feat in windows["features"]:
            p=feat["properties"]
            p["launch_name"]=event["name"]
            p["launch_pacific_date"]=event["pacific_date"]
            p["catalog_net_utc"]=net.isoformat()
            p["source_urls"]=sorted({s["source_url"] for nid in p["source_notice_ids"] for s in evidence[nid]["sources"]})
            p["source"]="; ".join(p["source_urls"])
            p["geometry_and_times_match_archived_text"]=True
            p["cross_archive_copies_agree"]=all(evidence[nid]["cross_archive_copies_agree"] for nid in p["source_notice_ids"])
            date_start=utc(event["pacific_date"]+"T00:00:00-07:00")
            date_end=date_start+pd.Timedelta("1d")
            p["overlaps_catalog_launch_pacific_day"]=utc(p["start_utc"])<date_end and utc(p["end_utc"])>date_start
            p["contains_catalog_net"]=utc(p["start_utc"])<=net<utc(p["end_utc"])
            # A same-mission backup block is retained, never silently shifted to NET.
            on_date+=int(p["overlaps_catalog_launch_pacific_day"])
            at_net+=int(p["contains_catalog_net"])
        write_json(folder/"restriction_windows.geojson",windows)
        features.extend(windows["features"])
        catalogs.append(c)
        status="no_published_boundaries_recovered" if not accepted else "only_other_attempt_dates_recovered" if not on_date else "published_launch_day_blocks_recovered"
        coverage.append(dict(launch_id=event["launch_id"],launch_name=event["name"],
            launch_pacific_date=event["pacific_date"],catalog_net_utc=net.isoformat(),
            source_notice_texts=len(candidates),accepted_mission_notices=len(accepted),unique_component_blocks=len(windows["features"]),
            unique_boundary_components=len(c["components"]),
            launch_day_component_blocks=on_date,component_blocks_containing_catalog_net=at_net,
            geometry_status=status,primary_source_confirmed=False,actual_activation_verified=False,
            amendment_history_complete=False,boundary_coverage_complete=False,source_url=event["source_url"],
            additional_source_urls="; ".join(sorted({r["source_url"] for r in accepted_records if r["source_url"]!=event["source_url"]}))))
    write_json(root/"catalogs.json",catalogs)
    write_json(root/"restriction_windows.geojson",dict(type="FeatureCollection",features=features))
    write_json(root/"rejected_or_misattached_notices.json",rejected)
    write_json(root/"cross_archive_comparisons.json",crosschecks)
    pd.DataFrame(coverage).to_csv(root/"launch_boundary_coverage.csv",index=False)
    rows=[]
    for feat in features:
        p=feat["properties"]
        rows.append({k:p[k] for k in ["window_id","event_id","launch_name","launch_pacific_date","area",
            "start_utc","end_utc","start_pacific","end_pacific","vertical_text","time_basis",
            "overlaps_catalog_launch_pacific_day","contains_catalog_net","source","actual_activation_verified",
            "geometry_and_times_match_archived_text","cross_archive_copies_agree"]}|
            dict(source_notice_ids="; ".join(p["source_notice_ids"])))
    pd.DataFrame(rows).to_csv(root/"restriction_time_blocks.csv",index=False)
    vertices=[]
    for feat in features:
        for i,(lon,lat) in enumerate(feat["geometry"]["coordinates"][0]):
            vertices.append(dict(window_id=feat["properties"]["window_id"],vertex_index=i,longitude=lon,latitude=lat))
    pd.DataFrame(vertices).to_csv(root/"boundary_vertices.csv",index=False)
    report=dict(calendar="July 2026, America/Los_Angeles launch dates",launches=len(coverage),
        launches_with_any_published_geometry=sum(c["accepted_mission_notices"]>0 for c in coverage),
        launches_with_launch_day_published_geometry=sum(c["launch_day_component_blocks"]>0 for c in coverage),
        source_notices_retained=sum(c["accepted_mission_notices"] for c in coverage),
        unique_component_time_blocks=len(features),unique_boundary_components=sum(len(c["components"]) for c in catalogs),
        rejected_or_misattached=len(rejected),
        notices_crosschecked_between_archives=len(crosschecks),
        actual_activation_verified_launches=0,complete_boundary_coverage_verified_launches=0,
        notes=["Missing geometry is unknown, not zero restricted area.",
            "The July 31 Pacific launch has an August 1 UTC NET.",
            "Backup or alternate-attempt blocks are retained on their published dates; none are shifted to the launch date.",
            "Published notices cannot establish actual activation, cancellation, amendment completeness or early release.",
            "The current import covers recovered CARF airspace reservations only; other TFR/SUA/downrange components may be absent.",
            "FAA original archive browser access was denied by the origin-permission gate; no bypass was attempted."])
    write_json(root/"coverage_summary.json",report)
    write_json(root/"build_provenance.json",dict(code=identity(Path(__file__)),parser=identity(Path(__file__).with_name("restriction_catalog.py")),
        source_inventory=identity(root/"source_inventory.json"),archives=[identity(Path(e["source_html"])) for e in inventory if Path(e.get("source_html","")).is_file()],
        additional_archives=[identity(p) for p in sorted((root/"source_secondary").glob("notam-*.html"))]))
    print(json.dumps(report,indent=2))
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=Path(__file__).resolve().parent/"restrictions/july_2026")
    build(p.parse_args().root)
