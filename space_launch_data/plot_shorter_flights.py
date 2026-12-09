#!/usr/bin/env python3
"""All recovered boundaries with observed flights below their matched baselines."""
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
import numpy as np
import pandas as pd
from shapely.geometry import shape

from build_cohort_candidates import airport_lookup
from memo_common import PACIFIC,fresh_output,identity,write_json
from plot_footprint_flights import accepted_links,land_layer,mission_components

TARGET="#14866e"
CONTROL="#627fa8"


def individual_differences(memberships,cases):
    """All target flights, equal-date means within the original exact strata."""
    if cases.case_id.duplicated().any():raise ValueError("Ambiguous case IDs")
    if memberships.duplicated(["case_id","window_id","flight_key"]).any():raise ValueError("Duplicate physical journey within a window")
    m=memberships.copy();m["distance_km"]=pd.to_numeric(m.distance_km,errors="raise")
    if not np.isfinite(m.distance_km).all() or m.distance_km.lt(0).any():raise ValueError("Invalid observed distance")
    rows=[];links=[]
    for case in cases.to_dict("records"):
        b=m[m.case_id.eq(case["case_id"])]
        if not (b.origin.eq(case["origin"])&b.destination.eq(case["destination"])).all():raise ValueError("Mixed directed routes in a case")
        controls=case["control_window_ids"].split(";")
        if len(set(controls))!=len(controls) or len(controls)<3:raise ValueError("Require three distinct existing candidate controls")
        targets=b[b.role.eq("target")]
        if len(targets)!=int(float(case["target_journeys"])):raise ValueError("Target population changed")
        for r in targets.to_dict("records"):
            peers=b[b.role.eq("control")&b.aircraft_type.eq(r["aircraft_type"])&b.pacific_hour.eq(r["pacific_hour"])]
            blocks=[peers[peers.window_id.eq(cid)] for cid in controls]
            if any(c.empty for c in blocks):raise ValueError("Missing fixed-stratum control")
            baseline=float(np.mean([c.distance_km.mean() for c in blocks]))
            target_id="flight_"+hashlib.sha256(f"{case['case_id']}|{r['flight_key']}".encode()).hexdigest()[:16]
            rows.append(dict(target_id=target_id,case_id=case["case_id"],launch_window_id=case["launch_window_id"],event_id=case["event_id"],
                date=pd.Timestamp(case["published_start_pacific"]).strftime("%Y-%m-%d"),flight_id=r["flight_id"],flight_key=r["flight_key"],
                callsign=r["callsign"],origin=r["origin"],destination=r["destination"],aircraft_type=r["aircraft_type"],pacific_hour=r["pacific_hour"],
                observed_distance_km=r["distance_km"],equal_date_baseline_km=baseline,signed_difference_km=r["distance_km"]-baseline,
                candidate_control_dates=len(controls),candidate_control_journeys=len(peers),launch_caused_shortening_verified=False))
            for p in peers.to_dict("records"):
                links.append(dict(target_id=target_id,**{k:p[k] for k in ["window_id","flight_id","flight_key","callsign","aircraft_type","pacific_hour","distance_km","scheduled_departure_utc"]}))
    return pd.DataFrame(rows),pd.DataFrame(links)


def boundaries(ax,features):
    """Draw each unique published component polygon once onto the map axis."""
    # Repeated blocks of the same source component are shown once, without any hull/fill between pieces.
    for c in mission_components(features):
        polygon=shape(c["geometry"])
        ax.add_patch(Polygon(np.asarray(polygon.exterior.coords),fc="#c97589",ec="#a65267",alpha=.19,lw=.8,zorder=2))


def route_lines(ax,tracks,ids,color,width,alpha):
    """Add accepted observed track link collections for the given flight IDs onto ax."""
    for fid in sorted(set(ids)):
        ax.add_collection(LineCollection(accepted_links(tracks[fid]),colors=color,linewidths=width,alpha=alpha,zorder=4 if color==TARGET else 3))


def overview(out,name,features,shorter,peers,tracks,land,title):
    """Plot a two-panel Pacific and West Coast overview of shorter-target and peer tracks."""
    fig,axes=plt.subplots(1,2,figsize=(15,9),layout="constrained",gridspec_kw={"width_ratios":[1.1,1]})
    bounds=[(-174,-115.5,25.5,45.5),(-126,-116.3,26.5,40)]
    for ax,limits in zip(axes,bounds):
        land_layer(ax,land,limits);boundaries(ax,features)
        route_lines(ax,tracks,peers.flight_id,CONTROL,.65,.3)
        route_lines(ax,tracks,shorter.flight_id,TARGET,1.5,.86)
    axes[0].set_title("Entire Pacific footprint context\nDistant North Pacific component included",loc="left",fontsize=12)
    axes[1].set_title("West Coast detail · same observed routes\nGreen = below matched baseline; blue = comparison flights",loc="left",fontsize=12)
    fig.suptitle(title+"\nPublished polygons from multiple dates are context only, not simultaneous closures",fontsize=15)
    fig.legend(handles=[Patch(fc="#c97589",alpha=.3,label="Recovered component polygons"),
        Line2D([0],[0],color=TARGET,lw=2,label=f"Shorter target journeys (n={len(shorter)})"),
        Line2D([0],[0],color=CONTROL,lw=2,label=f"Observed comparison journeys (n={peers.flight_id.nunique()})")],
        loc="outside lower center",ncol=3,fontsize=9,frameon=False)
    fig.savefig(out/(name+".png"),dpi=160);fig.savefig(out/(name+".svg"));plt.close(fig)


def draw_flight(out,row,peers,tracks,features,airports,land):
    """Plot one shorter target flight's route map and matched control distance comparison."""
    fig,axes=plt.subplots(1,2,figsize=(13,6.5),layout="constrained",gridspec_kw={"width_ratios":[1.3,1]})
    coords=pd.concat([tracks[fid] for fid in set([row["flight_id"],*peers.flight_id.tolist()])])
    limits=(float(coords.longitude.min())-.3,float(coords.longitude.max())+.3,float(coords.latitude.min())-.3,float(coords.latitude.max())+.3)
    land_layer(axes[0],land,limits);boundaries(axes[0],features)
    route_lines(axes[0],tracks,peers.flight_id,CONTROL,1.,.55)
    route_lines(axes[0],tracks,[row["flight_id"]],TARGET,2.,1.)
    for name in [row["origin"],row["destination"]]:
        a=airports[name];axes[0].scatter(a["lon"],a["lat"],s=20,color="#213f50",zorder=5)
        axes[0].annotate(name,(a["lon"],a["lat"]),xytext=(5,5),textcoords="offset points",fontsize=9)
    axes[0].set_title("Observed target and matched comparison routes",loc="left",fontsize=12)
    p=peers.copy();p["date"]=pd.to_datetime(p.scheduled_departure_utc,utc=True).dt.tz_convert(PACIFIC).dt.strftime("%m-%d")
    dates=sorted(p.date.unique());labels=["Target",*dates]
    axes[1].scatter([0],[row["observed_distance_km"]],color=TARGET,s=65,zorder=4)
    for i,date in enumerate(dates,1):
        values=p.loc[p.date.eq(date),"distance_km"].to_numpy()
        offsets=np.linspace(-.08,.08,len(values)) if len(values)>1 else np.zeros(1)
        axes[1].scatter(np.full(len(values),i)+offsets,values,color=CONTROL,s=35)
    axes[1].axhline(row["equal_date_baseline_km"],ls="--",color="#415568",lw=1,label="Equal-date baseline mean")
    axes[1].set_xticks(range(len(labels)),labels,rotation=30)
    axes[1].set_ylabel("Observed airborne-scope distance (km)");axes[1].grid(axis="y",alpha=.2)
    axes[1].set_title(f"{abs(row['signed_difference_km']):.1f} km below matched baseline",loc="left",fontsize=12)
    axes[1].legend(fontsize=8)
    fig.suptitle(f"{row['callsign']} · {row['origin']} → {row['destination']} · {row['date']}\nExact aircraft/hour matching; descriptive difference, cause unverified",fontsize=14)
    fig.legend(handles=[Line2D([0],[0],color=TARGET,lw=2,label="Target flight"),Line2D([0],[0],color=CONTROL,lw=2,label="Comparison flights")],
        loc="outside lower center",ncol=2,frameon=False)
    folder=out/"flights";folder.mkdir(exist_ok=True)
    fig.savefig(folder/(row["target_id"]+".png"),dpi=150);fig.savefig(folder/(row["target_id"]+".svg"));plt.close(fig)


def bar_plot(out,shorter):
    """Plot a horizontal bar chart of observed distance below matched baseline per target."""
    fig,ax=plt.subplots(figsize=(12,max(6,len(shorter)*.34)),layout="constrained")
    labels=[f"{r.callsign} · {r.origin}→{r.destination} · {r.date[5:]}" for r in shorter.itertuples()]
    values=-shorter.signed_difference_km.to_numpy()
    ax.barh(labels,values,color=TARGET);ax.invert_yaxis();ax.set_xlim(0,max(values)*1.13)
    for i,v in enumerate(values):ax.text(v+.7,i,f"{v:.1f}",va="center",fontsize=9)
    ax.set_xlabel("Observed distance below matched baseline (km)")
    ax.set_title("Every target flight below its matched baseline\nPost-hoc shorter-flight subset; this does not establish launch-caused savings",loc="left",fontsize=14)
    ax.grid(axis="x",alpha=.15);fig.savefig(out/"shorter_flight_distances.png",dpi=160);fig.savefig(out/"shorter_flight_distances.svg");plt.close(fig)


def run(args):
    """Generate maps, bar charts, CSVs, and HTML report for targets below matched baselines."""
    state_path=args.run.resolve()/"pipeline_state.json";state=json.loads(state_path.read_text())
    restriction_path=Path(state["stages"]["restrictions"]["artifact"])/"restriction_windows.geojson"
    clean_path=Path(state["stages"]["clean"]["artifact"])/"cleaning_report.json"
    airport_path=next(Path(r["output"]) for r in json.loads(clean_path.read_text())["files"].values() if r.get("kind")=="airports")
    inputs=[state_path,restriction_path,clean_path,airport_path,args.diagnosis/"case_inventory.csv",args.diagnosis/"flight_memberships.csv",args.diagnosis/"observed_points.parquet",args.land]
    out=fresh_output(args.out,inputs)
    cases=pd.read_csv(inputs[4]);membership=pd.read_csv(inputs[5])
    all_flights,all_pairs=individual_differences(membership,cases)
    all_flights.to_csv(out/"all_target_flight_differences.csv",index=False)
    shorter=all_flights[all_flights.signed_difference_km.lt(0)].sort_values(["signed_difference_km","flight_key"]).copy()
    if shorter.empty:raise ValueError("No target flights below baseline")
    if shorter.flight_key.duplicated().any():raise ValueError("One physical journey appears in multiple selected cases; resolve before plotting")
    peers=all_pairs[all_pairs.target_id.isin(shorter.target_id)].copy()
    shorter.to_csv(out/"shorter_flights.csv",index=False);peers.to_csv(out/"matched_comparison_flights.csv",index=False)
    ids=set(shorter.flight_id)|set(peers.flight_id)
    db=duckdb.connect()
    try:
        db.execute("SET TimeZone='UTC'");db.register("needed",pd.DataFrame({"flight_id":sorted(ids)}))
        points=db.execute("SELECT t.* FROM read_parquet(?) t JOIN needed n USING(flight_id) ORDER BY t.flight_id,t.timestamp_utc",[str(inputs[6])]).fetchdf()
    finally:db.close()
    points["timestamp_utc"]=pd.to_datetime(points.timestamp_utc,utc=True)
    points.to_parquet(out/"observed_track_points.parquet",index=False)
    tracks={fid:g for fid,g in points.groupby("flight_id")}
    if set(tracks)!=ids:raise ValueError("Missing observed source tracks")
    features=json.loads(restriction_path.read_text())["features"]
    components=mission_components(features)
    land=json.loads(args.land.read_text());airports=airport_lookup(pd.read_parquet(airport_path))
    overview(out,"all_boundaries_shorter_routes",features,shorter,peers,tracks,land,"All July recovered boundaries + observed shorter-flight routes")
    bar_plot(out,shorter)
    for date in sorted({f["properties"]["launch_pacific_date"] for f in features}):
        selected=shorter[shorter.date.eq(date)];p=peers[peers.target_id.isin(selected.target_id)]
        parts=[f for f in features if f["properties"]["launch_pacific_date"]==date]
        overview(out,"date_"+date,parts,selected,p,tracks,land,date+" · all recovered mission components and shorter-flight routes")
    for row in shorter.to_dict("records"):
        parts=[f for f in features if f["properties"]["event_id"]==row["event_id"]]
        draw_flight(out,row,peers[peers.target_id.eq(row["target_id"])],tracks,parts,airports,land)
    write_json(out/"recovered_notam_components.geojson",dict(type="FeatureCollection",features=features))
    pd.DataFrame([f["properties"] for f in features]).to_csv(out/"all_component_time_blocks.csv",index=False)
    summary=dict(all_target_journeys=len(all_flights),shorter_target_journeys=len(shorter),shorter_route_window_comparisons=shorter.case_id.nunique(),
        directed_routes=len(shorter[["origin","destination"]].drop_duplicates()),distinct_control_journeys=peers.flight_key.nunique(),
        source_missions=len({f["properties"]["event_id"] for f in features}),component_geometries=len(components),source_time_blocks=len(features),
        minimum_observed_difference_km=float(shorter.signed_difference_km.min()),maximum_observed_difference_km=float(shorter.signed_difference_km.max()),
        selection="User-requested post-hoc subset of individual target flights with negative signed differences; all39 targets retained in CSV",
        actual_activation_verified=False,launch_caused_savings_verified=False)
    write_json(out/"summary.json",summary)
    write_page(out,shorter,summary,features)
    write_json(out/"provenance.json",dict(inputs=[identity(p) for p in inputs],implementation=identity(Path(__file__)),
        helpers=[identity(Path(__file__).parent/n) for n in ["plot_footprint_flights.py","memo_tracks.py"]],
        baseline="Equal weight to each existing control-date mean within the original exact aircraft/hour stratum; original directed route and target membership unchanged",
        limitations="Descriptive conditional subset; 18 other target journeys omitted from maps, not source CSV. Weather, traffic, intended exposure and identity remain unreviewed. All recovered components shown across dates; no simultaneous or complete closure claim. Source geometry gaps remain unfilled."))
    print(json.dumps(summary,indent=2));return summary


def write_page(out,shorter,summary,features):
    """Write an interactive HTML report with date selector and per-flight route disclosures."""
    dates=sorted({f["properties"]["launch_pacific_date"] for f in features})
    options="<option value='all'>All July dates together</option>"+"".join(f"<option value='{d}'>{d}</option>" for d in dates)
    body="<h1>All recovered boundaries + flights with shorter observed routes</h1>"
    body+=f"<div class='notice'><b>{summary['shorter_target_journeys']} of {summary['all_target_journeys']} target journeys were below their matched baselines.</b> "
    body+=f"This requested subset spans {summary['directed_routes']} directed routes and {summary['shorter_route_window_comparisons']} route/window comparisons. "
    body+="It is not evidence that launches caused savings. The full39-target result file is preserved; only the shorter subset is highlighted here.</div>"
    body+="<p><b>All recovered boundaries:</b> eight missions, 22 source component geometries and 42 separate component/time blocks, "
    body+="including backup dates. The distant North Pacific component is included. Overlaid July polygons were not necessarily active together; "
    body+="original FAA authentication, complete amendments and actual activation remain unverified.</p>"
    body+="<p><b>Green:</b> observed target routes below their matched baselines. <b>Blue:</b> actual comparison-date routes matched on directed route, "
    body+="aircraft and Pacific hour/weekday. Shading shows recovered polygons. No gaps in tracking or between restriction components are filled.</p>"
    body+=f"<label for='date'><b>Boundary/flight date:</b> </label><select id='date'>{options}</select>"
    body+="<img id='overview' src='all_boundaries_shorter_routes.png' alt='All recovered polygons and shorter-flight route overlay'>"
    body+="<h2>How much shorter were the observed scopes?</h2><img src='shorter_flight_distances.png' alt='All individual shorter-flight differences'>"
    body+="<p>The baseline averages each control date equally within the original aircraft/hour stratum. These are observed airborne-scope "
    body+="distances, not guaranteed complete takeoff-to-landing paths. Missing boundary tails remain in the upstream audit. "
    body+="Control comparability, weather and traffic-program differences still limit attribution.</p>"
    body+=shorter[["date","callsign","origin","destination","aircraft_type","observed_distance_km","equal_date_baseline_km","signed_difference_km"]].to_html(index=False,border=0,float_format=lambda x:f"{x:.1f}")
    body+="<h2>Every shorter flight and its actual comparison routes</h2>"
    for row in shorter.to_dict("records"):
        body+=f"<details><summary>{html.escape(row['date']+' · '+row['callsign']+' · '+row['origin']+' → '+row['destination'])} · {abs(row['signed_difference_km']):.1f} km below baseline</summary>"
        body+=f"<img loading='lazy' src='flights/{row['target_id']}.png' alt='Observed target route and comparison flights'></details>"
    body+="<p><a href='all_target_flight_differences.csv'>All39 target differences</a> · <a href='shorter_flights.csv'>Shorter-flight results</a> · "
    body+="<a href='matched_comparison_flights.csv'>Matched comparisons</a> · <a href='all_component_time_blocks.csv'>All42 time blocks</a> · "
    body+="<a href='recovered_notam_components.geojson'>Exact polygons</a> · <a href='provenance.json'>Sources and selection rule</a></p>"
    css="body{max-width:1450px;margin:28px auto;padding:0 22px;font:16px/1.6 system-ui;color:#213f50;background:#fafcfd}img{max-width:100%}.notice{padding:16px;background:#edf5f3;border-left:5px solid #14866e}select{font:inherit;padding:8px}table{display:block;max-width:100%;overflow:auto;border-collapse:collapse;font-size:13px}td,th{padding:8px;border-bottom:1px solid #ccd;text-align:left}details{border:1px solid #ccd;padding:10px;margin:12px 0}summary{cursor:pointer}"
    script="document.getElementById('date').addEventListener('change',function(){document.getElementById('overview').src=this.value==='all'?'all_boundaries_shorter_routes.png':'date_'+this.value+'.png';});"
    (out/"index.html").write_text("<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>All boundaries and shorter flights</title><style>"+css+"</style>"+body+"<script>"+script+"</script>")


if __name__=="__main__":
    root=Path(__file__).resolve().parents[1]
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run",type=Path,required=True);p.add_argument("--diagnosis",type=Path,required=True);p.add_argument("--out",type=Path,required=True)
    p.add_argument("--land",type=Path,default=root/"output/figures/west_coast_routes/source/ne_50m_land.geojson")
    run(p.parse_args())
