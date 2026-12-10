#!/usr/bin/env python
"""Descriptive EDA of cleaned data and optional batched route-cohort track analysis."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import html
import json
from pathlib import Path
import re
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

COLORS = ["#2262A5", "#DE783C", "#298777", "#9359A2"]
LAUNCH_COLOR = "#C96A22"
VERSION = "1.2"


def json_default(value):
    """Serialize timestamps, numpy scalars, and Path objects for finite JSON reports."""
    if isinstance(value, (datetime, pd.Timestamp)): return value.isoformat()
    if hasattr(value, "isoformat"): return value.isoformat()
    if isinstance(value, np.generic): return value.item()
    if isinstance(value, Path): return str(value)
    raise TypeError(type(value).__name__)


def write_json(path, value):
    """Write a formatted JSON file with allow_nan=False so NaNs never leak into reports."""
    path.write_text(json.dumps(value, indent=2, default=json_default, allow_nan=False)+"\n")


def month_days(month):
    """Return a daily DatetimeIndex spanning every calendar day in a YYYY-MM month."""
    start = pd.Timestamp(month + "-01")
    return pd.date_range(start, start + pd.offsets.MonthEnd(0))


def inventory(root, report):
    """Use committed manifest entries, supporting a relocated cleaned folder."""
    files, issues = {}, []
    for key, item in report.get("files", {}).items():
        if not item.get("status", "").startswith("complete"):
            issues.append(f"Excluded unfinished cleaning job: {key} ({item.get('status')})")
            continue
        relative = Path(key)
        if relative.is_absolute() or ".." in relative.parts:
            issues.append(f"Excluded invalid output ID: {key}")
            continue
        local = root / relative
        if local.suffix != ".parquet": local = local.with_suffix(".parquet")
        # Relocation is resolved by ID first; old absolute locations are not preferred.
        path = local if local.is_file() else Path(item.get("output", ""))
        try:
            if not path.is_file() or path.suffix != ".parquet":
                raise ValueError("completed output not found")
            footer = pq.ParquetFile(path)
            if footer.metadata.num_rows != item.get("output_rows"):
                raise ValueError("row count differs from cleaning report")
            if item.get("bytes") is not None and path.stat().st_size != item["bytes"]:
                raise ValueError("file size differs from cleaning report")
            files[key] = dict(item, resolved_path=str(path.resolve()))
        except Exception as exc:
            issues.append(f"Excluded {key}: {exc}")
    return files, issues


def read_table(files, name, columns=None):
    """Read an optional cleaned non-Sherlock Parquet table, verifying requested columns exist."""
    item = files.get("non_sherlock/"+name)
    if item is None: return None
    path = item["resolved_path"]
    if columns is not None:
        present = set(pq.ParquetFile(path).schema_arrow.names)
        missing = set(columns) - present
        if missing: raise ValueError(f"{name}: missing required columns {sorted(missing)}")
    return pd.read_parquet(path, columns=columns)


def flight_cohort(frame, days):
    """Filter BTS records to study days, verify unique flight_key, and derive valid delay columns."""
    frame = frame.copy()
    frame["date"] = pd.to_datetime(frame.scheduled_departure_pacific_date).dt.normalize()
    frame = frame.loc[frame.date.isin(days)].copy()
    if frame.flight_key.isna().any() or frame.flight_key.duplicated().any():
        raise ValueError("BTS flight keys are missing or conflicting; resolve before EDA")
    # Unknown statuses are not silently counted as completed.
    frame["delay_valid"] = frame.completed_nondiverted.fillna(False) & frame.ArrDelay.notna()
    frame["arrival_delay"] = frame.ArrDelay.where(frame.delay_valid)
    frame["late_15"] = (frame.ArrDelay >= 15).astype(float).where(frame.delay_valid)
    frame["cancel_status"] = frame.Cancelled.astype("Float64")
    frame["divert_status"] = frame.Diverted.astype("Float64")
    return frame


def daily_summary(flights, days):
    """Aggregate daily flight counts, arrival delay quantiles, and cancellation/diversion rates."""
    daily = flights.groupby("date").agg(
        flight_records=("flight_key", "size"), delay_observations=("arrival_delay", "count"),
        mean_arrival_delay=("arrival_delay", "mean"), median_arrival_delay=("arrival_delay", "median"),
        p95_arrival_delay=("arrival_delay", lambda x: x.quantile(.95)),
        late_15_fraction=("late_15", "mean"), cancelled=("cancel_status", "sum"),
        cancellation_observations=("cancel_status", "count"),
        cancellation_fraction=("cancel_status", "mean"), diverted=("divert_status", "sum"))
    # Absent days remain missing; they are not fabricated zero-flight days.
    return daily.reindex(days).rename_axis("date")


def style():
    """Apply consistent Matplotlib typography, palette, and clean grid defaults."""
    plt.rcParams.update({"font.family":"DejaVu Sans", "font.size":11,
        "axes.titlesize":16, "axes.titleweight":"bold", "axes.labelsize":11,
        "axes.spines.top":False, "axes.spines.right":False,
        "axes.prop_cycle":matplotlib.cycler(color=COLORS), "figure.facecolor":"white",
        "savefig.facecolor":"white", "axes.grid":True, "grid.color":"#DCE2E8",
        "grid.alpha":.65, "grid.linewidth":.6, "axes.axisbelow":True})


def date_axis(ax, days):
    """Format an x-axis across the study month with 3-day ticks and 12-hour edge padding."""
    ax.set_xlim(days[0]-pd.Timedelta(hours=12), days[-1]+pd.Timedelta(hours=12))
    ax.xaxis.set_major_locator(mdates.DayLocator(interval=3))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))


def launch_marks(ax, dates):
    """Shade launch NET calendar dates in translucent amber without implying closure times."""
    for day in dates:
        ax.axvspan(day-pd.Timedelta(hours=5), day+pd.Timedelta(hours=5),
                   color=LAUNCH_COLOR, alpha=.13, linewidth=0)


def sherlock_exclusion_marks(ax, dates):
    """Shade excluded Sherlock fileset dates in gray so gaps remain distinct from zero traffic."""
    for day in dates:
        ax.axvspan(day-pd.Timedelta(hours=12),day+pd.Timedelta(hours=12),
                   color="#8A929C",alpha=.18,linewidth=0)
        ax.text(day,.98,f"{day:%b %d}\nexcluded",transform=ax.get_xaxis_transform(),
                ha="center",va="top",fontsize=8,color="#485563")


class Figures:
    """Manage figure layout, captioning, PNG/SVG export, and manifest tracking."""

    def __init__(self, out, month):
        """Create the output figures directory and initialize figure metadata list."""
        self.out, self.month, self.items = out, month, []
        (out/"figures").mkdir(parents=True, exist_ok=True)

    def save(self, fig, slug, caption):
        """Attach bottom caption text, render PNG and SVG files, and record figure metadata."""
        fig.text(.055, .026, caption, fontsize=9, color="#445465", va="bottom")
        # Leave bottom margin (rect[1]=0.10) so multi-line captions never overlap x-axis labels.
        fig.tight_layout(rect=(.02,.10,.99,.98))
        for suffix in ("png", "svg"):
            fig.savefig(self.out/"figures"/(slug+"."+suffix), dpi=180)
        plt.close(fig)
        self.items.append(dict(file="figures/"+slug+".png", title=slug.replace("_"," ").capitalize(),
                               caption=caption))
        print("Saved graph:", slug, flush=True)


def non_sherlock_eda(files, report, days, airports, figures, tables, summary, notes, include_net_comparisons=True):
    """Generate descriptive tables and plots for cleaned BTS, launch-calendar, weather, and fuel data."""
    columns = ["flight_key","scheduled_departure_pacific_date","scheduled_departure_pacific_hour",
        "Origin","Dest","Reporting_Airline","Cancelled","Diverted","completed_nondiverted",
        "ArrDelay","DepDelay","AirTime","ActualElapsedTime","CRSElapsedTime",
        "airport_pair_distance_miles"]
    flights = read_table(files,"flights",columns)
    launches = read_table(files,"launches")
    launch_dates = pd.DatetimeIndex([])
    launch_calendar = report.get("source_reports",{}).get("non_sherlock",{}).get("sources",{}).get("launches",{}).get("status") == "complete" and launches is not None
    if launches is not None:
        launches["net_pacific_date"] = pd.to_datetime(launches.net_pacific_date)
        launches = launches.loc[launches.net_pacific_date.isin(days)]
        launches.to_csv(tables/"launch_calendar.csv",index=False)
        launch_dates = pd.DatetimeIndex(launches.loc[launches.completed_attempt.fillna(False),"net_pacific_date"].dropna().unique()).sort_values()
        summary["launches"] = {"records":len(launches), "completed_attempt_records":int(launches.completed_attempt.fillna(False).sum()),
            "calendar_dates":list(launch_dates), "verified_actual_times":int(launches.actual_launch_utc_verified.notna().sum()),
            "comparison_calendar_complete":launch_calendar}
    if not launch_calendar: notes.append("Launch calendar unavailable or incomplete: launch/non-launch comparisons omitted.")
    if flights is None:
        notes.append("No committed cleaned BTS flights were available; flight plots omitted.")
    else:
        flights = flight_cohort(flights, days)
        if not len(flights): raise ValueError("No BTS flights match --month")
        observed = flights.loc[flights.delay_valid,"arrival_delay"]
        daily = daily_summary(flights, days)
        daily["launch_net_date"] = daily.index.isin(launch_dates) if launch_calendar else pd.NA
        daily.to_csv(tables/"daily_flights.csv")
        summary["flights"] = {"records":len(flights), "completed_nondiverted":int(flights.completed_nondiverted.fillna(False).sum()),
            "arrival_delay_observations":len(observed), "cancelled":int(flights.cancel_status.sum()),
            "cancellation_status_observations":int(flights.cancel_status.count()),
            "cancelled_percent":float(flights.cancel_status.mean()*100), "diverted":int(flights.divert_status.sum()),
            "mean_arrival_delay_min":float(observed.mean()), "median_arrival_delay_min":float(observed.median()),
            "p90_arrival_delay_min":float(observed.quantile(.9)), "p95_arrival_delay_min":float(observed.quantile(.95)),
            "p99_arrival_delay_min":float(observed.quantile(.99)), "max_arrival_delay_min":float(observed.max()),
            "arrival_at_least_15_min_late_percent":float(flights.late_15.mean()*100),
            "highest_daily_mean_date":daily.mean_arrival_delay.idxmax(),
            "highest_daily_mean_min":float(daily.mean_arrival_delay.max()),
            "date_assignment":"Scheduled departure date in America/Los_Angeles; records touching selected airports counted once"}
        fig, ax = plt.subplots(figsize=(12,5.7))
        ax.plot(daily.index,daily.mean_arrival_delay,lw=2,marker="o",ms=4,label="Mean")
        ax.plot(daily.index,daily.median_arrival_delay,lw=2,label="Median",color=COLORS[2])
        launch_marks(ax,launch_dates)
        ax.axhline(0,color="#718096",lw=.8)
        peak = daily.mean_arrival_delay.idxmax()
        ax.annotate(f"{peak:%b %d}: {daily.loc[peak,'mean_arrival_delay']:.1f} min",xy=(peak,daily.loc[peak,"mean_arrival_delay"]),
            xytext=(12,10),textcoords="offset points",fontsize=10)
        ax.set(title=f"Arrival delays during {days[0]:%B %Y}",ylabel="Arrival delay (minutes)",
               ylim=(min(-12,float(daily.median_arrival_delay.min())-2),float(daily.mean_arrival_delay.max())+5))
        handles,labels=ax.get_legend_handles_labels()
        if len(launch_dates): handles.append(Patch(color=LAUNCH_COLOR,alpha=.2));labels.append("Launch calendar date (NET)")
        ax.legend(handles,labels,loc="upper left")
        date_axis(ax,days)
        figures.save(fig,"daily_arrival_delays","Completed, non-diverted BTS flights with reported delays. Negative = early.\nLaunch dates use NET, not verified actual launch or airspace closure times; associations are descriptive.")

        fig, axes = plt.subplots(2,1,figsize=(12,7),sharex=True)
        axes[0].plot(daily.index,daily.flight_records,lw=2,marker="o",ms=3)
        axes[0].set(title="Traffic and cancellations",ylabel="Flight records per day")
        axes[1].plot(daily.index,daily.cancellation_fraction*100,lw=2,marker="o",ms=3,color=COLORS[1])
        axes[1].set(ylabel="Cancelled (%)",ylim=(0,None))
        for ax in axes: launch_marks(ax,launch_dates);date_axis(ax,days)
        figures.save(fig,"daily_traffic_cancellations","Flights touching selected airports are counted once; cancellation denominator = records with known status.\nAll dates are Pacific scheduled departure dates. Missing August BTS boundary can affect July 31.")

        fig, axes = plt.subplots(1,2,figsize=(12,5.6))
        values = np.sort(observed.to_numpy(dtype=float))
        y = np.arange(1,len(values)+1)/len(values)*100
        # The full ECDF includes the entire observed delay range, including extreme delays.
        axes[0].plot(values,y,lw=2)
        axes[0].set(title="Full arrival-delay distribution",xlabel="Arrival delay (minutes)",ylabel="Flights at or below delay (%)",ylim=(0,100))
        axes[0].set_xscale("symlog",linthresh=30)
        axes[0].set_xticks([-60,0,30,120,600,3000]);axes[0].set_xticklabels(["−60","0","30","120","600","3,000"])
        quantiles = observed.quantile([.5,.9,.95,.99])
        axes[1].bar(["Median","90th","95th","99th"],quantiles,color=[COLORS[2],COLORS[0],COLORS[0],COLORS[1]])
        axes[1].axhline(0,color="#718096",lw=.8)
        for i,v in enumerate(quantiles): axes[1].annotate(f"{v:g}",(i,v),xytext=(0,5),textcoords="offset points",ha="center")
        axes[1].set(title="Typical flight versus delay tail",ylabel="Arrival delay (minutes)",
                    ylim=(min(-15,float(quantiles.min())-15),max(15,float(quantiles.max())*1.15)))
        figures.save(fig,"delay_distribution","All reported arrival delays of completed, non-diverted flights; no tail observations removed.\nLeft axis uses a symmetric log scale beyond ±30 minutes. Percentiles describe flights, not launch effects.")

        departures = flights.loc[flights.Origin.isin(airports)].copy()
        airport = departures.groupby("Origin").agg(flight_records=("flight_key","size"),delay_observations=("arrival_delay","count"),
            mean_arrival_delay=("arrival_delay","mean"),median_arrival_delay=("arrival_delay","median"),
            late_15_fraction=("late_15","mean"),cancellation_observations=("cancel_status","count"),
            cancellation_fraction=("cancel_status","mean")).reindex(airports)
        airport.to_csv(tables/"departure_airports.csv")
        fig, axes = plt.subplots(1,2,figsize=(12,5.7))
        axes[0].bar(airport.index,airport.late_15_fraction*100,color=COLORS)
        axes[1].bar(airport.index,airport.cancellation_fraction*100,color=COLORS)
        for i,row in enumerate(airport.itertuples()):
            if pd.notna(row.late_15_fraction): axes[0].text(i,row.late_15_fraction*100+.6,f"n={row.delay_observations:,.0f}",ha="center",fontsize=9)
            if pd.notna(row.cancellation_fraction): axes[1].text(i,row.cancellation_fraction*100+.06,f"n={row.cancellation_observations:,.0f}",ha="center",fontsize=9)
        axes[0].set(title="Late arrivals by departure airport",ylabel="Arrived ≥15 minutes late (%)",ylim=(0,max(1,airport.late_15_fraction.max()*120)))
        axes[1].set(title="Cancellations by departure airport",ylabel="Cancelled (%)",ylim=(0,max(1,airport.cancellation_fraction.max()*125)))
        figures.save(fig,"airport_delay_cancellations","Departures FROM the four project airports. Arrival-delay denominator excludes cancellations, diversions and missing delays.\nCancellation denominator includes all departures with known cancellation status; routes and carriers differ by airport.")

        hours = departures.assign(hour=pd.to_numeric(departures.scheduled_departure_pacific_hour,errors="coerce"))
        heat = pd.crosstab(hours.Origin,hours.hour).reindex(index=airports,columns=range(24),fill_value=0)/len(days)
        heat.to_csv(tables/"hourly_departure_heatmap.csv")
        fig, ax = plt.subplots(figsize=(12,4.9))
        im = ax.imshow(heat.to_numpy(dtype=float),aspect="auto",cmap="Blues",vmin=0)
        ax.set_xticks(range(24));ax.set_xticklabels([str(h) for h in range(24)])
        ax.set_yticks(range(len(airports)));ax.set_yticklabels(airports)
        ax.grid(False);ax.set(title="When departures are scheduled",xlabel="Scheduled departure hour (Pacific)")
        fig.colorbar(im,ax=ax,label="Recorded departures per calendar day")
        figures.save(fig,"departure_hour_heatmap","Monthly recorded departures divided by calendar days; cancellations remain in scheduled traffic.\nHours are Pacific for every airport; missing coverage is not repaired or extrapolated.")

        by_airport_day = departures.groupby(["Origin","date"]).agg(mean_arrival_delay=("arrival_delay","mean"),
            delay_observations=("arrival_delay","count"),flight_records=("flight_key","size")).reset_index()
        by_airport_day.to_csv(tables/"airport_day_delays.csv",index=False)
        flights.loc[flights.delay_valid].nlargest(50,"arrival_delay")[
            ["flight_key","date","Origin","Dest","Reporting_Airline","arrival_delay","DepDelay",
             "ActualElapsedTime","CRSElapsedTime","AirTime"]].to_csv(tables/"largest_delays_for_review.csv",index=False)
        if launch_calendar and include_net_comparisons:
            by_airport_day["launch_net_date"] = by_airport_day.date.isin(launch_dates)
            comparison = flights.assign(launch_net_date=flights.date.isin(launch_dates)).groupby("launch_net_date").agg(
                flight_records=("flight_key","size"),delay_observations=("arrival_delay","count"),
                mean_arrival_delay=("arrival_delay","mean"),median_arrival_delay=("arrival_delay","median"),
                late_15_fraction=("late_15","mean"))
            comparison.to_csv(tables/"launch_date_comparison.csv")
            summary["launch_date_comparison"] = {str(k):{c:(int(v) if c.endswith(("records","observations")) else float(v)) for c,v in row.items()} for k,row in comparison.iterrows()}
            boundary = flights.date.eq(days[-1])
            sensitivity = flights.loc[~boundary].assign(launch_net_date=lambda x:x.date.isin(launch_dates)).groupby("launch_net_date").agg(
                delay_observations=("arrival_delay","count"),mean_arrival_delay=("arrival_delay","mean"),late_15_fraction=("late_15","mean"))
            sensitivity.to_csv(tables/"launch_comparison_excluding_last_day.csv")
            fig, axes = plt.subplots(2,2,figsize=(12,8),sharey=True)
            for ax,code in zip(axes.flat,airports):
                data=by_airport_day.loc[by_airport_day.Origin.eq(code)]
                for match,color,label in [(False,COLORS[0],"Other dates"),(True,LAUNCH_COLOR,"Launch NET dates")]:
                    group=data.loc[data.launch_net_date.eq(match)]
                    ax.scatter(group.date.dt.day,group.mean_arrival_delay,c=color,s=42,label=label,zorder=3)
                ax.set(title=code,xlabel="Day of month",ylabel="Daily mean arrival delay (min)",xlim=(0,32))
                ax.axhline(0,color="#718096",lw=.8)
            axes[0,0].legend(fontsize=9,loc="upper left")
            figures.save(fig,"launch_date_airport_comparison","Each dot = one departure-airport day, using completed, non-diverted flights with delay observations.\nNET-date overlap does not establish exposure to closures or causation; no adjusted impact estimate is shown.")

        routes = departures.groupby(["Origin","Dest"]).agg(delay_observations=("arrival_delay","count"),
            mean_arrival_delay=("arrival_delay","mean"),median_arrival_delay=("arrival_delay","median"))
        routes.to_csv(tables/"route_delay_summary.csv")
        top = routes.loc[routes.delay_observations>=100].sort_values("mean_arrival_delay",ascending=False).head(12).iloc[::-1]
        if len(top):
            fig, ax = plt.subplots(figsize=(12,7))
            ax.barh([f"{a} → {b}" for a,b in top.index],top.mean_arrival_delay,color=COLORS[0])
            for i,row in enumerate(top.itertuples()): ax.text(row.mean_arrival_delay+.5,i,f"n={row.delay_observations:,}",va="center",fontsize=9)
            ax.set(title="Routes with the largest observed mean delays",xlabel="Mean arrival delay (minutes)",xlim=(0,top.mean_arrival_delay.max()*1.27))
            figures.save(fig,"route_delays","Top 12 directional routes departing project airports, limited to ≥100 reported arrival delays in the month.\nCompleted, non-diverted BTS flights only; rankings reflect route mix and many possible causes.")

    weather = read_table(files,"weather_observations",["station","observed_utc","sknt","gust","vsby","tmpf"])
    if weather is not None:
        weather["date"] = pd.to_datetime(weather.observed_utc,utc=True).dt.tz_convert("America/Los_Angeles").dt.tz_localize(None).dt.normalize()
        weather = weather.loc[weather.date.isin(days) & weather.station.isin(airports)]
        wd = weather.groupby(["station","date"]).agg(observations=("observed_utc","size"),
            wind_knots_max=("sknt","max"),visibility_miles_min=("vsby","min"),temp_f_mean=("tmpf","mean")).reset_index()
        wd.to_csv(tables/"weather_daily.csv",index=False)
        summary["weather"]={"observations":len(weather),"station_days":len(wd),"stations":sorted(weather.station.unique().tolist())}
        fig, axes = plt.subplots(2,1,figsize=(12,7.3),sharex=True)
        for code,color in zip(airports,COLORS):
            data=wd.loc[wd.station.eq(code)].set_index("date").reindex(days)
            axes[0].plot(data.index,data.wind_knots_max,lw=1.7,color=color,label=code)
            axes[1].plot(data.index,data.visibility_miles_min,lw=1.7,color=color)
        axes[0].set(title="Airport weather during the study month",ylabel="Daily max sustained wind (knots)")
        axes[1].set(ylabel="Daily minimum visibility (miles)",ylim=(0,None))
        axes[0].legend(ncol=4,loc="upper left")
        for ax in axes: date_axis(ax,days)
        figures.save(fig,"airport_weather","Daily summaries of available routine IEM/METAR observations at project airports.\nReported visibility is often capped; surface observations do not describe the entire flight route.")
        if flights is not None:
            merged=by_airport_day.merge(wd,left_on=["Origin","date"],right_on=["station","date"],how="inner")
            merged.to_csv(tables/"weather_delay_pairs.csv",index=False)
            fig,ax=plt.subplots(figsize=(10,6))
            for code,color in zip(airports,COLORS):
                data=merged.loc[merged.Origin.eq(code)]
                ax.scatter(data.wind_knots_max,data.mean_arrival_delay,color=color,s=35,alpha=.75,label=code)
            ax.set(title="Weather is a possible comparison variable",xlabel="Daily maximum sustained wind at origin (knots)",ylabel="Daily mean arrival delay (minutes)")
            ax.legend(ncol=4)
            figures.save(fig,"weather_delay_association","One dot per departure-airport day; completed, non-diverted flights with delays.\nExploratory association only: routes, destination weather, demand and weekday are not controlled.")
    else: notes.append("No committed cleaned weather observations were available; weather plots omitted.")

    fuel=read_table(files,"fuel_prices")
    if fuel is not None:
        fuel["date"]=pd.to_datetime(fuel.date)
        fuel=fuel.loc[fuel.date.isin(days)].sort_values("date")
        fuel.to_csv(tables/"fuel_prices.csv",index=False)
        valid=fuel.dropna(subset=["jet_fuel_spot_usd_per_us_gallon"])
        if len(valid):
            first,last=valid.iloc[0],valid.iloc[-1]
            change=(last.jet_fuel_spot_usd_per_us_gallon/first.jet_fuel_spot_usd_per_us_gallon-1)*100
            summary["fuel"]={"published_prices":len(valid),"first_date":first.date,"last_date":last.date,
                "first_usd_per_gallon":float(first.jet_fuel_spot_usd_per_us_gallon),"last_usd_per_gallon":float(last.jet_fuel_spot_usd_per_us_gallon),
                "change_between_first_last_published_percent":float(change)}
            fig,ax=plt.subplots(figsize=(12,5.7))
            ax.scatter(valid.date,valid.jet_fuel_spot_usd_per_us_gallon,s=48,color=COLORS[2],zorder=3)
            ax.set(title="Published jet-fuel spot prices",ylabel="US Gulf Coast jet fuel (USD / gallon)")
            for row,offset in [(first,(12,14)),(last,(-80,12))]:
                ax.annotate(f"${row.jet_fuel_spot_usd_per_us_gallon:.3f}",xy=(row.date,row.jet_fuel_spot_usd_per_us_gallon),xytext=offset,textcoords="offset points")
            ax.text(.04,.9,f"First to last published price: {change:+.1f}%",transform=ax.transAxes,fontsize=12)
            date_axis(ax,days)
            figures.save(fig,"fuel_spot_prices","EIA published price dates only; no weekend or holiday values imputed and no connecting interpolation.\nUS Gulf Coast spot benchmark, not airline purchase prices, fuel burn, or launch-attributable costs.")
    else: notes.append("No committed cleaned fuel prices were available; fuel plot omitted.")


def sherlock_eda(files, report, days, airports, figures, tables, summary, notes, event_counts, excluded_days=()):
    """Summarize national Sherlock footer row counts, header airport matches, and optional EV counts."""
    excluded_dates=pd.DatetimeIndex([day for day in days if day.day in set(excluded_days)])
    summary["excluded_sherlock_fileset_dates"]=[day.date().isoformat() for day in excluded_dates]
    if len(excluded_dates):
        notes.append("Sherlock fileset dates excluded from EDA: "+", ".join(day.date().isoformat() for day in excluded_dates)+". The dates remain visible as gaps; other data sources retain those dates.")
    sherlock=[item for key,item in files.items() if key.startswith("sherlock/")]
    if not sherlock:
        notes.append("No cleaned Sherlock outputs available here. Run this script locally to add Sherlock graphs.")
        return
    rows=[]; header_rows=[]; aircraft=Counter();events=Counter();excluded_files=0
    aliases={code:code for code in airports};aliases.update({"K"+code:code for code in airports})
    for item in sherlock:
        match=re.match(r"sherlock/(\d{8})/(RD|IFF|EV)/",item["id"])
        if not match:
            notes.append("Sherlock date cannot be resolved from manifest ID: "+item["id"]);continue
        day,product=match.groups();date=pd.Timestamp(day)
        if date not in days: continue
        if date in excluded_dates:
            excluded_files+=1
            continue
        rows.append(dict(date=date,product=product,kind=item["kind"],rows=item["output_rows"],file=item["resolved_path"]))
        if item["kind"]=="flight_headers":
            print("Summarizing Sherlock headers:",day,flush=True)
            path=item["resolved_path"]
            present=set(pq.ParquetFile(path).schema_arrow.names)
            wanted=["origin","destination","estimated_origin","estimated_destination","aircraft_type"]
            cols=[c for c in wanted if c in present]
            counts=Counter(all_headers=0,listed_project_airport_headers=0,estimated_only_headers=0)
            for batch in pq.ParquetFile(path).iter_batches(batch_size=100_000,columns=cols):
                frame=batch.to_pandas()
                def norm(col):
                    """Strip, uppercase, and map K-prefixed ICAO aliases to IATA airport codes."""
                    return frame[col].astype("string").str.strip().str.upper().replace(aliases) if col in frame else pd.Series(pd.NA,index=frame.index,dtype="string")
                origin,dest=norm("origin"),norm("destination")
                listed=origin.isin(airports)|dest.isin(airports)
                estimated=norm("estimated_origin").isin(airports)|norm("estimated_destination").isin(airports)
                counts["listed_project_airport_headers"]+=int(listed.sum())
                counts["estimated_only_headers"]+=int((estimated & ~listed).sum())
                counts["all_headers"]+=len(frame)
                if "aircraft_type" in frame:
                    aircraft.update(frame.loc[listed,"aircraft_type"].fillna("Unknown").value_counts().to_dict())
            header_rows.append(dict(date=date,**counts))
        elif event_counts and item["kind"]=="ev_records":
            print("Counting EV types:",day,flush=True)
            for batch in pq.ParquetFile(item["resolved_path"]).iter_batches(batch_size=100_000,columns=["EvType"]):
                events.update(batch.to_pandas().EvType.fillna("Unknown").value_counts().to_dict())
    counts=pd.DataFrame(rows)
    if counts.empty:
        notes.append("No Sherlock files remain after the date selection; Sherlock plots omitted.")
        return
    counts.to_csv(tables/"sherlock_file_row_counts.csv",index=False)
    daily_counts=counts.groupby(["date","kind"]).rows.sum().unstack("kind").reindex(days).rename_axis("date")
    daily_counts["excluded_from_sherlock_eda"]=daily_counts.index.isin(excluded_dates)
    daily_counts.to_csv(tables/"sherlock_daily_record_counts.csv")
    summary["sherlock"]={"available_cleaned_files":len(rows),"rows_by_kind":counts.groupby("kind").rows.sum().astype(int).to_dict(),
        "available_fileset_days":int(counts.date.nunique()),"excluded_available_files":excluded_files,
        "dates_without_available_records_by_kind":{kind:[day.date().isoformat() for day in days if day not in set(group.date)] for kind,group in counts.groupby("kind")},
        "date_semantics":"Source fileset date, not Pacific flight date", "track_rows_scanned":0,
        "event_rows_scanned":int(counts.loc[counts.kind.eq('ev_records'),'rows'].sum()) if event_counts else 0}
    notes.append("Sherlock totals count records across available filesets, not globally unique full flights. No whole-track scan or trajectory distance is computed.")
    fig,axes=plt.subplots(2,1,figsize=(12,7),sharex=True)
    for ax,kind,label in [(axes[0],"track_points","Track-point records"),(axes[1],"ev_records","Flight-event records")]:
        data=counts.loc[counts.kind.eq(kind)].groupby("date").rows.sum().reindex(days)
        ax.plot(days,data/1e6,lw=2,marker="o",ms=3)
        ax.set(ylabel=label+" (millions)")
        date_axis(ax,days)
        sherlock_exclusion_marks(ax,excluded_dates)
    axes[0].set_title("Available cleaned Sherlock records by fileset date")
    figures.save(fig,"sherlock_record_volume","Counts read from Parquet footers; track points were not loaded. Missing outputs are gaps, not zero traffic.\nSource fileset dates may span more than one calendar day; coverage and flight selection affect counts.")
    if header_rows:
        headers=pd.DataFrame(header_rows).groupby("date").sum().reindex(days)
        headers.to_csv(tables/"sherlock_project_headers.csv")
        fig,ax=plt.subplots(figsize=(12,5.7))
        ax.plot(days,headers.listed_project_airport_headers,lw=2,marker="o",ms=3,label="Listed origin or destination")
        ax.plot(days,headers.estimated_only_headers,lw=2,marker="o",ms=3,label="Additional estimated-only match",color=COLORS[1])
        ax.set(title="Sherlock header matches to project airports",ylabel="Flight-header records")
        sherlock_exclusion_marks(ax,excluded_dates)
        ax.legend();date_axis(ax,days)
        figures.save(fig,"sherlock_project_airports","Origin OR destination touches a project airport; each header counted once. Estimated-only records are shown separately.\nSource fileset date; records across days can describe overlapping coverage of the same physical flight.")
    if aircraft:
        top=pd.Series(aircraft).sort_values(ascending=False)
        top.rename("headers").to_csv(tables/"sherlock_aircraft_types.csv",index_label="reported_aircraft_type")
        show=top.head(12).iloc[::-1]
        fig,ax=plt.subplots(figsize=(12,7))
        ax.barh(show.index,show,color=COLORS[0]);ax.set(title="Reported aircraft types in project-airport headers",xlabel="Header records")
        figures.save(fig,"sherlock_aircraft_types","Listed project-airport matches only; source aircraft-type labels are not independently validated.\nTop 12 labels; counts describe available header records, not globally deduplicated aircraft or flights.")
    if events:
        series=pd.Series(events).sort_values(ascending=False)
        series.rename("event_records").to_csv(tables/"sherlock_event_types.csv",index_label="EvType")
        show=series.head(15).iloc[::-1]
        fig,ax=plt.subplots(figsize=(12,7))
        ax.barh(show.index,show,color=COLORS[2]);ax.set(title="Most frequent Sherlock flight-event labels",xlabel="Event records")
        figures.save(fig,"sherlock_event_types","All available cleaned EV records; multiple computed events can belong to the same flight.\nRaw event labels are preserved; no absolute tEv interpretation or event altitude conversion is inferred.")


def make_report(out, summary, notes, figures):
    """Write descriptive REPORT.md and self-contained report.html summarizing tables and figures."""
    findings=[]
    if "sherlock_routes" in summary:
        data=summary["sherlock_routes"]
        findings.extend([f"{data['track_bearing_scoped_ids']:,} Sherlock scoped IDs have exported track positions across {data['available_fileset_days']} source days.",
            f"{data['track_rows_represented']:,} track records are represented; {data['cache_files_reused']} source summaries were reused from cache.",
            "These are route-cohort descriptions. Analysis grouped by verified launch restriction windows remains pending historical boundaries and active times."])
    if "flights" in summary:
        f=summary["flights"]
        findings.extend([f"{f['records']:,} BTS flight records; {f['arrival_delay_observations']:,} completed, non-diverted flights with arrival delays.",
            f"Median arrival delay: {f['median_arrival_delay_min']:.1f} min; mean: {f['mean_arrival_delay_min']:.1f} min; 95th percentile: {f['p95_arrival_delay_min']:.1f} min.",
            f"{f['arrival_at_least_15_min_late_percent']:.1f}% of flights with valid arrival delays were at least 15 min late; {f['cancelled_percent']:.2f}% of records with known status were cancelled.",
            f"Largest daily mean arrival delay: {f['highest_daily_mean_date']:%b %d}, {f['highest_daily_mean_min']:.1f} min."])
        findings.append(f"The largest reported arrival delay is {f['max_arrival_delay_min']:,.0f} min. Extreme records are retained and exported for review rather than automatically deleted.")
    if "fuel" in summary:
        f=summary["fuel"]
        findings.append(f"The Gulf Coast jet-fuel spot benchmark moved from ${f['first_usd_per_gallon']:.3f} to ${f['last_usd_per_gallon']:.3f}/gallon ({f['change_between_first_last_published_percent']:+.1f}%) across {f['published_prices']} published dates.")
    if "launch_date_comparison" in summary:
        c=summary["launch_date_comparison"]
        if "True" in c and "False" in c:
            findings.append(f"Unadjusted flight-level mean arrival delay: {c['True']['mean_arrival_delay']:.2f} min on launch NET dates versus {c['False']['mean_arrival_delay']:.2f} min on other dates. This comparison does not establish a launch effect.")
    title=f"Space launch project — {summary['month']} exploratory analysis"
    md=["# "+title,"",*['- '+f for f in findings],"","## Interpretation and coverage","",
        "These figures describe available data. They do not estimate causal launch impacts, additional flown distance, fuel burn, or launch-attributable cost.","",*['- '+n for n in notes],"","## Figures",""]
    for item in figures.items:
        md.extend([f"### {item['title']}","",f"![{item['title']}]({item['file']})","",item['caption'].replace('\n',' '),""])
    (out/"REPORT.md").write_text("\n".join(md))
    cards=[]
    for item in figures.items:
        cards.append(f"<section><h2>{html.escape(item['title'])}</h2><img src='{item['file']}' alt='{html.escape(item['title'])}'><p>{html.escape(item['caption'])}</p></section>")
    markup="""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Space launch EDA</title><style>
body{font:17px/1.6 system-ui,sans-serif;color:#203248;background:#eef2f6;margin:0}main{max-width:1120px;margin:32px auto;padding:28px;background:white;border-radius:16px}h1{font-size:30px;line-height:1.3}h2{font-size:22px}section{border-top:1px solid #dce2e8;margin-top:30px;padding-top:12px}img{width:100%;height:auto}li{margin:8px 0}p{white-space:pre-line;color:#475569}.tag{color:#2262a5;font-weight:600}@media(max-width:700px){main{padding:18px;margin:8px}}
</style></head><body><main><p class="tag">DESCRIPTIVE EDA · CLEANED PARQUET DATA</p>"""
    markup+=f"<h1>{html.escape(title)}</h1><ul>"+"".join("<li>"+html.escape(f)+"</li>" for f in findings)+"</ul>"
    markup+="<h2>Interpretation and coverage</h2><p>These figures describe available records. They do not establish launch impacts, rerouting distance or costs.</p><ul>"+"".join("<li>"+html.escape(n)+"</li>" for n in notes)+"</ul>"
    markup+="".join(cards)+"</main></body></html>"
    (out/"report.html").write_text(markup)


def gap_note(gap):
    """Format a coverage-gap record into a plain-language limitation note for the EDA report."""
    source=gap.get("source","Unknown source")
    if source=="sherlock":
        return f"Sherlock {gap.get('job','')}: {gap.get('details','coverage unavailable')}. This is a coverage gap, not zero activity."
    details=gap.get("details",{})
    if isinstance(details,dict):
        missing=[f"{m.get('month')} ({m.get('role','study')}): {m.get('status')}"
                 for m in details.get("months",[]) if m.get("status")!="complete"]
        if missing:
            suffix=" The missing August boundary can affect July 31 Pacific departure-date coverage." if source=="flights" and any(m.get("month")=="2026-08" for m in details.get("months",[]) if m.get("status")!="complete") else ""
            return f"{source.capitalize()} coverage: "+"; ".join(missing)+"."+suffix
        return f"{source.capitalize()} coverage: {details.get('status','incomplete')}."
    return f"{source.capitalize()} coverage: {details}."


def main(argv=None):
    """Validate CLI inputs and orchestrate non-Sherlock, route-cohort, or national Sherlock EDA."""
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month",default="2026-07")
    parser.add_argument("--cleaned",type=Path,help="Folder containing cleaning_report.json; default cleaned/MONTH")
    parser.add_argument("--out",type=Path,help="New output folder; default eda/MONTH/run_TIMESTAMP")
    parser.add_argument("--airports",nargs="+",default=["LAX","SAN","SEA","SFO"])
    parser.add_argument("--event-counts",action="store_true",help="Also scan EvType only, in bounded batches; default no event-row scan")
    parser.add_argument("--route-report",type=Path,help="route_filter_report.json or its folder; analyze exported filtered positions instead of national Sherlock metadata")
    parser.add_argument("--track-cache",type=Path,help="Default eda_cache/MONTH/route_tracks; completed per-file track summaries are reusable")
    parser.add_argument("--track-view-km",type=float,help="Local map extent in each direction; default three circle radii")
    parser.add_argument("--track-grid-km",type=float,default=10)
    parser.add_argument("--track-batch-rows",type=int,default=100000)
    parser.add_argument("--track-threads",type=int,default=4)
    parser.add_argument("--refresh-track-cache",action="store_true")
    parser.add_argument("--exclude-sherlock-days",nargs="+",type=int,default=[],
        help="Exclude these fileset days from Sherlock EDA only, keeping labeled gaps; other data sources are unaffected")
    args=parser.parse_args(argv)
    if not re.fullmatch(r"\d{4}-\d{2}",args.month): parser.error("--month must be YYYY-MM")
    days=month_days(args.month)
    if any(day<1 or day>len(days) for day in args.exclude_sherlock_days):
        parser.error("--exclude-sherlock-days contains a day outside the selected month")
    root=(args.cleaned or Path("cleaned")/args.month).resolve()
    report_path=root/"cleaning_report.json"
    if args.route_report:
        args.route_report=args.route_report.resolve()
        if args.route_report.is_dir(): args.route_report=args.route_report/"route_filter_report.json"
        if not args.route_report.is_file(): parser.error(f"Route export report not found: {args.route_report}")
        if not 1<=args.track_batch_rows<=1000000 or args.track_threads<1: parser.error("Use positive track threads and batch rows between 1 and 1000000")
    if not report_path.is_file() and not args.route_report: parser.error(f"Not found: {report_path}. Run clean_data.py first or pass --cleaned.")
    report=json.loads(report_path.read_text()) if report_path.is_file() else {"month":args.month,"files":{},"status":"unavailable"}
    if report.get("month")!=args.month: parser.error("Cleaning report month differs from --month")
    source_airports=report.get("source_reports",{}).get("non_sherlock",{}).get("airports")
    airports=sorted(set(a.upper() for a in args.airports))
    if len(airports)!=4: parser.error("This figure layout requires four project airports")
    if source_airports and airports!=sorted(source_airports): parser.error("--airports must match the cleaned collection's airport list")
    out=(args.out or Path("eda")/args.month/("run_"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ"))).resolve()
    if out==root or root in out.parents: parser.error("Write EDA outside the cleaned data folder")
    if args.route_report and (out==args.route_report.parent or args.route_report.parent in out.parents):
        parser.error("Write EDA outside the route-export input folder")
    if out.exists() and any(out.iterdir()): parser.error(f"Output folder is not empty: {out}; choose a new --out")
    inventory_report=report if not args.route_report else {**report,"files":{key:item for key,item in report.get("files",{}).items() if key.startswith("non_sherlock/")}}
    files,issues=inventory(root,inventory_report)
    if not files and not args.route_report: parser.error("No validated completed cleaned files available")
    out.mkdir(parents=True,exist_ok=True);tables=out/"tables";tables.mkdir()
    style();figures=Figures(out,args.month)
    notes=["BTS reporting-carrier data covers flights touching project airports, not all aviation traffic.",
        "BTS charts assign a flight to its scheduled departure date in Pacific time, including flights arriving from elsewhere.",
        "Launch markers use completed-attempt NET dates; verified actual launch times and historical airspace closure geometries are unavailable.",
        "Route mix, carrier mix, weekday, weather and network disruption can explain differences. No causal model is fitted."]
    if not report.get("status","").startswith("cleaning_complete"):
        notes.append("Cleaning is incomplete; EDA includes only committed outputs available when the report was read.")
    notes.extend(issues)
    for gap in report.get("coverage_gaps",[]):
        notes.append(gap_note(gap))
    summary={"eda_version":VERSION,"month":args.month,"airports":airports,"created_utc":datetime.now(timezone.utc),
        "cleaning_status":report.get("status"),"cleaned_files_used":len(files),"coverage_gaps":report.get("coverage_gaps",[])}
    write_json(out/"input_manifest.json",dict(cleaning_report=str(report_path) if report_path.is_file() else None,files=files,route_report=args.route_report))
    if files:
        non_sherlock_eda(files,report,days,airports,figures,tables,summary,notes,include_net_comparisons=not bool(args.route_report))
    if args.route_report:
        import eda_routes
        eda_routes.pa.set_cpu_count(args.track_threads); eda_routes.pa.set_io_thread_count(min(args.track_threads,4))
        summary["excluded_sherlock_fileset_dates"]=[d.date().isoformat() for d in days if d.day in args.exclude_sherlock_days]
        eda_routes.run(args.route_report,args.month,days,figures,tables,summary,notes,
            cache_root=args.track_cache or Path("eda_cache")/args.month/"route_tracks",
            batch_rows=args.track_batch_rows,view_km=args.track_view_km,grid_km=args.track_grid_km,
            excluded_days=args.exclude_sherlock_days,refresh=args.refresh_track_cache,event_counts=args.event_counts,
            airports=read_table(files,"airports",["iata","lat","lon"]))
        notes.append("Whole-day launch NET comparisons are omitted in route mode. NET markers on separate BTS context charts are not restriction-window exposure labels.")
    else:
        sherlock_eda(files,report,days,airports,figures,tables,summary,notes,args.event_counts,args.exclude_sherlock_days)
    summary["figures"]=figures.items;summary["notes"]=notes
    write_json(out/"eda_summary.json",summary)
    make_report(out,summary,notes,figures)
    print(f"\nEDA output: {out}\nGraphs: {len(figures.items)}\nOpen report.html to view all figures.")
    if issues or not report.get("status","").startswith("cleaning_complete"):
        print("Cleaning outputs are incomplete; see eda_summary.json for exclusions.")
    return 0


if __name__=="__main__":
    try: sys.exit(main())
    except (ValueError,KeyError,OSError) as exc:
        print("EDA error:",exc,file=sys.stderr);sys.exit(2)
