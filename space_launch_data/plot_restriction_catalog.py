#!/usr/bin/env python3
"""Map archived published boundaries for every July launch; show coverage gaps."""
import argparse
import html
import json
import math
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import Polygon
import matplotlib.patheffects as pe
import numpy as np
import pandas as pd
from shapely.geometry import shape

from memo_common import PACIFIC, fresh_output, identity, utc, write_json
from plot_route_illustration import basemap, xy, label, INK, MUTED

COLORS={"A":"#c25258","B":"#be8925","C":"#785cac","UNLABELLED":"#347d85"}


def day_features(all_features,event_id):
    """Return restriction features for event_id overlapping the catalog Pacific launch day."""
    return [f for f in all_features if f["properties"]["event_id"]==event_id and f["properties"]["overlaps_catalog_launch_pacific_day"]]


def map_groups(features):
    """Split restriction features into West Coast local polygons and remote North Pacific polygons."""
    remote=[f for f in features if shape(f["geometry"]).bounds[0]<-140]
    local=[f for f in features if f not in remote]
    return local,remote


def enclosing_bounds(features,base):
    """Expand base map bounds by 0.5 degrees around all polygons in features."""
    if not features:return base
    bounds=np.asarray([shape(f["geometry"]).bounds for f in features])
    return (min(base[0],bounds[:,0].min()-.5),min(base[1],bounds[:,1].min()-.5),
            max(base[2],bounds[:,2].max()+.5),max(base[3],bounds[:,3].max()+.5))


def timeline_extent(features,date):
    """Return 4-hour-aligned Pacific hour bounds covering all component blocks for date."""
    midnight=pd.Timestamp(date).tz_localize(PACIFIC)
    starts=[(utc(f["properties"]["start_utc"])-midnight).total_seconds()/3600 for f in features]
    ends=[(utc(f["properties"]["end_utc"])-midnight).total_seconds()/3600 for f in features]
    return min(0,4*math.floor(min(starts,default=0)/4)),max(24,4*math.ceil(max(ends,default=24)/4))


def draw_map(ax,event,features,small=False):
    """Draw published notice polygons, coastal landmarks, and any North Pacific inset for an event."""
    short=event["launch_name"].split(" | ")[-1].replace("Starlink Group ","Starlink ").replace(" (Dedicated SSO Rideshare)","").replace("SDA Tranche 1 Transport Layer E","SDA T1TL-E")
    local,remote=map_groups(features)
    basemap(ax,enclosing_bounds(local,(-125,26.9,-114.4,38.7)),event["launch_pacific_date"][5:]+" Pacific · "+short if small else "Published boundary polygons")
    if small: ax.title.set_fontsize(11)
    p=xy([(-120.6107,34.6320)])[0]
    ax.scatter(*p,marker="*",s=45 if small else 85,c=INK,zorder=8)
    for name,lon,lat in [("San Francisco",-122.375,37.619),("Los Angeles",-118.408,33.942),("San Diego",-117.193,32.734)]:
        p=xy([(lon,lat)])[0];ax.scatter(*p,s=10,c=INK,zorder=7)
        if not small: ax.annotate(name,xy=p,xytext=(5,2),textcoords="offset points",fontsize=8,color=INK,zorder=7)
    for feat in local:
        prop=feat["properties"];g=shape(feat["geometry"]);color=COLORS[prop["area"]]
        ax.add_patch(Polygon(xy(g.exterior.coords),fc=color,ec=color,alpha=.45,lw=1.3,zorder=4))
        c=g.centroid;p=xy([(c.x,c.y)])[0]
        ax.annotate(prop["area"] if prop["area"]!="UNLABELLED" else "Unlabelled",xy=p,xytext=(-18,-2),
            textcoords="offset points",fontsize=10 if small else 12,fontweight="bold",color=color,
            ha="right",zorder=9,path_effects=[pe.Stroke(linewidth=3,foreground="white"),pe.Normal()])
    if remote:
        inset=ax.inset_axes([.58,.62,.40,.31])
        basemap(inset,enclosing_bounds(remote,(-172,30.5,-160,44.2)),"North Pacific · area C")
        inset.title.set_fontsize(6.5 if small else 8)
        for feat in remote:
            p=feat["properties"];g=shape(feat["geometry"])
            inset.add_patch(Polygon(xy(g.exterior.coords),fc=COLORS[p["area"]],ec=COLORS[p["area"]],alpha=.6,lw=1,zorder=5))
        inset.set_xlabel("172°W–160°W",fontsize=6 if small else 7)
        inset.set_ylabel("31°N–44°N",fontsize=6 if small else 7)
    if not features:
        suffix="Earlier-attempt notices exist;\nno launch-day block recovered." if event["unique_component_blocks"] else "No matching CARF boundary\nrecovered from the saved archive."
        ax.text(.5,.50,"BOUNDARY UNAVAILABLE\n\n"+suffix+"\n\nMissing evidence is not zero restriction.",
            transform=ax.transAxes,ha="center",va="center",fontsize=10 if small else 11,color=MUTED,
            bbox=dict(boxstyle="round,pad=.7",fc="white",ec="#b8c5cc",alpha=.97),zorder=10)
    label(ax,-122.6,27.4,"Pacific Ocean",fontsize=8 if small else 10,color="#7896a9",fontstyle="italic")


def block_labels(features):
    """Format concise UTC time-window and altitude labels sorted by component area."""
    lines=[]
    for f in sorted(features,key=lambda f:f["properties"]["area"]):
        p=f["properties"];a,b=utc(p["start_utc"]),utc(p["end_utc"])
        area=p["area"] if p["area"]!="UNLABELLED" else "Unlabelled"
        if shape(f["geometry"]).bounds[0]<-140:area+=" (inset)"
        lines.append(f"{area}: {a.strftime('%b %d %H:%M')}–{b.strftime('%H:%M')} UTC · SFC–UNL")
    return lines


def render(root,out):
    """Render the July restriction catalog overview, per-launch figures, and HTML report."""
    root=Path(root)
    events=pd.read_csv(root/"launch_boundary_coverage.csv",keep_default_na=False).to_dict("records")
    all_features=json.loads((root/"restriction_windows.geojson").read_text())["features"]
    coverage=json.loads((root/"coverage_summary.json").read_text())
    out=fresh_output(out,[root])
    figures=out/"figures";figures.mkdir()
    plt.rcParams.update({"svg.fonttype":"none"})
    fig,axs=plt.subplots(2,4,figsize=(19,14),facecolor="#fbfcfd")
    fig.subplots_adjust(left=.025,right=.985,top=.84,bottom=.12,hspace=.32,wspace=.10)
    fig.text(.035,.96,"July 2026 · recovered published CARF boundaries",fontsize=25,fontweight="bold",color=INK)
    count=coverage["launches_with_launch_day_published_geometry"];total=coverage["launches"]
    fig.text(.035,.925,f"{count} of {total} launch days have recovered notice polygons. Original-source verification and actual activation history remain incomplete.",fontsize=13,color="#b24d52")
    fig.text(.035,.895,"Each polygon comes from notice coordinates. Times below are published UTC blocks; launch dates use Pacific time.",fontsize=12,color=MUTED)
    for ax,event in zip(axs.flat,events):
        selected=day_features(all_features,event["launch_id"])
        draw_map(ax,event,selected,small=True)
        lines=block_labels(selected)
        ax.text(.02,-.035,"\n".join(lines),transform=ax.transAxes,fontsize=8,color=INK,va="top",linespacing=1.6)
    fig.text(.035,.045,"Blocks touching the Pacific launch day are shown in full, including midnight overlaps. Other dates remain in the catalog.",fontsize=11,color=MUTED)
    fig.text(.035,.022,"Sources: archived FAA CARF transcriptions at MaxQ / Space Notices · Basemap: Natural Earth · No hypothetical zone or inferred reroute.",fontsize=10,color=MUTED)
    fig.savefig(out/"july_published_restriction_boundaries.png",dpi=160)
    fig.savefig(out/"july_published_restriction_boundaries.svg")
    plt.close(fig)
    index=[]
    for event in events:
        features=day_features(all_features,event["launch_id"])
        date=event["launch_pacific_date"]
        fig=plt.figure(figsize=(12,9),facecolor="#fbfcfd")
        gs=fig.add_gridspec(2,2,width_ratios=[1.1,1.1],height_ratios=[.9,1.1],
            left=.045,right=.96,bottom=.11,top=.84,wspace=.15,hspace=.4)
        ax=fig.add_subplot(gs[:,0]);draw_map(ax,event,features)
        timeline=fig.add_subplot(gs[0,1]);note=fig.add_subplot(gs[1,1]);note.axis("off")
        fig.text(.05,.95,date+" Pacific · "+event["launch_name"].split(" | ")[-1],fontsize=18,fontweight="bold",color=INK)
        fig.text(.05,.90,"Archived published reservations · activation, amendments and early release are unverified",fontsize=11,color="#b24d52")
        timeline.set_title("Published time blocks on the Pacific launch day",fontsize=11,color=INK,loc="left")
        timeline.set_xlim(0,24);timeline.set_xticks(range(0,25,4));timeline.set_xlabel("Pacific daylight time (UTC−7)",fontsize=10)
        timeline.spines[["top","right"]].set_visible(False);timeline.grid(axis="x",color="#dbe3e8",zorder=0)
        midnight=pd.Timestamp(date).tz_localize(PACIFIC)
        lo,hi=timeline_extent(features,date)
        ticks=list(range(int(lo),int(hi)+1,4))
        timeline.set_xlim(lo,hi)
        timeline.set_xticks(ticks,[(midnight+pd.Timedelta(hours=h)).strftime('%b %d\n%H:%M') for h in ticks],fontsize=7)
        if features:
            labels=[]
            for i,feat in enumerate(sorted(features,key=lambda f:f["properties"]["area"])):
                p=feat["properties"];a,b=utc(p["start_utc"]),utc(p["end_utc"])
                start=(a-midnight).total_seconds()/3600;end=(b-midnight).total_seconds()/3600
                timeline.barh(i,end-start,left=start,color=COLORS[p["area"]],height=.5,zorder=3)
                labels.append(p["area"])
            timeline.set_yticks(range(len(labels)),labels);timeline.invert_yaxis()
            timeline.set_ylim(len(labels)-.4,-.6)
            text=[]
            for feat in sorted(features,key=lambda f:f["properties"]["area"]):
                p=feat["properties"];a,b=utc(p["start_utc"]),utc(p["end_utc"])
                area=p["area"] if p["area"]!="UNLABELLED" else "Unlabelled component"
                aa,bb=a.tz_convert(PACIFIC),b.tz_convert(PACIFIC)
                end_label=bb.strftime('%b %d %H:%M') if aa.date()!=bb.date() else bb.strftime('%H:%M')
                text.append(f"{area}  ·  {aa.strftime('%b %d %H:%M')}–{end_label} PDT\n"
                    f"{a.strftime('%b %d %H:%M')}–{b.strftime('%H:%M')} UTC  ·  SFC–UNL\n"+" / ".join(p["source_notice_ids"]))
            note.text(0,1,"\n\n".join(text),va="top",fontsize=8 if len(text)>3 else 10,
                color=INK,linespacing=1.25)
        else:
            timeline.set_yticks([]);timeline.text(.5,.5,"Timing evidence unavailable\nfor this launch day",transform=timeline.transAxes,ha="center",va="center",color=MUTED,fontsize=12)
            note.text(0,1,"No launch-day polygon or timing has been invented.\n\n"+
                ("Same-mission notices were recovered for earlier\nattempt dates only. Those retain their original dates." if event["unique_component_blocks"] else "The saved archive does not provide matching\nCARF polygon text for this launch."),va="top",color=MUTED,fontsize=11,linespacing=1.6)
        fig.text(.05,.062,"Source class: archived notice transcription, not independently confirmed FAA originals. Other TFR / SUA components may be missing.",fontsize=9,color=MUTED)
        fig.text(.05,.037,"Published start/end windows are not proof of actual activation or reopening. No before/after flight changes are inferred.",fontsize=9,color=MUTED)
        fig.savefig(figures/(date+".png"),dpi=160)
        fig.savefig(figures/(date+".svg"))
        plt.close(fig)
        table=[p["properties"] for p in all_features if p["properties"]["event_id"]==event["launch_id"]]
        index.append((event,table))
    title="July restriction-boundary catalog"
    body='<h1>'+title+f'</h1><p class="warning">Published launch-day polygons recovered for {count} of {total} launches. Actual activation and complete boundary coverage remain unverified.</p>'
    body+='<p>Launch dates use America/Los_Angeles. The July 31 local launch has an August 1 UTC catalog NET. Missing data is unknown, not zero restriction.</p>'
    body+='<img src="july_published_restriction_boundaries.png" style="width:100%">'
    coverage_frame=pd.DataFrame(events)[["launch_pacific_date","launch_name","unique_boundary_components","unique_component_blocks","launch_day_component_blocks","geometry_status"]]
    body+=coverage_frame.to_html(index=False,border=0)
    for event,table in index:
        body+='<details><summary>'+html.escape(event["launch_pacific_date"]+" · "+event["launch_name"].split(" | ")[-1])+ '</summary><img style="width:100%" src="figures/'+event["launch_pacific_date"]+'.png">'
        if table:
            frame=pd.DataFrame(table)[["area","start_utc","end_utc","start_pacific","end_pacific","vertical_text","overlaps_catalog_launch_pacific_day","source_notice_ids"]]
            body+='<p>All recovered blocks below, including alternate-attempt dates:</p>'+frame.to_html(index=False,border=0)
        body+='<p><a href="'+html.escape(event["source_url"],quote=True)+'">Archived source page</a></p></details>'
        extra=event.get("additional_source_urls","")
        if extra:
            body+='<p>Additional notice records: '+', '.join('<a href="'+html.escape(url,quote=True)+'">'+html.escape(url.rsplit('/',1)[-1])+'</a>' for url in extra.split('; '))+'</p>'
    body+='<p>The catalog preserves original coordinates, notice IDs, independent per-boundary time blocks, altitude limits, duplicate ARTCC provenance, and all missing-data flags. Original FAA archive access was denied by the browser origin-permission gate; no bypass was attempted.</p>'
    css='body{font:16px/1.6 system-ui;max-width:1450px;margin:35px auto;padding:0 25px;color:#193c50}table{display:block;overflow:auto;border-collapse:collapse;font-size:13px}th,td{padding:8px;border-bottom:1px solid #ccd8df;text-align:left}details{margin:22px 0;border:1px solid #ccd8df;padding:12px}summary{cursor:pointer;font-weight:bold}.warning{background:#fff0ec;padding:15px;color:#9d363b}'
    (out/"index.html").write_text('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+title+'</title><style>'+css+'</style></head><body>'+body+'</body></html>')
    write_json(out/"map_provenance.json",dict(code=identity(Path(__file__)),catalog=identity(root/"restriction_windows.geojson"),coverage=coverage,illustrative_zone_used=False))
    print(out/"index.html")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=Path(__file__).resolve().parent/"restrictions/july_2026")
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args();render(a.root,a.out)
