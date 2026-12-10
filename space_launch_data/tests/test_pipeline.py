"""Exercise evidence gates, stale-cache invalidation, retries and noninteractive failures."""
from contextlib import redirect_stdout
from io import StringIO,BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch,MagicMock
from urllib.error import URLError
from types import SimpleNamespace

import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pipeline as p
import collect
import download_month
from launch_periods import WINDOW_COLUMNS,COMPARISON_COLUMNS,WINDOW_REVIEWS
from memo_tracks import COHORT_COLUMNS


class PipelineTests(unittest.TestCase):
    """Test pipeline configuration loading, stage resume/invalidation, locking, HTTP caching, and evidence gates."""
    def config(self,root):
        """Return a minimal valid pipeline configuration dictionary rooted at the given directory."""
        return dict(schema_version=1,workspace_root=str(root),month="2026-07",airports=["LAX","SFO"],
            existing={},collection=dict(mode="existing"),cleaning=dict(mode="reuse"),selection=dict(mode="reuse"),
            restrictions=dict(mode="rebuild_saved_july",root="archives"),research={},settings={})

    def test_configuration_paths_are_relative_to_config_location(self):
        """Verify load_config resolves relative paths against the configuration file's parent directory."""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);directory=root/"configs";directory.mkdir();cfg=self.config(root);cfg["workspace_root"]=".."
            source=directory/"run.json";source.write_text(json.dumps(cfg))
            self.assertEqual(p.load_config(source)["workspace_root"],str(root))

    def test_configuration_rejects_embedded_secrets_and_wrong_month_adapter(self):
        """Verify load_config rejects embedded API keys and unsupported month configurations."""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/"run.json";cfg=self.config(root)
            cfg["collection"]["api_key"]="never-write-me";source.write_text(json.dumps(cfg))
            with self.assertRaisesRegex(ValueError,"environment"):p.load_config(source)
            del cfg["collection"]["api_key"];cfg["month"]="2026-08";source.write_text(json.dumps(cfg))
            with self.assertRaisesRegex(ValueError,"July"):p.load_config(source)

    def test_resume_reuses_complete_stage_and_invalidates_changed_input_content(self):
        """Verify Runner.stage skips unchanged inputs on resume and re-runs when input content changes despite preserved mtime."""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/"input.txt";source.write_text("aaaa");calls=[]
            def action(out):
                """Record the output directory and write a derived test file."""
                calls.append(out);(out/"answer.txt").write_text("derived")
            config=self.config(root);run=root/"run"
            a=p.Runner(run,config);a.stage("test",action,[source])
            b=p.Runner(run,config,resume=True);b.stage("test",action,[source]);self.assertEqual(len(calls),1)
            # Preserving mtime proves resume invalidation hashes file content rather than relying on timestamps.
            stamp=source.stat().st_mtime_ns;source.write_text("bbbb");os.utime(source,ns=(stamp,stamp))
            c=p.Runner(run,config,resume=True);c.stage("test",action,[source]);self.assertEqual(len(calls),2)

    def test_corrupt_output_is_not_a_successful_checkpoint(self):
        """Verify Runner.stage detects modified stage output via checksum and re-executes the stage."""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);run=p.Runner(root/"run",self.config(root));calls=[]
            def action(out):
                """Record the output directory and write a clean stage output file."""
                calls.append(out);(out/"data.txt").write_text("good")
            old=run.stage("test",action);output=Path(old["folder"])/"data.txt";stamp=output.stat().st_mtime_ns
            output.write_text("evil");os.utime(output,ns=(stamp,stamp))
            run.stage("test",action)
            self.assertEqual(len(calls),2)
            self.assertEqual((calls[-1]/"data.txt").read_text(),"good")

    def test_failed_stage_retries_in_a_fresh_attempt_and_preserves_error(self):
        """Verify a failed stage saves error.txt and subsequent runs retry in a fresh attempt folder."""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);runner=p.Runner(root/"run",self.config(root))
            def failure(out):
                """Raise StageError to simulate a failing pipeline stage."""
                raise p.StageError("intentional test failure")
            with self.assertRaises(p.StageError):runner.stage("test",failure)
            first=Path(runner.state["stages"]["test"]["folder"])
            self.assertEqual(runner.state["stages"]["test"]["status"],"failed")
            runner.stage("test",lambda out:(out/"success.txt").write_text("done") and {})
            self.assertTrue((first/"error.txt").exists())
            self.assertEqual(runner.state["stages"]["test"]["attempt"],2)

    def test_expected_missing_evidence_is_blocked_without_raising(self):
        """Verify Runner.blocked records blocked status and writes blocked.json without raising an exception."""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);runner=p.Runner(root/"run",self.config(root))
            row=runner.blocked("historical_model","No actual activation evidence")
            self.assertEqual(row["status"],"blocked")
            self.assertTrue((Path(row["folder"])/"blocked.json").is_file())

    def test_changed_config_cannot_resume_a_different_study(self):
        """Verify resuming a run directory with a changed configuration raises ValueError."""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);config=self.config(root);runner=p.Runner(root/"run",config);runner.save()
            other={**config,"month":"2026-08"}
            with self.assertRaisesRegex(ValueError,"Configuration changed"):p.Runner(root/"run",other,resume=True)

    def test_creating_resume_runner_does_not_overwrite_active_state_before_lock(self):
        """Verify instantiating a resume Runner while locked does not mutate state and nested locks fail."""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);config=self.config(root);run=root/"run"
            runner=p.Runner(run,config);runner.save();before=(run/"pipeline_state.json").read_bytes()
            with p.run_lock(run):
                p.Runner(run,config,resume=True)
                with self.assertRaisesRegex(ValueError,"already running"):
                    with p.run_lock(run):pass
                self.assertEqual((run/"pipeline_state.json").read_bytes(),before)

    def test_evidence_gate_never_promotes_published_times_or_false_review_flags(self):
        """Verify research_readiness rejects published NOTAM times and False review flags and passes only when verified."""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);paths={k:root/(k+".csv") for k in ["windows","comparisons","cohorts"]}
            w={c:"source" for c in WINDOW_COLUMNS};w.update(window_id="launch",event_id="e",kind="launch",time_basis="published_notam")
            for c in WINDOW_REVIEWS:w[c]=False
            pd.DataFrame([w]).to_csv(paths["windows"],index=False)
            pd.DataFrame([dict(launch_window_id="launch",control_window_id="c",comparison_reviewed=False,source="unreviewed")],columns=COMPARISON_COLUMNS).to_csv(paths["comparisons"],index=False)
            cohort={c:"candidate" for c in COHORT_COLUMNS}
            for c in ["scope_reviewed","cohort_reviewed","timing_aligned"]:cohort[c]=False
            pd.DataFrame([cohort]).to_csv(paths["cohorts"],index=False)
            reasons=p.research_readiness(paths)
            self.assertTrue(any("actual activation" in s for s in reasons))
            self.assertTrue(any("reviews" in s for s in reasons))
            for c in WINDOW_REVIEWS:w[c]=True
            w["time_basis"]="actual_activation"
            pd.DataFrame([w]).to_csv(paths["windows"],index=False)
            pd.DataFrame([dict(launch_window_id="launch",control_window_id="c",comparison_reviewed=True,source="unit-test evidence")]).to_csv(paths["comparisons"],index=False)
            for c in ["scope_reviewed","cohort_reviewed","timing_aligned"]:cohort[c]=True
            pd.DataFrame([cohort]).to_csv(paths["cohorts"],index=False)
            self.assertEqual(p.research_readiness(paths),[])

    def test_empty_review_templates_report_all_missing_tables(self):
        """Verify research_readiness reports blocking reasons for all three empty review tables."""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);paths={}
            for name,cols in [("windows",WINDOW_COLUMNS),("comparisons",COMPARISON_COLUMNS),("cohorts",COHORT_COLUMNS)]:
                paths[name]=root/(name+".csv");pd.DataFrame(columns=cols).to_csv(paths[name],index=False)
            self.assertEqual(len(p.research_readiness(paths)),3)

    def test_one_attempt_network_failure_is_bounded_and_keeps_no_partial_file(self):
        """Verify collect.HTTP stops after one attempt on URLError and leaves no .part file behind."""
        with tempfile.TemporaryDirectory() as tmp,patch.object(collect,"urlopen",side_effect=URLError("offline")) as request,patch.object(collect.time,"sleep"):
            http=collect.HTTP(Path(tmp),timeout_seconds=7,attempts=1)
            with self.assertRaises(collect.SourceError):http.fetch("weather.csv","https://example.org/weather",kind="csv")
            self.assertEqual(request.call_count,1)
            self.assertEqual(request.call_args.kwargs["timeout"],7)
            self.assertFalse((Path(tmp)/"weather.csv.part").exists())

    def test_command_timeout_stops_its_process_group_and_saves_safe_argv(self):
        """Verify Runner.command terminates the process group on timeout, writes command.json, and raises StageError."""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);config=self.config(root);config["settings"]["stage_timeout_seconds"]=1
            runner=p.Runner(root/"run",config);folder=runner.root/"test";folder.mkdir()
            process=MagicMock();process.pid=999999;process.wait.side_effect=[subprocess.TimeoutExpired("test",1),0]
            with patch.object(p.subprocess,"Popen",return_value=process),patch.object(p.os,"killpg",create=True) as terminate:
                with self.assertRaises(p.StageError):runner.command(folder,"pipeline.py",["plan","--config","fixture.json"])
            terminate.assert_called_once_with(999999,p.signal.SIGTERM)
            self.assertTrue((folder/"command.json").is_file())

    def test_large_file_identity_does_not_claim_content_hashing(self):
        """Verify file_id omits sha256 and records a metadata-only identity note for large files."""
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"track.parquet"
            # Truncate to 17 MiB to exceed the 16 MiB content-hashing threshold in file_id.
            with path.open("wb") as f:f.truncate(17*1024**2)
            record=p.file_id(path)
            self.assertNotIn("sha256",record)
            self.assertIn("not been hashed",record["identity_note"])

    def test_request_cache_collision_preserves_both_responses_and_relocated_paths(self):
        """Verify HTTP cache separates distinct parameter queries sharing a filename and reuses both offline."""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);old=root/"weather.csv";old.write_bytes(b"first")
            collect.write_json(old.with_suffix(".csv.meta.json"),dict(request=dict(url="https://example.org/weather",parameters=dict(station="LAX")),
                sha256=collect.digest(old),path="/previous/cache/weather.csv"))
            http=collect.HTTP(root,attempts=1)
            with patch.object(collect,"urlopen",return_value=BytesIO(b"second")),patch.object(collect.time,"sleep"):
                new=http.fetch("weather.csv","https://example.org/weather",dict(station="SFO"))
            self.assertNotEqual(new,old)
            self.assertEqual(old.read_bytes(),b"first");self.assertEqual(new.read_bytes(),b"second")
            with patch.object(collect,"urlopen",side_effect=AssertionError("cached request went online")),patch.object(collect.time,"sleep"):
                self.assertEqual(http.fetch("weather.csv","https://example.org/weather",dict(station="SFO")),new)
                self.assertEqual(http.fetch("weather.csv","https://example.org/weather",dict(station="LAX")),old)
            self.assertEqual(http.records[-1]["path"],str(old.resolve()))

    def test_refresh_keeps_previous_raw_response_snapshot(self):
        """Verify HTTP refresh archives the prior response under snapshots/ before overwriting."""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);old=root/"weather.csv";old.write_bytes(b"first")
            collect.write_json(old.with_suffix(".csv.meta.json"),dict(request=dict(url="https://example.org/weather",parameters={}),sha256=collect.digest(old)))
            with patch.object(collect,"urlopen",return_value=BytesIO(b"second")),patch.object(collect.time,"sleep"):
                collect.HTTP(root,refresh=True,attempts=1).fetch("weather.csv","https://example.org/weather")
            self.assertEqual(old.read_bytes(),b"second")
            snapshots=list((root/"snapshots").glob("*.csv"))
            self.assertEqual(len(snapshots),1);self.assertEqual(snapshots[0].read_bytes(),b"first")

    def test_noninteractive_sherlock_never_prompts_when_session_is_missing(self):
        """Verify non-interactive download_month.run raises SherlockError without invoking getpass."""
        with tempfile.TemporaryDirectory() as tmp:
            args=SimpleNamespace(month="2026-07",out=Path(tmp),workers=1,arrow_threads=1,days=[11],products=["IFF"],csv_days=[],non_interactive=True)
            with patch.dict(os.environ,{"SHERLOCK_COOKIE":"","SHERLOCK_TOKEN":""}),patch.object(download_month.getpass,"getpass",side_effect=AssertionError("interactive prompt")):
                with self.assertRaises(download_month.sherlock.SherlockError):download_month.run(args)

    def test_reviewed_inputs_dispatch_full_model_sensitivity_and_prediction_chain(self):
        """Verify pipeline.execute runs prepare, model, sensitivity, and predict in order when synthetic review flags pass."""
        # This is orchestration-only synthetic data. Numerical model behavior is
        # exercised separately by the launch-period and prediction test suites.
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);config=self.config(root);source=root/"source";source.mkdir()
            folders={name:source/name for name in ["public","raw","clean","catalog","routes","measure","diagnose","candidate","prepared","review"]}
            for folder in folders.values():folder.mkdir()
            for name in ["coverage_report.json","source_manifest.json"]:(folders["public"]/name).write_text("{}")
            (folders["raw"]/"2026-07").mkdir();(folders["raw"]/"2026-07/month_report.json").write_text("{}")
            (folders["clean"]/"cleaning_report.json").write_text("{}")
            tables={k:folders["clean"]/(k+".parquet") for k in ["flights","airports","weather_observations"]}
            for file in tables.values():file.write_text("mocked source")
            (folders["catalog"]/"restriction_windows.geojson").write_text("{}")
            for name in ["route_filter_report.json","selected_flights.parquet","track_points.parquet","flight_headers.parquet"]:(folders["routes"]/name).write_text("mocked route source")
            for folder,names in [("measure",["manifest.json","track_metrics.parquet"]),("diagnose",["flight_diagnostics.parquet","contiguous_blocks.parquet"]),
                ("candidate",["airborne_track_points.parquet","flight_cohorts.csv","window_candidates.csv","comparison_candidates.csv","flight_scope_review.csv","launch_route_time_support.csv"]),
                ("prepared",["observations.csv"])]:
                for name in names:(folders[folder]/name).write_text("mocked upstream artifact")
            research=root/"reviewed";research.mkdir()
            w={k:"unit-test evidence" for k in WINDOW_COLUMNS};w.update(window_id="launch",kind="launch",event_id="unit-event",time_basis="actual_activation")
            for k in WINDOW_REVIEWS:w[k]=True
            pd.DataFrame([w]).to_csv(research/"windows.csv",index=False)
            pd.DataFrame([dict(launch_window_id="launch",control_window_id="control",comparison_reviewed=True,source="unit-test evidence")]).to_csv(research/"comparisons.csv",index=False)
            cohort={k:"unit-test fixture" for k in COHORT_COLUMNS}
            for k in ["scope_reviewed","cohort_reviewed","timing_aligned"]:cohort[k]=True
            pd.DataFrame([cohort]).to_csv(research/"cohorts.csv",index=False)
            pd.DataFrame([dict(scenario=s) for s in ["low","expected","high"]]).to_csv(research/"scenarios.csv",index=False)
            config["existing"]={"collection_run":str(folders["public"]),"sherlock_root":str(folders["raw"]),"cleaned":str(folders["clean"]),"route_export":str(folders["routes"])}
            config["restrictions"]={"mode":"existing","root":str(folders["catalog"])}
            config["research"]={k:str(research/(k+".csv")) for k in ["windows","comparisons","cohorts","scenarios"]}
            upstream={"collect_public":"public","collect_tracks":"raw","clean":"clean","restrictions":"catalog","select_routes":"routes",
                      "measure":"measure","diagnose":"diagnose","cohort_candidates":"candidate","prepare_candidates":"prepared","comparison_review":"review"}
            original=p.Runner.stage;calls=[]
            def stage(runner,name,action,inputs=(),settings=None):
                """Stub upstream stages with synthetic artifacts while delegating downstream stages to Runner.stage."""
                if name not in upstream:return original(runner,name,action,inputs,settings)
                folder=runner.root/"stages"/name;folder.mkdir(parents=True,exist_ok=True)
                row=dict(name=name,status="complete",folder=str(folder),artifact=str(folders[upstream[name]]))
                runner.state["stages"][name]=row;return row
            def command(runner,folder,script,args,accepted=(0,)):
                """Record invoked subcommand names and write minimal expected synthetic output files."""
                calls.append(args[0]);target=Path(args[args.index("--out")+1]);target.mkdir()
                if args[0]=="prepare":pd.DataFrame([cohort]).to_csv(target/"observations.csv",index=False)
                elif args[0]=="model":
                    collect.write_json(target/"coverage.json",dict(retained_complete_events=2,projection_eligible_events=2))
                    pd.DataFrame([dict(event_id="unit-test-1",status="retained"),dict(event_id="unit-test-2",status="retained")]).to_csv(target/"historical_event_impacts.csv",index=False)
                elif args[0]=="predict":pd.DataFrame([dict(scenario="unit-test-only")]).to_csv(target/"scenario_summary.csv",index=False)
                return 0
            with patch.object(p,"cleaned_files",return_value=({},[])),patch.object(p,"clean_table",side_effect=lambda root,kind:tables[kind]),\
                 patch.object(p,"route_files",return_value=({},[folders["routes"]/"track_points.parquet"],[folders["routes"]/"flight_headers.parquet"])),\
                 patch.object(p.Runner,"stage",stage),patch.object(p.Runner,"command",command):
                result=p.execute(config,root/"run")
            self.assertEqual(calls,["prepare","model","sensitivity","predict"])
            self.assertEqual(result.state["status"],"complete")
            self.assertTrue(json.loads((root/"run/summary.json").read_text())["launch_effect_estimated"])


if __name__=="__main__":unittest.main()
