#!/usr/bin/env python3
"""One-command collection, cleaning, candidate analysis and evidence-gated TM3 modeling."""
import argparse
from contextlib import contextmanager
from datetime import datetime,timezone
import hashlib
import html
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time

import pandas as pd
import pyarrow.parquet as pq

from memo_common import identity,is_true,write_json

HERE=Path(__file__).resolve().parent
STAGES=["collect_public","collect_tracks","clean","restrictions","select_routes","measure","diagnose",
        "cohort_candidates","prepare_candidates","comparison_review","research_inputs","prepare_research",
        "historical_model","sensitivity","prediction"]


def now():
    """Return the current UTC timestamp formatted as an ISO-8601 string."""
    return datetime.now(timezone.utc).isoformat()


def fingerprint(value):
    """Return a deterministic SHA-256 hex digest of JSON-serialized `value`."""
    return hashlib.sha256(json.dumps(value,sort_keys=True,default=str).encode()).hexdigest()


def file_id(path):
    """Return file metadata for `path`, hashing content with SHA-256 for files up to 16 MiB."""
    path=Path(path)
    return identity(path,content_hash=path.stat().st_size<=16*1024**2)


def matches_identity(record,path=None):
    """Return True when `path` exists with matching byte size and either SHA-256 digest or mtime_ns."""
    p=Path(path or record["path"])
    if not p.is_file():return False
    stat=p.stat()
    if record.get("bytes",stat.st_size)!=stat.st_size:return False
    if record.get("sha256"):
        return identity(p)["sha256"]==record["sha256"]
    return record.get("modified_ns",record.get("mtime_ns",stat.st_mtime_ns))==stat.st_mtime_ns


def load_config(path):
    """Load and validate a schema-v1 pipeline configuration JSON file, rejecting secrets and invalid stage settings."""
    path=Path(path).resolve();c=json.loads(path.read_text())
    allowed={"schema_version","workspace_root","month","airports","existing","restrictions","collection","cleaning","selection","research","settings"}
    if set(c)-allowed:raise ValueError("Unknown configuration fields: "+", ".join(sorted(set(c)-allowed)))
    def reject_secrets(x):
        """Recursively reject configuration keys matching token, cookie, password, API key, auth, or secret patterns."""
        if isinstance(x,dict):
            for k,v in x.items():
                if re.search(r"token|cookie|password|api_key|authorization|secret",k,re.I):
                    raise ValueError("Keep credentials in environment variables, not pipeline configuration")
                reject_secrets(v)
        elif isinstance(x,list):
            for v in x:reject_secrets(v)
    reject_secrets(c)
    if c.get("schema_version")!=1:raise ValueError("Use configuration schema_version 1")
    try:
        month=pd.Timestamp(c["month"]+"-01")
        if month.strftime("%Y-%m")!=c["month"]:raise ValueError()
    except (ValueError,KeyError):raise ValueError("Use a study month YYYY-MM") from None
    if c.get("collection",{}).get("mode") not in {"existing","download"}:raise ValueError("collection.mode must be existing or download")
    if c.get("cleaning",{}).get("mode") not in {"reuse","refresh_public","full"}:raise ValueError("Unsupported cleaning mode")
    if c.get("selection",{}).get("mode") not in {"reuse","build"}:raise ValueError("Unsupported route selection mode")
    airports=c.get("airports",[])
    if not airports or any(not re.fullmatch(r"[A-Z0-9]{3}",a) for a in airports):raise ValueError("Supply uppercase three-character airport codes")
    root=(path.parent/c.get("workspace_root",".")).resolve()
    settings=c.setdefault("settings",{})
    if not 1<=settings.get("stage_timeout_seconds",3600)<=86400:raise ValueError("Stage timeout must be 1–86400 seconds")
    collection=c["collection"]
    if not 1<=collection.get("http_attempts",1)<=4 or not 1<=collection.get("http_timeout_seconds",20)<=300:
        raise ValueError("Invalid HTTP retry/timeout settings")
    if c.get("restrictions",{}).get("mode") not in {"rebuild_saved_july","existing"}:raise ValueError("Use saved July archives or a supplied restriction catalog")
    if c["restrictions"]["mode"]=="rebuild_saved_july" and c["month"]!="2026-07":
        raise ValueError("The saved July archive adapter is only for July 2026; supply a month-appropriate catalog")
    c["workspace_root"]=str(root)
    return c


def configured_path(c,section,key,required=True):
    """Resolve a path configured at `c[section][key]` relative to `workspace_root`, raising if required and missing."""
    value=c.get(section,{}).get(key)
    if not value:
        if required:raise ValueError(f"Configure {section}.{key}")
        return None
    return (Path(c["workspace_root"])/value).resolve()


def snapshot(folder):
    """Return `file_id` metadata records for all files under `folder` excluding `log.txt`."""
    return [file_id(p) for p in sorted(Path(folder).rglob("*")) if p.is_file() and p.name!="log.txt"]


class StageError(RuntimeError):
    """Raised when a pipeline stage subprocess exits non-zero or violates stage invariants."""
    pass


@contextmanager
def run_lock(root):
    """Acquire an exclusive `pipeline.lock` PID file under `root` (reaping dead PIDs) and unlink it on exit."""
    lock=root/"pipeline.lock"
    try:
        f=lock.open("x")
    except FileExistsError:
        try:pid=int(json.loads(lock.read_text())["pid"])
        except (ValueError,KeyError):raise ValueError("Unrecognized pipeline lock; inspect before removing it") from None
        if pid<1:raise ValueError("Invalid pipeline lock PID")
        try:os.kill(pid,0)
        except ProcessLookupError:lock.unlink();f=lock.open("x")
        else:raise ValueError(f"Pipeline already running with PID {pid}")
    f.write(json.dumps(dict(pid=os.getpid())));f.close()
    try:yield
    finally:lock.unlink(missing_ok=True)


def stop_process(process,sig):
    """Stop a stage and its children: POSIX process group, else the process itself (Windows has no killpg)."""
    if hasattr(os,"killpg"):os.killpg(process.pid,sig)
    elif sig==getattr(signal,"SIGKILL",None):process.kill()
    else:process.terminate()


class Runner:
    """Manage fingerprinted pipeline stage execution, resume state, and artifact locking."""
    def __init__(self,root,config,resume=False,retry_incomplete=False):
        """Initialize or resume a pipeline run directory, verifying config fingerprint and recording runtime metadata."""
        self.root=Path(root).resolve();self.config=config;self.retry_incomplete=retry_incomplete
        self.root.mkdir(parents=True,exist_ok=True)
        self.path=self.root/"pipeline_state.json"
        if self.path.exists():
            if not resume:raise ValueError("Run already exists; use --resume or a new --out")
            self.state=json.loads(self.path.read_text())
            if self.state["config_sha256"]!=fingerprint(config):raise ValueError("Configuration changed; use a new output directory")
        else:
            if any(self.root.iterdir()):raise ValueError("Use a new empty output directory")
            self.state=dict(schema_version=1,status="running",started_utc=now(),config_sha256=fingerprint(config),config=config,stages={})
        self.code=[file_id(p) for p in sorted(HERE.glob("*.py"))]
        self.runtime=dict(python=sys.version,dependencies={name:version(name) for name in ["pandas","numpy","pyarrow","duckdb","pyproj"]})
        self.state["runtime"]=self.runtime

    def save(self):
        """Atomically persist `self.state` to `pipeline_state.json` via a temporary file."""
        temp=self.path.with_suffix(".tmp");write_json(temp,self.state);temp.replace(self.path)

    def stage(self,name,action,inputs=(),settings=None):
        """Run or resume a fingerprinted stage, recording inputs, timings, output snapshots, and failures."""
        ids=[file_id(p) for p in sorted(set(Path(p).resolve() for p in inputs)) if p.is_file()]
        signature=fingerprint(dict(inputs=ids,settings=settings or {},code=self.code,runtime=self.runtime))
        old=self.state["stages"].get(name)
        if old and old.get("signature")==signature and old.get("status") in {"complete","reused","partial","blocked"}:
            retry=self.retry_incomplete and old["status"] in {"partial","blocked"}
            if not retry and all(matches_identity(r) for r in old.get("outputs",[])):
                print(f"[{name}] resume: {old['status']}",flush=True)
                return old
        attempt=(old or {}).get("attempt",0)+1
        folder=self.root/"stages"/name/f"attempt_{attempt:02d}";folder.mkdir(parents=True,exist_ok=False)
        row=dict(name=name,status="running",attempt=attempt,signature=signature,started_utc=now(),
            folder=str(folder),inputs=ids,settings=settings or {},log=str(folder/"log.txt"))
        self.state["stages"][name]=row;self.save();print(f"[{name}] running",flush=True)
        try:
            result=action(folder) or {}
            row.update(result);row.setdefault("artifact",str(folder));row["artifact"]=str(row["artifact"])
            row["status"]=result.get("status","complete")
            if row["status"] not in {"complete","reused","partial","blocked"}:raise StageError("Invalid stage completion status")
        except Exception as exc:
            row.update(status="failed",error=f"{type(exc).__name__}: {exc}")
            (folder/"error.txt").write_text(row["error"]+"\n",encoding="utf-8")
            raise
        finally:
            row["finished_utc"]=now();row["outputs"]=snapshot(folder);self.save()
            print(f"[{name}] {row['status']}",flush=True)
        return row

    def command(self,folder,script,args,accepted=(0,)):
        """Execute a stage script in a new process group with timeout handling, logging stdout/stderr to `log.txt`."""
        command=[sys.executable,str(HERE/script),*[str(v) for v in args]]
        write_json(folder/"command.json",dict(argv=command,credentials="Environment only; values are not recorded"))
        timeout=self.config.get("settings",{}).get("stage_timeout_seconds",3600)
        with (folder/"log.txt").open("a") as log:
            process=subprocess.Popen(command,cwd=self.config["workspace_root"],stdin=subprocess.DEVNULL,
                stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
            try:code=process.wait(timeout=timeout)
            except (subprocess.TimeoutExpired,KeyboardInterrupt):
                stop_process(process,signal.SIGTERM)
                try:process.wait(timeout=10)
                except subprocess.TimeoutExpired:stop_process(process,signal.SIGKILL);process.wait()
                raise StageError(f"Stage interrupted or exceeded {timeout}s; inspect its log") from None
        if code not in accepted:raise StageError(f"{script} exited {code}; see {folder/'log.txt'}")
        return code

    def blocked(self,name,reason,inputs=()):
        """Record a blocked pipeline stage with `blocked.json` and explanatory notes."""
        def action(out):
            """Write `blocked.json` with the blocking reason and return a blocked stage status dict."""
            write_json(out/"blocked.json",dict(reason=reason))
            return dict(status="blocked",notes=[reason])
        return self.stage(name,action,inputs,dict(reason=reason))


def cleaned_files(root):
    """Validate `cleaning_report.json` outputs, row counts, and source file profiles under `root`."""
    report=json.loads((Path(root)/"cleaning_report.json").read_text())
    files=[]
    for item in report.get("files",{}).values():
        if item.get("status","").startswith("complete"):
            p=Path(item["output"])
            if not p.is_file() or p.stat().st_size!=item["bytes"] or pq.read_metadata(p).num_rows!=item["output_rows"]:
                raise ValueError(f"Cleaned output does not match its report: {p}")
            source=Path(item["source"]);profile=item.get("input_profile",{})
            if source.is_file() and (source.stat().st_size!=profile.get("bytes",source.stat().st_size) or
                source.stat().st_mtime_ns!=profile.get("mtime_ns",source.stat().st_mtime_ns)):
                raise ValueError(f"Source changed since cleaning: {source}")
            files.append(p)
    if not files:raise ValueError("No completed cleaned tables")
    return report,files


def clean_table(root,kind):
    """Return the unique completed cleaned Parquet path of `kind` from `cleaning_report.json`."""
    report=json.loads((Path(root)/"cleaning_report.json").read_text())
    rows=[r for r in report["files"].values() if r.get("kind")==kind and r.get("status","").startswith("complete")]
    if len(rows)!=1:raise ValueError(f"Expected one cleaned {kind} table")
    return Path(rows[0]["output"])


def route_files(root):
    """Validate a completed `route_filter_report.json` export and return the report plus track and header paths."""
    report=json.loads((Path(root)/"route_filter_report.json").read_text())
    if not report.get("status","").startswith("export_complete"):raise ValueError("Route export is not complete")
    tracks=[];headers=[]
    for r in report["files"].values():
        if r.get("kind") not in {"track_points","flight_headers"}:continue
        p=Path(r["output"]);size=r.get("output_bytes",r.get("bytes"))
        if not p.is_file() or (size is not None and p.stat().st_size!=size):raise ValueError(f"Route export changed: {p}")
        profile=r.get("input_profile",{});source=Path(r["source"])
        if not source.is_file() or source.stat().st_size!=profile.get("bytes",source.stat().st_size) or source.stat().st_mtime_ns!=profile.get("mtime_ns",source.stat().st_mtime_ns):
            raise ValueError(f"Route export source changed: {source}")
        (tracks if r["kind"]=="track_points" else headers).append(p)
    if not tracks or not headers:raise ValueError("Route export needs observed tracks and headers")
    return report,tracks,headers


def reusable_run(root,stage,required,tracks,critical_inputs=()):
    """Validate recorded source/code identity, not just presence of a cache directory."""
    root=Path(root)
    try:
        m=json.loads((root/"manifest.json").read_text())
        if m.get("stage")!=stage or not all((root/name).is_file() for name in required):return False
        references=[*m.get("inputs",[]),*m.get("implementation",[]),*m.get("track_inputs",[])]
        if m.get("diagnostic_implementation"):references.append(m["diagnostic_implementation"])
        if not all(matches_identity(r) for r in references):return False
        if {str(Path(r["path"]).resolve()) for r in m.get("track_inputs",[])}!={str(Path(p).resolve()) for p in tracks}:return False
        for p in critical_inputs:
            candidates=[r for r in m.get("inputs",[]) if Path(r["path"]).name==Path(p).name]
            if len(candidates)!=1 or not matches_identity(candidates[0],p):return False
        for name in required:
            if name.endswith(".parquet"):pq.read_metadata(root/name)
        return True
    except (OSError,ValueError,KeyError):return False


def research_readiness(paths):
    """Expected research gaps are data statuses; malformed supplied records remain errors."""
    from launch_periods import WINDOW_COLUMNS,COMPARISON_COLUMNS,WINDOW_REVIEWS
    from memo_tracks import COHORT_COLUMNS
    problems=[];tables={}
    for key,columns in [("windows",WINDOW_COLUMNS),("comparisons",COMPARISON_COLUMNS),("cohorts",COHORT_COLUMNS)]:
        p=paths.get(key)
        if not p or not p.is_file():problems.append(f"Missing reviewed {key} input");continue
        f=pd.read_csv(p,keep_default_na=False);tables[key]=f
        if not set(columns)<=set(f):raise ValueError(f"Reviewed {key}: missing required columns")
        if f.empty:problems.append(f"Reviewed {key} input is empty")
    if problems:return problems
    w=tables["windows"];launch=w[w.kind.eq("launch")]
    if launch.empty:problems.append("No launch intervals supplied")
    elif not launch.time_basis.eq("actual_activation").all():problems.append("Launch timing must use actual activation evidence")
    if not w[WINDOW_REVIEWS].map(is_true).all().all():problems.append("Window timing/weather/traffic/restriction reviews are incomplete")
    if not tables["comparisons"].comparison_reviewed.map(is_true).all():problems.append("Comparison reviews are incomplete")
    for c in ["scope_reviewed","cohort_reviewed","timing_aligned"]:
        if not tables["cohorts"][c].map(is_true).all():problems.append(f"Flight {c} evidence is incomplete")
    return problems


def execute(config,out,resume=False,retry_incomplete=False):
    """Orchestrate collection, cleaning, restrictions, route selection, QC, candidates, and gated research stages."""
    runner=Runner(out,config,resume,retry_incomplete);c=config;existing=c.get("existing",{})
    month=c["month"];airport_args=["--airports",*c["airports"]]
    paths={k:configured_path(c,"research",k,False) for k in ["windows","comparisons","cohorts","scenarios","costs"]}
    project=Path(c["workspace_root"])/"space_launch_data"
    with run_lock(runner.root):
        runner.state["status"]="running";runner.state["last_started_utc"]=now()
        runner.save()
        try:
            public_source=configured_path(c,"existing","collection_run",False)
            def collect_public(folder):
                """Reuse an existing public collection run or run `collect.py` for non-Sherlock datasets."""
                if c["collection"]["mode"]=="existing":
                    if not public_source or not (public_source/"coverage_report.json").is_file():raise ValueError("Configure existing collection_run")
                    write_json(folder/"collection_source.json",dict(source=identity(public_source/"coverage_report.json"),network_used=False))
                    return dict(status="reused",artifact=public_source,notes=["Previously collected source data; no new retrieval claimed"])
                settings=c["collection"]
                args=["--month",month,*airport_args,"--out",folder/"data","--sources",*settings.get("sources",["launches","flights","weather"]),
                    "--http-attempts",settings.get("http_attempts",1),"--http-timeout-seconds",settings.get("http_timeout_seconds",20)]
                cache=configured_path(c,"collection","cache_dir",False)
                if cache:args += ["--cache-dir",cache]
                runner.command(folder,"collect.py",args,accepted=(0,2))
                reports=list((folder/"data").glob("*/run_*/coverage_report.json"))
                if len(reports)!=1:raise StageError("Collector did not write exactly one coverage report")
                report=json.loads(reports[0].read_text())
                return dict(status="complete" if report["retrieval_status"]=="complete_for_requested_sources" else "partial",
                    artifact=reports[0].parent,notes=report.get("known_gaps",[]),coverage=report.get("coverage_gaps",[]))
            source_inputs=[public_source/"coverage_report.json",public_source/"source_manifest.json"] if public_source else []
            public=runner.stage("collect_public",collect_public,source_inputs,c["collection"])
            public_root=Path(public["artifact"])
            raw_root=configured_path(c,"existing","sherlock_root",False)
            enabled=c["collection"].get("sherlock_enabled",False)
            credentials=bool(os.environ.get("SHERLOCK_COOKIE") or os.environ.get("SHERLOCK_TOKEN"))
            def collect_tracks(folder):
                """Reuse an existing Sherlock archive, block if unconfigured/unauthenticated, or run `download_month.py`."""
                if not enabled:
                    if not raw_root or not (raw_root/month/"month_report.json").is_file():
                        write_json(folder/"blocked.json",dict(reason="No supplied track archive or enabled acquisition"))
                        return dict(status="blocked",notes=["Supply an authorized Sherlock archive or enable acquisition"])
                    shutil.copy2(raw_root/month/"month_report.json",folder/"source_month_report.json")
                    return dict(status="reused",artifact=raw_root,notes=["Previously gathered track source inventory retained; coverage is not inferred"])
                if not credentials:
                    write_json(folder/"blocked.json",dict(reason="Set SHERLOCK_COOKIE or SHERLOCK_TOKEN privately in the environment"))
                    return dict(status="blocked",artifact=raw_root or folder,notes=["Authenticated track acquisition needs an environment session; no interactive credential prompt"])
                dest=folder/"sherlock_months"
                code=runner.command(folder,"download_month.py",["--month",month,"--products","IFF","--csv-days","--non-interactive","--workers",2,"--out",dest],accepted=(0,2,3))
                return dict(status="complete" if code==0 else "partial",artifact=dest,
                    notes=[] if code==0 else ["Track acquisition incomplete; inspect source log and environment session before retrying"])
            raw_inputs=[raw_root/month/"month_report.json"] if raw_root else []
            track_collection=runner.stage("collect_tracks",collect_tracks,raw_inputs,dict(enabled=enabled,session_present=credentials))
            base_clean=configured_path(c,"existing","cleaned",False)
            base_files=cleaned_files(base_clean)[1] if base_clean and base_clean.is_dir() else []
            def clean(folder):
                """Reuse existing cleaned tables, refresh public tables, or run `clean_data.py` across all sources."""
                mode=c["cleaning"]["mode"]
                if mode=="reuse":
                    if not base_clean:raise ValueError("Configure existing.cleaned")
                    report,files=cleaned_files(base_clean)
                    write_json(folder/"cleaning_source.json",dict(report=identity(base_clean/"cleaning_report.json"),files=[file_id(p) for p in files]))
                    return dict(status="reused",artifact=base_clean,notes=["Existing cleaning report and output/source metadata validated; large files are not content-hashed"])
                if not (public_root/"flights.parquet").is_file() or not (public_root/"airports.parquet").is_file():
                    if base_clean:
                        write_json(folder/"fallback.json",dict(reason="Fresh collection lacks required public tables",source=str(base_clean)))
                        return dict(status="partial",artifact=base_clean,notes=["Collection gap: explicitly fell back to the supplied previously cleaned dataset"])
                    raise StageError("Public collection has no usable flight/airport tables and no fallback dataset")
                target=folder/"cleaned_public" if mode=="refresh_public" else folder/"cleaned"
                args=["--month",month,"--project",project,"--non-sherlock-run",public_root,"--out",target,*airport_args,
                    "--sources",*( ["non-sherlock"] if mode=="refresh_public" else ["non-sherlock","sherlock"])]
                if mode=="full":args += ["--sherlock-months-root",track_collection["artifact"]]
                runner.command(folder,"clean_data.py",args,accepted=(0,2))
                report,_=cleaned_files(target)
                if mode=="refresh_public":
                    if not base_clean:raise ValueError("refresh_public needs existing cleaned tracks; use full for a new study")
                    old,_=cleaned_files(base_clean);combined=folder/"combined_cleaned";combined.mkdir()
                    report["files"]={**old["files"],**report["files"]}
                    report["coverage_gaps"]=[*[g for g in old.get("coverage_gaps",[]) if g.get("source")=="sherlock"],*report.get("coverage_gaps",[])]
                    report["source_reports"]={**{k:v for k,v in old.get("source_reports",{}).items() if k=="sherlock"},**report.get("source_reports",{})}
                    report["status"]="cleaning_complete_with_coverage_gaps" if report["coverage_gaps"] else "cleaning_complete"
                    report["source_bundle_note"]="Freshly cleaned public tables plus the supplied unchanged cleaned Sherlock tables; absolute source paths retained"
                    write_json(combined/"cleaning_report.json",report);target=combined
                return dict(status="partial" if report.get("coverage_gaps") else "complete",artifact=target,coverage=report.get("coverage_gaps",[]))
            clean_inputs=[*base_files,*public_root.glob("*.parquet"),public_root/"coverage_report.json"]
            if base_clean:clean_inputs.append(base_clean/"cleaning_report.json")
            cleaned=runner.stage("clean",clean,clean_inputs,c["cleaning"]);clean_root=Path(cleaned["artifact"])
            supporting={name:clean_table(clean_root,name) for name in ["flights","airports","weather_observations"]}
            restriction_root=configured_path(c,"restrictions","root")
            def restrictions(folder):
                """Copy the restriction catalog, optionally rebuild saved July archives, and validate GeoJSON properties."""
                target=folder/"catalog"
                shutil.copytree(restriction_root,target)
                if c["restrictions"]["mode"]=="rebuild_saved_july":
                    runner.command(folder,"build_july_restrictions.py",["--root",target])
                    runner.command(folder,"plot_restriction_catalog.py",["--root",target,"--out",folder/"maps"])
                doc=json.loads((target/"restriction_windows.geojson").read_text())
                if not doc.get("features"):raise ValueError("A nonempty published/verified restriction catalog is required for candidate analysis")
                fields={"event_id","window_id","start_utc","end_utc","source","overlaps_catalog_launch_pacific_day"}
                if any(not fields<=set(f.get("properties",{})) for f in doc["features"]):raise ValueError("Restriction catalog lacks candidate-stage source/date fields")
                return dict(artifact=target,notes=["Archived notice import only; actual activation and original-source verification are not inferred"])
            restriction_inputs=[p for p in restriction_root.rglob("*") if p.is_file()]
            restricted=runner.stage("restrictions",restrictions,restriction_inputs,c["restrictions"])
            catalog=Path(restricted["artifact"])/"restriction_windows.geojson"
            old_routes=configured_path(c,"existing","route_export",False)
            route_inputs=[clean_root/"cleaning_report.json"]
            if old_routes:
                _,ts,hs=route_files(old_routes);route_inputs += [old_routes/"route_filter_report.json",old_routes/"selected_flights.parquet",*ts,*hs]
            def select(folder):
                """Reuse an existing route export or run `filter_sherlock_routes.py` for the configured month and radius."""
                if c["selection"]["mode"]=="reuse":
                    if not old_routes:raise ValueError("Configure existing.route_export")
                    report,tracks,headers=route_files(old_routes)
                    write_json(folder/"selection_source.json",dict(report=identity(old_routes/"route_filter_report.json"),
                        tracks=[file_id(p) for p in tracks],headers=[file_id(p) for p in headers]))
                    return dict(status="reused",artifact=old_routes,notes=["Selection retains its recorded original cleaned sources. Population/selection bias remains for review."])
                target=folder/"routes"
                runner.command(folder,"filter_sherlock_routes.py",["--month",month,"--cleaned",clean_root,"--out",target,
                    "--radius-km",c["selection"].get("radius_km",100),"--tables","tracks","headers"])
                return dict(artifact=target,notes=["Circle is a candidate route-selection screen, never a historical restriction polygon"])
            selected=runner.stage("select_routes",select,route_inputs,c["selection"]);route_root=Path(selected["artifact"])
            _,tracks,headers=route_files(route_root)
            def measured(folder):
                """Reuse a verified measurement cache or invoke `memo_pipeline.py measure` on selected tracks."""
                cache=configured_path(c,"existing","measurement",False)
                options=[p for p in sorted(folder.parent.glob("attempt_*/data"),reverse=True) if p!=folder/"data"]+([cache] if cache else [])
                for cache in options:
                    if reusable_run(cache,"measure",["track_metrics.parquet","measurement_summary.json"],tracks):
                        shutil.copytree(cache,folder/"data")
                        return dict(status="reused",artifact=folder/"data",cache_source=str(cache),notes=["QC cache source/code identity verified; source metadata is not a large-file content hash"])
                runner.command(folder,"memo_pipeline.py",["measure","--tracks",*tracks,"--out",folder/"data"])
                return dict(artifact=folder/"data")
            measurement=runner.stage("measure",measured,tracks)
            measure_root=Path(measurement["artifact"])
            critical=[measure_root/"track_metrics.parquet",supporting["airports"],route_root/"selected_flights.parquet"]
            def diagnose(folder):
                """Reuse a verified diagnosis cache or invoke `diagnose_tracks.py` on measurement and cohort inputs."""
                cache=configured_path(c,"existing","diagnosis",False)
                options=[p for p in sorted(folder.parent.glob("attempt_*/data"),reverse=True) if p!=folder/"data"]+([cache] if cache else [])
                for cache in options:
                    if reusable_run(cache,"diagnose",["flight_diagnostics.parquet","contiguous_blocks.parquet"],tracks,critical):
                        shutil.copytree(cache,folder/"data")
                        return dict(status="reused",artifact=folder/"data",cache_source=str(cache))
                runner.command(folder,"diagnose_tracks.py",["--measurement",measure_root,"--cohort",route_root/"selected_flights.parquet",
                    "--airports",supporting["airports"],"--out",folder/"data"])
                return dict(artifact=folder/"data")
            diagnosed=runner.stage("diagnose",diagnose,[measure_root/"manifest.json",*critical,*tracks])
            diagnose_root=Path(diagnosed["artifact"])
            def candidates(folder):
                """Run `build_cohort_candidates.py` to link observed scopes with BTS records and propose comparison candidates."""
                runner.command(folder,"build_cohort_candidates.py",["--route-export",route_root,"--diagnosis",diagnose_root,
                    "--bts",supporting["flights"],"--airports",supporting["airports"],"--weather",supporting["weather_observations"],
                    "--restrictions",catalog,"--out",folder/"data"])
                return dict(artifact=folder/"data")
            candidate=runner.stage("cohort_candidates",candidates,[diagnose_root/"flight_diagnostics.parquet",diagnose_root/"contiguous_blocks.parquet",catalog,*supporting.values(),*tracks,*headers])
            candidate_root=Path(candidate["artifact"])
            def prepare_candidates(folder):
                """Run `memo_pipeline.py prepare` on candidate airborne track points and cohort memberships."""
                runner.command(folder,"memo_pipeline.py",["prepare","--tracks",candidate_root/"airborne_track_points.parquet",
                    "--cohort",candidate_root/"flight_cohorts.csv","--out",folder/"data"])
                return dict(artifact=folder/"data")
            prepared=runner.stage("prepare_candidates",prepare_candidates,[candidate_root/"airborne_track_points.parquet",candidate_root/"flight_cohorts.csv"])
            prepared_root=Path(prepared["artifact"])
            # Review's original standalone contract locates prepared/observations.csv
            # under its preparation folder. A small explicit bundle keeps stages immutable.
            def compare(folder):
                """Bundle candidate outputs and run `review_comparisons.py` for descriptive comparison diagnostics."""
                bundle=folder/"input_bundle";bundle.mkdir()
                for name in ["window_candidates.csv","comparison_candidates.csv","flight_scope_review.csv","launch_route_time_support.csv"]:
                    shutil.copy2(candidate_root/name,bundle/name)
                (bundle/"prepared").mkdir();shutil.copy2(prepared_root/"observations.csv",bundle/"prepared/observations.csv")
                runner.command(folder,"review_comparisons.py",["--preparation",bundle,"--bts",supporting["flights"],
                    "--weather",supporting["weather_observations"],"--out",folder/"data"])
                return dict(artifact=folder/"data")
            review_inputs=[candidate_root/name for name in ["window_candidates.csv","comparison_candidates.csv","flight_scope_review.csv","launch_route_time_support.csv"]]
            review_inputs += [prepared_root/"observations.csv",supporting["flights"],supporting["weather_observations"],*HERE.glob("review_sources/*")]
            runner.stage("comparison_review",compare,review_inputs)
            problems=research_readiness(paths)
            def gate(folder):
                """Write `readiness.json` and gate downstream research modeling until reviewed inputs pass `research_readiness`."""
                write_json(folder/"readiness.json",dict(ready=not problems,missing_evidence=problems,
                    note="Generated candidate review flags are never promoted automatically"))
                return dict(status="blocked" if problems else "complete",notes=problems)
            runner.stage("research_inputs",gate,[p for p in paths.values() if p],dict(problems=problems))
            if problems:
                for name in ["prepare_research","historical_model","sensitivity","prediction"]:
                    runner.blocked(name,"Reviewed research inputs are not ready; see research_inputs/readiness.json",[p for p in paths.values() if p])
            else:
                research_tracks=[(Path(c["workspace_root"])/p).resolve() for p in c.get("research",{}).get("track_paths",[])] or [candidate_root/"airborne_track_points.parquet"]
                def research_prepare(folder):
                    """Run `memo_pipeline.py prepare` on reviewed research cohort inputs and configured track files."""
                    runner.command(folder,"memo_pipeline.py",["prepare","--tracks",*research_tracks,
                        "--cohort",paths["cohorts"],"--out",folder/"data"])
                    return dict(artifact=folder/"data")
                rp=runner.stage("prepare_research",research_prepare,[paths["cohorts"],*research_tracks])
                ro=Path(rp["artifact"])/"observations.csv";s=c.get("settings",{})
                args=["--windows",paths["windows"],"--comparisons",paths["comparisons"],"--observations",ro,
                    "--bootstrap-runs",s.get("bootstrap_runs",2000),"--seed",s.get("seed",2026)]
                def historical(folder):
                    """Run `memo_pipeline.py model` on reviewed windows, comparisons, and prepared research observations."""
                    runner.command(folder,"memo_pipeline.py",["model",*args,"--out",folder/"data"])
                    return dict(artifact=folder/"data")
                model=runner.stage("historical_model",historical,[paths["windows"],paths["comparisons"],ro],s)
                model_root=Path(model["artifact"]);coverage=json.loads((model_root/"coverage.json").read_text())
                if not coverage["retained_complete_events"]:
                    runner.blocked("sensitivity","No complete eligible historical events; inspect the model's support audit")
                    runner.blocked("prediction","No complete eligible historical events")
                else:
                    def sensitivity(folder):
                        """Run `memo_pipeline.py sensitivity` across alternative matching configurations."""
                        runner.command(folder,"memo_pipeline.py",["sensitivity",*args,"--out",folder/"data"])
                        return dict(artifact=folder/"data")
                    runner.stage("sensitivity",sensitivity,[paths["windows"],paths["comparisons"],ro],s)
                    scenarios=paths["scenarios"]
                    if coverage["projection_eligible_events"]<2 or not scenarios or not scenarios.is_file() or pd.read_csv(scenarios).empty:
                        runner.blocked("prediction","Need at least two projection-eligible events and sourced low/expected/high scenarios",[model_root/"historical_event_impacts.csv"])
                    else:
                        def prediction(folder):
                            """Run `memo_pipeline.py predict` using projection-eligible historical events, scenarios, and optional costs."""
                            options=["predict","--events",model_root/"historical_event_impacts.csv","--scenarios",scenarios,
                                "--runs",s.get("simulation_runs",10000),"--seed",s.get("seed",2026),"--out",folder/"data"]
                            if paths["costs"] and paths["costs"].is_file() and not pd.read_csv(paths["costs"]).empty:options += ["--costs",paths["costs"]]
                            runner.command(folder,"memo_pipeline.py",options);return dict(artifact=folder/"data")
                        runner.stage("prediction",prediction,[model_root/"historical_event_impacts.csv",scenarios,*([paths["costs"]] if paths["costs"] else [])],s)
            blocked=any(r["status"] in {"partial","blocked"} for r in runner.state["stages"].values())
            runner.state["status"]="completed_with_research_gaps" if blocked else "complete"
        except BaseException:
            runner.state["status"]="failed";raise
        finally:
            runner.state["finished_utc"]=now();runner.save();render_report(runner)
    return runner


def render_report(runner):
    """Render the pipeline `index.html` stage summary dashboard and write `summary.json` from `runner.state`."""
    root=runner.root;state=runner.state
    def link(path,label):
        """Return a relative HTML link under `root`, or an escaped external-source label if outside `root`."""
        p=Path(path)
        try:relative=p.relative_to(root)
        except ValueError:return html.escape(label)+" (external source; see provenance)"
        return '<a href="'+html.escape(relative.as_posix(),quote=True)+'">'+html.escape(label)+'</a>'
    body='<h1>Space Launch Impacts · complete pipeline</h1><p class="status">'+html.escape(state["status"].replace("_"," "))+'</p>'
    body+='<p>Collection → cleaning → restrictions → route selection → QC → cohorts → comparison evidence → reviewed historical analysis → sensitivity → scenarios.</p>'
    body+='<p>Candidate data and verified research results remain separate. Missing evidence never becomes zero impact or an approved review flag.</p>'
    rows=[]
    for name in STAGES:
        r=state["stages"].get(name,{"status":"not_run"});folder=Path(r.get("folder",root))
        artifact=Path(r.get("artifact",folder));links=[]
        for filename in ["review.html","diagnosis.html","readiness.json","coverage.json","scenario_summary.csv","selection_source.json","cleaning_source.json","collection_source.json","blocked.json"]:
            p=artifact/filename
            if not p.exists():p=folder/filename
            if p.is_file():links.append(link(p,filename))
        if (folder/"log.txt").is_file():links.append(link(folder/"log.txt","log"))
        if name=="restrictions" and (folder/"maps/index.html").is_file():links.append(link(folder/"maps/index.html","boundary maps"))
        rows.append('<tr><td>'+html.escape(name.replace("_"," "))+'</td><td>'+html.escape(r["status"])+'</td><td>'+" · ".join(links)+'</td><td>'+html.escape("; ".join(r.get("notes",[])) or r.get("error",""))+'</td></tr>')
    body+='<table><tr><th>Stage</th><th>Status</th><th>Outputs</th><th>Evidence / notes</th></tr>'+''.join(rows)+'</table>'
    summary={"pipeline_status":state["status"],"launch_effect_estimated":False}
    for name,title,image in [("cohort_candidates","Flight and comparison preparation","preparation_summary.png"),("comparison_review","Comparison evidence","comparison_evidence.png")]:
        stage=state["stages"].get(name,{})
        if stage.get("status") in {"complete","reused","partial"}:
            folder=Path(stage["artifact"]);p=folder/"summary.json"
            if p.is_file():
                result=json.loads(p.read_text());summary[name]=result
                body+='<h2>'+title+'</h2>'+pd.DataFrame(list(result.items()),columns=["Measure","Value"]).to_html(index=False,border=0)
            if (folder/image).is_file():body+='<img alt="'+title+'" src="'+(folder/image).relative_to(root).as_posix()+'">'
    model=state["stages"].get("historical_model",{})
    if model.get("status")=="complete":
        folder=Path(model["artifact"]);coverage=json.loads((folder/"coverage.json").read_text())
        summary["historical_model"]=coverage;summary["launch_effect_estimated"]=coverage["retained_complete_events"]>0
        body+='<h2>Historical model</h2>'+pd.read_csv(folder/"historical_event_impacts.csv").to_html(index=False)
    gate=state["stages"].get("research_inputs",{})
    if gate:
        p=Path(gate["folder"])/"readiness.json"
        if p.is_file():summary["research_readiness"]=json.loads(p.read_text())
    body+='<p>'+link(root/"pipeline_state.json","Full stage/provenance state")+' · '+link(root/"summary.json","Run summary")+'</p>'
    css='body{font:15px/1.6 system-ui;max-width:1450px;margin:35px auto;padding:0 25px;color:#193c50}.status{padding:16px;background:#fff0dc;font-weight:700}table{border-collapse:collapse;display:block;overflow:auto;font-size:13px}th,td{padding:9px;border-bottom:1px solid #ccd8df;text-align:left}img{width:100%;max-width:1200px}h2{margin-top:35px}'
    (root/"index.html").write_text('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Space launch pipeline</title><style>'+css+'</style>'+body,encoding="utf-8")
    write_json(root/"summary.json",summary)


def main(argv=None):
    """Parse `plan`, `run`, and optional subcommands, execute the selected command, and return the exit code."""
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="command",required=True)
    for command in ["plan","run"]:
        a=sub.add_parser(command);a.add_argument("--config",type=Path,required=True)
        if command=="run":
            a.add_argument("--out",type=Path,required=True);a.add_argument("--resume",action="store_true")
            a.add_argument("--retry-incomplete",action="store_true");a.add_argument("--require-impact",action="store_true")
    from pipeline_commands import dispatch, register_commands
    register_commands(sub, argv)
    args=p.parse_args(argv)
    try:
        if dispatch(args):
            return 0
        c=load_config(args.config)
        if args.command=="plan":
            print(json.dumps(dict(month=c["month"],collection=c["collection"]["mode"],cleaning=c["cleaning"]["mode"],
                stages=STAGES,credentials="SHERLOCK_COOKIE/SHERLOCK_TOKEN environment only",config=c),indent=2));return 0
        runner=execute(c,args.out,args.resume,args.retry_incomplete)
        summary=json.loads((runner.root/"summary.json").read_text())
        print(json.dumps(dict(status=runner.state["status"],report=str(runner.root/"index.html"),launch_effect_estimated=summary["launch_effect_estimated"]),indent=2))
        return 2 if args.require_impact and not summary["launch_effect_estimated"] else 0
    except (OSError,ValueError,KeyError,StageError) as exc:
        print(f"Pipeline failed: {type(exc).__name__}: {exc}",file=sys.stderr);return 1


if __name__=="__main__":raise SystemExit(main())
