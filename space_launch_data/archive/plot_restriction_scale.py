#!/usr/bin/env python3
"""Show the scale of recovered historical notice polygons without changing them."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon
from matplotlib.ticker import MaxNLocator
import numpy as np
import pandas as pd
from pyproj import Geod,Transformer
from shapely.geometry import shape,box
from shapely.ops import transform

from memo_common import fresh_output,identity,write_json

GEOD=Geod(ellps="WGS84")


def dimensions(geometry):
    """Return enclosing rectangle length, width, and geodesic area (km, km, km^2)."""
    center=geometry.centroid
    projection=Transformer.from_crs("EPSG:4326",f"+proj=aeqd +lat_0={center.y} +lon_0={center.x} +datum=WGS84 +units=m",always_xy=True)
    rectangle=transform(projection.transform,geometry).minimum_rotated_rectangle
    xy=np.asarray(rectangle.exterior.coords)
    sides=np.linalg.norm(np.diff(xy,axis=0),axis=1)/1000
    return float(sides.max()),float(sides.min()),abs(GEOD.geometry_area_perimeter(geometry)[0])/1e6


def run(args):
    """Export polygon dimensions and plot July 13 restriction component closeups."""
    out=fresh_output(args.out,[args.restrictions,args.land])
    features=json.loads(args.restrictions.read_text())["features"]
    rows=[]
    for f in features:
        p=f["properties"]
        if not p["overlaps_catalog_launch_pacific_day"]:continue
        length,width,area=dimensions(shape(f["geometry"]))
        rows.append(dict(date=p["launch_pacific_date"],component=p["area"],window_id=p["window_id"],
            enclosing_length_km=length,enclosing_width_km=width,polygon_area_km2=area,
            basis="Approximate minimum rotated enclosing rectangle in locally centered AEQD; not constant polygon width",
            actual_activation_verified=False))
    pd.DataFrame(rows).to_csv(out/"polygon_dimensions.csv",index=False)
    parts=[f for f in features if f["properties"]["launch_pacific_date"]=="2026-07-13" and f["properties"]["overlaps_catalog_launch_pacific_day"]]
    parts=sorted(parts,key=lambda f:f["properties"]["area"])
    if len(parts)!=2:raise ValueError("Expected July13 components A and B")
    land=json.loads(args.land.read_text())
    fig,axes=plt.subplots(1,2,figsize=(12,7.5),layout="constrained")
    for ax,f in zip(axes,parts):
        p=f["properties"];g=shape(f["geometry"]);minx,miny,maxx,maxy=g.bounds
        padding=.35 if p["area"]=="A" else .035
        region=box(minx-padding,miny-padding,maxx+padding,maxy+padding)
        ax.set_facecolor("#edf5f9")
        for source in land["features"]:
            clipped=shape(source["geometry"]).intersection(region)
            if clipped.is_empty:continue
            for poly in list(clipped.geoms) if hasattr(clipped,"geoms") else [clipped]:
                if poly.geom_type=="Polygon":ax.add_patch(Polygon(np.asarray(poly.exterior.coords),fc="#e8e7dc",ec="#8f9797",lw=.7))
        ax.add_patch(Polygon(np.asarray(g.exterior.coords),fc="#cb687c",ec="#9e3852",alpha=.5,lw=1.5))
        length,width,area=dimensions(g)
        a,b=pd.Timestamp(p["start_pacific"]),pd.Timestamp(p["end_pacific"])
        ax.set_title(f"Area {p['area']} · approx. {length:.0f} × {width:.0f} km\n{a:%H:%M}–{b:%H:%M} PDT · {p['vertical_text']}",loc="left",fontsize=13)
        if p["area"]=="A":
            ax.scatter(-120.601,34.742,s=30,color="#183a49")
            ax.annotate("Vandenberg",(-120.601,34.742),xytext=(5,5),textcoords="offset points",fontsize=9)
        # Each panel has its own explicit geodesic scale bar.
        scale_km=50 if p["area"]=="A" else 5
        x,y=minx-padding*.5,miny-padding*.5
        endx,endy,_=GEOD.fwd(x,y,90,scale_km*1000)
        ax.plot([x,endx],[y,endy],color="#183a49",lw=3)
        ax.text((x+endx)/2,y+padding*.15,f"{scale_km} km",ha="center",fontsize=10)
        ax.set(xlim=(minx-padding,maxx+padding),ylim=(miny-padding,maxy+padding),xlabel="Longitude",ylabel="Latitude")
        ax.xaxis.set_major_locator(MaxNLocator(4))
        ax.set_aspect(1/np.cos(np.deg2rad(g.centroid.y)));ax.grid(alpha=.2)
    fig.suptitle("July 13, 2026 · published component polygons at closer scales\nPanels use different zoom levels; dimensions are enclosing lengths, not uniform widths",fontsize=14)
    fig.savefig(out/"boundary_closeup.png",dpi=170)
    fig.savefig(out/"boundary_closeup.svg")
    plt.close(fig)
    write_json(out/"provenance.json",dict(inputs=[identity(args.restrictions),identity(args.land)],implementation=identity(Path(__file__)),
        notes="Original vertices preserved. Archived published polygons only; source completeness and actual activation unverified. Dimension calculation is approximate."))


if __name__=="__main__":
    root=Path(__file__).resolve().parents[1]
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--restrictions",type=Path,default=root/"space_launch_data/restrictions/july_2026/restriction_windows.geojson")
    p.add_argument("--land",type=Path,default=root/"output/figures/west_coast_routes/source/ne_50m_land.geojson")
    p.add_argument("--out",type=Path,required=True)
    run(p.parse_args())
