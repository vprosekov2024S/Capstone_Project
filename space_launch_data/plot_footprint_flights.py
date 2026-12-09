#!/usr/bin/env python3
"""Show all recovered mission components alongside observed candidate flight links."""
import argparse
import hashlib
import html
import json
from pathlib import Path

import duckdb
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
from matplotlib.patches import Polygon,Patch
from matplotlib.ticker import MaxNLocator
import numpy as np
import pandas as pd
from pyproj import Geod
from shapely.geometry import shape,box

from launch_mechanisms import partial_footprint_screen
from memo_common import PACIFIC,fresh_output,identity,is_true,write_json
from memo_tracks import segment_data
from published_window_analysis import members

GEOD=Geod(ellps="WGS84")
COLORS={"A":"#bf5369","B":"#c39638","C":"#8267ad","UNLABELLED":"#4c8d99"}


def accepted_links(frame):
    """Return an (N, 2, 2) array of lon/lat segments for QC-accepted links in frame."""
    f,invalid,_,conflicts,_,_,_,good=segment_data(frame)
    if invalid or conflicts:return np.empty((0,2,2))
    xy=f[["longitude","latitude"]].to_numpy()
    return np.stack([xy[:-1],xy[1:]],axis=1)[good] if len(xy)>1 else np.empty((0,2,2))


def land_layer(ax,land,limits):
    """Clip Natural Earth land polygons to limits and configure map axis bounds and aspect."""
    region=box(limits[0],limits[2],limits[1],limits[3])
    ax.set_facecolor("#eef5f9")
    for f in land["features"]:
        g=shape(f["geometry"]).intersection(region)
        if g.is_empty:continue
        for p in list(g.geoms) if hasattr(g,"geoms") else [g]:
            if p.geom_type=="Polygon":ax.add_patch(Polygon(np.asarray(p.exterior.coords),fc="#e9e7dc",ec="#8b9698",lw=.55,zorder=1))
    ax.set(xlim=limits[:2],ylim=limits[2:],xlabel="Longitude",ylabel="Latitude")
    ax.xaxis.set_major_locator(MaxNLocator(5));ax.yaxis.set_major_locator(MaxNLocator(6))
    ax.set_aspect(1/np.cos(np.deg2rad((limits[2]+limits[3])/2)));ax.grid(alpha=.18)


def mission_components(features):
    """Display once per source component; retain every independent block in exports."""
    grouped={}
    for f in features:grouped.setdefault(f["properties"]["component_id"],[]).append(f)
    result=[]
    for component,parts in grouped.items():
        hashes={hashlib.sha256(json.dumps(p["geometry"],sort_keys=True).encode()).hexdigest() for p in parts}
        if len(hashes)!=1:raise ValueError("Geometry revision needs a separate component ID")
        result.append(dict(component_id=component,geometry=parts[0]["geometry"],
            area=parts[0]["properties"]["area"],on_catalog_day=any(p["properties"]["overlaps_catalog_launch_pacific_day"] for p in parts)))
    return result


def extent_separation(components):
    """Return the maximum geodesic separation in km between component vertices and its endpoints."""
    vertices=np.concatenate([np.asarray(c["geometry"]["coordinates"][0])[:-1] for c in components])
    best=0.;ends=None
    for point in vertices:
        distances=np.asarray(GEOD.inv(np.full(len(vertices),point[0]),np.full(len(vertices),point[1]),vertices[:,0],vertices[:,1])[2])
        index=int(distances.argmax())
        if distances[index]>best:best=float(distances[index]);ends=(point,vertices[index])
    return best/1000,ends


def draw_mission(out,date,features,tracks,flight_rows,land,pooled=False):
    """Render two-panel mission footprint and corridor flight-fragment figure and return stats."""
    components=mission_components(features)
    bounds=np.asarray([shape(c["geometry"]).bounds for c in components])
    lo,hi=bounds[:,0].min(),bounds[:,2].max();bottom,top=bounds[:,1].min(),bounds[:,3].max()
    # Keep every recovered component in view, including the distant North Pacific.
    margin_x=max(.8,(hi-lo)*.06);margin_y=max(.7,(top-bottom)*.07)
    limits=(min(lo-margin_x,-122.7),max(hi+margin_x,-116.7),min(bottom-margin_y,32),max(top+margin_y,35.8))
    fig,axes=plt.subplots(1,2,figsize=(15,8.5),layout="constrained",gridspec_kw={"width_ratios":[1,1.35]})
    for ax,b in zip(axes,[limits,(-126.5,-116.7,31.5,37.5)]):
        land_layer(ax,land,b)
        for c in components:
            polygon=shape(c["geometry"])
            color=COLORS.get(c["area"],"#4c8d99")
            ax.add_patch(Polygon(np.asarray(polygon.exterior.coords),fc=color if c["on_catalog_day"] else "none",ec=color,
                alpha=.3 if c["on_catalog_day"] else .8,lw=1.3,ls="-" if c["on_catalog_day"] else "--",zorder=2))
            if ax==axes[0]:
                center=polygon.representative_point()
                label=c["area"] if c["area"]!="UNLABELLED" else "Unlabelled"
                ax.annotate(label,(center.x,center.y),xytext=(7,1),textcoords="offset points",fontsize=10,color="#253f50")
        for name,lon,lat in [("Vandenberg",-120.601,34.742),("LAX",-118.4085,33.9416),("SAN",-117.19,32.7336),("BUR",-118.359,34.2007)]:
            if ax==axes[0] and limits[1]-limits[0]>20 and name!="Vandenberg":continue
            if b[0]<lon<b[1] and b[2]<lat<b[3]:
                ax.scatter(lon,lat,color="#203f50",s=20,zorder=5)
                ax.annotate(name,(lon,lat),xytext=(5,5),textcoords="offset points",fontsize=8,zorder=5)
        for row in sorted(flight_rows,key=lambda r:r["role"]=="target"):
            if row["flight_id"] not in tracks:continue
            links=accepted_links(tracks[row["flight_id"]])
            color="#d2762e" if row["role"]=="target" else "#a53b69" if row["intersection"] is True else "#3782aa"
            ax.add_collection(LineCollection(links,colors=color,linewidths=1.45 if row["role"]=="target" else .85,
                alpha=.85 if row["role"]=="target" else .55,zorder=4 if row["role"]=="target" else 3))
    separation,ends=extent_separation(components)
    axes[0].set_title(f"All {len(components)} recovered component geometries\nFarthest vertices: ≈{separation:,.0f} km apart",loc="left",fontsize=12)
    axes[1].set_title("Observed flight fragments near the launch corridor\nDifferent zoom; no missing track sections connected",loc="left",fontsize=12)
    target_count=sum(r["role"]=="target" for r in flight_rows)
    control_count=sum(r["role"]=="control" for r in flight_rows)
    intersecting=sum(r["role"]=="control" and r["intersection"] is True for r in flight_rows)
    if pooled:
        axes[1].text(.04,.1,"Flight overlay not pooled across\ndisjoint intervals / alternate attempts",transform=axes[1].transAxes,
            bbox=dict(fc="white",alpha=.9,ec="#cbd6dd"),fontsize=10)
    title=features[0]["properties"]["launch_name"].split(" | ")[-1]
    fig.suptitle(f"{date} Pacific · {title}\nEntire recovered footprint and candidate flight interactions — actual activation and flight causation unverified",fontsize=15)
    legend=[Patch(fc=COLORS["A"],alpha=.35,label="Published components (not one continuous closure)"),
        Line2D([0],[0],color="#a53b69",lw=2,label=f"Control fragments with aligned footprint/time intersection (n={intersecting})"),
        Line2D([0],[0],color="#3782aa",lw=2,label=f"Other observed controls (total controls n={control_count})"),
        Line2D([0],[0],color="#d2762e",lw=2,label=f"Launch-date candidate fragments (n={target_count})")]
    if pooled:legend=legend[:1]
    fig.legend(handles=legend,loc="outside lower center",ncol=2,fontsize=8,frameon=False)
    folder=out/"figures";folder.mkdir(exist_ok=True)
    fig.savefig(folder/(date+".png"),dpi=160);fig.savefig(folder/(date+".svg"));plt.close(fig)
    return dict(date=date,mission=title,component_geometries=len(components),time_blocks=len(features),
        farthest_vertex_separation_km=separation,target_candidate_scopes=target_count,control_scope_memberships=control_count,
        controls_with_aligned_intersection=intersecting,multiple_intervals_not_pooled=pooled)


def run(args):
    """Plot all July mission components alongside candidate flight links and write HTML report."""
    state_path=args.run.resolve()/"pipeline_state.json";state=json.loads(state_path.read_text())
    source=Path(state["stages"]["cohort_candidates"]["artifact"])
    restrictions=Path(state["stages"]["restrictions"]["artifact"])/"restriction_windows.geojson"
    inputs=[state_path,restrictions,source/"flight_scope_review.csv",source/"window_candidates.csv",
        args.diagnosis/"baseline_interaction_inventory.csv",args.diagnosis/"observed_points.parquet",args.land]
    out=fresh_output(args.out,inputs)
    features=json.loads(restrictions.read_text())["features"]
    scopes=pd.read_csv(inputs[2],keep_default_na=False)
    scopes=scopes[scopes.selected_scope_for_bts_key.map(is_true)].copy()
    if scopes.flight_key.duplicated().any():raise ValueError("Repeated physical journey in selected source scopes")
    for col in ["scheduled_departure_utc","wheels_off_utc_derived","wheels_on_utc_derived"]:
        scopes[col]=pd.to_datetime(scopes[col],utc=True)
    windows=pd.read_csv(inputs[3],keep_default_na=False)
    for col in ["start_utc","end_utc"]:windows[col]=pd.to_datetime(windows[col],utc=True)
    inventory=pd.read_csv(inputs[4],keep_default_na=False)
    inventory["intersection"]=inventory.intersection.map(lambda v:True if is_true(v) else None if str(v)=="" else False)
    relevant=set(inventory.loc[inventory.intersection.eq(True),["origin","destination"]].itertuples(index=False,name=None))
    scopes=scopes[[(r.candidate_origin,r.candidate_destination) in relevant for r in scopes.itertuples()]]
    ids=set(scopes.flight_id)
    db=duckdb.connect()
    try:
        db.execute("SET TimeZone='UTC'")
        db.register("needed",pd.DataFrame({"flight_id":sorted(ids)}))
        points=db.execute("""SELECT t.* FROM read_parquet(?) t JOIN needed n USING(flight_id)
            ORDER BY t.flight_id,t.timestamp_utc""",[str(inputs[5])]).fetchdf()
    finally:db.close()
    points["timestamp_utc"]=pd.to_datetime(points.timestamp_utc,utc=True)
    points.to_parquet(out/"observed_corridor_points.parquet",index=False)
    tracks={fid:g for fid,g in points.groupby("flight_id")}
    lookup={f["properties"]["window_id"]:f for f in features}
    land=json.loads(args.land.read_text())
    days=sorted({f["properties"]["launch_pacific_date"] for f in features})
    block_rows=[];flight_rows=[];summaries=[]
    for date in days:
        parts=[f for f in features if f["properties"]["launch_pacific_date"]==date]
        event_id=parts[0]["properties"]["event_id"]
        w=windows[windows.kind.eq("launch")&windows.event_id.eq(event_id)]
        rows=[];pooled=len(w)!=1
        if not pooled:
            window=w.iloc[0];wid=window.window_id
            selected_parts=[lookup[k] for k in window.source_component_window_ids.split(";")]
            targets=members(scopes,window.start_utc,window.end_utc)
            for r in targets.to_dict("records"):
                result=partial_footprint_screen(tracks[r["flight_id"]],selected_parts) if r["flight_id"] in tracks else dict(intersection=None,status="no_points",component_ids="")
                rows.append(dict(date=date,role="target",flight_id=r["flight_id"],flight_key=r["flight_key"],callsign=r["callsign"],
                    origin=r["candidate_origin"],destination=r["candidate_destination"],window_id=wid,
                    wheels_off_pacific=r["wheels_off_utc_derived"].tz_convert(PACIFIC),
                    takeoff_after_recovered_window_end_minutes=(r["wheels_off_utc_derived"]-window.end_utc).total_seconds()/60,
                    intersection=result["intersection"],screen_status=result["status"],component_ids=result["component_ids"],
                    actual_activation_verified=False,forced_reroute_verified=False))
            selected=inventory[inventory.launch_window_id.eq(wid)]
            selected=selected[[(r.origin,r.destination) in relevant for r in selected.itertuples()]]
            callsigns=scopes.set_index("flight_id").callsign.to_dict()
            for r in selected.to_dict("records"):
                rows.append(dict(date=date,role="control",flight_id=r["flight_id"],flight_key=r["flight_key"],callsign=callsigns.get(r["flight_id"],""),
                    origin=r["origin"],destination=r["destination"],window_id=r["control_window_id"],
                    intersection=True if is_true(r["intersection"]) else None if r["intersection"] is None else False,
                    screen_status=r["status"],component_ids=r["component_ids"],actual_activation_verified=False,forced_reroute_verified=False))
        summary=draw_mission(out,date,parts,tracks,rows,land,pooled)
        summaries.append(summary);flight_rows.extend(rows)
        for f in parts:block_rows.append(dict(**f["properties"]))
        print(f"Rendered {date}: {summary['component_geometries']} components, {len(rows)} flight memberships",flush=True)
    pd.DataFrame(block_rows).to_csv(out/"all_component_time_blocks.csv",index=False)
    pd.DataFrame(flight_rows).to_csv(out/"flight_overlay_evidence.csv",index=False)
    pd.DataFrame(summaries).to_csv(out/"mission_footprints.csv",index=False)
    write_json(out/"recovered_components.geojson",dict(type="FeatureCollection",features=features))
    write_page(out,summaries,pd.DataFrame(block_rows),pd.DataFrame(flight_rows))
    write_json(out/"summary.json",dict(missions=len(summaries),source_time_blocks=len(features),route_corridors=len(relevant),
        mission_summaries=summaries,actual_activation_verified=False,causal_flight_effects_estimated=False))
    write_json(out/"provenance.json",dict(inputs=[identity(p) for p in inputs],
        implementations=[identity(Path(__file__)),identity(Path(__file__).parent/"launch_mechanisms.py"),identity(Path(__file__).parent/"memo_tracks.py")],
        population="Eight corridors identified using observed baseline footprint interaction; source coverage/identity incomplete; no affected-flight census",
        rules="Original vertices/components/time blocks preserved; clock-aligned controls; valid observed links only; no oceanic gaps bridged; no distance/fuel/cost extrapolation"))


def write_page(out,summaries,blocks,flights):
    """Write an interactive HTML viewer for mission footprints and candidate flight tables."""
    esc=html.escape
    options="";articles=""
    for row in summaries:
        date=row["date"];selected=date=="2026-07-21"
        options+=f"<option value='{date}'{' selected' if selected else ''}>{date} · {esc(row['mission'])}</option>"
        articles+=f"<article id='d{date}'{' hidden' if not selected else ''}><h2>{date} · {esc(row['mission'])}</h2>"
        articles+=f"<p><b>{row['component_geometries']} recovered geometries spanning ≈{row['farthest_vertex_separation_km']:,.0f} km end to end.</b> "
        articles+="This is separation between components, not one continuously closed polygon. Each block has its own time and altitude limits.</p>"
        articles+=f"<img src='figures/{date}.png' alt='Entire recovered footprint and observed corridor flights for {date}'>"
        articles+="<h3>What the flight colors mean</h3><p><b>Magenta:</b> observed control fragments intersect a component after aligning the control clock to the published event interval. "
        articles+="<b>Orange:</b> observed candidate flights scheduled to depart on the launch date in the recovered interval. "
        articles+="<b>Blue:</b> other observed control fragments. These are actual observed links; no missing oceanic sections are connected.</p>"
        articles+="<p>Crossings in control data show where a normal-period route could interact with the published footprint. Different orange routing or timing "
        articles+="is a candidate response to investigate, not proof of a forced launch detour. Extra distance/fuel and total affected flights are not estimated from these incomplete tracks.</p>"
        f=flights[flights.date.eq(date)&flights.role.eq("target")]
        if len(f):
            articles+="<h3>Launch-date flight evidence</h3>"+f[["callsign","origin","destination","wheels_off_pacific","intersection","takeoff_after_recovered_window_end_minutes"]].rename(
                columns={"intersection":"observed footprint/time intersection","takeoff_after_recovered_window_end_minutes":"takeoff relative to recovered window end (min; positive=after)"}).to_html(index=False,escape=True,border=0,float_format=lambda x:f"{x:.1f}")
        else:articles+="<p>No pooled target-flight overlay is shown for this date; this is missing/unassessed evidence, not zero impact.</p>"
        articles+="<h3>All recovered blocks, including alternate attempts</h3><p>Times below are Pacific; UTC timestamps are retained in the CSV. These blocks were not necessarily simultaneous or enforced.</p>"
        b=blocks[blocks.launch_pacific_date.eq(date)]
        articles+=b[["area","start_pacific","end_pacific","vertical_text","overlaps_catalog_launch_pacific_day","source_notice_ids"]].to_html(index=False,escape=True,border=0)
        articles+="</article>"
    css="body{max-width:1450px;margin:28px auto;padding:0 22px;font:16px/1.6 system-ui;color:#213f50;background:#fafcfd}select{padding:10px;font:inherit;max-width:100%}.notice{padding:16px;background:#edf4f8;border-left:5px solid #3b819c}img{max-width:100%}table{display:block;overflow:auto;max-width:100%;border-collapse:collapse;font-size:12px}td,th{padding:8px;border-bottom:1px solid #ccd;text-align:left}h2{margin-top:32px}article[hidden]{display:none}"
    body="<h1>Entire recovered launch footprint + observed flights</h1><div class='notice'>All eight July 2026 missions; all 42 recovered component/time blocks. "
    body+="These are archived published CARF components. Other restrictions/amendments and actual activation/reopening remain unverified. "
    body+="The flight overlay shows eight candidate Hawaii corridors, not every flight affected across the aviation network.</div>"
    body+="<p>Choose a mission. July 21 shows the three-part footprint spanning about 790 km; July 7 includes a distant North Pacific component, "
    body+="giving a recovered span of about 4,663 km. These are disconnected components, not continuous closures. July 13 shows the LAX–Hawaii route comparison in detail.</p>"
    body+=f"<label for='mission'><b>Mission:</b> </label><select id='mission'>{options}</select>"+articles
    body+="<p><a href='all_component_time_blocks.csv'>All 42 time blocks</a> · <a href='recovered_components.geojson'>Exact source polygons</a> · "
    body+="<a href='flight_overlay_evidence.csv'>Flight evidence</a> · <a href='mission_footprints.csv'>Footprint dimensions/counts</a> · <a href='provenance.json'>Sources</a></p>"
    script="document.getElementById('mission').addEventListener('change',function(){document.querySelectorAll('article').forEach(a=>a.hidden=a.id!=='d'+this.value);});"
    (out/"index.html").write_text("<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Full footprint and flights</title><style>"+css+"</style>"+body+"<script>"+script+"</script>")


if __name__=="__main__":
    root=Path(__file__).resolve().parents[1]
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run",type=Path,required=True);p.add_argument("--diagnosis",type=Path,required=True);p.add_argument("--out",type=Path,required=True)
    p.add_argument("--land",type=Path,default=root/"output/figures/west_coast_routes/source/ne_50m_land.geojson")
    run(p.parse_args())
