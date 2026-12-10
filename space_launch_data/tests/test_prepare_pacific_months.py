"""Unit tests for multi-month Pacific preparation, sample archive reuse, and signature checks."""
import argparse
from datetime import date
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import filter_pacific_routes
import prepare_pacific_months as prep
import pipeline


class ExtraMonthPreparationTests(unittest.TestCase):
    """Test public-only resume behavior, unauthenticated Sherlock blocking, and sample archive sharing."""
    def fixture(self, root):
        """Create a synthetic public-run workspace, preparation config JSON, and carrier code registry in root."""
        public=root/'public';public.mkdir()
        (public/'coverage_report.json').write_text(json.dumps(dict(start_pacific='2026-06-01',end_pacific='2026-06-30',
            airports=['LAX','HNL','OGG','KOA','LIH','ITO'],sources={'flights':{'status':'complete'}})))
        (public/'source_manifest.json').write_text('{}')
        pd.DataFrame(dict(Reporting_Airline=['UA'],Flight_Number_Reporting_Airline=['2390'],Origin=['LAX'],Dest=['HNL'])).to_parquet(public/'flights.parquet',index=False)
        config=root/'config.json'
        config.write_text(json.dumps(dict(workspace_root=str(root),sherlock_root='sources',months={
            '2026-06':dict(public_run='public',sample_days=[8,15,22,29])})))
        # Use the real carrier registry while keeping every data input synthetic.
        codes=root/'space_launch_data/review_sources';codes.mkdir(parents=True)
        shutil.copyfile(Path(__file__).resolve().parents[1]/'review_sources/carrier_codes.csv',codes/'carrier_codes.csv')
        return config

    def args(self,root,config,resume=False):
        """Build an argparse.Namespace of preparation CLI options for prepare_pacific_months.run."""
        return argparse.Namespace(config=config,out=root/'run',scope='full',download_sherlock=True,
                                  resume=resume,retry_incomplete=False)

    def command(self, runner, folder, script, args, accepted=(0,)):
        """Mock pipeline.Runner.command to block unauthenticated downloads and simulate public cleaning and filtering."""
        def arg(name):
            """Return the Path argument immediately following name in args."""
            return Path(args[args.index(name)+1])
        target=arg('--out')
        if script=='download_month.py':
            self.fail('No authenticated download may start without a session')
        if script=='clean_data.py':
            target.mkdir(parents=True)
            source=arg('--non-sherlock-run')/'flights.parquet';output=target/'flights.parquet';shutil.copyfile(source,output)
            # Return exit code 3 (partial coverage with Sherlock gaps) to mirror clean_data.py convention.
            (target/'cleaning_report.json').write_text(json.dumps(dict(month='2026-06',files={
                'bts':dict(kind='flights',status='complete',output=str(output),bytes=output.stat().st_size)},
                coverage_gaps=[dict(source='sherlock',details='missing')])) )
            return 3
        if script=='filter_pacific_routes.py':
            filter_pacific_routes.run(argparse.Namespace(month='2026-06',cleaned=arg('--cleaned'),out=target,
                carrier_codes=Path(runner.config['workspace_root'])/'space_launch_data/review_sources/carrier_codes.csv',batch_rows=10))
            return 0
        self.fail('Unexpected command '+script)

    def test_missing_session_does_not_skip_public_cleaning_or_invent_tracks(self):
        """Verify prep.run completes public BTS cleaning without Sherlock credentials, blocks the track stage, leaves track count None, and reports research gaps."""
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);config=self.fixture(root)
            test=self
            with patch.dict('os.environ',{'SHERLOCK_TOKEN':'','SHERLOCK_COOKIE':''}), patch.object(pipeline.Runner,'command',autospec=True,side_effect=lambda *a,**k:test.command(*a,**k)):
                prep.run(self.args(root,config))
            state=json.loads((root/'run/pipeline_state.json').read_text())
            self.assertEqual(state['stages']['tracks_2026-06']['status'],'blocked')
            summary=json.loads((root/'run/summary.json').read_text())
            self.assertIsNone(summary['months'][0]['filtered_track_rows'])
            self.assertEqual(summary['months'][0]['bts_reporting_rows'],1)
            self.assertEqual(summary['status'],'completed_with_research_gaps')

    def test_resume_rechecks_changed_public_input(self):
        """Verify prep.run with resume=True re-runs public cleaning when flights.parquet changes and updates BTS row counts."""
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);config=self.fixture(root);test=self
            with patch.dict('os.environ',{'SHERLOCK_TOKEN':'','SHERLOCK_COOKIE':''}), patch.object(pipeline.Runner,'command',autospec=True,side_effect=lambda *a,**k:test.command(*a,**k)):
                prep.run(self.args(root,config))
                source=root/'public/flights.parquet'
                rows=pd.read_parquet(source);pd.concat([rows,rows.assign(Flight_Number_Reporting_Airline='2')]).to_parquet(source,index=False)
                prep.run(self.args(root,config,resume=True))
            state=json.loads((root/'run/pipeline_state.json').read_text())
            self.assertEqual(state['stages']['clean_2026-06']['attempt'],2)
            summary=json.loads((root/'run/summary.json').read_text())
            self.assertEqual(summary['months'][0]['bts_reporting_rows'],2)

    def test_invalid_sample_date_is_rejected_before_acquisition(self):
        """Verify prep.load_preparation raises ValueError when sample_days contains an invalid calendar day."""
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);config=self.fixture(root)
            c=json.loads(config.read_text());c['months']['2026-06']['sample_days']=[31];config.write_text(json.dumps(c))
            with self.assertRaises(ValueError):prep.load_preparation(config)

    def test_native_runner_dispatch(self):
        """Verify pipeline.main dispatches prepare-pacific-months to prepare_pacific_months.run and returns zero."""
        with patch('prepare_pacific_months.run') as run:
            self.assertEqual(pipeline.main(['prepare-pacific-months','--config','/tmp/prep.json','--out','/tmp/prep']),0)
            run.assert_called_once()

    def test_full_acquisition_reuses_sample_archive_without_overwriting_decisions(self):
        """Verify prep.share_sample_downloads reuses sample archives without altering source bytes or overwriting existing manifests."""
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)/'sources';sample=root.with_name('sources_samples')/'2026-06/raw/20260608/IFF'
            sample.mkdir(parents=True);archive=sample/'response.zip';archive.write_bytes(b'preserved source bytes')
            manifest=dict(files=[dict(remote_path=prep.remote_path('2026-06',8,'IFF'),local_file=str(archive),bytes=archive.stat().st_size)])
            (sample/'download_manifest.json').write_text(json.dumps(manifest))
            before=archive.read_bytes()
            reused=prep.share_sample_downloads(root,'2026-06',[8])
            self.assertEqual(len(reused),1)
            self.assertEqual(archive.read_bytes(),before)
            target=root/'2026-06/raw/20260608/IFF/download_manifest.json'
            self.assertEqual(json.loads(target.read_text()),manifest)
            # Existing manifest files must not be clobbered on a subsequent share_sample_downloads call.
            target.write_text('{"existing":"decision"}')
            self.assertEqual(prep.share_sample_downloads(root,'2026-06',[8]),[])
            self.assertEqual(json.loads(target.read_text()),{'existing':'decision'})

    def test_changed_candidate_population_is_rejected_without_authentication(self):
        """Verify prep.imported_files raises ValueError when the expected candidate-selection signature mismatches the import report."""
        with tempfile.TemporaryDirectory() as t:
            report=Path(t)/'month_report.json'
            report.write_text(json.dumps(dict(jobs={'08/IFF':dict(status='complete',import_selection_signature='old',outputs=[])})))
            with self.assertRaisesRegex(ValueError,'population changed'):
                prep.imported_files(report,expected_selection='new',enforce_selection=True)


if __name__=='__main__':unittest.main()
