#!/usr/bin/env python3
"""Draw a conceptual West Coast route/closure map; no historical effects inferred."""
import json
import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/capstone-matplotlib")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon, Patch
from matplotlib.lines import Line2D
import matplotlib.patheffects as pe
import numpy as np
import pandas as pd
from pyproj import Geod, Transformer
from shapely.geometry import shape, box, LineString, Polygon as GeoPolygon

ROOT = Path(__file__).resolve().parents[1] / "output/figures/west_coast_routes"
ROOT.mkdir(parents=True, exist_ok=True)
BLUE, ORANGE, RED = "#2476ad", "#de7626", "#c84f57"
INK, MUTED, WATER, LAND = "#193c50", "#5e7582", "#eaf3f8", "#f6f2e9"
GEOD = Geod(ellps="WGS84")
PROJECTION = "+proj=lcc +lat_1=33 +lat_2=45 +lat_0=37 +lon_0=-121 +datum=WGS84 +units=m +no_defs"
TF = Transformer.from_crs("EPSG:4326", PROJECTION, always_xy=True)


def xy(points):
    """Project lon/lat coordinates into Lambert conformal conic kilometers."""
    a = np.asarray(points)
    x, y = TF.transform(a[:, 0], a[:, 1])
    return np.column_stack([np.asarray(x)/1000, np.asarray(y)/1000])


def parts(g):
    """Return a list of constituent geometries for single or multi-part Shapely objects."""
    return list(g.geoms) if hasattr(g, "geoms") else [g]


def basemap(ax, bounds, title):
    """Draw projected Natural Earth land, state lines, and graticule within bounds."""
    west, south, east, north = bounds
    clipping = box(west-2, south-2, east+2, north+2)
    ax.set_facecolor(WATER)
    for feat in json.loads((ROOT / "source/ne_50m_land.geojson").read_text())["features"]:
        g = shape(feat["geometry"])
        if not g.intersects(clipping):
            continue
        for polygon in parts(g.intersection(clipping)):
            if polygon.geom_type == "Polygon":
                ax.add_patch(Polygon(xy(polygon.exterior.coords), facecolor=LAND,
                                    edgecolor="#a5b5bd", lw=.75, zorder=1))
    for feat in json.loads((ROOT / "source/ne_50m_admin_1_states_provinces_lines.geojson").read_text())["features"]:
        g = shape(feat["geometry"])
        if not g.intersects(clipping):
            continue
        for line in parts(g.intersection(clipping)):
            if line.geom_type == "LineString":
                p = xy(line.coords)
                ax.plot(p[:,0],p[:,1],color="#b7c0bf",lw=.65,zorder=2)
    for lon in range(-128, -112, 2):
        p=xy([(lon,lat) for lat in np.linspace(south-2,north+2,100)])
        ax.plot(p[:,0],p[:,1],color="#cbdbe3",lw=.5,ls=(0,(2,5)),zorder=0)
    for lat in range(32, 51, 2):
        p=xy([(lon,lat) for lon in np.linspace(west-2,east+2,100)])
        ax.plot(p[:,0],p[:,1],color="#cbdbe3",lw=.5,ls=(0,(2,5)),zorder=0)
    corners=xy([(west,south),(east,south),(west,north),(east,north)])
    ax.set_xlim(corners[:,0].min(),corners[:,0].max())
    ax.set_ylim(corners[:,1].min(),corners[:,1].max())
    ax.set_aspect("equal"); ax.set_xticks([]); ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_color("#ccd8df")
    ax.set_title(title,loc="left",fontsize=15,color=INK,pad=14,fontweight="bold")


def label(ax, lon, lat, text, **kwargs):
    """Place a text annotation on ax at projected geographic coordinates (lon, lat)."""
    p=xy([(lon,lat)])[0]
    return ax.text(*p,text,**kwargs)


def route(ax, points, color, dashed=False, lw=3, arrow=True):
    """Densify conceptual route waypoints geodesically and plot them with an optional arrow."""
    # Geodesic densification preserves the supplied conceptual waypoints.
    dense=[]
    for a,b in zip(points[:-1],points[1:]):
        dense.extend([a,*GEOD.npts(*a,*b,20)])
    dense.append(points[-1]); p=xy(dense)
    line,=ax.plot(p[:,0],p[:,1],color=color,lw=lw,
                 ls=(0,(4,3)) if dashed else "-",zorder=5)
    line.set_path_effects([pe.Stroke(linewidth=lw+2.5,foreground="white"),pe.Normal()])
    if arrow:
        k=int(len(p)*.54)
        ax.annotate("",xy=p[k+4],xytext=p[k-4],
            arrowprops=dict(arrowstyle="-|>",color=color,lw=lw,mutation_scale=17),zorder=6)


def callout(ax, text, where, target, color, align="left"):
    """Draw a rounded text callout at where pointing to geographic coordinate target."""
    ax.annotate(text,xy=xy([target])[0],xytext=xy([where])[0],ha=align,va="center",
        fontsize=11.5,color=color,fontweight="bold",linespacing=1.4,
        bbox=dict(boxstyle="round,pad=.5",fc="white",ec="none",alpha=.96),
        arrowprops=dict(arrowstyle="-",color=color,lw=1.2),zorder=10)


def main():
    """Generate the conceptual West Coast route/closure illustration and assumptions JSON."""
    plt.rcParams.update({"font.family":"DejaVu Sans","svg.fonttype":"none"})
    airports=pd.read_parquet(Path(__file__).resolve().parent / "cleaned/2026-07/non_sherlock/airports.parquet")
    airport_lookup={r.iata:(float(r.lon),float(r.lat)) for r in airports.itertuples() if r.iata in ["SEA","PDX","SFO","LAX","SAN"]}
    sfo,lax,san=[airport_lookup[c] for c in ["SFO","LAX","SAN"]]
    center=(-120.6107,34.6320)
    az=np.linspace(0,360,361)
    lo,la,_=GEOD.fwd(np.full(len(az),center[0]),np.full(len(az),center[1]),az,np.full(len(az),70000.))
    zone=list(zip(lo,la)); zone_polygon=GeoPolygon(zone)
    normal=[san,(-118.1,33.25),(-119.45,34.0),center,(-121.4,35.7),(-122.05,36.75),sfo]
    normal_lax=[lax,(-119.35,34.2),center,(-121.4,35.7),(-122.05,36.75),sfo]
    offshore=[san,(-118.35,32.95),(-119.65,33.25),(-120.75,33.5),(-121.45,34.1),(-121.75,35.0),(-122.15,35.9),(-122.35,36.85),sfo]
    inland=[lax,(-118.8,34.9),(-119.15,35.5),(-120.1,36.2),(-121.15,36.8),sfo]
    assert LineString(normal).intersects(zone_polygon)
    assert not LineString(offshore).intersects(zone_polygon)
    assert not LineString(inland).intersects(zone_polygon)
    fig=plt.figure(figsize=(16,10),facecolor="#fbfcfd")
    gs=fig.add_gridspec(1,2,width_ratios=[.77,1.7],left=.045,right=.965,bottom=.16,top=.80,wspace=.07)
    overview,detail=fig.add_subplot(gs[0]),fig.add_subplot(gs[1])
    basemap(overview,(-127.8,31.8,-115.3,49.2),"West Coast context")
    basemap(detail,(-124.7,32.15,-116.55,38.55),"California route detail")
    fig.text(.047,.94,"How a launch restriction could reroute West Coast flights",fontsize=25,fontweight="bold",color=INK)
    fig.text(.047,.895,"EXPLANATORY MAP  ·  Zone and flight paths are illustrative",fontsize=13,color=RED,fontweight="bold")
    fig.text(.047,.86,"Blue paths cross an example zone near Vandenberg; orange paths show possible ways around it.",fontsize=13,color=MUTED)
    for text,lon,lat in [("WASHINGTON",-120.6,47.0),("OREGON",-120.8,44.1),("CALIFORNIA",-119.9,38.7)]:
        label(overview,lon,lat,text,fontsize=9,color="#7f8d8c",ha="center",rotation=0)
    for code,name in [("SEA","Seattle"),("PDX","Portland"),("SFO","San Francisco"),("LAX","Los Angeles"),("SAN","San Diego")]:
        lon,lat=airport_lookup[code]; p=xy([(lon,lat)])[0]
        overview.scatter(*p,s=22,c=INK,zorder=8)
        overview.annotate(name,xy=p,xytext=(7,2),textcoords="offset points",fontsize=9,color=INK,zorder=9)
    zoom=xy([(-124.7,32.15),(-116.55,32.15),(-116.55,38.55),(-124.7,38.55),(-124.7,32.15)])
    overview.plot(zoom[:,0],zoom[:,1],color="#9cabb3",lw=1.2,ls="--",zorder=4)
    label(overview,-126.2,40.6,"PACIFIC\nOCEAN",ha="center",fontsize=12,color="#8aabbc",fontstyle="italic")
    z=xy(zone)
    detail.add_patch(Polygon(z,facecolor="#eb9c9d",alpha=.30,edgecolor=RED,lw=1.5,hatch="///",zorder=3))
    detail.plot(z[:,0],z[:,1],color=RED,lw=1.3,ls="--",zorder=4)
    route(detail,normal,BLUE,dashed=True,lw=2.8)
    route(detail,normal_lax,BLUE,dashed=True,lw=2.8,arrow=False)
    route(detail,offshore,ORANGE,lw=3.4)
    route(detail,inland,ORANGE,lw=3.4)
    for ax in [overview,detail]:
        p=xy([center])[0]; ax.scatter(*p,s=115 if ax is detail else 65,marker="*",c=RED,edgecolors="white",linewidths=.7,zorder=11)
    for code,name in [("SFO","San Francisco  ·  SFO"),("LAX","Los Angeles  ·  LAX"),("SAN","San Diego  ·  SAN")]:
        p=xy([airport_lookup[code]])[0]
        detail.scatter(*p,s=48,facecolor="white",edgecolor=INK,lw=1.5,zorder=12)
        offset={"SFO":(7,9),"LAX":(9,-17),"SAN":(-9,-18)}[code]
        detail.annotate(name,xy=p,xytext=offset,textcoords="offset points",fontsize=11,color=INK,
                        fontweight="bold",ha="right" if code=="SAN" else "left",zorder=13)
    callout(detail,"Normal coastal paths\ncross the example zone",(-119.2,36.95),(-121.15,35.35),BLUE)
    callout(detail,"Possible offshore\ndetour",(-124.1,35.85),(-121.7,34.9),ORANGE)
    callout(detail,"Possible inland\ndetour",(-117.1,36.0),(-119.65,35.9),ORANGE,align="right")
    callout(detail,"Example restriction area\nnear Vandenberg",(-121.1,32.55),(-120.9,34.35),RED,align="center")
    label(detail,-120.55,34.69,"Vandenberg",fontsize=10,color=INK,ha="left",va="bottom",zorder=12,
        path_effects=[pe.Stroke(linewidth=3,foreground="white"),pe.Normal()])
    label(detail,-123.9,33.45,"PACIFIC OCEAN",fontsize=12,color="#8aabbc",fontstyle="italic",rotation=0)
    detail.annotate("N",xy=(.95,.94),xytext=(.95,.84),xycoords="axes fraction",textcoords="axes fraction",
        ha="center",va="center",fontsize=11,color=INK,arrowprops=dict(arrowstyle="-|>",lw=1.5,color=INK))
    scale_a=(-124.0,32.8); scale_lon,scale_lat,_=GEOD.fwd(*scale_a,90,100000)
    bar=xy([scale_a,(scale_lon,scale_lat)])
    detail.plot(bar[:,0],bar[:,1],color=INK,lw=3,zorder=9)
    detail.annotate("100 km",xy=bar.mean(axis=0),xytext=(0,8),textcoords="offset points",ha="center",fontsize=9,color=INK)
    handles=[Line2D([0],[0],color=BLUE,lw=3,ls="--",label="Normal path (illustrative)"),
             Line2D([0],[0],color=ORANGE,lw=3.4,label="Possible reroute (illustrative)"),
             Patch(facecolor="#f1c4c5",edgecolor=RED,hatch="///",label="Example restriction footprint")]
    fig.legend(handles=handles,loc="lower center",bbox_to_anchor=(.51,.091),ncol=3,frameon=False,fontsize=11)
    fig.text(.047,.057,"The zone is not a verified FAA closure boundary. These paths are not measured before/after flights or evidence of required rerouting.",fontsize=10.5,color=MUTED)
    fig.text(.047,.031,"Geography: Natural Earth 1:50m  ·  Airport locations: saved project airport table  ·  Projection: Lambert conformal conic",fontsize=9.5,color=MUTED)
    for ext in ["png","svg"]:
        fig.savefig(ROOT/f"west_coast_route_illustration.{ext}",dpi=180,facecolor=fig.get_facecolor())
    plt.close(fig)
    data={"status":"conceptual_illustration_only","zone":{"center_lon_lat":center,"radius_km":70,"verified_faa_boundary":False},
        "paths":{"coastal_reference_san_sfo":normal,"coastal_reference_lax_sfo":normal_lax,"possible_offshore_san_sfo":offshore,"possible_inland_lax_sfo":inland},
        "historical_before_after_flights_verified":False,
        "geography_source":"https://www.naturalearthdata.com/downloads/50m-physical-vectors/50m-land/",
        "projection":PROJECTION,"code":str(Path(__file__).resolve())}
    (ROOT/"map_assumptions.json").write_text(json.dumps(data,indent=2)+"\n")
    print(ROOT/"west_coast_route_illustration.png")


if __name__=="__main__":
    main()
