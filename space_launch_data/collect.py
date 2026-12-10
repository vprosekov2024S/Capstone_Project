#!/usr/bin/env python3
"""Public-data collection for Vandenberg aviation impact research. Python 3.10+."""
import argparse
import calendar
import csv
import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import sys
import time
import zipfile
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlparse
from urllib.request import Request, urlopen

import pandas as pd

PACIFIC = "America/Los_Angeles"
LL = "https://ll.thespacedevs.com/2.3.0/"
BTS = "https://transtats.bts.gov/PREZIP/"
IEM = "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py"
# Explicit identifiers verified against the provider's HI_ASOS station inventory:
# https://mesonet.agron.iastate.edu/geojson/network/HI_ASOS.geojson
# Do not infer station IDs by blindly adding/removing an ICAO prefix.
IEM_STATION_IDS = {"HNL": "PHNL", "OGG": "PHOG", "KOA": "PHKO", "LIH": "PHLI", "ITO": "PHTO"}
EIA = "https://api.eia.gov/v2/petroleum/pri/spt/data/"
EIA_XLS = "https://www.eia.gov/dnav/pet/hist_xls/EER_EPJK_PF4_RGC_DPGd.xls"
FUEL_SERIES = "EER_EPJK_PF4_RGC_DPG"
AIRPORTS = "https://raw.githubusercontent.com/mborsetti/airportsdata/main/airportsdata/airports.csv"
REGISTRY = "https://registry.faa.gov/database/ReleasableAircraft.zip"
CORE = ["FlightDate", "Reporting_Airline", "Flight_Number_Reporting_Airline",
        "Origin", "Dest", "CRSDepTime", "Cancelled", "Diverted", "AirTime",
        "ActualElapsedTime", "CRSElapsedTime", "DepDelay", "ArrDelay", "TaxiOut"]
NUMERIC = ["AirTime", "ActualElapsedTime", "CRSElapsedTime", "DepDelay", "ArrDelay",
           "DepDelayMinutes", "ArrDelayMinutes", "TaxiOut", "TaxiIn", "Distance",
           "Cancelled", "Diverted", "CarrierDelay", "WeatherDelay", "NASDelay",
           "SecurityDelay", "LateAircraftDelay"]
LAUNCH_COLS = ["launch_id", "name", "status_id", "status", "completed_attempt",
               "net_utc", "net_pacific_date", "window_start_utc", "window_end_utc",
               "actual_launch_utc_verified", "net_precision", "location", "pad",
               "rocket", "provider", "source_url", "last_updated"]


def write_json(path, obj):
    """Atomically write obj as formatted JSON to path via a .tmp temporary file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, default=str), encoding="utf-8")
    tmp.replace(path)


def write_csv(path, frame):
    """Atomically write a pandas DataFrame to CSV at path via a .tmp temporary file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    frame.to_csv(tmp, index=False)
    tmp.replace(path)


def digest(path):
    """Compute the streaming SHA-256 hex digest of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


class SourceError(RuntimeError):
    """Raised when a required external source fetch or payload validation fails."""
    pass


class BTSUnavailable(SourceError):
    """Raised when the Bureau of Transportation Statistics archive cannot be reached."""
    pass


class HTTP:
    """Cached GETs. Never logs credentials or caches EIA's echoed request object."""
    def __init__(self, root, refresh=False, timeout_seconds=180, attempts=4):
        """Initialize the cached HTTP client with root directory, refresh flag, timeout, and retry limit."""
        if not 1 <= attempts <= 4 or not 1 <= timeout_seconds <= 300:
            raise ValueError("HTTP attempts must be 1–4 and timeout seconds 1–300")
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.refresh = refresh
        self.last_call = 0
        self.records = []
        self.timeout_seconds, self.attempts = timeout_seconds, attempts

    def fetch(self, name, url, params=None, kind="text"):
        """Fetch and validate a remote resource with caching, snapshot retention, and credential-free metadata."""
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        meta_path = path.with_suffix(path.suffix + ".meta.json")
        safe_params = {k: v for k, v in (params or {}).items() if k != "api_key"}
        identity = {"url": url, "parameters": safe_params}
        # A shared cache can serve different station/airport requests. Preserve
        # the earlier response instead of overwriting it under the same name.
        if path.exists():
            try:existing_request=json.loads(meta_path.read_text()).get("request")
            except (OSError,ValueError):existing_request=None
            if existing_request!=identity:
                tag=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()[:16]
                path=path.with_name(path.stem+"_"+tag+path.suffix)
                meta_path=path.with_suffix(path.suffix+".meta.json")
                if path.exists():
                    try:version_request=json.loads(meta_path.read_text()).get("request")
                    except (OSError,ValueError):version_request=None
                    if version_request!=identity:raise SourceError("Cache identity collision; existing raw data retained")
        # Identity URL must never contain an API key. EIA keys are only in params.
        if path.exists() and meta_path.exists() and not self.refresh:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if meta.get("request") == identity and meta.get("sha256") == digest(path):
                self.records.append({**meta, "path":str(path.resolve()), "cache_used": True})
                print(f"  Cached: {name}", flush=True)
                return path
        full_url = url + (("&" if "?" in url else "?") + urlencode(params, doseq=True) if params else "")
        print(f"  Downloading: {name}", flush=True)
        for attempt in range(self.attempts):
            time.sleep(max(0, 1.1 - (time.monotonic() - self.last_call)))
            self.last_call = time.monotonic()
            tmp = path.with_suffix(path.suffix + ".part")
            try:
                req = Request(full_url, headers={"User-Agent": "VT-SpaceLaunch-Research/1.0", "Accept": "*/*"})
                with urlopen(req, timeout=self.timeout_seconds) as response, open(tmp, "wb") as f:
                    for block in iter(lambda: response.read(1024 * 1024), b""):
                        f.write(block)
                if kind == "zip":
                    if not zipfile.is_zipfile(tmp):
                        raise SourceError("Expected ZIP; provider returned a different format")
                    with zipfile.ZipFile(tmp) as z:
                        if z.testzip() is not None:
                            raise SourceError("ZIP checksum failed")
                elif kind == "xls":
                    with tmp.open("rb") as f:
                        if f.read(8) != bytes.fromhex("d0cf11e0a1b11ae1"):
                            raise SourceError("Expected an XLS workbook; provider returned a different format")
                elif kind in ("json", "eia"):
                    obj = json.loads(tmp.read_text(encoding="utf-8"))
                    if kind == "eia":
                        if "response" not in obj:
                            raise SourceError("EIA response missing data envelope")
                        # EIA echoes the requested API key. Keep only the data envelope.
                        tmp.write_text(json.dumps({"response": obj["response"]}), encoding="utf-8")
                elif kind == "csv":
                    with open(tmp, encoding="utf-8-sig") as f:
                        head = f.read(512)
                    if "<html" in head.lower() or "<!doctype" in head.lower() or "," not in head:
                        raise SourceError("Expected CSV; provider returned an error or HTML")
                if path.exists():
                    previous_hash=digest(path)
                    if previous_hash!=digest(tmp):
                        snapshots=path.parent/"snapshots";snapshots.mkdir(exist_ok=True)
                        prior=snapshots/(path.stem+"_"+previous_hash+path.suffix)
                        if not prior.exists():shutil.copy2(path,prior)
                        if meta_path.is_file() and not prior.with_suffix(prior.suffix+".meta.json").exists():
                            shutil.copy2(meta_path,prior.with_suffix(prior.suffix+".meta.json"))
                tmp.replace(path)
                meta = {"request": identity, "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
                        "path": str(path), "bytes": path.stat().st_size, "sha256": digest(path)}
                write_json(meta_path, meta)
                self.records.append({**meta, "cache_used": False})
                print(f"  Saved raw: {name} ({meta['bytes'] / 1024**2:.2f} MiB)", flush=True)
                return path
            except HTTPError as e:
                tmp.unlink(missing_ok=True)
                if e.code not in (429, 500, 502, 503, 504):
                    raise SourceError(f"HTTP {e.code} from {urlparse(url).netloc}") from None
                wait = 2 ** (attempt + 1)
                header = e.headers.get("Retry-After", "")
                if header:
                    try:
                        wait = max(wait, float(header))
                    except ValueError:
                        try:
                            wait = max(wait, (parsedate_to_datetime(header) - datetime.now(timezone.utc)).total_seconds())
                        except (ValueError, TypeError):
                            pass
                if wait > 60 or attempt == self.attempts-1:
                    raise SourceError(f"HTTP {e.code}; retry later (cached downloads are retained)") from None
                time.sleep(wait)
            except (URLError, TimeoutError, ConnectionError, OSError) as e:
                tmp.unlink(missing_ok=True)
                if attempt == self.attempts-1:
                    raise SourceError(f"Network/file error ({type(e).__name__}); rerun to resume") from None
                time.sleep(2 ** (attempt + 1))
            except (ValueError, SourceError):
                tmp.unlink(missing_ok=True)
                raise
        raise SourceError("Download retry limit reached")

    def pages(self, prefix, endpoint, params):
        """Fetch all paginated Launch Library 2 API results for endpoint and verify total item count."""
        url, query, page, records, seen = LL + endpoint, params, 0, [], set()
        expected = None
        while url:
            if url in seen or urlparse(url).netloc != urlparse(LL).netloc:
                raise SourceError("Invalid or repeated LL2 pagination link")
            seen.add(url)
            obj = json.loads(self.fetch(f"{prefix}_{page}.json", url, query, "json").read_text())
            if not isinstance(obj.get("results"), list):
                raise SourceError("LL2 result schema changed")
            expected = obj.get("count", expected)
            records.extend(obj["results"])
            url, query, page = obj.get("next"), None, page + 1
        if expected is not None and len(records) != int(expected):
            raise SourceError("LL2 result count differs from retrieved rows; refresh and retry")
        return records


def months(start, end):
    """Yield inclusive month-start and exclusive next-month-start dates covering start through end."""
    current = start.replace(day=1)
    while current <= end:
        nxt = (current.replace(day=28) + timedelta(days=4)).replace(day=1)
        yield current, nxt
        current = nxt


def launch_frame(records):
    """Normalize Launch Library 2 launch records into a deduplicated DataFrame with Pacific NET dates."""
    rows = []
    for r in records:
        status, pad = r.get("status") or {}, r.get("pad") or {}
        net = pd.to_datetime(r.get("net"), utc=True, errors="coerce")
        rows.append(dict(zip(LAUNCH_COLS, [
            r["id"], r.get("name"), status.get("id"), status.get("name"),
            status.get("id") in (3, 4, 7), r.get("net"),
            net.tz_convert(PACIFIC).date().isoformat() if pd.notna(net) else None,
            r.get("window_start"), r.get("window_end"), None,
            json.dumps(r.get("net_precision")), (pad.get("location") or {}).get("name"),
            pad.get("name"), ((r.get("rocket") or {}).get("configuration") or {}).get("full_name"),
            (r.get("launch_service_provider") or {}).get("name"), r.get("url"), r.get("last_updated")
        ])))
    return pd.DataFrame(rows, columns=LAUNCH_COLS).drop_duplicates("launch_id")


def collect_launches(http, out, start, end):
    """Fetch Vandenberg launch records from Launch Library 2 over Pacific-bounded dates and save launches.csv."""
    locs = http.pages("locations", "locations/", {"search": "Vandenberg", "limit": 100, "format": "json"})
    ids = [str(r["id"]) for r in locs if "vandenberg" in r.get("name", "").lower()]
    if not ids:
        raise SourceError("Vandenberg location not found")
    # Pacific midnight boundaries expressed in UTC, with no date truncation.
    a = pd.Timestamp(start, tz=PACIFIC).tz_convert("UTC").isoformat()
    b = pd.Timestamp(end + timedelta(days=1), tz=PACIFIC).tz_convert("UTC").isoformat()
    records = http.pages("launches", "launches/", {"location__ids": ",".join(ids),
        "net__gte": a, "net__lt": b, "limit": 100, "ordering": "net", "format": "json"})
    frame = launch_frame(records)
    write_csv(out / "launches.csv", frame)
    return frame


def load_airports(http, out):
    """Fetch airport metadata CSV, save deduplicated airports.csv, and return an IATA-to-timezone map."""
    path = http.fetch("airports.csv", AIRPORTS, kind="csv")
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    if not {"iata", "tz", "icao", "lat", "lon"}.issubset(frame.columns):
        raise SourceError("Airport metadata schema changed")
    frame = frame[frame.iata.ne("")].drop_duplicates("iata")
    write_csv(out / "airports.csv", frame)
    return frame.set_index("iata")["tz"].to_dict()


def scheduled_utc(frame, tzmap):
    """Convert BTS FlightDate and origin local CRSDepTime into UTC timestamps using origin airport timezones."""
    clock = pd.to_numeric(frame["CRSDepTime"], errors="coerce")
    valid = clock.eq(2400) | ((clock >= 0) & (clock < 2400) & clock.mod(100).lt(60))
    mins = ((clock // 100) * 60 + clock.mod(100)).where(valid & clock.mod(1).eq(0))
    naive = pd.to_datetime(frame["FlightDate"], errors="coerce").dt.normalize() + pd.to_timedelta(mins, unit="m")
    result = pd.Series(pd.NaT, index=frame.index, dtype="datetime64[ns, UTC]")
    zones = frame["Origin"].map(tzmap)
    for tz, indices in zones.dropna().groupby(zones.dropna()).groups.items():
        # Ambiguous/nonexistent wall times remain missing, never silently shifted.
        result.loc[indices] = naive.loc[indices].dt.tz_localize(tz, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
    return result


def normalize_flights(frame, tzmap):
    """Validate BTS columns, derive UTC/Pacific timestamps and flight keys, and rename airport-pair distance."""
    frame = frame.copy()
    missing = set(CORE) - set(frame.columns)
    if missing:
        raise SourceError("Missing BTS columns: " + ", ".join(sorted(missing)))
    for col in NUMERIC:
        if col in frame:
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
    scheduled = scheduled_utc(frame, tzmap)
    frame["scheduled_departure_utc"] = scheduled
    frame["scheduled_departure_pacific_date"] = scheduled.dt.tz_convert(PACIFIC).dt.strftime("%Y-%m-%d")
    frame["scheduled_departure_pacific_hour"] = scheduled.dt.tz_convert(PACIFIC).dt.hour
    frame["departure_time_unresolved"] = scheduled.isna()
    frame["actual_departure_utc_derived"] = scheduled + pd.to_timedelta(frame.DepDelay, unit="m")
    frame["wheels_off_utc_derived"] = frame.actual_departure_utc_derived + pd.to_timedelta(frame.TaxiOut, unit="m")
    frame["wheels_on_utc_derived"] = frame.wheels_off_utc_derived + pd.to_timedelta(frame.AirTime, unit="m")
    frame["actual_arrival_utc_derived"] = frame.actual_departure_utc_derived + pd.to_timedelta(frame.ActualElapsedTime, unit="m")
    frame["completed_nondiverted"] = frame.Cancelled.eq(0) & frame.Diverted.eq(0)
    for c in ["actual_departure_utc_derived", "wheels_off_utc_derived", "wheels_on_utc_derived", "actual_arrival_utc_derived"]:
        frame.loc[~frame.completed_nondiverted, c] = pd.NaT
    # Identity includes schedule so repeated flight numbers on a day remain distinct.
    keycols = ["FlightDate", "Reporting_Airline", "Flight_Number_Reporting_Airline", "Origin", "Dest", "CRSDepTime"]
    frame["flight_key"] = frame[keycols].fillna("").astype(str).agg("|".join, axis=1)
    frame["elapsed_minus_schedule_min"] = (frame.ActualElapsedTime - frame.CRSElapsedTime).where(frame.completed_nondiverted)
    # BTS Distance is airport-pair distance, not flown trajectory length.
    return frame.rename(columns={"Distance": "airport_pair_distance_miles"})


def get_bts_zip(http, year, month):
    """Download a monthly BTS reporting-carrier ZIP archive, trying historical filename variants on 404."""
    # Historical BTS names include both spellings. Only try an alternative on 404.
    names = [f"On_Time_Reporting_Carrier_On_Time_Performance_1987_present_{year}_{month}.zip",
             f"On_Time_Reporting_Carrier_On_Time_Performance_(1987_present)_{year}_{month}.zip"]
    for name in names:
        try:
            return http.fetch(f"bts/{year}_{month:02d}.zip", BTS + name, kind="zip")
        except SourceError as e:
            if "HTTP 404" not in str(e):
                raise
    raise BTSUnavailable(f"BTS {year}-{month:02d} not found; may be unpublished. Check PREZIP or use --bts-local-dir")


def collect_flights(http, out, start, end, airports, tzmap, local_dir=None):
    """Collect and normalize BTS reporting-carrier flights touching target airports across study and buffer months."""
    # Buffer handles origin-local dates on either side of Pacific dates.
    a, b = start - timedelta(days=1), end + timedelta(days=1)
    partial = out / "flights.csv.part"
    header_written, statuses, output_columns = False, [], None
    with open(partial, "w", encoding="utf-8", newline="") as target:
        for month, _ in months(a, b):
            stamp = month.strftime("%Y-%m")
            role = "study" if start.replace(day=1) <= month <= end.replace(day=1) else "boundary"
            print(f"  BTS {stamp} ({role} month)", flush=True)
            month_tmp = out / f"bts_{stamp}.csv.part"
            month_header = False
            try:
                candidates = sorted(Path(local_dir).glob(f"*_{month.year}_{month.month}.zip")) if local_dir else []
                if len(candidates) > 1:
                    raise SourceError("Multiple local ZIPs for one month; keep only one reporting-carrier file")
                path = candidates[0] if candidates else get_bts_zip(http, month.year, month.month)
                if candidates:
                    http.records.append({"source": "user supplied BTS ZIP", "path": str(path.resolve()), "sha256": digest(path)})
                retained, raw_rows, selected_rows = 0, 0, 0
                with zipfile.ZipFile(path) as z:
                    members = [n for n in z.namelist() if n.lower().endswith(".csv")]
                    if len(members) != 1:
                        raise SourceError("Expected exactly one reporting-carrier CSV in ZIP")
                    with z.open(members[0]) as f:
                        for chunk in pd.read_csv(f, dtype=str, chunksize=75000, low_memory=False):
                            chunk.columns = chunk.columns.str.strip()
                            chunk = chunk.loc[:, ~chunk.columns.str.startswith("Unnamed")]
                            if not {"Origin", "Dest", "FlightDate"}.issubset(chunk.columns):
                                raise SourceError("Not a BTS reporting-carrier CSV")
                            raw_rows += len(chunk)
                            chunk = chunk[chunk.Origin.isin(airports) | chunk.Dest.isin(airports)].copy()
                            dates = pd.to_datetime(chunk.FlightDate, errors="coerce").dt.date
                            chunk = chunk[dates.between(a, b)].copy()
                            selected_rows += len(chunk)
                            if chunk.empty:
                                continue
                            chunk = normalize_flights(chunk, tzmap)
                            pac_dates = chunk.scheduled_departure_pacific_date
                            # Keep unresolved records to measure missingness; panel excludes them.
                            chunk = chunk[pac_dates.between(start.isoformat(), end.isoformat()) | pac_dates.isna()]
                            if chunk.empty:
                                continue
                            if output_columns is None:
                                output_columns = list(chunk.columns)
                            if set(chunk.columns) != set(output_columns):
                                raise SourceError("BTS columns changed between files; inspect before combining")
                            chunk = chunk[output_columns]
                            chunk.to_csv(month_tmp, mode="a", index=False, header=not month_header)
                            month_header = True
                            retained += len(chunk)
                # Commit a month only after every chunk parsed successfully.
                if month_header:
                    with open(month_tmp, encoding="utf-8", newline="") as staged:
                        if header_written:
                            next(staged)
                        for block in iter(lambda: staged.read(1024 * 1024), ""):
                            target.write(block)
                    header_written = True
                month_tmp.unlink(missing_ok=True)
                statuses.append({"month": stamp, "role": role, "status": "complete", "raw_rows": raw_rows,
                                 "airport_rows_in_buffer": selected_rows, "retained_rows": retained})
                print(f"  BTS {stamp}: retained {retained:,} flights for the study dates", flush=True)
            except (SourceError, ValueError, zipfile.BadZipFile, OSError, EOFError) as e:
                month_tmp.unlink(missing_ok=True)
                status = "unavailable" if isinstance(e, BTSUnavailable) else "failed"
                statuses.append({"month": stamp, "role": role, "status": status, "error": str(e)})
                print(f"  Coverage gap: {stamp} ({role} month): {e}", flush=True)
    write_csv(out / "bts_month_coverage.csv", pd.DataFrame(statuses))
    if header_written:
        partial.replace(out / "flights.csv")
    else:
        partial.unlink(missing_ok=True)
        raise SourceError("No flight records retrieved")
    return statuses


def collect_weather(http, out, start, end, stations):
    """Download routine IEM/ASOS hourly weather observations for stations and aggregate daily summaries."""
    pieces, coverage = [], []
    provider_ids={station:IEM_STATION_IDS.get(station,station) for station in stations}
    if len(set(provider_ids.values()))!=len(provider_ids):
        raise SourceError("Ambiguous airport to IEM station mapping")
    airport_ids={v:k for k,v in provider_ids.items()}
    # One daily routine series per station; no over-weighting SPECI observations.
    for month, nxt in months(start, end):
        a, b = max(month, start), min(nxt, end + timedelta(days=1))
        params = {"station": list(provider_ids.values()), "data": "all", "tz": "Etc/UTC", "format": "onlycomma",
                  "sts": pd.Timestamp(a, tz=PACIFIC).tz_convert("UTC").isoformat(),
                  "ets": pd.Timestamp(b, tz=PACIFIC).tz_convert("UTC").isoformat(),
                  "missing": "M", "trace": "T", "latlon": "yes", "elev": "yes", "report_type": 3}
        try:
            path = http.fetch(f"weather/{a}_{b}.csv", IEM, params, "csv")
            frame = pd.read_csv(path, dtype=str, comment="#")
            if not {"station", "valid"}.issubset(frame.columns):
                raise SourceError("Weather schema missing station/valid")
            frame["provider_station"]=frame.station
            if not frame.provider_station.isin(airport_ids).all():
                raise SourceError("Unexpected IEM station in response; raw data retained")
            frame["station"]=frame.provider_station.map(airport_ids)
            frame["requested_airport"]=frame.station
            frame["observed_utc"] = pd.to_datetime(frame.valid, utc=True, errors="coerce")
            frame["pacific_date"] = frame.observed_utc.dt.tz_convert(PACIFIC).dt.strftime("%Y-%m-%d")
            frame = frame[frame.pacific_date.between(start.isoformat(), end.isoformat())]
            pieces.append(frame)
            coverage.append({"start": str(a), "end_exclusive": str(b), "status": "complete", "rows": len(frame)})
        except (SourceError, ValueError) as e:
            coverage.append({"start": str(a), "end_exclusive": str(b), "status": "failed", "error": str(e)})
    write_csv(out / "weather_month_coverage.csv", pd.DataFrame(coverage))
    if not pieces:
        raise SourceError("No weather data retrieved")
    weather = pd.concat(pieces, ignore_index=True).drop_duplicates(["station", "valid"])
    write_csv(out / "weather_observations.csv", weather)
    for col in ["tmpf", "sknt", "gust", "vsby"]:
        weather[col] = pd.to_numeric(weather.get(col, pd.Series(index=weather.index, dtype=float)), errors="coerce")
    daily = weather.groupby(["station", "pacific_date"]).agg(
        weather_observation_count=("valid", "size"), temp_f_mean=("tmpf", "mean"),
        wind_knots_mean=("sknt", "mean"), wind_knots_max=("sknt", "max"),
        gust_knots_max=("gust", "max"), visibility_miles_min=("vsby", "min"),
        wind_valid_count=("sknt", "count"), visibility_valid_count=("vsby", "count")).reset_index()
    grid = pd.MultiIndex.from_product([stations, pd.date_range(start, end).strftime("%Y-%m-%d")], names=["station", "pacific_date"]).to_frame(index=False)
    daily = grid.merge(daily, how="left", on=["station", "pacific_date"])
    # Missing weather stays missing; zero means no observations, not clear conditions.
    daily["weather_observation_count"] = daily.weather_observation_count.fillna(0).astype(int)
    write_csv(out / "weather_daily.csv", daily)
    return {"rows": len(weather), "months": coverage,"station_mapping":provider_ids,
            "station_days_without_observations": int(daily.weather_observation_count.eq(0).sum())}


def collect_fuel_api(http, out, start, end):
    """Fetch daily US Gulf Coast jet fuel spot prices from the EIA v2 API when EIA_API_KEY is set."""
    key = os.environ.get("EIA_API_KEY")
    if not key:
        return {"status": "missing_key", "message": "Set EIA_API_KEY to enable fuel-price API"}
    rows, offset = [], 0
    while True:
        params = {"api_key": key, "frequency": "daily", "data[0]": "value",
                  "facets[series][]": FUEL_SERIES, "start": str(start), "end": str(end),
                  "sort[0][column]": "period", "sort[0][direction]": "asc", "offset": offset, "length": 5000}
        obj = json.loads(http.fetch(f"fuel_{offset}.json", EIA, params, "eia").read_text())["response"]
        page = obj.get("data", [])
        rows.extend(page)
        offset += len(page)
        total = int(obj.get("total", len(rows)))
        if offset >= total:
            break
        if not page:
            raise SourceError("EIA pagination stopped before all records arrived")
    if not rows:
        raise SourceError("No EIA fuel prices returned")
    frame = pd.DataFrame(rows)
    if not {"period", "value", "units"}.issubset(frame.columns):
        raise SourceError("EIA schema changed")
    if not frame.units.eq("$/GAL").all():
        raise SourceError("Unexpected fuel price units; inspect response")
    frame["value"] = pd.to_numeric(frame.value, errors="coerce")
    frame = frame.rename(columns={"period": "date", "value": "jet_fuel_spot_usd_per_us_gallon"})
    return save_fuel(frame, out, start, end, "api_v2", EIA)


def collect_fuel_xls(http, out, start, end):
    """Download and parse EIA's public daily jet fuel spot-price XLS workbook."""
    path = http.fetch("fuel/jet_fuel_daily.xls", EIA_XLS, kind="xls")
    try:
        raw = pd.read_excel(path, sheet_name="Data 1", header=None, engine="xlrd")
    except ImportError:
        raise SourceError("Public fuel workbook requires xlrd; run python -m pip install -r requirements.txt") from None
    if (raw.shape[0] < 4 or raw.shape[1] != 2
            or str(raw.iloc[1, 1]).strip() != FUEL_SERIES
            or str(raw.iloc[2, 0]).strip() != "Date"
            or "Dollars per Gallon" not in str(raw.iloc[2, 1])):
        raise SourceError("EIA workbook schema or fuel series changed; inspect before importing")
    frame = raw.iloc[3:].copy().dropna(how="all")
    frame.columns = ["date", "jet_fuel_spot_usd_per_us_gallon"]
    frame["series"] = FUEL_SERIES
    frame["units"] = "$/GAL"
    return save_fuel(frame, out, start, end, "public_xls", EIA_XLS)


def save_fuel(frame, out, start, end, method, source_url):
    """Validate date/price ranges on jet fuel spot data and write fuel_prices.csv and fuel_source.json."""
    frame = frame.copy()
    dates = pd.to_datetime(frame["date"], errors="coerce")
    if dates.isna().any():
        raise SourceError("Invalid date in EIA fuel data")
    frame["date"] = dates.dt.strftime("%Y-%m-%d")
    frame = frame[frame.date.between(str(start), str(end))].copy()
    if frame.empty:
        raise SourceError("No EIA fuel prices for the requested dates; no other period was substituted")
    if frame.date.duplicated().any():
        raise SourceError("Duplicate EIA fuel dates; inspect before analysis")
    prices = pd.to_numeric(frame.jet_fuel_spot_usd_per_us_gallon, errors="coerce")
    if (prices.dropna().le(0).any()
            or prices.isin([float("inf"), float("-inf")]).any()):
        raise SourceError("Invalid EIA fuel-price values")
    if not prices.notna().any():
        raise SourceError("EIA returned no numeric fuel prices for the requested dates")
    frame["jet_fuel_spot_usd_per_us_gallon"] = prices
    frame = frame.sort_values("date").reset_index(drop=True)
    write_csv(out / "fuel_prices.csv", frame)
    result = {"status": "partial" if prices.isna().any() else "complete",
              "rows": len(frame), "missing_price_values": int(prices.isna().sum()),
              "method": method, "source_url": source_url, "series": FUEL_SERIES,
              "units": "$/GAL", "benchmark": "US Gulf Coast spot; not airline purchase price",
              "date_semantics": "EIA published price date; no timezone conversion or imputation"}
    write_json(out / "fuel_source.json", result)
    return result


def collect_fuel(http, out, start, end, source="auto"):
    """Collect daily jet fuel spot prices via the EIA API or public XLS fallback according to source."""
    if source == "api":
        return collect_fuel_api(http, out, start, end)
    if source not in ("auto", "xls"):
        raise ValueError("Fuel source must be auto, api, or xls")
    api_error = None
    if source == "auto" and os.environ.get("EIA_API_KEY", "").strip():
        try:
            return collect_fuel_api(http, out, start, end)
        except (SourceError, ValueError, KeyError, TypeError) as exc:
            api_error = str(exc) if isinstance(exc, SourceError) else type(exc).__name__
            print(f"  EIA API unavailable ({api_error}); trying the public workbook", flush=True)
    else:
        print("  Using EIA's public workbook; no API key required", flush=True)
    result = collect_fuel_xls(http, out, start, end)
    if api_error:
        result.update(api_status="failed", api_error=api_error)
        write_json(out / "fuel_source.json", result)
    return result


def collect_registry(http, out):
    """Download the current FAA aircraft registry ZIP and join master tail numbers with aircraft reference data."""
    path = http.fetch("registry/ReleasableAircraft.zip", REGISTRY, kind="zip")
    with zipfile.ZipFile(path) as z:
        names = {Path(n).name.upper(): n for n in z.namelist()}
        with z.open(names["ACFTREF.TXT"]) as f:
            ref = pd.read_csv(f, dtype=str, encoding="latin-1")
        ref.columns = ref.columns.str.strip()
        ref = ref[["CODE", "MFR", "MODEL", "TYPE-ACFT", "TYPE-ENG", "NO-ENG", "NO-SEATS"]].copy()
        for c in ref:
            ref[c] = ref[c].str.strip()
        # Retain aircraft identifiers and make/model only, not owner information.
        with z.open(names["MASTER.TXT"]) as f:
            master = pd.read_csv(f, dtype=str, encoding="latin-1", usecols=lambda c: c.strip() in {"N-NUMBER", "MFR MDL CODE"})
        master.columns = master.columns.str.strip()
        for c in master:
            master[c] = master[c].str.strip()
        master["Tail_Number"] = "N" + master["N-NUMBER"]
        aircraft = master.merge(ref, left_on="MFR MDL CODE", right_on="CODE", how="left", validate="many_to_one")
        aircraft["registry_snapshot_utc"] = json.loads(path.with_suffix(".zip.meta.json").read_text())["retrieved_at_utc"]
        write_csv(out / "aircraft_registry_current.csv", aircraft)
    return {"status": "complete", "rows": len(aircraft), "limitation": "Current registry only; historical tail assignments require validation"}


def build_panel(out, launches, weather_available):
    """Aggregate normalized flights into route_day_panel.csv joined with launch counts and daily weather."""
    flights = pd.read_csv(out / "flights.csv", dtype={"Tail_Number": str, "Flight_Number_Reporting_Airline": str}, low_memory=False)
    duplicates = int(flights.flight_key.duplicated().sum())
    if duplicates:
        raise SourceError(f"{duplicates} duplicate flight keys; resolve source duplicates before aggregation")
    unresolved = int(flights.departure_time_unresolved.sum())
    eligible = flights[~flights.departure_time_unresolved].copy()
    good = eligible.Cancelled.eq(0) & eligible.Diverted.eq(0)
    eligible["airtime_for_summary"] = eligible.AirTime.where(good & eligible.AirTime.ge(0))
    eligible["elapsed_for_summary"] = eligible.ActualElapsedTime.where(good & eligible.ActualElapsedTime.ge(0))
    eligible["arrdelay_for_summary"] = eligible.ArrDelay.where(good)
    keys = ["scheduled_departure_pacific_date", "Origin", "Dest", "Reporting_Airline"]
    grouped = eligible.groupby(keys, dropna=False)
    panel = grouped.agg(scheduled_flights=("flight_key", "size"),
        completed_nondiverted=("completed_nondiverted", "sum"), cancelled=("Cancelled", "sum"), diverted=("Diverted", "sum"),
        observed_airtime_flights=("airtime_for_summary", "count"), mean_airtime_min=("airtime_for_summary", "mean"),
        mean_elapsed_min=("elapsed_for_summary", "mean"), mean_arrival_delay_min=("arrdelay_for_summary", "mean")).reset_index()
    totals = grouped.airtime_for_summary.sum(min_count=1).reset_index(name="total_airtime_min")
    panel = panel.merge(totals, on=keys, validate="one_to_one").rename(columns={keys[0]: "pacific_date"})
    panel["weekday"] = pd.to_datetime(panel.pacific_date).dt.day_name()
    if launches is not None:
        counts = launches[launches.completed_attempt].groupby("net_pacific_date").size()
        panel["completed_launch_attempts_on_date"] = panel.pacific_date.map(counts).fillna(0).astype(int)
        panel["launch_calendar_available"] = True
    else:
        panel["completed_launch_attempts_on_date"] = pd.NA
        panel["launch_calendar_available"] = False
    if weather_available:
        weather = pd.read_csv(out / "weather_daily.csv")
        for side in ["Origin", "Dest"]:
            renamed = weather.rename(columns={"station": side, **{c: side.lower() + "_" + c for c in weather.columns if c not in ("station", "pacific_date")}})
            panel = panel.merge(renamed, on=[side, "pacific_date"], how="left", validate="many_to_one")
    write_csv(out / "route_day_panel.csv", panel)
    return {"flight_rows": len(flights), "panel_rows": len(panel), "unresolved_departure_times": unresolved,
            "missing_airtime_completed": int((flights.completed_nondiverted & flights.AirTime.isna()).sum()),
            "duplicate_flight_keys": duplicates}


def templates(out):
    """Create empty manual-input CSV schema templates under out/manual_inputs if they do not exist."""
    target = out / "manual_inputs"
    target.mkdir(exist_ok=True)
    schemas = {
      "restrictions.csv": ["restriction_id", "launch_id", "event_type", "start_utc", "end_utc", "geometry_geojson_file", "source_url", "verified"],
      "verified_launch_times.csv": ["launch_id", "actual_launch_utc", "source_url"],
      "flight_tracks.csv": ["flight_id", "timestamp_utc", "latitude", "longitude", "altitude_ft", "aircraft_type", "source"],
      "cost_assumptions.csv": ["aircraft_type", "fuel_us_gallons_per_minute", "nonfuel_usd_per_minute", "flight_phase", "source_url"],
      "forecast_scenarios.csv": ["scenario", "year", "annual_launch_count", "traffic_multiplier", "source_or_assumption"],
      "comparison_window_review.csv": ["launch_id", "launch_start_utc", "launch_end_utc", "control_start_utc", "control_end_utc", "weather_screened", "traffic_screened", "other_restrictions_screened", "accepted", "notes"]}
    for name, cols in schemas.items():
        if not (target / name).exists():
            write_csv(target / name, pd.DataFrame(columns=cols))


def main():
    """Parse CLI arguments, collect requested public datasets into a timestamped run folder, and write reports."""
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--month", help="One study month, YYYY-MM; replaces --start/--end")
    p.add_argument("--start", type=date.fromisoformat, help="Inclusive Pacific date, YYYY-MM-DD")
    p.add_argument("--end", type=date.fromisoformat, help="Inclusive Pacific date, YYYY-MM-DD")
    p.add_argument("--airports", nargs="+", default=["LAX", "SFO", "SEA", "SAN"])
    p.add_argument("--out", type=Path, default=Path("data"))
    p.add_argument("--cache-dir",type=Path,help="Reuse a raw HTTP cache while writing a fresh processed run")
    p.add_argument("--http-timeout-seconds",type=int,default=180)
    p.add_argument("--http-attempts",type=int,default=4)
    p.add_argument("--sources", nargs="+", choices=["launches", "flights", "weather", "fuel", "registry"], default=["launches", "flights", "weather", "fuel"])
    p.add_argument("--bts-local-dir", type=Path, help="Folder of reporting-carrier BTS ZIPs downloaded manually")
    p.add_argument("--fuel-source", choices=["auto", "api", "xls"], default="auto",
                   help="auto uses the EIA API when a key is set, otherwise its public XLS workbook")
    p.add_argument("--format", choices=["parquet","csv"], default="parquet", help="Processed storage format; raw downloads remain cached")
    p.add_argument("--refresh", action="store_true", help="Replace cached HTTP responses")
    args = p.parse_args()
    if args.month:
        if args.start or args.end:p.error('Choose --month or --start/--end')
        try:
            if not re.fullmatch(r'\d{4}-\d{2}',args.month):raise ValueError()
            args.start=date.fromisoformat(args.month+'-01')
            args.end=args.start.replace(day=calendar.monthrange(args.start.year,args.start.month)[1])
        except ValueError:p.error('Use --month YYYY-MM')
    if args.start is None or args.end is None:p.error('Supply --month or both --start and --end')
    if args.end < args.start or args.end >= date.today():
        p.error("Use a historical range with start <= end and end before today")
    airports = sorted(set(a.upper() for a in args.airports))
    if any(not re.fullmatch(r"[A-Z0-9]{3}", a) for a in airports):
        p.error("Use three-character IATA airport codes")
    # Each run gets a fresh processed folder; raw cache can be reused safely.
    root = args.out.resolve() / f"{args.start}_{args.end}_{'-'.join(airports)}"
    out = root / ("run_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ"))
    out.mkdir(parents=True)
    http = HTTP(args.cache_dir or root / "raw", args.refresh,args.http_timeout_seconds,args.http_attempts)
    report = {"start_pacific": str(args.start), "end_pacific": str(args.end), "airports": airports,
              "sources": {}, "all_required_project_data_available": False,
              "python": sys.version.split()[0], "pandas": importlib.metadata.version("pandas"),
              "known_gaps": ["Historical trajectory points and planned routes", "Verified historical airspace closure windows and geometries, including scrubbed attempts and reentries", "Historical aircraft-type validation and sourced fuel-burn/nonfuel-cost rates", "Forecast assumptions and screened equal-duration comparison windows"]}
    launch_data, wx_ok, flights_ok = None, False, False
    templates(out)
    for source in args.sources:
        print(f"Collecting {source}...", flush=True)
        try:
            if source == "launches":
                launch_data = collect_launches(http, out, args.start, args.end)
                result = {"status": "complete", "rows": len(launch_data)}
            elif source == "flights":
                tzmap = load_airports(http, out)
                coverage = collect_flights(http, out, args.start, args.end, airports, tzmap, args.bts_local_dir)
                flights_ok = True
                result = {"status": "complete" if all(r["status"] == "complete" for r in coverage) else "partial",
                          "rows": sum(r.get("retained_rows", 0) for r in coverage), "months": coverage,
                          "study_months_complete": all(r["status"] == "complete" for r in coverage if r["role"] == "study"),
                          "boundary_months_complete": all(r["status"] == "complete" for r in coverage if r["role"] == "boundary")}
            elif source == "weather":
                result = {"status": "complete", **collect_weather(http, out, args.start, args.end, airports)}
                if any(r["status"] == "failed" for r in result["months"]) or result["station_days_without_observations"]:
                    result["status"] = "partial"
                wx_ok = True
            elif source == "fuel":
                result = collect_fuel(http, out, args.start, args.end, args.fuel_source)
            else:
                result = collect_registry(http, out)
            report["sources"][source] = result
            print(f"  {source}: {result['status']}; rows: {result.get('rows', 'not available')}", flush=True)
        except Exception as e:
            # Never emit raw HTTP exception URLs containing API keys.
            message = str(e) if isinstance(e, SourceError) else f"{type(e).__name__}; inspect source schema or local file"
            report["sources"][source] = {"status": "failed", "error": message}
            print(f"  Failed: {message}", flush=True)
        finally:
            write_json(out / "coverage_report.json", report)
            write_json(out / "source_manifest.json", http.records)
    if flights_ok:
        try:
            print("Building route/day summaries...", flush=True)
            report["processing"] = build_panel(out, launch_data, wx_ok)
        except Exception as e:
            report["processing"] = {"status": "failed", "error": str(e)}
    if args.format == 'parquet':
        try:
            from compact import compact_tables
            print("Writing compressed Parquet tables...", flush=True)
            report['parquet_tables'] = compact_tables(out)
        except Exception as e:
            report['processing'] = {'status':'failed','error':f'Parquet conversion failed: {type(e).__name__}; intermediate CSVs retained'}
    report['output_format'] = args.format
    report["retrieval_status"] = "complete_for_requested_sources" if all(r["status"] == "complete" for r in report["sources"].values()) else "incomplete"
    report["coverage_gaps"] = [
        {"source": name, "status": result["status"], "details": result.get("error", result.get("message", "")),
         "missing_intervals": [entry for entry in result.get("months", []) if entry["status"] != "complete"]}
        for name, result in report["sources"].items() if result["status"] != "complete"
    ]
    write_json(out / "coverage_report.json", report)
    print(f"\nOutput: {out}\nRetrieval: {report['retrieval_status']}")
    for name, result in report["sources"].items():
        print(f"  {name}: {result['status']} ({result.get('rows', 'unknown')} rows)")
    if args.format == "parquet":
        print(f"Saved {len(report.get('parquet_tables', []))} Parquet tables.")
    if report["coverage_gaps"]:
        print("Available tables were saved; the following coverage gaps remain:")
        for gap in report["coverage_gaps"]:
            print(f"  {gap['source']}: {gap['status']} {gap['details']}")
            for entry in gap["missing_intervals"]:
                print(f"    {entry.get('month', entry.get('start'))} ({entry.get('role', 'study')}): {entry.get('error', 'incomplete')}")
    print("Read coverage_report.json before analysis. A launch-day flag is not a measured launch effect.")
    return 2 if report["retrieval_status"] == "incomplete" or report.get("processing", {}).get("status") == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
