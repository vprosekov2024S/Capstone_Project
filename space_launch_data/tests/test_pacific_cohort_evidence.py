"""Unit tests for fixed Pacific cohort case design, segment attachment, wind cycle completeness, and enrichment."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pacific_cohort_evidence import (attach_segments, fixed_case_design, complete_wind_cycles,
                                     member_evidence, enrich_cases, SITES, PRESSURES)


class CohortEvidenceTests(unittest.TestCase):
    """Test suite for fixed control-date slot accounting, segment linkage, and case evidence enrichment."""

    def fixture(self, missing=()):
        """Build synthetic comparisons, members, calendar, windows, surface, and retention fixture DataFrames."""
        event='event';days=['2026-08-04','2026-08-18','2026-08-25']
        def row(key,role,day):
            """Construct a single target or control member row dictionary for the given Pacific date."""
            start=pd.Timestamp(day+'T19:00Z');wid='target_event' if role=='target' else 'control_event_'+day
            return dict(event_id=event,window_id=wid,flight_key=key,association_id='a_'+key,
                variant='exit_121W',Origin='LAX',Dest='HNL',aircraft_type='B763',pacific_hour=12,
                role=role,window_start_utc=start,window_end_utc=start+pd.Timedelta(hours=4),
                status='observed_coastal_segment',measurement_candidate_usable=True,
                distance_km=100.,start_utc=start,end_utc=start+pd.Timedelta(minutes=20),
                start_longitude=-119.,end_longitude=-121.,start_latitude=34.,end_latitude=34.)
        rows=[row('target','target','2026-08-11')]
        for i,day in enumerate(days):
            if i not in missing:rows.append(row('peer'+str(i),'control',day))
        members=pd.DataFrame(rows)
        status='missing_fixed_aircraft_hour_control' if missing else 'exploratory_segment_comparison'
        comparisons=pd.DataFrame([dict(event_id=event,flight_key='target',variant='exit_121W',
            status=status,target_distance_km=100.,equal_date_baseline_km=100.,signed_difference_km=0.)])
        calendar=pd.DataFrame([dict(event_id=event,candidate_date=day,fixed_before_distance=True,
            other_completed_catalog_launch=False) for day in days])
        windows=pd.DataFrame([dict(event_id=event,status='published_plan_interval_available',
            start_utc='2026-08-11T19:00Z',end_utc='2026-08-11T23:00Z')])
        surface=pd.DataFrame([dict(event_id=event,target_flight_key='target',control_flight_key=r.flight_key,
            control_window_id=r.window_id,side=side,surface_evidence_complete=True,surface_pattern_candidate=True)
            for r in members[members.role.eq('control')].itertuples() for side in ['origin','destination']])
        retention=pd.DataFrame([dict(event_id=event,Origin='LAX',Dest='HNL',pacific_hour=12,
            control_window_id='control_event_'+d,absolute_retention_difference=.1,
            above_exploratory_20pp_flag=False,all_fixed_window_strata_present=True) for d in days])
        return comparisons,members,calendar,windows,surface,retention

    def test_missing_fixed_peer_keeps_all_three_date_slots(self):
        """Verify fixed_case_design retains all three fixed control date slots and marks missing peer evidence as NA."""
        args=self.fixture(missing=(1,));cases,dates,links=fixed_case_design(*args)
        self.assertEqual(len(cases),1);self.assertEqual(len(dates),3)  # All 3 fixed control date slots preserved.
        self.assertEqual(dates.missing_fixed_peer.sum(),1)
        missing=dates[dates.missing_fixed_peer].iloc[0]
        self.assertTrue(pd.isna(missing.all_peer_endpoint_surface_evidence_complete))
        self.assertEqual(missing.control_pacific_date,'2026-08-18')
        self.assertEqual(len(links),3)

    def test_all_peers_on_one_date_are_retained_and_dates_have_equal_weight(self):
        """Verify multiple peer flights on a single control date are all retained with per-date slot accounting."""
        args=list(self.fixture());m=args[1]
        m.loc[m.flight_key.eq('peer0'),'distance_km']=80.
        extra=m[m.flight_key.eq('peer0')].copy();extra['flight_key']='extra';extra['association_id']='extra'
        extra['distance_km']=120.;args[1]=pd.concat([m,extra],ignore_index=True)
        s=args[4][args[4].control_flight_key.eq('peer0')].copy();s['control_flight_key']='extra'
        args[4]=pd.concat([args[4],s],ignore_index=True)
        cases,dates,links=fixed_case_design(*args)
        self.assertEqual(cases.iloc[0].known_control_peer_memberships,4)
        self.assertEqual(dates.iloc[0].known_metadata_peer_rows,2)
        self.assertEqual(links.flight_key.nunique(),5)

    def test_unavailable_surface_peer_cannot_disappear_from_complete_check(self):
        """Verify an incomplete endpoint surface record causes the date slot completeness check to be False."""
        args=list(self.fixture());args[4]=args[4].iloc[:-1]
        _,dates,_=fixed_case_design(*args)
        self.assertFalse(dates.iloc[-1].all_peer_endpoint_surface_evidence_complete)

    def test_missing_retention_fraction_remains_an_evidence_gap(self):
        """Verify NaN retention difference marks retention_evidence_available as False for that date slot."""
        args=list(self.fixture());args[5].loc[0,'absolute_retention_difference']=np.nan
        _,dates,_=fixed_case_design(*args)
        self.assertFalse(dates.iloc[0].retention_evidence_available)

    def test_duplicate_or_replaced_fixed_dates_are_rejected(self):
        """Verify dropping a fixed calendar date or substituting an unapproved control window_id raises ValueError."""
        args=list(self.fixture());args[2]=args[2].iloc[:2]
        with self.assertRaises(ValueError):fixed_case_design(*args)
        args=list(self.fixture());args[1].loc[1,'window_id']='unapproved_replacement'
        with self.assertRaises(ValueError):fixed_case_design(*args)

    def test_control_time_shift_cannot_cross_to_wrong_day_silently(self):
        """Verify shifting a control window timestamp to a different day raises ValueError in fixed_case_design."""
        args=list(self.fixture());args[1].loc[1,'window_start_utc']+=pd.Timedelta(days=1)
        with self.assertRaises(ValueError):fixed_case_design(*args)

    def test_original_status_or_distance_change_is_rejected(self):
        """Verify modifying a comparison's signed distance difference inconsistently raises ValueError."""
        args=list(self.fixture());args[0].loc[0,'signed_difference_km']=3.
        with self.assertRaises(ValueError):fixed_case_design(*args)

    def test_selected_source_cannot_be_replaced(self):
        """Verify attach_segments raises ValueError if an association_id does not match the selected segment."""
        _,members,*_=self.fixture();segments=members.copy()
        segments.loc[0,'association_id']='another_scope'
        with self.assertRaises(ValueError):attach_segments(members,segments)

    def test_reused_membership_is_allowed_but_duplicate_window_member_is_not(self):
        """Verify reusing a flight across distinct events is permitted while duplicate window members raise ValueError."""
        _,members,*_=self.fixture();segments=members.copy()
        reused=members.iloc[:1].copy();reused['event_id']='other';reused['window_id']='target_other'
        self.assertEqual(len(attach_segments(pd.concat([members,reused]),segments)),5)  # Cross-event reuse is valid.
        with self.assertRaises(ValueError):attach_segments(pd.concat([members,members.iloc[:1]]),segments)  # Same window duplicate fails.

    def test_model_cycle_requires_every_fixed_site_pressure_component(self):
        """Verify complete_wind_cycles accepts a cycle only when all site, pressure, and U/V values are present."""
        rows=[dict(analysis_utc='2026-08-12T00:00Z',site=site,pressure_or_level=p,
            parameter=k,value=1.) for site,_,_ in SITES for p in PRESSURES for k in ['UGRD','VGRD']]
        d=pd.DataFrame(rows)
        self.assertEqual(len(complete_wind_cycles(d)),1)
        self.assertEqual(complete_wind_cycles(d.iloc[:-1]),set())
        d.loc[0,'value']=np.nan;self.assertEqual(complete_wind_cycles(d),set())

    def test_missing_track_is_unknown_not_zero_polygon_hits(self):
        """Verify member_evidence leaves recovered hit links as NaN and measurability False when tracks are absent."""
        _,members,*_=self.fixture()
        evidence,passages=member_evidence(members,{},[],set(),set(),set())
        self.assertEqual(len(evidence),4)
        self.assertTrue(evidence.recovered_component_hit_links.isna().all())
        self.assertFalse(evidence.coastal_segment_measurable.any())
        self.assertTrue(passages.empty)

    def test_full_case_enrichment_retains_existing_flags_and_missing_dates(self):
        """Verify enrich_cases preserves unverified activation, weather, and approval flags and missing control counts."""
        args=self.fixture(missing=(1,));cases,dates,links=fixed_case_design(*args)
        cases['actual_activation_verified']=False;cases['weather_reviewed']=False
        evidence,_=member_evidence(args[1],{},[],set(),set(),set())
        result,joined=enrich_cases(cases,dates,links,evidence)
        self.assertEqual(len(result),1);self.assertEqual(result.iloc[0].missing_control_dates,1)
        self.assertFalse(result.iloc[0].all_fixed_members_coastal_segments_measurable)
        self.assertFalse(result.iloc[0].actual_activation_verified)
        self.assertFalse(result.iloc[0].weather_reviewed)
        self.assertFalse(result.iloc[0].comparison_approved)  # Approval flags remain false until formally verified.

    def test_pipeline_dispatch(self):
        """Verify the pacific-cohort-evidence CLI subcommand dispatches to pacific_cohort_evidence.run."""
        import pipeline
        with patch('pacific_cohort_evidence.run') as run:
            self.assertEqual(pipeline.main(['pacific-cohort-evidence','--review','r','--tracks','t',
                '--boundaries','b','--case-sources','s','--out','fresh']),0)
        run.assert_called_once()


if __name__=='__main__':unittest.main()
